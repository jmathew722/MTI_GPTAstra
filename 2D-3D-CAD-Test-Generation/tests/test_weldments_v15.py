"""Weldment profile registry, path analysis, trim / corner plan and independent cut list (no SolidWorks, no API cost)."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from pipeline.weldments import fixtures as FX
from pipeline.weldments import paths as P
from pipeline.weldments import profiles as PR
from pipeline.weldments import trim as TR
from pipeline.weldments.schema import ProfileRef


# ------------------------------------------------------------------ profile registry
def test_catalog_lists_buildable_sizes_and_marks_the_rest_unbuildable():
    cat = PR.catalog()
    ids = [e.id for e in cat]
    assert len(ids) == len(set(ids))
    e = PR.entry("ansi inch", "square tube", "3 x 3 x 0.25")
    assert e.buildable and e.verified and e.area_in2 == pytest.approx(2.589049, abs=1e-6)
    pipe = [x for x in cat if x.shape == "pipe"]
    assert pipe and all(not x.buildable and x.area_in2 is None for x in pipe)           # bundled by SolidWorks, no section in this build: listed, never guessed
    ref, why = PR.resolve(ProfileRef(standard="ansi inch", shape="square tube", size="5 x 5 x 0.25"))
    assert not (ref and ref.buildable) and "no reference cross-section" in why           # the nearest size is never substituted
    ref, why = PR.resolve(ProfileRef(standard="ansi inch", shape="banana tube", size="1 x 1"))
    assert ref is None and "not in" in why


def test_section_orientation_roll_and_units():
    e = PR.entry("ansi inch", "rectangular tube", "4 x 2 x 0.25")
    assert PR.section_dims(e, "inch", 0) == (4.0, 2.0) and PR.section_dims(e, "inch", 90) == (2.0, 4.0)
    assert PR.section_dims(e, "mm", 0) == pytest.approx((101.6, 50.8))
    assert PR.catalog_json("mm")["profiles"][0]["units"] == "mm"


def test_mass_needs_an_explicit_density():
    e = PR.entry("ansi inch", "square tube", "3 x 3 x 0.25")
    assert PR.mass_per_length_kg_m(e, None) is None
    assert PR.mass_per_length_kg_m(e, 7850.0) == pytest.approx(2.589049 * 0.0254 ** 2 * 7850.0, rel=1e-9)


# ------------------------------------------------------------------ path analysis
def test_straight_tube_has_no_joints_and_two_free_ends():
    rep = P.analyze_paths(FX.straight_tube_ir())
    assert rep.joints == [] and rep.findings == [] and len(rep.free_ends) == 2


def test_t_junction_is_detected_with_its_stem_and_angle():
    rep = P.analyze_paths(FX.t_junction_ir())
    (j,) = rep.joints
    assert j.kind == "t" and j.a == "Stem" and j.b == "Through" and j.angle_deg == pytest.approx(90.0) and j.param_b == pytest.approx(0.5)


def test_miter_frame_closes_into_one_loop_of_four_corners():
    rep = P.analyze_paths(FX.miter_frame_ir())
    assert len(rep.joints) == 4 and all(j.kind == "end_end" and j.angle_deg == pytest.approx(90.0) for j in rep.joints)
    assert rep.free_ends == [] and len(rep.groups) == 1


def test_zero_length_duplicate_crossing_and_gap_findings():
    ir = FX.t_junction_ir()
    d = ir.model_dump(mode="json")
    d["instances"].append({"instance_id": "Dup", "member_id": "STEM", "start": [18, 0, 0], "end": [18, 12, 0]})              # same line as the stem
    d["instances"].append({"instance_id": "Zero", "member_id": "STEM", "start": [5, 5, 0], "end": [5, 5, 0]})
    d["instances"].append({"instance_id": "Cross", "member_id": "STEM", "start": [8, -6, 0], "end": [8, 6, 0]})               # passes through the through member's interior
    d["instances"].append({"instance_id": "Near", "member_id": "STEM", "start": [50, 0, 0], "end": [60, 0, 0]})
    d["instances"].append({"instance_id": "Near2", "member_id": "STEM", "start": [60.03, 0, 0], "end": [70, 0, 0]})            # stops 0.03 in short of Near
    from pipeline.weldments.schema import load_ir
    codes = {f.code for f in P.analyze_paths(load_ir(d)).findings}
    assert {"ZERO_LENGTH", "DUPLICATE_SEGMENT", "GAP"} <= codes
    assert any(j.kind == "t" and j.a == "Cross" for j in P.analyze_paths(load_ir(d)).joints) or "CROSSING" in codes


def test_separate_groups_are_reported_not_merged_into_one_frame():
    rep = P.analyze_paths(FX.multi_group_ir())
    assert len(rep.groups) >= 2 and any(f.code == "DISCONNECTED" for f in rep.findings)


def test_already_trimmed_frame_is_recognised_as_abutting_not_as_missing_joints():
    ir = FX.frame_ir()
    rep = P.analyze_paths(ir, supports=TR._supports(ir, TR._sections(ir)))
    assert {j.kind for j in rep.joints} == {"abut"} and len(rep.joints) == 4
    assert not any(f.code == "JOINT_WITHOUT_CONTACT" for f in rep.findings)
    plans = TR.plan_trims(ir)
    assert all(p.finished_length == pytest.approx(p.centerline_length) for p in plans.values())       # an already-trimmed layout is never trimmed twice


def test_segment_distance_basics():
    import numpy as np
    d, s, t = P.segment_distance(np.array([0.0, 0, 0]), np.array([10.0, 0, 0]), np.array([5.0, 3, 0]), np.array([5.0, 8, 0]))
    assert d == pytest.approx(3.0) and s == pytest.approx(0.5) and t == pytest.approx(0.0)
    d, *_ = P.segment_distance(np.array([0.0, 0, 0]), np.array([1.0, 0, 0]), np.array([0.0, 0, 2]), np.array([1.0, 0, 2]))      # parallel
    assert d == pytest.approx(2.0)


# ------------------------------------------------------------------ trim plan
def test_t_junction_trims_the_stem_by_half_the_through_width():
    plans = TR.plan_trims(FX.t_junction_ir())
    stem = plans["Stem"]
    assert stem.centerline_length == pytest.approx(12.0) and stem.finished_length == pytest.approx(10.5)
    assert stem.ends[0].treatment == "butt" and stem.ends[0].trim == pytest.approx(1.5) and stem.ends[0].against == "Through"
    assert stem.ends[1].treatment == "square" and plans["Through"].finished_length == pytest.approx(36.0)


def test_miter_ends_are_45_degrees_and_lengthen_the_outside_edge():
    plans = TR.plan_trims(FX.miter_frame_ir())
    for p in plans.values():
        assert [e.treatment for e in p.ends] == ["miter", "miter"] and all(e.angle_deg == pytest.approx(45.0) for e in p.ends)
        assert p.overall_length == pytest.approx(p.finished_length + 2.0)                          # 2 x (w / 2) x tan 45 with w = 2 in
    assert plans["Bottom"].finished_length == pytest.approx(24.0)


def test_unspecified_joint_is_never_trimmed():
    ir = FX.t_junction_ir()
    ir.joints = []
    stem = TR.plan_trims(ir)["Stem"]
    assert stem.finished_length == pytest.approx(12.0) and stem.ends[0].treatment == "unspecified" and "never invented" in stem.ends[0].note


def test_oblique_butt_joint_trim_uses_the_sine_of_the_angle():
    import math
    from pipeline.weldments.schema import Instance, Joint, WeldmentIR
    base = FX.t_junction_ir()
    d = base.model_dump(mode="json")
    a = math.radians(60.0)
    d["instances"][1]["end"] = [18 + 12 * math.cos(a), 12 * math.sin(a), 0.0]
    d["instances"][1]["start"] = [18.0, 0.0, 0.0]
    from pipeline.weldments.schema import load_ir
    ir = load_ir(d)
    stem = TR.plan_trims(ir)["Stem"]
    assert stem.ends[0].trim == pytest.approx(1.5 / math.sin(a), rel=1e-6)


def test_formulas_agree_with_the_independent_reference_solids():
    for name in ("t_junction", "miter_frame", "mixed_units"):
        ir = FX.V15[name]()
        plans = TR.plan_trims(ir)
        ref = TR.reference_lengths(ir, plans)
        assert ref, name
        for iid, m in ref.items():
            assert m["measured_finished"] == pytest.approx(plans[iid].finished_length, abs=1e-6), (name, iid)
            assert m["measured_overall"] == pytest.approx(plans[iid].overall_length, abs=1e-6), (name, iid)


def test_mixed_units_give_the_same_trims_in_millimetres():
    inch = TR.plan_trims(FX.t_junction_ir())["Stem"]
    mm = TR.plan_trims(FX.mixed_units_ir())["Stem"]
    assert mm.finished_length == pytest.approx(inch.finished_length * 25.4) and mm.ends[0].trim == pytest.approx(inch.ends[0].trim * 25.4)


def test_effective_layout_moves_trimmed_ends_inward_and_keeps_the_record():
    ir = FX.t_junction_ir()
    eff = TR.effective_ir(ir)
    assert eff.instance("Stem").start == pytest.approx((18.0, 1.5, 0.0)) and eff.instance("Stem").end == pytest.approx((18.0, 12.0, 0.0))
    assert ir.instance("Stem").start == (18.0, 0.0, 0.0)                                              # the original IR is untouched
    miter = TR.effective_ir(FX.miter_frame_ir())
    assert TR.native_unsupported(TR.plan_trims(FX.miter_frame_ir())) and miter.instance("Bottom").start == pytest.approx(FX.miter_frame_ir().instance("Bottom").start)


# ------------------------------------------------------------------ cut list
def test_cut_list_groups_by_fabrication_requirements_and_separates_the_lengths():
    rows = TR.cut_list(FX.t_junction_ir())
    assert [r["quantity"] for r in rows] == [1, 1]
    stem = next(r for r in rows if "Stem" in r["members"])
    assert (stem["centerline_length"], stem["finished_length"], stem["overall_length"]) == (12.0, 10.5, 10.5)
    assert stem["end_a"]["treatment"] == "butt" and stem["raw_length"] is None and "centerline" in stem["convention"]
    rows = TR.cut_list(FX.miter_frame_ir())
    assert sorted(r["quantity"] for r in rows) == [2, 2] and all(r["overall_length"] > r["finished_length"] for r in rows)


def test_cut_list_mass_only_with_a_density_and_says_which():
    rows = TR.cut_list(FX.straight_tube_ir())
    assert rows[0]["mass_each_kg"] is None and "unknown" in rows[0]["mass_note"]
    rows = TR.cut_list(FX.straight_tube_ir(), density_kg_m3=7850.0, density_source="test value")
    assert rows[0]["mass_each_kg"] == pytest.approx(2.589049 * 0.0254 ** 2 * 7850.0 * 24 * 0.0254, rel=1e-3) and "test value" in rows[0]["mass_note"]
    csv_text = TR.cut_list_csv(rows)
    assert csv_text.splitlines()[0].startswith("item,description,profile,size,material,quantity,centerline_length_inch")


def test_missing_profile_pauses_and_nothing_is_planned_as_buildable():
    ir = FX.missing_profile_ir()
    assert [u.field_path for u in ir.spec_gate()] == ["members[A].profile"]
    assert TR.plan_trims(ir)["A-1"].section is None


# ------------------------------------------------------------------ orchestrator integration (mock worker)
def test_orchestrator_builds_the_finished_layout_and_publishes_the_trim_plan():
    from pipeline.weldments.orchestrator import Orchestrator
    from pipeline.weldments.store import RunStore
    store = RunStore(Path(tempfile.mkdtemp(prefix="weld15_")))
    orch = Orchestrator(store)
    ir = FX.t_junction_ir()
    run, rev = orch.create(source_bytes=ir.model_dump_json().encode(), name="t.json", worker="mock", ir=ir)
    state = orch.execute(run, rev)
    assert state == "completed_with_warnings"
    rd = store.rev_dir(run, rev)
    plan = json.loads((rd / "cut_list" / "trim_plan.json").read_text(encoding="utf-8"))
    assert plan["members"]["Stem"]["finished_length"] == pytest.approx(10.5) and plan["built_layout_differs"] is True
    assert (rd / "cut_list" / "cut_list_independent.csv").is_file()
    man = store.manifest(run, rev)
    assert {"trim_plan", "cut_list_independent"} <= {a["id"] for a in man["artifacts"]}
    checks = {c["id"]: c for c in man["validation"]["checks"]}
    assert checks["MEM-Stem-length"]["expected"] == pytest.approx(10.5) and checks["PLC-interference"]["status"] in ("pass", "unknown")


def test_miter_frame_run_names_the_unsupported_native_treatment():
    from pipeline.weldments.orchestrator import Orchestrator
    from pipeline.weldments.store import RunStore
    store = RunStore(Path(tempfile.mkdtemp(prefix="weld15m_")))
    orch = Orchestrator(store)
    ir = FX.miter_frame_ir()
    run, rev = orch.create(source_bytes=ir.model_dump_json().encode(), name="m.json", worker="mock", ir=ir)
    orch.execute(run, rev)
    man = store.manifest(run, rev)
    chk = next(c for c in man["validation"]["checks"] if c["id"] == "TRIM-native-miter")
    assert chk["status"] == "fail" and "built square" in chk["observed"]


def test_existing_frame_fixture_is_unchanged_by_the_trim_stage():
    ir = FX.frame_ir()
    eff = TR.effective_ir(ir)
    assert [i.model_dump() for i in eff.instances] == [i.model_dump() for i in ir.instances]          # an already-trimmed layout is built exactly as before


# ------------------------------------------------------------------ native corner treatment (pure parts; the SolidWorks build is proven live: tools/weld_live.py)
def test_miter_groups_connect_the_frame_into_one_group_and_leave_others_alone():
    from pipeline.weldments import native_corners as NC
    g = NC.miter_groups(FX.miter_frame_ir())
    assert len(g) == 1 and sorted(g[0]) == ["Bottom", "Left", "Right", "Top"]
    g = NC.miter_groups(FX.t_junction_ir())
    assert sorted(map(sorted, g)) == [["Stem"], ["Through"]]                       # a butt joint is not a miter group


def test_native_corners_are_wanted_only_when_a_miter_is_planned():
    from pipeline.weldments import native_corners as NC
    assert NC.wants_native_corners(FX.miter_frame_ir(), TR.plan_trims(FX.miter_frame_ir()))
    assert not NC.wants_native_corners(FX.t_junction_ir(), TR.plan_trims(FX.t_junction_ir()))
    assert not NC.wants_native_corners(FX.miter_frame_ir(), None)


def test_cut_length_check_expects_the_overall_length_of_a_natively_mitered_member():
    from pipeline.weldments.base import WorkerResult
    from pipeline.weldments import scoring
    ir = FX.miter_frame_ir()
    plans = TR.plan_trims(ir)
    res = WorkerResult(kind="solidworks")
    for i in ir.instances:
        res.members[i.instance_id] = {"built": True, "extent": plans[i.instance_id].overall_length, "volume": None,
                                      "expected_length": plans[i.instance_id].overall_length, "corner_native": True}
    res.cut_list = [{"quantity": 2, "length": 26.0}, {"quantity": 2, "length": 18.0}]
    checks = {c.id: c for c in scoring.build_checks(ir, res, {})}
    assert checks["CUT-lengths"].status == "pass" and checks["MEM-Bottom-length"].status == "pass"
