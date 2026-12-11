"""Native primitive parts for assembly fixtures (Windows + SOLIDWORKS only; imports ``win32com`` lazily).

A box is centred in x/y and spans z in [0, depth]; a cylinder is centred on the z axis and spans z in [0, length]; a head (optional) occupies z in [-head_len, 0]; through
holes run along z. The frame is exact BY CONSTRUCTION and VERIFIED after every build: the saved part's bounding box and body volume are read back and compared with the
fixture's reference solid; a part whose frame differs raises (so a mate computed from the IR frame can never silently use another frame).

User parts (``source_kind="part"``) are NOT built here: they are used as supplied, and their reference geometry is read from the native file by ``probe.py``.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Optional

from pipeline.solidworks_builder import (SolidWorksError, com_doubles, create_new_part, select_ref_plane, to_radians)

VOLUME_REL_TOL = 1e-4
BOX_TOL_MM = 0.01


class PartBuildError(Exception):
    pass


def expected_volume_mm3(spec: dict) -> float:
    if spec.get("primitive") == "box":
        v = spec["w"] * spec["h"] * spec["d"]
        for _x, _y, dia in spec.get("holes", []) or []:
            v -= math.pi * (dia / 2) ** 2 * spec["d"]
        return v
    v = math.pi * (spec["dia"] / 2) ** 2 * spec["length"]
    if spec.get("head_len"):
        v += math.pi * (spec["head_dia"] / 2) ** 2 * spec["head_len"]
    return v


def expected_box_mm(spec: dict) -> list[float]:
    if spec.get("primitive") == "box":
        return [-spec["w"] / 2, -spec["h"] / 2, 0.0, spec["w"] / 2, spec["h"] / 2, spec["d"]]
    r = (spec["head_dia"] / 2) if spec.get("head_len") else spec["dia"] / 2
    z0 = -float(spec.get("head_len") or 0.0)
    return [-r, -r, z0, r, r, spec["length"]]


def _extrude(doc, depth_m: float):
    return doc.FeatureManager.FeatureExtrusion3(True, False, False, 0, 0, depth_m, 0.01, False, False, False, False, to_radians(0), to_radians(0),
                                                False, False, False, False, True, True, True, 0, 0, False)


def _cut_through(doc):
    """Direction-proof through cut (error log E005 pattern): Through All - Both first; when SOLIDWORKS refuses it (a sketch lying on the body's boundary face),
    re-select the sketch and use Through All with the direction flipped (measured live on 2025 SP5: that is the form that works on the Front plane)."""
    def attempt(end: int, flip: bool):
        return doc.FeatureManager.FeatureCut4(True, False, flip, end, 0, 0.0, 0.01, False, False, False, False, to_radians(0), to_radians(0),
                                              False, False, False, False, False, True, True, True, True, False, 0, 0, False, False)
    feat = attempt(9, False)
    if feat is None:
        last = doc.FeatureByPositionReverse(0)
        doc.ClearSelection2(True)
        if last is not None:
            last.Select2(False, 0)
        feat = attempt(1, True)
    return feat


def _sketch_on_front(doc, offset_m: float = 0.0) -> None:
    """Open a sketch on the Front plane (offset_m > 0 uses a plane offset by a reference plane would be needed; only 0 is used: every feature starts on Front)."""
    if not select_ref_plane(doc, "Front Plane"):
        raise PartBuildError("the Front Plane could not be selected")
    doc.SketchManager.InsertSketch(True)
    if doc.SketchManager.ActiveSketch is None:
        raise PartBuildError("could not enter sketch mode")


def build_primitive(app, spec: dict, out_path: Path, name: str = "") -> dict:
    """Build the primitive described by ``spec`` (see ``fixtures.box_component`` / ``cylinder_component``), save it to ``out_path`` and verify it.
    Returns {"path", "volume_mm3", "box_mm", "ok"}; raises PartBuildError on any mismatch."""
    prim = spec.get("primitive")
    if prim not in ("box", "cylinder"):
        raise PartBuildError(f"unknown primitive {prim!r}")
    doc = create_new_part(app)
    sk = doc.SketchManager
    mm = 0.001
    try:
        _sketch_on_front(doc)
        if prim == "box":
            if sk.CreateCenterRectangle(0, 0, 0, spec["w"] / 2 * mm, spec["h"] / 2 * mm, 0) is None:
                raise PartBuildError("CreateCenterRectangle refused the profile")
            sk.InsertSketch(True)
            if _extrude(doc, spec["d"] * mm) is None:
                raise PartBuildError("the base extrusion returned nothing")
            holes = spec.get("holes") or []
            if holes:
                _sketch_on_front(doc)
                for x, y, dia in holes:
                    if sk.CreateCircleByRadius(x * mm, y * mm, 0, dia / 2 * mm) is None:
                        raise PartBuildError("CreateCircleByRadius refused a hole")
                sk.InsertSketch(True)
                if _cut_through(doc) is None:
                    raise PartBuildError("the through-hole cut returned nothing")
        else:
            if sk.CreateCircleByRadius(0, 0, 0, spec["dia"] / 2 * mm) is None:
                raise PartBuildError("CreateCircleByRadius refused the shank")
            sk.InsertSketch(True)
            if _extrude(doc, spec["length"] * mm) is None:
                raise PartBuildError("the shank extrusion returned nothing")
            if spec.get("head_len"):
                _sketch_on_front(doc)
                if sk.CreateCircleByRadius(0, 0, 0, spec["head_dia"] / 2 * mm) is None:
                    raise PartBuildError("CreateCircleByRadius refused the head")
                sk.InsertSketch(True)
                # the head extends toward -z: the DIRECTION flag (3rd argument) reverses it; the 2nd argument only flips the side of a cut
                f = doc.FeatureManager.FeatureExtrusion3(True, False, True, 0, 0, spec["head_len"] * mm, 0.01, False, False, False, False, to_radians(0), to_radians(0),
                                                         False, False, False, False, True, True, True, 0, 0, False)
                if f is None:
                    raise PartBuildError("the head extrusion returned nothing")
        doc.ClearSelection2(True)
        box = _body_box_mm(doc)
        vol = _body_volume_mm3(doc)
        want_box, want_vol = expected_box_mm(spec), expected_volume_mm3(spec)
        bad = [i for i in range(6) if abs(box[i] - want_box[i]) > BOX_TOL_MM]
        if bad or abs(vol - want_vol) > VOLUME_REL_TOL * want_vol:
            raise PartBuildError(f"frame/volume check failed for {name or prim}: box {box} vs {want_box}; volume {vol:.4f} vs {want_vol:.4f} mm3")
        out_path = Path(out_path).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.unlink(missing_ok=True)
        err = doc.SaveAs3(str(out_path), 0, 1)
        if not out_path.is_file():
            raise PartBuildError(f"SaveAs3 did not write {out_path} (result {err})")
        return {"path": str(out_path), "volume_mm3": vol, "box_mm": box, "ok": True}
    finally:
        try:
            app.CloseDoc(doc.GetTitle)
        except Exception:      # noqa: BLE001
            pass


def _body_box_mm(doc) -> list[float]:
    """Bounding box of the solid bodies (mm) via IBody2.GetBodyBox (meters)."""
    bodies = doc.GetBodies2(0, False)
    if not bodies:
        raise PartBuildError("the part has no solid body")
    lo = [1e18] * 3
    hi = [-1e18] * 3
    for b in bodies:
        bx = b.GetBodyBox()
        for i in range(3):
            lo[i] = min(lo[i], bx[i])
            hi[i] = max(hi[i], bx[i + 3])
    return [v * 1000.0 for v in lo + hi]


def _body_volume_mm3(doc) -> float:
    from pipeline.solidworks_builder import typed
    mp = typed(doc.Extension, "IModelDocExtension").CreateMassProperty()
    if mp is None:
        raise PartBuildError("mass properties unavailable")
    return float(mp.Volume) * 1e9
