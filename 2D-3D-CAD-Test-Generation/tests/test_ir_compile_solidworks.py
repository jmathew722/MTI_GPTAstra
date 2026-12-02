"""Feature IR v2, Task 6: SolidWorks compiler, the parts that run on any OS.

The COM build itself is verified live (ir_build.py --solidworks; all 5 golden plans
match the CadQuery reference feature by feature, 2026-10-04). These tests pin the
plane-map math measured on that SW 2025 template.
"""
import pytest

from pipeline.ir.compile_solidworks import PlaneMap

# Measured by probe_plane_map on the SW 2025 SP5 template (Z-up): Front = model YZ, +X normal.
SW2025 = PlaneMap({
    "Front Plane": ((0, 1, 0), (0, 0, 1), (1, 0, 0)),
    "Top Plane": ((0, 1, 0), (-1, 0, 0), (0, 0, 1)),
    "Right Plane": ((-1, 0, 0), (0, 0, 1), (0, 1, 0)),
})


def test_ir_frame_is_the_front_sketch():
    assert SW2025.to_model((1.0, 2.0, 3.0)) == (3.0, 1.0, 2.0)   # IR z = Front normal = model X


@pytest.mark.parametrize("axis, plane, sign", [("Z", "Front Plane", 1), ("Y", "Top Plane", 1),
                                               ("X", "Right Plane", 1)])
def test_plane_for_each_ir_axis(axis, plane, sign):
    assert SW2025.plane_for_ir_axis(axis) == (plane, sign)


def test_revolve_profile_point_lands_in_the_top_sketch():
    # IR (r=2, y=0, z=5) on the Top plane: sketch u = model Y = r, v = -model X = -z
    m = SW2025.to_model((2.0, 0.0, 5.0))
    assert SW2025.sketch_coords("Top Plane", m) == (2.0, -5.0)


# --------------------------------------------------------------------------- #
# MTI modeling convention (spec 2026-10-11-mti-modeling-standards-design.md)
# --------------------------------------------------------------------------- #
from pipeline.ir.compile_solidworks import (  # noqa: E402
    END_MID_PLANE, END_THROUGH_ALL, END_UP_TO_NEXT, _det, base_axis, origin_centered)
from pipeline.ir.model import BuildPlan  # noqa: E402


@pytest.mark.parametrize("axis", ["X", "Y", "Z"])
def test_mti_base_axis_maps_to_the_top_plane(axis):
    pm = SW2025.oriented(axis)
    assert pm.plane_for_ir_axis(axis) == ("Top Plane", 1)


@pytest.mark.parametrize("axis", ["X", "Y", "Z"])
def test_mti_orientation_is_a_rotation_never_a_mirror(axis):
    assert _det(*SW2025.oriented(axis).ir_basis) == pytest.approx(1.0)


def test_mti_orientation_refuses_a_left_handed_top_plane():
    bad = PlaneMap({**SW2025.planes, "Top Plane": ((1, 0, 0), (0, 1, 0), (0, 0, -1))})
    with pytest.raises(RuntimeError, match="mirrored"):
        bad.oriented("Z")


def test_origin_centered_checks_all_three_planes():
    assert origin_centered([-0.05, -0.02, -0.01, 0.05, 0.02, 0.01])
    assert not origin_centered([0.0, -0.02, -0.01, 0.1, 0.02, 0.01])   # corner origin (old frame)


def _plate_plan():
    return BuildPlan.model_validate({
        "part": "P", "frame": {"origin_kind": "corner", "units": "inch"},
        "features": [
            {"id": "F001", "kind": "prism", "on": "plane(front)", "profile": {"shape": "rect", "w": "D001", "h": "D002"},
             "depth": "D003"},
            {"id": "F002", "kind": "hole", "on": "face(F001,+Z)", "u": "D001 / 2", "v": "D002 / 2",
             "spec": {"type": "thru", "d": "D004"}}]})


