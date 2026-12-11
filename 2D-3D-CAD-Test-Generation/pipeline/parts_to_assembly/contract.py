"""Job contract shared by the engine and the UI/API (Architecture/19). Pure data + atomic file helpers; no CAD imports.

A job lives in one output directory:

    job.json            request + state                      events.jsonl     monotonic stage events (one JSON per line)
    result.json         final result (below)                 artifacts.json   artifact manifest (id, type, relative path, sha256, size, verified)
    inputs_manifest.json drawing_evidence.json geometry/*.json bom_mapping.json mate_plan.json solver_report.json
    Native_Parts/*.SLDPRT  <name>.SLDASM  PackAndGo.zip  assembly.step  assembled.stl  exploded.stl  meshes/<occ>.stl  transforms.json
    Screenshots/  QA/  Logs/  Recordings/   (OBS: assembly.mkv + assembly.mp4)
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Optional

STATES = ("QUEUED", "RUNNING", "REVIEW_REQUIRED", "FAILED", "CANCELLED", "VERIFIED")
TERMINAL = ("REVIEW_REQUIRED", "FAILED", "CANCELLED", "VERIFIED")
STAGES = ("validate", "drawing", "geometry", "bom", "mates", "solve", "native", "verify", "explode", "export", "recording")
STAGE_LABELS = {"validate": "Validate inputs", "drawing": "Extract drawing evidence", "geometry": "Extract B-rep geometry", "bom": "Map BOM", "mates": "Discover mates",
                "solve": "Solve constraints", "native": "Build native assembly", "verify": "Full-definition verification", "explode": "Native exploded view",
                "export": "Export artifacts", "recording": "OBS recording"}
ARTIFACT_TYPES = ("native_assembly", "native_part", "pack_and_go", "step", "stl_assembled", "stl_exploded", "mesh", "transforms", "recording_mkv", "recording_mp4",
                  "qa_report", "screenshot", "log", "evidence", "plan")
# request fields
REQUEST_DEFAULTS = {"level": 3, "parts_dir": "", "drawing_pdf": "", "bom_csv": "", "recording": False, "exploded": True, "model": None, "max_cost_usd": 5.0,
                    "worker": "solidworks", "options": {}}
MAX_OCCURRENCES = 35
PREFERRED_OCCURRENCES = 25


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json_atomic(path: Path, obj: Any) -> None:
    """Write via a unique temp file and os.replace, retrying: on Windows a poller holding the target open makes os.replace raise PermissionError."""
    import os, uuid
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(obj, indent=2, default=str), encoding="utf-8")
    for k in range(40):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05 * (k + 1) ** 0.5)
    try:
        path.write_text(tmp.read_text(encoding="utf-8"), encoding="utf-8")
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


class EventLog:
    """Monotonic stage events. ``seq`` increases by one per event; the UI polls ``events.jsonl`` with ``?since=<seq>`` or streams it."""

    def __init__(self, out_dir: Path, on_event=None, t0: Optional[float] = None):
        self.path = Path(out_dir) / "events.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.seq = 0
        if self.path.is_file():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                try: self.seq = max(self.seq, int(json.loads(line)["seq"]))
                except Exception: pass
        self.on_event = on_event
        self.t0 = t0 or time.time()
        self.cost_usd = 0.0

    def emit(self, stage: str, status: str, message: str = "", progress: Optional[float] = None, **extra) -> dict:
        self.seq += 1
        ev = {"seq": self.seq, "ts": now_iso(), "stage": stage, "status": status, "message": message, "progress": progress,
              "elapsed_ms": int((time.time() - self.t0) * 1000), "cost_usd": round(self.cost_usd, 6), **extra}
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, default=str) + "\n")
        if self.on_event:
            try: self.on_event(ev)
            except Exception: pass
        return ev


def artifact(out_dir: Path, rel: str, type_: str, label: str = "", verified: bool = False, source: str = "", **extra) -> Optional[dict]:
    p = Path(out_dir) / rel
    if not p.is_file() or p.stat().st_size == 0:
        return None
    return {"id": rel.replace("\\", "/"), "type": type_, "label": label or p.name, "path": rel.replace("\\", "/"), "sha256": sha256_file(p), "size": p.stat().st_size,
            "verified": bool(verified), "source_configuration": source, **extra}


def write_manifest(out_dir: Path, artifacts: list[dict]) -> dict:
    m = {"generated": now_iso(), "artifacts": [a for a in artifacts if a]}
    write_json_atomic(Path(out_dir) / "artifacts.json", m)
    return m


def artifact_path(out_dir: Path, artifact_id: str) -> Optional[Path]:
    """Allowlisted download: only registered artifacts, never a free path."""
    m = read_json(Path(out_dir) / "artifacts.json", {"artifacts": []})
    for a in m.get("artifacts", []):
        if a["id"] == artifact_id:
            p = (Path(out_dir) / a["path"]).resolve()
            if str(p).startswith(str(Path(out_dir).resolve())) and p.is_file():
                return p
    return None


# ---- transforms.json: viewer contract (Architecture/15). Matrices are 4x4, ROW-major list of 16, column-vector convention: world = M @ [x y z 1]^T, millimetres, right-handed.
def transforms_doc(occurrences: list[dict], bbox_assembled: list[float], bbox_exploded: list[float]) -> dict:
    return {"units": "mm", "matrix_convention": "row-major 4x4, column vectors, world = M @ local", "handedness": "right", "occurrences": occurrences,
            "bbox_assembled_mm": bbox_assembled, "bbox_exploded_mm": bbox_exploded}


RESULT_KEYS = ("job_id", "state", "level", "instances", "full_definition", "mate_errors", "interference_count", "dimension_checks", "corrections", "assumptions",
               "warnings", "run_cost", "elapsed_ms", "artifacts", "gates", "scores", "recording", "exploded_view")


def mock_job(out_dir: Path, level: int = 3, n: int = 6, state: str = "VERIFIED", skip_stages=()) -> dict:
    """Write a complete synthetic job directory (cube meshes, transforms, events, result, manifest) so the UI/API can be developed and tested without CAD."""
    import struct
    out_dir = Path(out_dir); (out_dir / "meshes").mkdir(parents=True, exist_ok=True)

    def cube_stl(path: Path, s: float):
        tris = []
        v = [(-s, -s, -s), (s, -s, -s), (s, s, -s), (-s, s, -s), (-s, -s, s), (s, -s, s), (s, s, s), (-s, s, s)]
        for a, b, c in ((0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6), (1, 2, 6), (1, 6, 5), (3, 0, 4), (3, 4, 7)):
            tris.append((v[a], v[b], v[c]))
        with open(path, "wb") as f:
            f.write(b"mock".ljust(80, b" ")); f.write(struct.pack("<I", len(tris)))
            for t in tris:
                f.write(struct.pack("<3f", 0, 0, 0))
                for p in t: f.write(struct.pack("<3f", *p))
                f.write(b"\0\0")
    occs = []; arts = []
    for i in range(n):
        occ = f"P{i+1:03d}-1"; mesh = f"meshes/{occ}.stl"; cube_stl(out_dir / mesh, 5 + i)
        a = [1, 0, 0, 12.0 * i, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]; e = [1, 0, 0, 12.0 * i, 0, 1, 0, 40.0 * (i % 3), 0, 0, 1, 25.0 * i, 0, 0, 0, 1]
        occs.append({"id": occ, "part_id": f"P{i+1:03d}", "name": f"Part {i+1}", "mesh": mesh, "assembled": a, "exploded": e, "fixed": i == 0})
        arts.append(artifact(out_dir, mesh, "mesh", occ, True))
    write_json_atomic(out_dir / "transforms.json", transforms_doc(occs, [-10, -10, -10, 80, 10, 10], [-10, -10, -10, 80, 90, 150]))
    cube_stl(out_dir / "assembled.stl", 20); cube_stl(out_dir / "exploded.stl", 30)
    (out_dir / "assembly.step").write_text("ISO-10303-21; mock", encoding="utf-8"); (out_dir / "Assembly.SLDASM").write_bytes(b"mock"); (out_dir / "PackAndGo.zip").write_bytes(b"PK\x05\x06" + b"\0" * 18)
    (out_dir / "QA").mkdir(exist_ok=True); (out_dir / "QA" / "final_report.md").write_text("# mock report\n", encoding="utf-8")
    for rel, t in (("transforms.json", "transforms"), ("assembled.stl", "stl_assembled"), ("exploded.stl", "stl_exploded"), ("assembly.step", "step"), ("Assembly.SLDASM", "native_assembly"),
                   ("PackAndGo.zip", "pack_and_go"), ("QA/final_report.md", "qa_report")):
        arts.append(artifact(out_dir, rel, t, rel, True))
    manifest = write_manifest(out_dir, arts)
    ev = EventLog(out_dir)
    for i, st in enumerate(STAGES):
        if skip_stages and st in skip_stages:
            ev.emit(st, "skipped", STAGE_LABELS[st], progress=(i + 1) / len(STAGES))
        else:
            ev.emit(st, "done", STAGE_LABELS[st], progress=(i + 1) / len(STAGES))
    res = {"job_id": out_dir.name, "state": state, "level": level, "instances": [{"id": o["id"], "part_id": o["part_id"], "fixed": o["fixed"], "constrained_status": "fully constrained" if not o["fixed"] else "fixed"} for o in occs],
           "full_definition": {"pass": True, "fixed_components": [occs[0]["id"]], "not_fully_constrained": [], "mate_count": 2 * n}, "mate_errors": [], "interference_count": 0,
           "dimension_checks": [{"id": "D1", "text": "mock", "expected": 10.0, "measured": 10.0, "unit": "mm", "tolerance": 0.1, "pass": True}], "corrections": [{"stage": "mates", "failure_class": "mate reference", "attempt": 1, "before": "x", "after": "y", "evidence": "mock", "cost_usd": 0.0}],
           "assumptions": [], "warnings": [], "run_cost": {"usd": 0.0, "input_tokens": 0, "output_tokens": 0, "calls": 0}, "elapsed_ms": 1000, "artifacts": manifest["artifacts"],
           "gates": {"completeness": True, "full_definition": True, "interference": True, "exploded_view": True, "exports": True, "recording": None}, "scores": None, "recording": None,
           "exploded_view": {"name": "Automatic_Service_Exploded", "steps": n}}
    write_json_atomic(out_dir / "result.json", res); 
    if not (out_dir / "job.json").is_file():
        write_json_atomic(out_dir / "job.json", {"request": dict(REQUEST_DEFAULTS, level=level), "state": state, "created": now_iso()})
    return res
