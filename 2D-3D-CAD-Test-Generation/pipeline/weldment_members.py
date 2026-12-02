"""Structural members with SolidWorks' Weldments toolset (spec 2026-11-29-structural-members-design.md).

Phase 1 builder, verified live 2026-11-29 on a synthetic 3 x 3 x 0.25 square-tube frame:

- ``IFeatureManager.InsertWeldmentFeature`` and ``InsertStructuralWeldment5`` only through the
  typed ``IFeatureManager`` (late binding: "Member not found").
- One Structural Member feature per member, on its own layout line, square-cut ends: MTI's style
  (SB18956: six member features, every cut-list ANGLE 0). Butt joints come from the layout: a
  rail runs outside to outside, a member fitted between rails ends at their inner faces.
- Each member is checked: its body's volume / length is the profile area (the same for every
  member of one size) and its long extent is its length; the part box is checked against the
  layout. The cut list (``pipeline/cut_list.py``) is read back.

Corner treatment (miter) set on the member group is ignored at insert, and set on the feature
definition it reads back but does not change the geometry (E046). Not used: MTI's members are
square-cut.

    rep = build_members(app, template, members, profile, size)   # members: [(name, (x1, y1), (x2, y2)), ...] inches
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

IN = 0.0254
SIMPLE_CUT = 1                 # swConnectedSegments_SimpleCut (swconst.tlb)
PROFILE_ROOT = Path(r"C:\ProgramData\SolidWorks\SOLIDWORKS 2025\weldment profiles")
REL_TOL = 1e-4


@dataclass
class MemberResult:
    name: str
    length_in: float
    built: bool = False
    volume_in3: float = 0.0
    extent_in: float = 0.0
    note: str = ""


@dataclass
class WeldmentReport:
    profile: str
    size: str
    members: list[MemberResult] = field(default_factory=list)
    area_in2: float | None = None
    box_in: list[float] = field(default_factory=list)
    cut_list: list[dict] = field(default_factory=list)
    ok: bool = False
    doc: object = None


def profile_path(standard: str = "ansi inch", shape: str = "square tube") -> Path:
    """A profile file of SolidWorks' bundled weldment library (MTI's own library, when it
    arrives, is MTI data and stays outside the repo)."""
    return PROFILE_ROOT / standard / f"{shape}.sldlfp"


def sizes(app, path: Path) -> list[str]:
    """The sizes (configurations) a profile file offers (``ISldWorks.GetConfigurationNames``)."""
    return list(app.GetConfigurationNames(str(path)) or ())


def member_checks(results: list[MemberResult]) -> tuple[float | None, list[str]]:
    """Pure: the common profile area, and what fails. Every member of one size must give the same
    area (volume / length) and a long extent equal to its length."""
    built = [m for m in results if m.built and m.length_in > 0]
    if not built:
        return None, ["no member built"]
    area = built[0].volume_in3 / built[0].length_in
    bad = []
    for m in results:
        if not m.built:
            bad.append(f"{m.name}: not built ({m.note})")
            continue
        a = m.volume_in3 / m.length_in
        if abs(a - area) > REL_TOL * area:
            bad.append(f"{m.name}: area {a:.5f} in2 differs from {area:.5f}")
        if abs(m.extent_in - m.length_in) > 1e-3:
            bad.append(f"{m.name}: extent {m.extent_in:.3f} in, layout length {m.length_in:.3f} in")
    return area, bad


def insert_member(doc, seg, profile: Path, size: str, name: str = "", angle: float = 0.0):
    """One Structural Member on one sketch segment of a part that already has its Weldment
    feature: ``IFeatureManager.CreateStructuralMemberGroup`` (segments, optional profile rotation
    ``angle`` in radians: ``IStructuralMemberGroup.Angle``), then ``InsertStructuralWeldment5``
    with the profile file and its size (configuration), square-cut (simple cut). Both through the
    typed ``IFeatureManager`` (E046). Returns the feature, or None when SolidWorks refused it.
    The caller verifies it (volume, extent)."""
    import pythoncom
    from win32com.client import VARIANT

    from pipeline.solidworks_builder import typed

    fm = typed(doc.FeatureManager, "IFeatureManager")
    g = typed(fm.CreateStructuralMemberGroup(), "IStructuralMemberGroup")
    g.Segments = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, [seg])
    if angle:
        g.Angle = angle   # not yet verified live: only used for a non-square section's retry
    feat = fm.InsertStructuralWeldment5(str(profile), SIMPLE_CUT, True,
                                        VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, [g]), size)
    if feat is not None and name:
        try:
            typed(feat, "IFeature").Name = name
        except Exception:  # noqa: BLE001 - a name never fails a build
            pass
    return feat


def build_members(app, template, members, profile: Path, size: str, progress=None) -> WeldmentReport:
    """Weldment feature, then one Structural Member per layout line on the Top plane (inches),
    each verified; ``progress(MemberResult)`` after each one (demos)."""
    from pipeline.cut_list import read_cut_list, update_cut_list
    from pipeline.solidworks_builder import _total_volume, create_new_part, select_ref_plane, typed

    rep = WeldmentReport(str(profile), size)
    doc = create_new_part(app, template)
    rep.doc = doc
    sm = doc.SketchManager
    sm.AddToDB = True   # exact coordinates, no inference (E020)
    fm = typed(doc.FeatureManager, "IFeatureManager")
    if fm.InsertWeldmentFeature() is None:
        log.warning("InsertWeldmentFeature returned nothing")

    for name, (x1, y1), (x2, y2) in members:
        m = MemberResult(name, ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5)
        select_ref_plane(doc, "Top Plane")
        sm.InsertSketch(True)
        seg = sm.CreateLine(x1 * IN, y1 * IN, 0, x2 * IN, y2 * IN, 0)
        sm.InsertSketch(True)
        if seg is None:
            m.note = "CreateLine refused the layout line"
            rep.members.append(m)
            continue
        before = _total_volume(doc)
        feat = insert_member(doc, seg, profile, size, name)
        m.volume_in3 = (_total_volume(doc) - before) / IN ** 3
        m.built = feat is not None and m.volume_in3 > 0
        if m.built:
            m.extent_in = _member_extent(doc, m.length_in)
        else:
            m.note = "InsertStructuralWeldment5 returned nothing" if feat is None else "added no material"
        rep.members.append(m)
        if progress is not None:
            progress(m)

    rep.area_in2, bad = member_checks(rep.members)
    box = _part_box(doc)
    rep.box_in = box
    update_cut_list(doc)
    rep.cut_list = read_cut_list(doc)
    rep.ok = not bad
    for b in bad:
        log.warning("weldment check: %s", b)
    return rep


def _member_extent(doc, length_in: float) -> float:
    """The long extent of the body closest to ``length_in`` (the member just built)."""
    from pipeline.solidworks_builder import typed
    best = 0.0
    for b in doc.GetBodies2(0, False) or ():
        bx = typed(b, "IBody2").GetBodyBox()
        ext = max(bx[i + 3] - bx[i] for i in range(3)) / IN
        if abs(ext - length_in) < abs(best - length_in):
            best = ext
    return best


def open_end_faces(body, profile_area_in2: float, tol: float = 0.01) -> list:
    """The open end faces of a tube member: its planar faces whose area is the profile's."""
    from pipeline.solidworks_builder import typed
    out = []
    for f in typed(body, "IBody2").GetFaces() or ():
        tf = typed(f, "IFace2")
        if abs(tf.GetArea() / IN ** 2 - profile_area_in2) <= tol * profile_area_in2:
            out.append(tf)
    return out


