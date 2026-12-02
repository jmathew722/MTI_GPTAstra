"""Weldment support in the Feature IR (spec 2026-11-09 audit-expansion plan, section 2).

A synthetic two-member weldment (no MTI data): a base plate A and an upright B welded on top,
with one hole drilled through both after welding.
"""
import pytest

from pipeline.ir.compile_solidworks import is_member, member_body_name, members_match
from pipeline.ir.model import BuildPlan

DIMS = {"D001": 4.0, "D002": 3.0, "D003": 0.5, "D004": 1.0, "D005": 2.0, "D006": 0.25,
        "D007": 2.0, "D008": 1.5}


def plan(**over):
    p = {
        "part": "WELD-DEMO",
        "frame": {"origin_kind": "corner", "units": "inch"},
        "weldment": True,
        "members": [{"id": "A", "qty": 1, "size": "0.50 X 3.00 X 4.00"},
                    {"id": "B", "qty": 1, "size": "1.00 X 2.00 X 3.00"}],
        "features": [
            {"kind": "prism", "id": "F001", "on": "plane(front)", "member": "A",
             "profile": {"shape": "rect", "w": "D001", "h": "D002"}, "depth": "D003"},
            {"kind": "prism", "id": "F002", "on": "face(F001,+Z)", "member": "B",
             "profile": {"shape": "rect", "w": "D004", "h": "D005", "u": "D004", "v": "D006 * 2"},
             "depth": "D007"},
            {"kind": "hole", "id": "F003", "on": "face(F002,+Z)", "u": "D008", "v": "D008",
             "spec": {"type": "thru", "d": "D006"}},
        ],
    }
    p.update(over)
    return BuildPlan.model_validate(p)


def codes(p):
    return [f.code for f in p.check_weldment()]


# --- plan rules ------------------------------------------------------------- #
def test_valid_weldment_has_no_findings():
    assert codes(plan()) == []


def test_body_without_member_and_unknown_member():
    p = plan()
    p.features[0].member = ""
    p.features[1].member = "Z"
    assert set(codes(p)) >= {"body_without_member", "unknown_member"}


def test_member_on_a_cut_and_members_without_weldment():
    p = plan()
    p.features[1].op = "cut"
    assert "member_on_cut" in codes(p)
    assert "member_without_weldment" in codes(plan(weldment=False))


def test_member_qty_mismatch_is_a_warning():
    p = plan(members=[{"id": "A", "qty": 1}, {"id": "B", "qty": 2}])
    f = [x for x in p.check_weldment() if x.code == "member_count"]
    assert f and f[0].severity == "warning" and "B" in f[0].message


def test_plain_plan_unaffected():
    p = plan(weldment=False, members=[])
    for f in p.features:
        if hasattr(f, "member"):
            f.member = ""
    assert codes(p) == []


# --- CadQuery reference ----------------------------------------------------- #
cq = pytest.importorskip("cadquery")


def test_reference_reports_each_member_after_machining():
    from pipeline.ir.compile_cadquery import build, emit_script

    p = plan()
    script = emit_script(p, DIMS)
    assert "member='A'" in script and "member='B'" in script
    fm = build(p, DIMS).feature_map
    w = fm["weldment"]
    assert [b["member"] for b in w["bodies"]] == ["A", "B"] and w["overlaps"] == []
    hole = 3.141592653589793 * 0.125 ** 2
    a = 4 * 3 * 0.5 - hole * 0.5          # the hole runs through both members
    b = 1 * 2 * 2 - hole * 2
    assert [r["volume"] for r in w["bodies"]] == pytest.approx([a, b], rel=1e-5)   # 0.01 mm hole lead-in
    assert fm["volume"] == pytest.approx(a + b, rel=1e-5)   # touching members: no double count
    after = w["after"]
    assert after["F003"]["bodies"] == pytest.approx(sorted([a, b]), rel=1e-5)
    assert after["F002"]["bbox"] == pytest.approx([0, 0, 0, 4, 3, 2.5])


def test_overlapping_members_are_reported():
    from pipeline.ir.compile_cadquery import build

    p = plan()
    p.features[1].on = "plane(front)"     # B now starts inside A: they overlap by A's thickness
    w = build(p, DIMS).feature_map["weldment"]
    hole_in_overlap = 3.141592653589793 * 0.125 ** 2 * 0.5   # the hole runs through the overlap
    assert w["overlaps"] and w["overlaps"][0]["volume"] == pytest.approx(1 * 2 * 0.5 - hole_in_overlap, rel=1e-4)


def test_cut_before_a_member_does_not_reach_it():
    """SB18966: a saddle cut in upright D, then tube C sits in it. SolidWorks cuts D only; the
    reference must not credit C's material to D."""
    from pipeline.ir.compile_cadquery import build

    p = plan()
    p.features.insert(1, p.features[1].model_copy(update={"id": "F010", "member": "", "op": "cut",
                                                          "on": "face(F001,+Z)", "depth": "D003"}))
    p.features[1].profile = p.features[1].profile.model_copy(update={"w": "D004", "h": "D005"})
    # F010 cuts a 1 x 2 x 0.5 pocket into A where B will stand; B is then added on A's top face
    p.features[2].on = "face(F001,+Z)"
    p.features = p.features[:3]
    w = build(p, DIMS, strict=False).feature_map["weldment"]
    vols = {r["member"]: r["volume"] for r in w["bodies"]}
    assert vols["A"] == pytest.approx(4 * 3 * 0.5 - 1 * 2 * 0.5, rel=1e-6)   # pocketed
    assert vols["B"] == pytest.approx(1 * 2 * 2, rel=1e-6)                   # untouched by the earlier cut


