"""Shared helpers for the precision-vise run (read-only imports of SolidFlow helpers; nothing in SolidFlow is modified)."""
from __future__ import annotations
import hashlib, json, sys, time
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parents[2]            # Advanced_Vise_V2
OUT = HERE / "Output"
IN = HERE / "Input_Parts"
REF = HERE / "Reference"
PARTS, REC, SHOT, QA, LOGS = OUT / "Native_Parts", OUT / "Recording", OUT / "Screenshots", OUT / "QA", OUT / "Logs"
sys.path.insert(0, str(HERE.parent / "2D-3D-CAD-Test-Generation"))
T0 = time.time()
EVENTS: list = []
REC_OBJ = None


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, default=str), encoding="utf-8")


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def event(kind: str, msg: str, **kw) -> None:
    e = {"t": round(time.time() - T0, 2), "kind": kind, "msg": msg, **kw}
    EVENTS.append(e)
    print(f"[{e['t']:7.2f}s] {kind}: {msg}", flush=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    with open(LOGS / "events.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(e, default=str) + "\n")
    if REC_OBJ is not None:
        try:
            REC_OBJ.mark(kind, msg[:70], "ok")
        except Exception:      # noqa: BLE001
            pass


def sw_connect():
    import win32com.client as wc
    from pipeline.solidworks_builder import typed
    app = wc.GetActiveObject("SldWorks.Application")
    return app, typed(app, "ISldWorks"), typed


def face_records(body, typed) -> list:
    out = []
    for i, f in enumerate(body.GetFaces() or ()):
        tf = typed(f, "IFace2")
        s = typed(tf.GetSurface(), "ISurface")
        sense = bool(tf.FaceInSurfaceSense())
        rec = {"index": i, "area_mm2": float(tf.GetArea()) * 1e6, "box_mm": [float(v) * 1000.0 for v in tf.GetBox()]}
        if s.IsCylinder():
            p = [float(x) for x in s.CylinderParams]
            rec.update(kind="cyl", origin_mm=[v * 1000 for v in p[0:3]], axis=p[3:6], radius_mm=p[6] * 1000.0, bore=sense)
        elif s.IsPlane():
            p = [float(x) for x in s.PlaneParams]
            n = np.array(p[0:3])
            rec.update(kind="plane", normal=p[0:3], point_mm=[v * 1000 for v in p[3:6]], outward=(-n if sense else n).tolist())
        else:
            rec.update(kind="other")
        out.append(rec)
    return out


def fsig(r: dict) -> list:
    """Identity of a face by geometry, in the PART frame (re-resolved on the component after every rebuild; no face index is used)."""
    b = r["box_mm"]
    c = [round((b[0] + b[3]) / 2, 2), round((b[1] + b[4]) / 2, 2), round((b[2] + b[5]) / 2, 2)]
    if r["kind"] == "cyl":
        return ["cyl", round(r["radius_mm"], 3), bool(r["bore"])] + c
    if r["kind"] == "plane":
        o = [round(v, 3) + 0.0 for v in r["outward"]]
        return ["plane"] + o + [round(r["area_mm2"], 1)] + c
    return ["other", round(r["area_mm2"], 1)] + c


def M_DW():
    """Design frame (X along rods and screw, Y along the crossbar, Z = base normal) -> SolidWorks world (Y up): a proper rotation, never a mirror."""
    return np.array([[1.0, 0, 0], [0, 0, 1.0], [0, -1.0, 0]])