def end_cap_volume_in3(outer_w: float, outer_h: float, thickness: float, inset: float) -> float:
    """Pure: an outward end cap is a plate inset ``inset`` from the tube's outer edges."""
    return (outer_w - 2 * inset) * (outer_h - 2 * inset) * thickness


def insert_end_cap(doc, face, thickness_in: float = 0.25, inset_in: float = 0.125):
    """An End Cap on one open end face (``IFeatureManager.InsertEndCapFeature3``, typed; verified
    live 2026-11-29: a 3 x 3 x 0.25 tube capped 0.25 thick, 0.125 inset, adds a body of exactly
    2.75 x 2.75 x 0.25 = 1.8906 in3, feature type "EndCap" as in MTI's SB18956). Returns the
    feature and the volume it added (in3); None if SolidWorks refused it."""
    from pipeline.solidworks_builder import _g, _total_volume, typed
    fm = typed(doc.FeatureManager, "IFeatureManager")
    doc.ClearSelection2(True)
    sel = typed(_g(doc, "SelectionManager"), "ISelectionMgr").CreateSelectData()
    if not typed(face, "IEntity").Select4(False, sel):
        return None, 0.0
    before = _total_volume(doc)
    # Depth, BIsGivenOffset, BIsChamfer, OffsetValue, WallThicknessRatio, ChamferValue,
    # BIsCornerTreatment, DepthOffset, BIsReverse, BIsEndCapInward
    feat = fm.InsertEndCapFeature3(thickness_in * IN, True, False, inset_in * IN, 0.5, 0.0, False, 0.0,
                                   False, False)
    return feat, (_total_volume(doc) - before) / IN ** 3


def _part_box(doc) -> list[float]:
    from pipeline.solidworks_builder import typed
    lo, hi = [1e9] * 3, [-1e9] * 3
    for b in doc.GetBodies2(0, False) or ():
        bx = typed(b, "IBody2").GetBodyBox()
        lo = [min(lo[i], bx[i]) for i in range(3)]
        hi = [max(hi[i], bx[i + 3]) for i in range(3)]
    return [round((hi[i] - lo[i]) / IN, 4) for i in range(3)] if hi[0] > lo[0] else []


def frame_layout(length: float, width: float, tube: float, cross_bars: int = 1) -> list:
    """A butt-jointed rectangular frame (inches): two rails full length outside to outside, two end
    members and ``cross_bars`` evenly spaced bars between the rails' inner faces."""
    L, W, h = length / 2, width / 2, tube / 2
    inner = W - tube            # the rails' inner faces: the fitted members end here
    out = [("Rail 1", (-L, -W + h), (L, -W + h)), ("Rail 2", (-L, W - h), (L, W - h)),
           ("End 1", (-L + h, -inner), (-L + h, inner)), ("End 2", (L - h, -inner), (L - h, inner))]
    for i in range(cross_bars):
        x = -L + (i + 1) * length / (cross_bars + 1)
        out.append((f"Cross bar {i + 1}", (x, -inner), (x, inner)))
    return out