def test_reference_records_the_base_body_and_its_axis():
    from pipeline.ir.compile_cadquery import build
    dims = {"D001": 4.0, "D002": 2.0, "D003": 0.5, "D004": 0.25}
    plan = _plate_plan()
    fmap = build(plan, dims).feature_map
    assert fmap["base"] == {"fid": "F001", "bbox": [0.0, 0.0, 0.0, 4.0, 2.0, 0.5]}
    assert base_axis(plan, fmap) == "Z"


def test_revolve_base_sketches_on_the_top_plane():
    plan = BuildPlan.model_validate({
        "part": "R", "frame": {"origin_kind": "axis_end", "units": "inch"},
        "features": [{"id": "F001", "kind": "revolve", "outer": [{"z": "0", "r": "D001"}, {"z": "D002", "r": "D001"}]}]})
    assert base_axis(plan, {"base": {"fid": "F001"}, "starts": {}}) == "Y"


class _FakeFM:
    def __init__(self, doc):
        self.doc = doc

    def _make(self, end):
        self.doc.history.append(self.doc.vol)
        self.doc.vol = self.doc.outcome.get(end, self.doc.vol)
        self.doc.ends.append(end)
        return object()

    def FeatureCut4(self, *a):
        return self._make(a[3])

    def FeatureExtrusion3(self, *a):
        return self._make(a[3])


class _FakeDoc:
    def __init__(self, vol, outcome):
        self.vol, self.outcome, self.history, self.ends = vol, outcome, [], []
        self.FeatureManager = _FakeFM(self)
        self.SketchManager = type("SM", (), {"AddToDB": False})()

    def EditUndo2(self, n):
        self.vol = self.history.pop()


@pytest.fixture
def fake_sw(monkeypatch):
    import pipeline.solidworks_builder as sb
    from pipeline.ir import compile_solidworks as cs

    def make(outcome, ref, vol=10.0, convention="mti"):
        doc = _FakeDoc(vol, outcome)
        monkeypatch.setattr(sb, "create_new_part", lambda app, t: doc)
        monkeypatch.setattr(sb, "_total_volume", lambda d: d.vol * 0.0254 ** 3)
        monkeypatch.setattr(sb, "_reselect_last_sketch", lambda d: None)
        fmap = {"volume_after": {"F001": ref, "F002": ref}, "starts": {"F001": {"axis": "Z"}},
                "base": {"fid": "F001", "bbox": [0, 0, 0, 4, 2, 0.5]}}
        return cs._SW(None, _plate_plan(), {}, fmap, SW2025, None, convention), doc
    return make


def test_through_cut_uses_up_to_next_when_it_matches(fake_sw):
    sw, doc = fake_sw({END_UP_TO_NEXT: 9.0, END_THROUGH_ALL: 9.0}, ref=9.0)
    res = sw.thru_cut("F002", lambda fl, end: sw.extrude(cut=True, reverse=fl, depth=None, start=0.0,
                                                          thru=True, end=end))
    assert (res.status, res.note, doc.ends) == ("built", "Up To Next", [END_UP_TO_NEXT])
    assert sw.report.conventions == []


def test_through_cut_falls_back_to_through_all_when_up_to_next_stops_short(fake_sw):
    # e.g. a hole that crosses a pocket: Up To Next ends at the pocket floor
    sw, doc = fake_sw({END_UP_TO_NEXT: 9.5, END_THROUGH_ALL: 9.0}, ref=9.0)
    res = sw.thru_cut("F002", lambda fl, end: sw.extrude(cut=True, reverse=fl, depth=None, start=0.0,
                                                          thru=True, end=end))
    assert (res.status, res.note, doc.vol) == ("built", "Through All", 9.0)
    assert doc.ends == [END_UP_TO_NEXT, END_UP_TO_NEXT, END_THROUGH_ALL]   # both directions tried first
    assert "used Through All" in sw.report.conventions[0]


