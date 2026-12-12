"""Parts -> Assembly API (UI half of the Parts -> Assembly feature; contract: pipeline/parts_to_assembly/{contract,job}.py, Architecture/14, 16, 19).

Mounted by ``app.py`` through :func:`install`, behind ``MCAGENT_PARTS_ASSEMBLY`` (default ON; ``0`` removes every route). Routes live under
``/api/parts-assembly``. A job runs in its own store (``<DATA>/parts_assembly/jobs/<job_id>/``); nothing here reads a part, weldment or assembly-design run.

Safety rules (tested in tests/server/test_parts_assembly_api.py):
  * uploads: extension allowlist (.step .stp .sldprt / .pdf / .csv), per-file and total size caps, a plain base name only (no separators, ``..``, drive letters,
    control characters), no duplicate names (case-insensitive), light content check (PDF / STEP signature), staged under ``<DATA>/parts_assembly/inputs/<id>/``;
  * packaged benchmarks: only ``Input_Parts``, ``Assembly_Drawing`` and ``BOM`` of ``SolidFlow_Assembly_Tests/Benchmarks/Level_*``; symlinks are skipped and
    ``Evaluator_Only`` is never read; the inputs are COPIED into the staging folder so a job never touches the benchmark tree;
  * downloads: only artifacts registered in the job's ``artifacts.json`` (``contract.artifact_path``) and still inside the job folder; HTTP Range works (mp4);
  * responses carry no absolute filesystem paths and no secret-looking text (``clean``).
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import os
import re
import shutil
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

PREFIX = "/api/parts-assembly"
MOCK_LABEL = "Preview (mock) — no CAD run, never verified"
BENCH_LABEL = "original synthetic benchmark — not third-party CAD"
PART_EXT = (".step", ".stp", ".sldprt")
MAX_PART_BYTES = 200 * 1024 * 1024
MAX_DRAWING_BYTES = 60 * 1024 * 1024
MAX_BOM_BYTES = 1024 * 1024
MAX_TOTAL_BYTES = 1024 * 1024 * 1024
MAX_PARTS = 60
NAME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ \-()+]{0,127}$")
LEVEL_DIR = re.compile(r"^Level_(\d+)$")
JOB_ID = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
TERMINAL = ("REVIEW_REQUIRED", "FAILED", "CANCELLED", "VERIFIED")
MEDIA = {".stl": "model/stl", ".step": "application/step", ".stp": "application/step", ".zip": "application/zip", ".mp4": "video/mp4", ".mkv": "video/x-matroska",
         ".sldasm": "application/octet-stream", ".sldprt": "application/octet-stream", ".json": "application/json", ".md": "text/markdown; charset=utf-8",
         ".png": "image/png", ".jpg": "image/jpeg", ".csv": "text/csv; charset=utf-8", ".log": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8",
         ".pdf": "application/pdf", ".html": "text/plain; charset=utf-8"}

_SECRET = re.compile(r"(sk-[A-Za-z0-9_\-]{8,}|Bearer\s+[A-Za-z0-9._\-]{8,}|(?i:api[_-]?key|token|password|passwd|secret|authorization)\s*[:=]\s*\S+)")
_WINPATH = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\)[^\s\"'<>|*?]+")
_POSIXPATH = re.compile(r"(?<![\w.:/-])/(?:home|Users|tmp|var|etc|mnt|opt|root|private|srv|usr)/[^\s\"'<>|*?]+")
_CACHE: dict[str, Any] = {}
_CACHE_LOCK = threading.Lock()


def enabled() -> bool:
    return os.environ.get("MCAGENT_PARTS_ASSEMBLY", "1").strip().lower() not in ("0", "false", "off", "no")


def clean(value: Any) -> Any:
    """Redact secret-looking text and absolute filesystem paths from anything returned to the client."""
    if isinstance(value, str):
        v = _SECRET.sub("[redacted]", value)
        v = _WINPATH.sub("[path]", v)
        return _POSIXPATH.sub("[path]", v)
    if isinstance(value, list):
        return [clean(x) for x in value]
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    return value


def safe_name(raw: str) -> str:
    """A plain base name or HTTPException(400). Folder uploads send base names; anything with a path component is refused rather than flattened."""
    name = raw or ""
    if not name or any(c in name for c in "/\\:\x00") or ".." in name or name.startswith(".") or any(ord(c) < 32 for c in name) or not NAME_OK.match(name):
        raise HTTPException(400, f"unsafe or unsupported file name: {clean(name)[:60]!r}")
    if name != name.strip() or name.endswith("."):
        raise HTTPException(400, "unsafe file name")
    return name


def ext_of(name: str) -> str:
    return os.path.splitext(name)[1].lower()


def check_signature(path: Path, ext: str) -> None:
    with open(path, "rb") as f:
        head = f.read(1024)
    if ext == ".pdf" and not head.lstrip().startswith(b"%PDF"):
        raise HTTPException(400, f"{path.name} is not a PDF file")
    if ext in (".step", ".stp") and b"ISO-10303-21" not in head:
        raise HTTPException(400, f"{path.name} is not a STEP file (no ISO-10303-21 header)")


def harden_atomic_writes(C) -> None:
    """Windows: os.replace raises PermissionError while another process or thread (this API's pollers, a sync client, an indexer) has the target open.
    ``contract.write_json_atomic`` does not retry, so a poll that lands inside a state write could fail the job. Wrap it once with a short retry; a no-op
    once the contract itself retries (it carries the marker attribute)."""
    fn = C.write_json_atomic
    if getattr(fn, "_retries", False):
        return

    def write_json_atomic(path, obj):
        for attempt in range(40):
            try:
                return fn(path, obj)
            except PermissionError:
                if attempt == 39:
                    raise
                time.sleep(0.025)

    write_json_atomic._retries = True      # type: ignore[attr-defined]
    C.write_json_atomic = write_json_atomic


def make_router(app_module) -> APIRouter:
    r = APIRouter()
    project = Path(app_module.PROJECT_DIR)
    if str(project) not in sys.path:
        sys.path.insert(0, str(project))
    data = Path(os.environ.get("MCAGENT_PARTS_ASSEMBLY_STORE", "").strip() or (Path(app_module.DATA_DIR) / "parts_assembly"))
    jobs_root, inputs_root = data / "jobs", data / "inputs"
    bench_root = Path(os.environ.get("MCAGENT_PARTS_ASSEMBLY_BENCH", "").strip() or (project.parent / "SolidFlow_Assembly_Tests" / "Benchmarks"))

    def modules():
        from pipeline.parts_to_assembly import contract as C
        from pipeline.parts_to_assembly import job as J
        harden_atomic_writes(C)
        return C, J

    def manager():
        with _CACHE_LOCK:
            key = str(jobs_root)
            if key not in _CACHE:
                _, J = modules()
                _CACHE[key] = J.JobManager(jobs_root)
            return _CACHE[key]

    def job_dir(job_id: str) -> Path:
        if not JOB_ID.match(job_id or ""):
            raise HTTPException(404, "no such job")
        d = jobs_root / job_id
        if not (d / "job.json").is_file():
            raise HTTPException(404, "no such job")
        return d

    # ------------------------------------------------------------------ capability
    def solidworks_status() -> dict:
        hit = _CACHE.get("sw")
        if hit and time.time() - hit[0] < 5:
            return hit[1]
        info = {"available": False, "reason": ""}
        try:
            if os.name != "nt":
                info["reason"] = "SolidWorks needs Windows"
            else:
                import importlib.util
                if importlib.util.find_spec("pipeline.parts_to_assembly.engine") is None:
                    info["reason"] = "the CAD engine is not installed in this build"
                else:
                    import pythoncom
                    import win32com.client
                    pythoncom.CoInitialize()
                    win32com.client.GetActiveObject("SldWorks.Application")
                    info["available"] = True
        except Exception as e:      # noqa: BLE001
            info["reason"] = f"SolidWorks is not running ({type(e).__name__})"
        _CACHE["sw"] = (time.time(), info)
        return info

    @r.get(PREFIX + "/capability")
    def capability():
        C, _ = modules()
        sw = solidworks_status()
        return {"flag": True, "contract": 1, "workers": {"solidworks": {"available": bool(sw["available"]), "reason": sw["reason"], "label": "SolidWorks (native build)"},
                                                         "mock": {"available": True, "reason": "", "label": MOCK_LABEL}},
                "stages": [{"id": s, "label": C.STAGE_LABELS[s]} for s in C.STAGES], "states": list(C.STATES), "levels": [3, 4],
                "limits": {"max_parts": MAX_PARTS, "max_part_mb": MAX_PART_BYTES >> 20, "max_drawing_mb": MAX_DRAWING_BYTES >> 20, "max_bom_kb": MAX_BOM_BYTES >> 10,
                           "max_total_mb": MAX_TOTAL_BYTES >> 20, "max_occurrences": C.MAX_OCCURRENCES, "preferred_occurrences": C.PREFERRED_OCCURRENCES,
                           "part_ext": list(PART_EXT), "max_cost_usd": 20},
                "recording": {"note": "Optional. Needs OBS Studio with WebSocket v5 enabled on the server machine; if requested but unavailable the recording gate fails."}}

    # ------------------------------------------------------------------ benchmarks (inputs only)
    def bench_sets() -> list[dict]:
        out = []
        if not bench_root.is_dir():
            return out
        for d in sorted(bench_root.iterdir(), key=lambda p: p.name):
            m = LEVEL_DIR.match(d.name)
            if not m or not d.is_dir() or d.is_symlink():
                continue
            parts_dir, draw_dir, bom_dir = d / "Input_Parts", d / "Assembly_Drawing", d / "BOM"
            parts = sorted(p.name for p in parts_dir.iterdir() if p.is_file() and not p.is_symlink() and ext_of(p.name) in PART_EXT) if parts_dir.is_dir() else []
            drawings = sorted(p.name for p in draw_dir.iterdir() if p.is_file() and not p.is_symlink() and ext_of(p.name) == ".pdf") if draw_dir.is_dir() else []
            boms = sorted(p.name for p in bom_dir.iterdir() if p.is_file() and not p.is_symlink() and ext_of(p.name) == ".csv") if bom_dir.is_dir() else []
            if not (parts and drawings and boms):
                continue
            out.append({"id": d.name, "level": int(m.group(1)), "label": BENCH_LABEL, "part_count": len(parts), "parts": parts, "drawing": drawings[0], "bom": boms[0]})
        return out

    @r.get(PREFIX + "/benchmarks")
    def benchmarks():
        return {"benchmarks": [b for b in bench_sets() if b["level"] in (3, 4)]}

    def bench_file(bid: str, kind: str) -> Path:
        b = {x["id"]: x for x in bench_sets()}.get(bid)
        if not b:
            raise HTTPException(404, "no such packaged benchmark")
        p = bench_root / b["id"] / ("BOM" if kind == "bom" else "Assembly_Drawing") / b[kind if kind == "bom" else "drawing"]
        if p.is_symlink() or not p.is_file():
            raise HTTPException(404, "no such packaged benchmark")
        return p

    @r.get(PREFIX + "/benchmarks/{bench_id}/bom")
    def benchmark_bom(bench_id: str):
        """The packaged BOM text (read-only) so the form can show and validate it."""
        return FileResponse(bench_file(bench_id, "bom"), media_type="text/csv; charset=utf-8", headers={"Cache-Control": "no-store"})

    @r.get(PREFIX + "/benchmarks/{bench_id}/drawing")
    def benchmark_drawing(bench_id: str):
        return FileResponse(bench_file(bench_id, "drawing"), media_type="application/pdf", content_disposition_type="inline", headers={"Cache-Control": "no-store"})

    def stage_benchmark(bid: str, dest: Path) -> dict:
        sets = {b["id"]: b for b in bench_sets()}
        b = sets.get(bid)
        if not b:
            raise HTTPException(404, "no such packaged benchmark")
        base = bench_root / b["id"]
        (dest / "parts").mkdir(parents=True)
        for n in b["parts"]:
            _copy_regular(base / "Input_Parts" / n, dest / "parts" / n)
        _copy_regular(base / "Assembly_Drawing" / b["drawing"], dest / b["drawing"])
        _copy_regular(base / "BOM" / b["bom"], dest / b["bom"])
        return {"parts": b["parts"], "drawing": b["drawing"], "bom": b["bom"], "level": b["level"]}

    def _copy_regular(src: Path, dst: Path) -> None:
        if src.is_symlink() or not src.is_file():
            raise HTTPException(400, "benchmark input is not a regular file")
        shutil.copyfile(src, dst)

    # ------------------------------------------------------------------ job creation
    async def save_upload(up, dest: Path, limit: int, ext_allowed: tuple, used: set, total: list) -> str:
        name = safe_name(up.filename or "")
        ext = ext_of(name)
        if ext not in ext_allowed:
            raise HTTPException(400, f"{name}: extension {ext or '(none)'} is not allowed here (allowed: {', '.join(ext_allowed)})")
        low = name.lower()
        if low in used:
            raise HTTPException(400, f"duplicate file name: {name}")
        used.add(low)
        dest.mkdir(parents=True, exist_ok=True)
        target = dest / name
        size = 0
        with open(target, "wb") as f:
            while True:
                chunk = await up.read(1 << 20)
                if not chunk:
                    break
                size += len(chunk)
                total[0] += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"{name} is larger than the {limit >> 20 or 1} MB limit")
                if total[0] > MAX_TOTAL_BYTES:
                    raise HTTPException(413, "the upload is larger than the total limit")
                f.write(chunk)
        if size == 0:
            raise HTTPException(400, f"{name} is empty")
        check_signature(target, ext)
        return name

    def content_key(stage: Path, opts: dict) -> str:
        h = hashlib.sha256(json.dumps(opts, sort_keys=True).encode())
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                h.update(str(p.relative_to(stage)).encode())
                with open(p, "rb") as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
        return "pa-" + h.hexdigest()[:24]

    def parse_options(src: dict) -> dict:
        def truthy(v, default):
            if v is None or v == "":
                return default
            return str(v).strip().lower() in ("1", "true", "on", "yes")
        try:
            level = int(src.get("level") or 3)
        except (TypeError, ValueError):
            raise HTTPException(400, "level must be 3 or 4")
        if level not in (3, 4):
            raise HTTPException(400, "level must be 3 or 4")
        worker = str(src.get("worker") or "").strip() or ("solidworks" if solidworks_status()["available"] else "mock")
        if worker not in ("solidworks", "mock"):
            raise HTTPException(400, "worker must be solidworks or mock")
        if worker == "solidworks":
            sw = solidworks_status()
            if not sw["available"]:
                raise HTTPException(409, f"SolidWorks is not available: {sw['reason']}")
        try:
            cost = float(src.get("max_cost_usd") if src.get("max_cost_usd") not in (None, "") else 5.0)
        except (TypeError, ValueError):
            raise HTTPException(400, "max_cost_usd must be a number")
        if not (0 <= cost <= 20):
            raise HTTPException(400, "max_cost_usd must be between 0 and 20")
        model = str(src.get("model") or "").strip() or None
        if model and not re.fullmatch(r"[A-Za-z0-9._:\-]{1,80}", model):
            raise HTTPException(400, "invalid model id")
        return {"level": level, "worker": worker, "max_cost_usd": cost, "recording": truthy(src.get("recording"), False), "exploded": truthy(src.get("exploded"), True), "model": model}

    def public_job(jid: str, full: bool = True) -> dict:
        C, J = modules()
        try:
            g = manager().get(jid)
        except J.JobError:
            raise HTTPException(404, "no such job")
        # The UI sidecar (ui_request.json) is authoritative: contract.mock_job rewrites job.json with defaults, which would lose worker/inputs/options.
        side = C.read_json(jobs_root / jid / "ui_request.json", None)
        if isinstance(side, dict):
            names = side.get("inputs") or {"parts": [], "drawing": "", "bom": ""}
            req = {k: side.get(k) for k in ("level", "worker", "max_cost_usd", "recording", "exploded", "model")}
        else:
            req = dict(g.get("request") or {})
            names = {"parts": [], "drawing": Path(req["drawing_pdf"]).name if req.get("drawing_pdf") else "", "bom": Path(req["bom_csv"]).name if req.get("bom_csv") else ""}
            for k in ("parts_dir", "drawing_pdf", "bom_csv", "options"):
                req.pop(k, None)
        evs = manager().events(jid, 0)
        stages = stage_rows(C, evs, req)
        out = {"job_id": jid, "state": g["state"], "request": req, "inputs": names, "created": g.get("created"), "progress": g.get("progress"), "elapsed_ms": g.get("elapsed_ms"),
               "cost_usd": g.get("cost_usd"), "last_event": g.get("last_event"), "stages": stages, "mock": req.get("worker") == "mock" or bool(((g.get("result") or {}) if isinstance(g.get("result"), dict) else {}).get("mock")), "last_seq": evs[-1]["seq"] if evs else 0,
               "result": g.get("result") if full else None, "active": g["state"] in ("QUEUED", "RUNNING")}
        if g["state"] == "QUEUED":
            out["queue"] = queue_info(jid)
        if g["state"] == "RUNNING":
            out["stalled_s"] = J.idle_seconds(g.get("last_event"))          # seconds since the last event; the page warns after a few minutes
        return clean(out)

    def stage_rows(C, evs: list[dict], req: dict) -> list[dict]:
        last: dict[str, dict] = {}
        for e in evs:
            last[e.get("stage")] = e
        rows = []
        for s in C.STAGES:
            e = last.get(s)
            st = (e or {}).get("status") or "pending"
            # contract.mock_job re-emits "done" for every stage at the end; a stage the request switched off was never run
            if (s == "recording" and req.get("recording") is False) or (s == "explode" and req.get("exploded") is False):
                st = "skipped"
            rows.append({"id": s, "label": C.STAGE_LABELS[s], "status": st, "progress": (e or {}).get("progress"), "message": (e or {}).get("message") or "",
                         "blocker": (e or {}).get("message") if st in ("failed", "blocked", "cancelled") else ""})
        return rows

    def queue_info(jid: str) -> dict:
        C, _ = modules()
        rows = []
        for d in jobs_root.iterdir() if jobs_root.is_dir() else []:
            j = C.read_json(d / "job.json")
            if j and j.get("state") in ("QUEUED", "RUNNING"):
                rows.append((j.get("created") or "", d.name, j["state"]))
        rows.sort()
        running = any(x[2] == "RUNNING" for x in rows if x[1] != jid)
        ahead = [x for x in rows if x[2] == "QUEUED" and x[1] != jid and x[0] <= next((y[0] for y in rows if y[1] == jid), "")]
        return {"waiting_for_running_job": running, "ahead": len(ahead) + (1 if running else 0)}

    @r.post(PREFIX + "/jobs")
    async def create_job(request: Request):
        C, J = modules()
        ctype = (request.headers.get("content-type") or "").lower()
        try:
            clen = int(request.headers.get("content-length") or 0)
        except ValueError:
            clen = 0
        if clen > MAX_TOTAL_BYTES + (8 << 20):
            raise HTTPException(413, "the upload is larger than the total limit")
        stage = inputs_root / uuid.uuid4().hex[:16]
        ok = False
        try:
            stage.mkdir(parents=True)
            if "application/json" in ctype:
                try:
                    body = await request.json()
                except Exception:      # noqa: BLE001
                    raise HTTPException(400, "invalid JSON body")
                if not isinstance(body, dict) or not isinstance(body.get("benchmark"), str):
                    raise HTTPException(400, "a JSON body must be {\"benchmark\": \"Level_3\", ...}; upload files as multipart/form-data")
                opts_src = dict(body)
                meta = stage_benchmark(body["benchmark"], stage)
                opts_src.setdefault("level", meta["level"])
                names = meta
            elif "multipart/form-data" in ctype:
                form = await request.form(max_files=MAX_PARTS + 4, max_fields=40)
                opts_src = {k: form.get(k) for k in ("level", "recording", "exploded", "model", "max_cost_usd", "worker")}
                parts, drawing, bom = form.getlist("parts"), form.get("drawing"), form.get("bom")
                is_file = lambda x: hasattr(x, "filename") and hasattr(x, "read")      # noqa: E731
                parts = [p for p in parts if is_file(p)]
                if not parts or not is_file(drawing) or not is_file(bom):
                    raise HTTPException(400, "send part files (field 'parts', repeatable), a drawing PDF ('drawing') and a BOM CSV ('bom')")
                if len(parts) > MAX_PARTS:
                    raise HTTPException(400, f"at most {MAX_PARTS} part files")
                used: set = set()
                total = [0]
                pn = [await save_upload(p, stage / "parts", MAX_PART_BYTES, PART_EXT, used, total) for p in parts]
                dn = await save_upload(drawing, stage, MAX_DRAWING_BYTES, (".pdf",), used, total)
                bn = await save_upload(bom, stage, MAX_BOM_BYTES, (".csv",), used, total)
                names = {"parts": pn, "drawing": dn, "bom": bn}
            else:
                raise HTTPException(415, "use multipart/form-data (files) or application/json ({\"benchmark\": ...})")
            opts = parse_options(opts_src)
            if len(names["parts"]) > MAX_PARTS:
                raise HTTPException(400, f"at most {MAX_PARTS} part files")
            try:
                with open(stage / names["bom"], "rb") as f:
                    f.read(MAX_BOM_BYTES).decode("utf-8-sig")
            except UnicodeDecodeError:
                raise HTTPException(400, "the BOM CSV must be UTF-8 text")
            key = request.headers.get("idempotency-key") or content_key(stage, opts)
            if not re.fullmatch(r"[A-Za-z0-9_.:\-]{1,80}", key):
                raise HTTPException(400, "invalid Idempotency-Key")
            req = dict(opts, parts_dir=str(stage / "parts"), drawing_pdf=str(stage / names["drawing"]), bom_csv=str(stage / names["bom"]))
            try:
                res = manager().submit(req, idempotency_key=key)
            except J.JobError as e:
                raise HTTPException(400, clean(str(e)))
            ok = not res.get("idempotent")
            if ok:
                C.write_json_atomic(jobs_root / res["job_id"] / "ui_request.json", dict(opts, inputs={"parts": names["parts"], "drawing": names["drawing"], "bom": names["bom"]}))
            return {"job_id": res["job_id"], "state": res["state"], "idempotent": bool(res.get("idempotent")), "mock": opts["worker"] == "mock"}
        finally:
            if not ok:
                shutil.rmtree(stage, ignore_errors=True)       # rejected, or an identical active job already owns its own copy of the inputs

    # ------------------------------------------------------------------ job state
    @r.get(PREFIX + "/jobs")
    def list_jobs():
        return {"jobs": clean(manager().list())}

    @r.get(PREFIX + "/jobs/{job_id}")
    def get_job(job_id: str):
        job_dir(job_id)
        return public_job(job_id)

    @r.get(PREFIX + "/jobs/{job_id}/events")
    def job_events(job_id: str, since: int = 0):
        job_dir(job_id)
        evs = manager().events(job_id, max(0, since))
        return {"events": clean(evs), "last_seq": evs[-1]["seq"] if evs else max(0, since)}

    @r.get(PREFIX + "/jobs/{job_id}/stream")
    async def job_stream(job_id: str, request: Request, since: int = 0):
        d = job_dir(job_id)
        C, _ = modules()
        last = request.headers.get("last-event-id")
        if last and last.isdigit():
            since = max(since, int(last))

        async def gen():
            cursor, idle = max(0, since), 0.0
            while True:
                if await request.is_disconnected():
                    return
                evs = manager().events(job_id, cursor)
                for ev in evs:
                    cursor = ev["seq"]
                    yield f"id: {ev['seq']}\ndata: {json.dumps(clean(ev))}\n\n"
                    idle = 0.0
                j = C.read_json(d / "job.json", {}) or {}
                if not evs and j.get("state") in TERMINAL:
                    yield f"event: end\ndata: {json.dumps({'state': j.get('state')})}\n\n"
                    return
                await asyncio.sleep(0.3)
                idle += 0.3
                if idle >= 15:
                    idle = 0.0
                    yield ": heartbeat\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @r.post(PREFIX + "/jobs/{job_id}/cancel")
    def cancel_job(job_id: str):
        d = job_dir(job_id)
        C, _ = modules()
        state = (C.read_json(d / "job.json", {}) or {}).get("state")
        if state in TERMINAL:
            return {"job_id": job_id, "state": state, "cancel_requested": False}
        manager().cancel(job_id)
        return {"job_id": job_id, "state": state, "cancel_requested": True}

    @r.post(PREFIX + "/jobs/{job_id}/retry")
    def retry_job(job_id: str):
        d = job_dir(job_id)
        C, J = modules()
        j = C.read_json(d / "job.json", {}) or {}
        if j.get("state") not in ("FAILED", "CANCELLED", "REVIEW_REQUIRED"):
            raise HTTPException(409, "only a failed, cancelled or review-required job can be retried")
        req = j.get("request") or {}
        for k in ("parts_dir", "drawing_pdf", "bom_csv"):
            if not req.get(k) or not Path(req[k]).exists():
                raise HTTPException(409, "the inputs of this job are no longer available; start a new job")
        if req.get("worker") == "solidworks" and not solidworks_status()["available"]:
            raise HTTPException(409, f"SolidWorks is not available: {solidworks_status()['reason']}")
        try:
            res = manager().submit(req, idempotency_key="retry-" + uuid.uuid4().hex[:12])
        except J.JobError as e:
            raise HTTPException(400, clean(str(e)))
        side = C.read_json(d / "ui_request.json", None)
        if side:
            C.write_json_atomic(jobs_root / res["job_id"] / "ui_request.json", side)
        return {"job_id": res["job_id"], "state": res["state"], "retry_of": job_id, "idempotent": False}

    # ------------------------------------------------------------------ artifacts
    def artifact_rows(jid: str) -> list[dict]:
        C, _ = modules()
        d = job_dir(jid)
        man = C.read_json(d / "artifacts.json", {"artifacts": []}) or {"artifacts": []}
        rows = []
        for a in man.get("artifacts", []):
            aid = a.get("id")
            if not isinstance(aid, str):
                continue
            p = manager().artifact(jid, aid)
            rows.append({"id": aid, "type": a.get("type"), "label": a.get("label") or aid, "size": a.get("size"), "sha256": a.get("sha256"), "verified": bool(a.get("verified")),
                         "source_configuration": a.get("source_configuration") or "", "available": p is not None, "media_type": MEDIA.get(ext_of(aid), "application/octet-stream"),
                         "url": f"{PREFIX}/jobs/{jid}/artifacts/{aid}"})
        return rows

    @r.get(PREFIX + "/jobs/{job_id}/artifacts")
    def artifacts(job_id: str):
        job_dir(job_id)
        return {"job_id": job_id, "artifacts": clean(artifact_rows(job_id))}

    @r.get(PREFIX + "/jobs/{job_id}/artifacts/{artifact_id:path}")
    def artifact(job_id: str, artifact_id: str, inline: int = 0):
        d = job_dir(job_id)
        _, J = modules()
        if not artifact_id or ".." in artifact_id.split("/") or "\\" in artifact_id or artifact_id.startswith("/") or "\x00" in artifact_id or ":" in artifact_id:
            raise HTTPException(404, "no such artifact")
        try:
            p = manager().artifact(job_id, artifact_id)
        except J.JobError:
            raise HTTPException(404, "no such artifact")
        if p is None:
            raise HTTPException(404, "no such artifact")
        try:
            p.relative_to(d.resolve())
        except ValueError:
            raise HTTPException(404, "no such artifact")
        ext = ext_of(p.name)
        # Range requests (mp4 seeking) are served by FileResponse; inline=1 lets a <video> element play instead of downloading.
        return FileResponse(p, media_type=MEDIA.get(ext, "application/octet-stream"), filename=p.name, content_disposition_type="inline" if inline else "attachment",
                            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})

    return r


def install(app, app_module) -> None:
    """Add the routes unless MCAGENT_PARTS_ASSEMBLY=0."""
    if not enabled():
        return
    router = make_router(app_module)
    for route in router.routes:
        app.router.routes.append(route)