def test_plain_part_feature_map_and_script_unchanged():
    from pipeline.ir.compile_cadquery import build, emit_script

    p = plan(weldment=False, members=[])
    for f in p.features:
        if hasattr(f, "member"):
            f.member = ""
    assert "member=" not in emit_script(p, DIMS)
    assert "weldment" not in build(p, DIMS).feature_map


# --- SolidWorks helpers (no SolidWorks) ------------------------------------- #
def test_is_member_only_for_add_bodies():
    p = plan()
    assert is_member(p.features[0]) and is_member(p.features[1])
    assert not is_member(p.features[2])
    p.features[1].op = "cut"
    assert not is_member(p.features[1])


def test_members_match_count_and_volumes():
    assert members_match([2.0, 6.0], [6.0, 2.0])[0]
    ok, msg = members_match([8.0], [6.0, 2.0])
    assert not ok and "1 bodies, 2 members" in msg
    ok, msg = members_match([2.0, 6.5], [6.0, 2.0])
    assert not ok and "differ" in msg


def test_member_body_names():
    assert member_body_name("A", 1, 1) == "A"
    assert [member_body_name("B", 2, n) for n in (1, 2)] == ["B-1", "B-2"]


def test_iou_of_multi_body_shapes_is_fused_first():
    """mti_score on a weldment: a compound of touching bodies vs the same geometry as one solid
    must score 1.0 (SB18966 read 0.246 before the bodies were fused)."""
    from pipeline.ir.score import iou, one_solid

    a = cq.Workplane().box(2, 1, 1, centered=False).val()
    b = cq.Workplane().box(2, 1, 1, centered=False).translate((0, 0, 1)).val()
    two_bodies = cq.Compound.makeCompound([a, b])
    one_body = cq.Workplane().box(2, 1, 2, centered=False).val()
    assert len(one_solid(two_bodies).Solids()) == 1
    assert iou(two_bodies, one_body)[0] == pytest.approx(1.0, abs=1e-6)


def test_tube_profile_is_hollow_in_one_feature():
    """REC. TUBE 6 X 4 X .50 X 10: one prism, hollow."""
    from pipeline.ir.compile_cadquery import build

    p = BuildPlan.model_validate({
        "part": "TUBE", "frame": {"origin_kind": "corner", "units": "inch"},
        "weldment": True, "members": [{"id": "F", "qty": 1, "size": "REC. TUBE 6 X 4 X .50 X 10"}],
        "features": [{"kind": "prism", "id": "F001", "on": "plane(front)", "member": "F",
                      "profile": {"shape": "tube", "w": "D001", "h": "D002", "t": "D003"}, "depth": "D004"}]})
    fm = build(p, {"D001": 6.0, "D002": 4.0, "D003": 0.5, "D004": 10.0}).feature_map
    assert fm["volume"] == pytest.approx((6 * 4 - 5 * 3) * 10, rel=1e-9)
    assert fm["bbox"] == pytest.approx([0, 0, 0, 6, 4, 10])
    with pytest.raises(Exception):
        build(p, {"D001": 6.0, "D002": 4.0, "D003": 2.5, "D004": 10.0})   # wall doesn't fit


def test_through_counterbore_on_a_weldment_cuts(tmp_path):   # E049: SB18461's .750 SHCS counterbores
    import math
    from pipeline.ir.compile_cadquery import emit_script, run_script
    p = plan()
    p.features[2].on = "face(F001,+Z)"
    p.features[2].u, p.features[2].v = "D006 * 2", "D006 * 2"     # in plate A, clear of upright B
    p.features[2].spec.type, p.features[2].spec.cbore_d, p.features[2].spec.cbore_depth = "cbore", "D003", "D006"
    full = run_script(emit_script(plan(features=plan().features[:2]), DIMS, strict=False), tmp_path / "a").feature_map
    fm = run_script(emit_script(p, DIMS, strict=False), tmp_path / "b").feature_map
    assert fm["skipped"] == {}
    hole = math.pi / 4 * (0.25 ** 2 * 0.5 + (0.5 ** 2 - 0.25 ** 2) * 0.25)   # drill thru plate + counterbore
    assert full["volume"] - fm["volume"] == pytest.approx(hole, rel=1e-3)


def test_iou_of_disjoint_members_counts_every_solid(monkeypatch):   # E050: SB18966 aligned the wrong way round
    import cadquery as cq
    from pipeline.ir import score
    a = cq.Solid.makeBox(10, 10, 10)
    b = cq.Solid.makeBox(4, 4, 4, cq.Vector(20, 0, 0))            # a second member, not touching
    ours = cq.Compound.makeCompound([a, b])
    real = score.boolean

    def lossy(kind, x, y, fuzzy=score.FUZZY_MM):                  # what OpenCascade did on SB18966:
        out = real(kind, x, y, fuzzy)                             # a multi-solid common keeps one solid
        return out.Solids()[0] if len(x.Solids()) > 1 and out.Solids() else out
    monkeypatch.setattr(score, "boolean", lossy)
    monkeypatch.setattr(cq.Shape, "intersect", lambda self, other, tol=None: lossy("common", self, other))
    assert score.inter_volume(ours, ours) == pytest.approx(1064, rel=1e-6)