def test_drawing_convention_keeps_through_all_and_the_drawing_origin(fake_sw):
    sw, doc = fake_sw({END_THROUGH_ALL: 9.0}, ref=9.0, convention="drawing")
    res = sw.thru_cut("F002", lambda fl, end: sw.extrude(cut=True, reverse=fl, depth=None, start=0.0,
                                                          thru=True, end=end))
    assert (res.note, doc.ends, sw.shift) == ("Through All", [END_THROUGH_ALL], (0.0, 0.0, 0.0))


def test_mti_shifts_the_origin_to_the_base_body_center(fake_sw):
    sw, _ = fake_sw({}, ref=9.0)
    assert sw.shift == (2.0, 1.0, 0.25)
    assert sw.local((2.0, 1.0, 0.25)) == (0.0, 0.0, 0.0)


def test_mid_plane_base_falls_back_when_the_volume_disagrees(fake_sw):
    sw, doc = fake_sw({END_MID_PLANE: 3.0}, ref=4.0, vol=0.0)
    assert sw.mid_plane("F001", 0.0127) is None and doc.vol == 0.0       # undone
    assert "Mid Plane did not match" in sw.report.conventions[0]
    sw2, doc2 = fake_sw({END_MID_PLANE: 4.0}, ref=4.0, vol=0.0)
    assert sw2.mid_plane("F001", 0.0127).note == "Mid Plane"


def test_sketches_bypass_inference_snapping(fake_sw):
    # E020: with a centered origin, a hole .005" off the origin snapped onto it (115-C F006)
    _, doc = fake_sw({}, ref=9.0)
    assert doc.SketchManager.AddToDB is True


def test_volume_check_credits_hole_wizard_drill_points(fake_sw):
    # E022: blind Hole Wizard holes end in a 118 deg point the reference doesn't model
    sw, doc = fake_sw({}, ref=9.0, vol=8.4)
    assert not sw.check("F002", 1)
    sw.extra_removed = 0.5
    assert sw.check("F002", 1, extra=0.1)


# --------------------------------------------------------------------------- #
# Patterned holes on construction geometry (E022)
# --------------------------------------------------------------------------- #
import math  # noqa: E402

from pipeline.ir.compile_solidworks import layout_shapes, on_shape  # noqa: E402


def test_bolt_circle_is_found_from_the_holes():
    pts = [(1 + 2 * math.cos(a), -1 + 2 * math.sin(a)) for a in (0.3, 1.9, 3.4, 5.0)]
    [(kind, ((cx, cy), r))] = layout_shapes(pts, "circle")
    assert kind == "circle" and (round(cx, 9), round(cy, 9), round(r, 9)) == (1.0, -1.0, 2.0)
    assert all(on_shape(p, "circle", ((cx, cy), r)) for p in pts)


def test_holes_not_on_one_circle_get_no_bolt_circle():
    assert layout_shapes([(0, 1), (1, 0), (0, -1), (0.5, 0.5)], "circle") == []


def test_grid_gets_a_rectangle_and_points_relate_only_to_their_own_edges():
    pts = [(0, 0), (2, 0), (0, 1), (2, 1), (1, 0)]
    edges = layout_shapes(pts, "grid")
    assert len(edges) == 4
    # a corner lies on exactly two edges, a mid-edge point on one, an interior point on none
    assert sum(on_shape((0, 0), "line", e[1]) for e in edges) == 2
    assert sum(on_shape((1, 0), "line", e[1]) for e in edges) == 1
    assert sum(on_shape((1, 0.5), "line", e[1]) for e in edges) == 0


def test_line_layout_runs_first_to_last():
    assert layout_shapes([(0, 0), (1, 1), (2, 2)], "line") == [("line", ((0, 0), (2, 2)))]
    assert not on_shape((3, 3), "line", ((0, 0), (2, 2)))     # beyond the segment


