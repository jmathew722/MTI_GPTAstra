"""Stage 10: exports (Architecture/16, /15). Pure CadQuery / OpenCascade, no SolidWorks.

Inputs (all under ``<plan_dir>/QA``): ``inputs_manifest.json`` ('files': part id -> STEP path, 'bom'), ``mate_plan.json`` ('occurrences', 'poses_design':
4x4 mm, Z up, world = M @ local) and optionally ``exploded_transforms.json`` (same shape as poses_design; exploded outputs are skipped when absent).

Outputs under ``<out_dir>/Exports``:
    Assembly.step            one solid per instance, product name = BOM description (a STEP assembly of solids: never called a native assembly)
    Assembly_assembled.stl   all instances in assembled poses (binary STL, mm)
    Assembly_exploded.stl    same in exploded poses (only if exploded transforms exist)
    meshes/<occ>.stl         per-occurrence LOCAL-frame mesh (binary STL, mm); '#' and other unsafe characters in an id become '_'
    transforms.json          contract.transforms_doc (assembled + exploded 4x4 per occurrence, mm, row-major, world = M @ local, right-handed)
Every export is RE-READ and checked (STEP solid count, STL triangle count > 0, bbox == expected within 0.01 mm); ``verified`` on the manifest entry
reflects that check, never the writer's return value. ``artifacts.json`` is merged (entries with the same id are replaced), ``QA/export_report.json`` holds the checks.
"""
from __future__ import annotations

import re
import struct
import zipfile
from pathlib import Path
from typing import Any, Optional

import numpy as np

from . import contract as C

BBOX_TOL_MM = 0.01
MESH_TOL_MM = 0.005


def safe_name(occ: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.\-]", "_", occ)


# ------------------------------------------------------------------ geometry helpers
def _mat(m) -> np.ndarray:
    a = np.asarray(m, float).reshape(4, 4)
    return a


def move_shape(shape, M: np.ndarray):
    """Rigid transform (4x4, mm, column vectors) baked into a copy of the shape (BRepBuilderAPI_Transform)."""
    import cadquery as cq
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf
    M = np.asarray(M, float).reshape(4, 4)
    t = gp_Trsf(); t.SetValues(*[float(M[i, j]) for i in range(3) for j in range(4)])
    return cq.Shape.cast(BRepBuilderAPI_Transform(shape.wrapped, t, True).Shape())


_move = move_shape


def exact_bbox(shape) -> list[float]:
    """[xmin, ymin, zmin, xmax, ymax, zmax] from OpenCascade's optimal bounding box (no triangulation slack)."""
    try:
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib
        b = Bnd_Box()
        BRepBndLib.AddOptimal_s(shape.wrapped, b, False, False)
        return [float(v) for v in b.Get()]
    except Exception:      # noqa: BLE001
        bb = shape.BoundingBox()
        return [bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax]


def mesh_of(shape, tol: float = MESH_TOL_MM) -> tuple[np.ndarray, np.ndarray]:
    verts, tris = shape.tessellate(tol, 0.1)
    return np.array([[v.x, v.y, v.z] for v in verts], float).reshape(-1, 3), np.array(tris, int).reshape(-1, 3)


def write_stl(path: Path, verts: np.ndarray, tris: np.ndarray, name: str = "solidflow") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    n = np.cross(b - a, c - a); ln = np.linalg.norm(n, axis=1, keepdims=True); n = np.where(ln > 0, n / np.where(ln > 0, ln, 1), 0)
    rec = np.zeros(len(tris), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"] = n; rec["v"][:, 0] = a; rec["v"][:, 1] = b; rec["v"][:, 2] = c
    tmp = path.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        f.write(name.encode("ascii", "replace")[:80].ljust(80, b" ")); f.write(struct.pack("<I", len(tris))); f.write(rec.tobytes())
    tmp.replace(path)


def read_stl(path: Path) -> tuple[int, list[float]]:
    """(triangle count, bbox) of a binary or ASCII STL."""
    data = Path(path).read_bytes()
    if len(data) >= 84:
        n = struct.unpack("<I", data[80:84])[0]
        if len(data) == 84 + 50 * n and n > 0:
            rec = np.frombuffer(data, dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")], count=n, offset=84)
            v = rec["v"].reshape(-1, 3).astype(float)
            return int(n), [*v.min(0).tolist(), *v.max(0).tolist()]
    pts = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)
    if not pts:
        return 0, [0.0] * 6
    v = np.array([[float(x) for x in p] for p in pts]); return len(v) // 3, [*v.min(0).tolist(), *v.max(0).tolist()]


def _union(boxes: list[list[float]]) -> list[float]:
    a = np.array(boxes, float); return [*a[:, :3].min(0).tolist(), *a[:, 3:].max(0).tolist()]


def _bbox_ok(got, want, tol=BBOX_TOL_MM) -> bool:
    return bool(np.max(np.abs(np.asarray(got, float) - np.asarray(want, float))) <= tol)


def _find_qa(plan_dir: Path) -> Path:
    plan_dir = Path(plan_dir)
    return plan_dir / "QA" if (plan_dir / "QA").is_dir() else plan_dir


# ------------------------------------------------------------------ main entry
def export_all(out_dir, plan_dir, ev=None) -> list[dict]:
    """Write and verify every export; return the artifact entries (also merged into ``<out_dir>/artifacts.json``)."""
    import cadquery as cq
    from .geometry import load_solid
    out_dir = Path(out_dir); qa = _find_qa(Path(plan_dir)); exp = out_dir / "Exports"; exp.mkdir(parents=True, exist_ok=True)

    def emit(msg, p=None, status="running"):
        if ev is not None:
            ev.emit("export", status, msg, p)

    man = C.read_json(qa / "inputs_manifest.json") or {}
    plan = C.read_json(qa / "mate_plan.json") or {}
    files: dict[str, str] = man.get("files") or {}
    occs: dict[str, dict] = plan.get("occurrences") or {}
    poses = {o: _mat(m) for o, m in (plan.get("poses_design") or {}).items()}
    if not files or not occs or not poses:
        raise RuntimeError("exports need QA/inputs_manifest.json (files) and QA/mate_plan.json (occurrences, poses_design)")
    expl_raw = C.read_json(qa / "exploded_transforms.json")
    expl = {o: _mat(m) for o, m in (expl_raw.get("poses") or expl_raw.get("occurrences") if isinstance(expl_raw, dict) and ("poses" in expl_raw or "occurrences" in expl_raw) else (expl_raw or {})).items()} if expl_raw else {}
    if expl and set(expl) != set(poses):
        emit(f"exploded transforms cover {len(expl)} of {len(poses)} instances: exploded outputs skipped", None)
        expl = {}
    checks: list[dict] = []; arts: list[Optional[dict]] = []

    def record(rel, type_, label, ok, **info):
        checks.append({"path": rel, "type": type_, "ok": bool(ok), **info})
        arts.append(C.artifact(out_dir, rel, type_, label, verified=ok))

    local: dict[str, Any] = {}      # part id -> solid in its own frame
    for pid, f in files.items():
        local[pid] = load_solid(Path(f))[1][0]
    emit(f"loaded {len(local)} part solids", 0.1)
    order = sorted(poses, key=lambda o: (occs[o].get("bom_index", 0), occs[o].get("quantity_index", 0), o))
    assembled = {o: _move(local[occs[o]["part_id"]], poses[o]) for o in order}
    boxes_a = {o: exact_bbox(s) for o, s in assembled.items()}

    # ---- per-occurrence local meshes
    tr_occs = []
    for i, o in enumerate(order):
        pid = occs[o]["part_id"]; rel = f"Exports/meshes/{safe_name(o)}.stl"
        v, t = mesh_of(local[pid]); write_stl(out_dir / rel, v, t, o)
        n, bb = read_stl(out_dir / rel); want = exact_bbox(local[pid])
        record(rel, "mesh", o, n > 0 and _bbox_ok(bb, want), triangles=n, bbox_mm=bb, expected_bbox_mm=want)
        tr_occs.append({"id": o, "part_id": pid, "name": occs[o].get("name", o), "mesh": f"meshes/{safe_name(o)}.stl",
                        "assembled": poses[o].reshape(-1).tolist(), "exploded": (expl[o] if expl else poses[o]).reshape(-1).tolist(), "fixed": o == plan.get("base")})
        emit(f"mesh {o}", 0.1 + 0.3 * (i + 1) / len(order))

    # ---- assembled STL
    def combined(shapes: dict[str, Any], rel: str, type_: str, label: str, boxes: dict[str, list[float]]):
        vs, ts, off = [], [], 0
        for o in order:
            v, t = mesh_of(shapes[o]); vs.append(v); ts.append(t + off); off += len(v)
        write_stl(out_dir / rel, np.vstack(vs), np.vstack(ts), label)
        n, bb = read_stl(out_dir / rel); want = _union([boxes[o] for o in order])
        record(rel, type_, label, n > 0 and _bbox_ok(bb, want), triangles=n, bbox_mm=bb, expected_bbox_mm=want)
        return want
    box_a = combined(assembled, "Exports/Assembly_assembled.stl", "stl_assembled", "Assembled STL", boxes_a)
    box_e = box_a
    if expl:
        exploded = {o: _move(local[occs[o]["part_id"]], expl[o]) for o in order}
        box_e = combined(exploded, "Exports/Assembly_exploded.stl", "stl_exploded", "Exploded STL", {o: exact_bbox(s) for o, s in exploded.items()})
    emit("STL exports written", 0.6)

    # ---- STEP (one solid per instance, named after the BOM description)
    asm = cq.Assembly(name="Assembly")
    names = {}
    for o in order:
        nm = occs[o].get("name") or o
        k = 1; base_nm = nm
        while nm in names.values():
            k += 1; nm = f"{base_nm} ({k})"
        names[o] = nm; asm.add(assembled[o], name=nm)
    step = exp / "Assembly.step"
    asm.save(str(step), "STEP")
    ok_step, info = False, {}
    try:
        back = cq.importers.importStep(str(step)).val(); sols = back.Solids(); bb = exact_bbox(back)
        names_found = sum(1 for nm in names.values() if f"'{nm}'" in step.read_text(encoding="utf-8", errors="ignore"))
        ok_step = len(sols) == len(order) and _bbox_ok(bb, box_a); info = {"solids": len(sols), "expected_solids": len(order), "bbox_mm": bb, "expected_bbox_mm": box_a, "product_names_found": names_found}
    except Exception as e:      # noqa: BLE001
        info = {"error": f"{type(e).__name__}: {e}"}
    record("Exports/Assembly.step", "step", "Assembled STEP (solids, not a native assembly)", ok_step, **info)
    emit("STEP exported and re-read", 0.8)

    # ---- transforms.json
    C.write_json_atomic(exp / "transforms.json", C.transforms_doc(tr_occs, box_a, box_e))
    tj = C.read_json(exp / "transforms.json") or {}
    ok_t = len(tj.get("occurrences", [])) == len(order) and all(len(o["assembled"]) == 16 and len(o["exploded"]) == 16 for o in tj["occurrences"]) \
        and all(np.linalg.det(np.array(o["assembled"]).reshape(4, 4)[:3, :3]) > 0 for o in tj["occurrences"]) and all((out_dir / "Exports" / o["mesh"]).is_file() for o in tj["occurrences"])
    record("Exports/transforms.json", "transforms", "Viewer transforms", ok_t, occurrences=len(tj.get("occurrences", [])), exploded_present=bool(expl))

    manifest = merge_manifest(out_dir, arts)
    C.write_json_atomic(qa / "export_report.json", {"generated": C.now_iso(), "all_verified": all(c["ok"] for c in checks), "checks": checks, "exploded": bool(expl)})
    emit(f"{sum(c['ok'] for c in checks)}/{len(checks)} exports verified by re-reading", 1.0, "done")
    return [a for a in manifest["artifacts"] if a["path"].startswith("Exports/")]


def merge_manifest(out_dir: Path, new: list[Optional[dict]]) -> dict:
    cur = C.read_json(Path(out_dir) / "artifacts.json", {"artifacts": []}) or {"artifacts": []}
    by = {a["id"]: a for a in cur.get("artifacts", [])}
    for a in new:
        if a:
            by[a["id"]] = a
    return C.write_manifest(Path(out_dir), list(by.values()))


def zip_bundle(out_dir, files, zip_path) -> Path:
    """Pack-and-Go-style ZIP: every file stored under its path RELATIVE to out_dir (no absolute paths, no '..'); files outside out_dir are refused."""
    out_dir = Path(out_dir).resolve(); zip_path = Path(zip_path)
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = zip_path.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            p = Path(f); p = (out_dir / p) if not p.is_absolute() else p; p = p.resolve()
            if out_dir not in p.parents or not p.is_file():
                raise ValueError(f"not a file inside the output folder: {f}")
            z.write(p, p.relative_to(out_dir).as_posix())
    tmp.replace(zip_path)
    with zipfile.ZipFile(zip_path) as z:
        if z.testzip() is not None:
            raise RuntimeError("zip failed its integrity check")
    return zip_path