def test_auto_layout_finds_a_bolt_circle_or_a_row():
    circ = [(math.cos(a), math.sin(a)) for a in (0.1, 2.2, 4.3)]
    assert layout_shapes(circ, "auto")[0][0] == "circle"
    row = [(0, 0), (2, 0), (1, 0)]
    assert layout_shapes(row, "auto") == [("line", ((0, 0), (2, 0)))]
    assert layout_shapes([(0, 0), (1, 0)], "auto") == []          # two holes: nothing to show


def test_drawing_convention_never_touches_sketch_definition(fake_sw):
    sw, _ = fake_sw({}, ref=9.0, convention="drawing")
    sw.define_sketch("F001")   # the fake doc has no SketchManager.ActiveSketch: must not be reached
    assert sw.sketch_status == {}


def test_failed_sketch_definition_is_recorded_not_raised(fake_sw):
    sw, _ = fake_sw({}, ref=9.0)
    sw.define_sketch("F001")   # COM unavailable on the fake: recorded as 0, never fails the build
    assert sw.sketch_status == {"F001": 0}


# --------------------------------------------------------------------------- #
# Circular patterns of prisms (E028)
# --------------------------------------------------------------------------- #
def _pattern_plan(axis="axis(part)", skip=()):
    return BuildPlan.model_validate({
        "part": "P", "frame": {"origin_kind": "axis_end", "units": "inch"},
        "features": [
            {"id": "F001", "kind": "revolve", "outer": [{"z": "0", "r": "D001"}, {"z": "D002", "r": "D001"}]},
            {"id": "F002", "kind": "prism", "on": "plane(top)", "op": "cut", "depth": "thru",
             "profile": {"shape": "slot", "length": "D003", "width": "D004", "angle": "90", "u": "0", "v": "D002 / 2"}},
            {"id": "F003", "kind": "pattern", "seed": "F002", "mode": "circular", "count": "4", "step": "equal",
             "axis": axis, "skip": list(skip)}]})


def test_circular_prism_pattern_routes_to_the_native_pattern(fake_sw):
    sw, _ = fake_sw({}, ref=9.0)
    plan = _pattern_plan()
    sw.plan = plan
    res = sw.pattern(plan.feature("F003"))
    # the fake never built the seed, so the native pattern refuses cleanly (no exception)
    assert res.status == "failed" and "seed F002 was not built" in res.note


@pytest.mark.parametrize("axis, skip", [("axis(F001)", ()), ("axis(part)", (2,))])
def test_circular_prism_pattern_limits_are_reported(fake_sw, axis, skip):
    sw, _ = fake_sw({}, ref=9.0)
    plan = _pattern_plan(axis, skip)
    sw.plan = plan
    res = sw.pattern(plan.feature("F003"))
    assert res.status == "failed" and "axis(part)" in res.note


# --- E030: GetBodyBox is loose on curved faces; the final bbox check uses extreme points --- #
class _Body:
    """SB14306 after the nose fillet: GetBodyBox overshoots, GetExtremePoint is exact."""
    R = 10.721764 * 0.0254

    def GetBodyBox(self):
        return (-10.728124 * 0.0254, -0.2, -10.728124 * 0.0254, 10.728516 * 0.0254, 0.2, 10.728516 * 0.0254)

    def GetExtremePoint(self, x, y, z):
        lim = (self.R, 0.2, self.R)
        return (True, *[d * l for d, l in zip((x, y, z), lim)])


def test_body_box_uses_extreme_points(monkeypatch):
    import pipeline.solidworks_builder as sb
    from pipeline.ir.compile_solidworks import body_box
    monkeypatch.setattr(sb, "typed", lambda obj, iface: obj)
    box = body_box(_Body())
    assert box == pytest.approx([-_Body.R, -0.2, -_Body.R, _Body.R, 0.2, _Body.R])


def test_body_box_falls_back_to_get_body_box(monkeypatch):
    import pipeline.solidworks_builder as sb
    from pipeline.ir.compile_solidworks import body_box

    def boom(obj, iface):
        raise RuntimeError("no typelib")
    monkeypatch.setattr(sb, "typed", boom)
    assert body_box(_Body()) == list(_Body().GetBodyBox())


def test_parts_box_spans_every_body(monkeypatch):
    """E031: SB12059 is four collet pads (sawcut through); the box must cover all of them."""
    import pipeline.solidworks_builder as sb
    from pipeline.ir.compile_solidworks import parts_box

    class Pad:
        def __init__(self, box):
            self.box = box

        def GetBodyBox(self):
            return self.box

    monkeypatch.setattr(sb, "typed", lambda obj, iface: (_ for _ in ()).throw(RuntimeError()))  # use GetBodyBox
    pads = [Pad((-2, -2, 0, -0.03, -0.03, 1.7)), Pad((0.03, 0.03, 0, 2, 2, 1.7)),
            Pad((-2, 0.03, 0, -0.03, 2, 1.7)), Pad((0.03, -2, 0, 2, -0.03, 1.7))]
    assert parts_box(pads) == [-2, -2, 0, 2, 2, 1.7]


# --- Radial holes (spec 2026-10-28-radial-holes-design.md) --- #
def _radial_plan():
    return BuildPlan.model_validate({
        "part": "P", "frame": {"origin_kind": "axis_end", "units": "inch"},
        "features": [
            {"id": "F001", "kind": "revolve", "outer": [{"z": "0", "r": "D001"}, {"z": "D002", "r": "D001"}]},
            {"id": "F002", "kind": "hole", "on": "wall(F001,D001)", "u": "45", "v": "D002 / 2",
             "spec": {"type": "blind", "d": "D004", "depth": "D004"}},
            {"id": "F003", "kind": "pattern", "seed": "F002", "mode": "circular", "count": "4", "step": "equal",
             "axis": "axis(part)"},
            {"id": "F004", "kind": "hole", "on": "wall(F001,D001)", "u": "0", "v": "D002 / 4",
             "spec": {"type": "blind", "d": "D004", "depth": "D004"}}]})


def test_radial_holes_are_recognised_and_never_grouped():
    from pipeline.ir.compile_solidworks import is_radial
    plan = _radial_plan()
    assert is_radial(plan.feature("F002")) and not is_radial(plan.feature("F001"))
    # two identical radial holes on one wall are still separate features (not one sketch)
    assert [f.id for f in plan.features if is_radial(f)] == ["F002", "F004"]


def test_radial_pattern_routes_to_the_native_circular_pattern(fake_sw):
    sw, _ = fake_sw({}, ref=9.0)
    plan = _radial_plan()
    sw.plan = plan
    res = sw.pattern(plan.feature("F003"))
    assert res.status == "failed" and "seed F002 was not built" in res.note   # routed, not the hole-sketch path


def test_niladic_com_calls_never_use_explicit_parens():
    """E036: late-bound COM (win32com.client.Dispatch) performs some zero-argument
    SolidWorks methods on attribute *access*, before any '()' is applied -- so
    'sw.doc.EditRebuild3()' calls the already-returned bool, raising
    "'bool' object is not callable". Every zero-arg call must go through _g(),
    exactly like the existing GetTitle/GetFaces call sites."""
    import re
    from pathlib import Path

    src = Path(__file__).parent.parent.joinpath("pipeline", "ir", "compile_solidworks.py").read_text()
    for niladic in ("EditRebuild3", "GetTitle", "ForceRebuild3"):
        assert f".{niladic}()" not in src, f"{niladic} must be called via _g(doc, \"{niladic}\"), not doc.{niladic}()"
    assert re.search(r'_g\(sw\.doc,\s*"EditRebuild3"\)', src), "the export must force a rebuild via _g() first"


# --------------------------------------------------------------------------- #
# A refused Hole Wizard call is never reported as Hole Wizard (Stage 4; error log E037)
# --------------------------------------------------------------------------- #
def _hw_ready(fake_sw, monkeypatch, refuse_with=None):
    from pipeline.ir import compile_solidworks as cs
    sw, doc = fake_sw({}, ref=9.0)
    choice = {"kind": "hole", "type": 2, "standard": 0, "fastener": 22, "size": "1/4", "values": [-1.0] * 12,
              "unitless": set(), "label": "Hole Wizard 1/4 clearance"}
    monkeypatch.setattr(cs, "hole_wizard_choice", lambda *a: choice)
    plain = cs.SwFeatureResult("F002", "built", note="")
    monkeypatch.setattr(sw, "_plain_holes", lambda *a, **k: plain)
    doc.Extension = type("Ext", (), {"SelectByRay": lambda self, *a: True})()
    doc.ClearSelection2 = lambda *a: None
    doc.FeatureManager.HoleWizard5 = lambda *a: None          # SolidWorks refuses
    monkeypatch.setattr(sw, "volume", lambda: 10.0)
    spec = type("S", (), {"d": "D001", "depth": None, "type": "thru", "thread": ""})()
    monkeypatch.setattr(cs, "evaluate", lambda e, d: type("V", (), {"value": 0.266})())
    return sw, spec


def test_refusal_is_recorded_with_a_code_and_the_note_says_plain_cut(fake_sw, monkeypatch):
    sw, spec = _hw_ready(fake_sw, monkeypatch)
    monkeypatch.delenv("MTI_HOLE_WIZARD_STRICT", raising=False)
    res = sw.holes("F002", [[1.0, 1.0]], spec, "Z", 0.0, 1)
    assert res.status == "built" and res.note.startswith("PLAIN CUT, NOT Hole Wizard (HW_CREATE_NULL)")
    assert sw.report.hole_wizard_substitutions == [
        {"fid": "F002", "code": "HW_CREATE_NULL", "detail": "Hole Wizard 1/4 clearance: HoleWizard5 refused Up To Next"}]


def test_strict_mode_fails_the_feature_instead_of_cutting(fake_sw, monkeypatch):
    sw, spec = _hw_ready(fake_sw, monkeypatch)
    monkeypatch.setenv("MTI_HOLE_WIZARD_STRICT", "1")
    res = sw.holes("F002", [[1.0, 1.0]], spec, "Z", 0.0, 1)
    assert res.status == "failed" and "HW_CREATE_NULL" in res.note and "strict" in res.note


def test_a_hole_that_never_wanted_hole_wizard_is_not_flagged(fake_sw, monkeypatch):
    from pipeline.ir import compile_solidworks as cs
    sw, doc = fake_sw({}, ref=9.0)
    monkeypatch.setattr(cs, "hole_wizard_choice", lambda *a: None)
    monkeypatch.setattr(sw, "_plain_holes", lambda *a, **k: cs.SwFeatureResult("F002", "built", note="plain"))
    res = sw.holes("F002", [[1.0, 1.0]], None, "Z", 0.0, 1)
    assert res.note == "plain" and sw.report.hole_wizard_substitutions == []


# --------------------------------------------------------------------------- #
# SOLIDWORKS 2025 environment gate in front of HoleWizard5 (Stage 4, slice A)
# --------------------------------------------------------------------------- #
def test_environment_mismatch_skips_holewizard5_loudly_with_the_preflight_code(fake_sw, monkeypatch):
    sw, spec = _hw_ready(fake_sw, monkeypatch)
    monkeypatch.delenv("MTI_HOLE_WIZARD_STRICT", raising=False)
    called = []
    sw.doc.FeatureManager.HoleWizard5 = lambda *a: called.append(a)
    sw._hw_pre = {"code": "HW_DATABASE_VERSION_MISMATCH", "message": "SOLIDWORKS 2025 expects Hole Wizard database 28.00, but the configured database is 29.01."}
    res = sw.holes("F002", [[1.0, 1.0]], spec, "Z", 0.0, 1)
    assert called == []                                        # InitializeHole/HoleWizard5 is never reached (it would block, E037)
    assert res.note.startswith("PLAIN CUT, NOT Hole Wizard (HW_DATABASE_VERSION_MISMATCH)")
    assert sw.report.hole_wizard_substitutions[0]["code"] == "HW_DATABASE_VERSION_MISMATCH"


def test_environment_mismatch_in_strict_mode_fails_the_feature(fake_sw, monkeypatch):
    sw, spec = _hw_ready(fake_sw, monkeypatch)
    monkeypatch.setenv("MTI_HOLE_WIZARD_STRICT", "1")
    sw._hw_pre = {"code": "SW_VERSION_UNSUPPORTED", "message": "SOLIDWORKS 2025 (revision 33.x) is required"}
    res = sw.holes("F002", [[1.0, 1.0]], spec, "Z", 0.0, 1)
    assert res.status == "failed" and "SW_VERSION_UNSUPPORTED" in res.note


def test_the_gate_does_not_run_for_apps_without_a_revision_string(fake_sw, monkeypatch):
    sw, spec = _hw_ready(fake_sw, monkeypatch)
    assert sw._hw_environment_failure() is False and sw.report.hole_wizard_preflight is None


# --- E041: CreateCenterRectangle snaps to nearby body edges; a taper's own volume is checked --- #
def test_center_rectangle_only_for_the_base_body():
    from pipeline.ir.compile_solidworks import center_rectangle
    assert center_rectangle(True, -0.0508, -0.0762, 0.0508, 0.0762)
    # MTC_BOX's flange: symmetric, 1.19 mm inside the outline; centered it snapped onto the outline
    assert not center_rectangle(False, -0.049607, -0.075007, 0.049607, 0.075007)
    assert not center_rectangle(True, -0.01, -0.02, 0.03, 0.02)          # not centered


def test_taper_own_volume_must_match_not_just_the_part_total():
    from pipeline.ir.compile_solidworks import delta_ok
    assert not delta_ok(-9.4, -967.6)     # rim chamfer drafted the wrong way: 0.001 of the part, 1% of the feature
    assert delta_ok(-925.1, -967.6)       # SolidWorks vs OCC where a short edge vanishes: 4.4%
    assert delta_ok(-7924.95, -7924.95) and delta_ok(5.0, None)


def test_reference_delta_follows_build_order(fake_sw):
    sw, _ = fake_sw({}, ref=9.0)
    sw.fmap["volume_after"] = {"F001": 100.0, "F002": 90.0, "F003": 87.5}
    assert (sw.ref_delta("F001"), sw.ref_delta("F002"), sw.ref_delta("F003"), sw.ref_delta("F9")) == \
        (None, -10.0, -2.5, None)


def test_volume_tolerance_scales_with_the_part_before_a_hollowing_cut(fake_sw):
    # MTC_COVER F1037: the cavity takes the part from 314470 to 91069 mm3; SolidWorks was 97 off
    sw, doc = fake_sw({}, ref=9.0)
    sw.k = 1.0
    sw.fmap["volume_after"] = {"F001": 314470.0, "F002": 91068.66}
    doc.vol = 91166.10 / 0.0254 ** 3
    assert sw.check("F002", 1)
    doc.vol = 91500.0 / 0.0254 ** 3                      # 431 off: more than 0.1% of 314k
    assert not sw.check("F002", 1)


def test_a_failed_feature_does_not_fail_the_ones_after_it(fake_sw):
    # MTC_BOX run 10: F1002 failed and every later feature failed the part-total check with it
    sw, doc = fake_sw({}, ref=9.0)
    sw.k = 1.0
    sw.fmap["volume_after"] = {"F001": 1000.0, "F002": 900.0, "F003": 890.0}
    doc.vol = 1000.0 / 0.0254 ** 3        # F002 failed and was undone: still 1000
    sw.track_drift(["F002"])
    doc.vol = 990.0 / 0.0254 ** 3         # F003 removed its own 10
    assert sw.check("F003", 1)
    doc.vol = 995.0 / 0.0254 ** 3         # ...or only 5: still caught
    assert not sw.check("F003", 1)
