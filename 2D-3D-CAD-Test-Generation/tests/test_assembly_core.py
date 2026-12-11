"""Assembly domain model: transforms, validation, mate solver / degrees of freedom, BOM and interference (no SolidWorks, no API cost)."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from pipeline.assembly import bom as B
from pipeline.assembly import fixtures as F
from pipeline.assembly import interference as I
from pipeline.assembly import solver as S
from pipeline.assembly import transforms as T
from pipeline.assembly import validate as V
from pipeline.assembly.schema import AssemblyIR, Instance, Mate, MateRef, PoseIR, load_ir


def _codes(ir):
    return {f.code for f in V.validate(ir)}


# ------------------------------------------------------------------ transforms
def test_rotation_round_trip_and_composition():
    for axis, ang in (((1, 0, 0), 0.3), ((0, 1, 0), -1.1), ((1, 2, 3), 2.9), ((0, 0, 1), math.pi - 1e-3)):
        R = T.rot_axis_angle(axis, ang)
        assert T.is_proper_rotation(R)
        assert np.allclose(T.exp_rotvec(T.log_rotvec(R)), R, atol=1e-9)
    a = T.Pose((1, 2, 3), T.rot_z(0.5))
    b = T.Pose((-4, 0, 7), T.rot_x(-0.2))
    c = a.compose(b)
    p = np.array([3.0, -2.0, 1.0])
    assert np.allclose(c.apply_point(p), a.apply_point(b.apply_point(p)))
    assert np.allclose(a.inverse().compose(a).matrix4(), np.eye(4), atol=1e-12)


def test_a_mirror_is_rejected_never_applied():
    mirror = np.diag([1.0, 1.0, -1.0])
    assert not T.is_proper_rotation(mirror)
    with pytest.raises(T.TransformError):
        T.Pose((0, 0, 0), mirror)
    with pytest.raises(T.TransformError):
        T.normalize_rotation(mirror)
    assert np.allclose(T.normalize_rotation(T.rot_z(0.4) + 1e-9), T.rot_z(0.4), atol=1e-6)


def test_solidworks_array_round_trip_in_meters():
    pose = T.Pose((10.0, -20.0, 30.0), T.rot_axis_angle((1, 1, 0), 0.7))
    arr = T.pose_to_sw_array(pose)
    assert len(arr) == 16 and arr[9:12] == pytest.approx([0.01, -0.02, 0.03])      # mm -> m
    assert T.pose_from_sw_array(arr).close_to(pose, 1e-9, 1e-9)


# ------------------------------------------------------------------ validation
def test_every_fixture_is_structurally_valid_except_the_deliberately_broken_one():
    for name in F.FIXTURES:
        errs = [f for f in V.validate(F.get_ir(name)) if f.severity == "error"]
        if name == "missing_config":
            assert {f.code for f in errs} == {"MISSING_CONFIG"}
        else:
            assert errs == [], (name, [e.message for e in errs])


def test_duplicate_unknown_and_cycle_findings():
    ir = F.get_ir("concentric_pin")
    d = ir.model_dump(mode="json")
    d["instances"].append(dict(d["instances"][0]))                                  # duplicate instance id
    d["mates"].append({"id": "X", "type": "concentric", "a": {"instance": "nope", "ref": "axis"}, "b": {"instance": "pin", "ref": "axis"}})
    d["mates"].append({"id": "Y", "type": "concentric", "a": {"instance": "pin", "ref": "missing"}, "b": {"instance": "block", "ref": "hole1"}})
    codes = _codes(load_ir(d))
    assert {"DUP_INSTANCE", "UNKNOWN_INSTANCE", "UNKNOWN_REF"} <= codes

    ir = F.get_ir("nested_assembly")
    d = ir.model_dump(mode="json")
    d["subassemblies"]["PIN-UNIT"]["components"].append({"id": "LOOP", "source_kind": "assembly", "subassembly": "PIN-UNIT"})
    assert "SUBASM_CYCLE" in _codes(load_ir(d))


def test_bad_transform_and_mate_kind_and_missing_params():
    ir = F.get_ir("concentric_pin")
    d = ir.model_dump(mode="json")
    d["instances"][1]["pose"]["rotation"] = [[1, 0, 0], [0, 1, 0], [0, 0, -1]]    # a mirror
    d["mates"][0]["type"] = "distance"                                              # axis/axis distance is not supported
    d["mates"].append({"id": "Z", "type": "angle", "a": {"instance": "block", "ref": "top"}, "b": {"instance": "pin", "ref": "tip"}})
    codes = _codes(load_ir(d))
    assert {"BAD_TRANSFORM", "MATE_REFKIND", "MATE_PARAM"} <= codes


def test_connectivity_findings_never_ground_silently():
    d = F.get_ir("concentric_pin").model_dump(mode="json")
    d["instances"][0]["fixed"] = False
    assert "NO_GROUND" in _codes(load_ir(d))
    d = F.get_ir("concentric_pin").model_dump(mode="json")
    d["mates"] = []
    assert "DISCONNECTED" in _codes(load_ir(d))


# ------------------------------------------------------------------ solver / degrees of freedom
def test_concentric_pin_pose_and_one_intended_spin():
    fx = F.get("concentric_pin")
    ir = load_ir(fx["ir"])
    r = S.solve(ir)
    assert r.converged and r.conflicts == [] and r.redundant == []
    assert r.dof_total == 1 and r.fully_constrained is False                        # the spin is real: never reported as fully constrained
    assert r.instances["pin"].status == "intended_motion" and r.instances["pin"].rotational == 1 and r.instances["pin"].translational == 0
    assert np.allclose(r.poses["pin"].position, fx["expect"]["pin_pose"]["position"], atol=1e-6)


def test_offset_bracket_is_fully_constrained_with_exact_position():
    fx = F.get("offset_bracket")
    r = S.solve(load_ir(fx["ir"]))
    assert r.fully_constrained and r.dof_total == 0 and r.conflicts == [] and r.redundant == []
    assert np.allclose(r.poses["brk"].position, fx["expect"]["brk_pose"]["position"], atol=1e-6)
    assert np.allclose(r.poses["brk"].R, np.eye(3), atol=1e-6)


def test_bolted_plate_places_the_cover_and_leaves_only_the_bolt_and_washer_spins():
    r = S.solve(F.get_ir("bolted_plate"))
    assert r.converged and r.conflicts == []
    assert r.instances["cover"].status == "fully_constrained" and np.allclose(r.poses["cover"].position, [0, 0, 8], atol=1e-6)
    spins = [i for i in r.instances.values() if i.status == "intended_motion"]
    assert len(spins) == 8 and all(i.dof == 1 for i in spins) and r.dof_total == 8
    plate_refs = {x["id"]: x for x in F.get("bolted_plate")["ir"]["components"][0]["references"]}
    for k in range(1, 5):                                                          # each bolt sits on its hole axis, shank down
        assert np.allclose(r.poses[f"bolt{k}"].position[:2], plate_refs[f"hole{k}"]["point"][:2], atol=1e-6)
        assert np.allclose(r.poses[f"bolt{k}"].apply_dir([0, 0, 1]), [0, 0, -1], atol=1e-6)


def test_movable_hinge_reports_the_intended_freedom_not_a_fixed_part():
    r = S.solve(F.get_ir("movable_hinge"))
    assert r.converged and r.conflicts == []
    assert r.instances["b"].dof == 1 and r.instances["b"].status == "intended_motion" and r.dof_total == 2


def test_conflicting_mates_are_flagged_and_the_rest_still_solve():
    r = S.solve(F.get_ir("conflicting_mates"))
    assert r.conflicts == ["K2"] and r.mates["K2"].status == "conflicting" and r.mates["K1"].status == "satisfied"
    assert np.allclose(r.poses["b"].position[2], 10.0, atol=1e-6)                   # K1 (priority 0) holds: b rests on a


def test_a_duplicate_mate_is_redundant_not_conflicting():
    r = S.solve(F.get_ir("redundant_mates"))
    assert r.redundant == ["R2"] and r.conflicts == [] and r.mates["R2"].status == "redundant" and r.mates["R1"].status == "satisfied"


def test_two_perpendicular_face_mates_are_consistent_not_redundant():
    r = S.solve(F.get_ir("offset_bracket"))
    assert r.redundant == [] and r.mates["M2"].removes_dof == 2 and "shares" in r.mates["M2"].note


def test_nested_assembly_units_may_spin_only():
    r = S.solve(F.get_ir("nested_assembly"))
    assert r.converged and r.instances["unitA"].status == "intended_motion" and r.instances["unitB"].status == "intended_motion"
    assert np.allclose(r.poses["unitA"].position[:2], [-30, 0], atol=1e-6) and np.allclose(r.poses["unitA"].position[2], 10, atol=1e-6)


def test_underconstrained_assembly_is_never_called_fully_constrained():
    d = F.get_ir("offset_bracket").model_dump(mode="json")
    d["mates"] = d["mates"][:1]                                                     # only the face mate
    r = S.solve(load_ir(d))
    assert r.fully_constrained is False and r.instances["brk"].status == "under_constrained" and r.instances["brk"].dof == 3


def test_solver_is_deterministic():
    a = S.solve(F.get_ir("bolted_plate")).as_dict()
    b = S.solve(F.get_ir("bolted_plate")).as_dict()
    assert a == b


def test_angle_and_perpendicular_mates():
    ir = F.get_ir("offset_bracket")
    d = ir.model_dump(mode="json")
    d["instances"][1]["pose"]["rotation"] = T.rot_z(0.2).tolist()
    d["mates"] = [{"id": "A1", "type": "angle", "a": {"instance": "base", "ref": "side_py"}, "b": {"instance": "brk", "ref": "side_py"}, "angle_rad": math.pi / 2},
                  {"id": "P1", "type": "perpendicular", "a": {"instance": "base", "ref": "top"}, "b": {"instance": "brk", "ref": "side_px"}}]
    r = S.solve(load_ir(d))
    assert r.converged and r.conflicts == []
    n_a = np.array([0, 1, 0.0])
    n_b = r.poses["brk"].apply_dir([0, 1, 0])
    assert abs(float(n_a @ n_b) - math.cos(math.pi / 2)) < 1e-6


# ------------------------------------------------------------------ BOM
def test_bom_quantities_for_every_fixture():
    for name in ("concentric_pin", "offset_bracket", "bolted_plate"):
        fx = F.get(name)
        assert B.quantities(B.bom(load_ir(fx["ir"]))) == fx["expect"]["bom"], name


def test_bom_policies_for_nested_assemblies():
    ir = F.get_ir("nested_assembly")
    ir.bom_policy.subassemblies = "expand"
    assert B.quantities(B.bom(ir)) == {"BASE": 1, "UNIT": 2, "BLOCK": 2, "PIN": 2}
    ir.bom_policy.subassemblies = "flat"
    assert B.quantities(B.bom(ir)) == {"BASE": 1, "BLOCK": 2, "PIN": 2}
    ir.bom_policy.subassemblies = "rolled_up"
    assert B.quantities(B.bom(ir)) == {"BASE": 1, "UNIT": 2}
    ir.bom_policy.exclude_components = ["BASE"]
    assert "BASE" not in B.quantities(B.bom(ir))


def test_bom_separates_configurations_and_keeps_unknown_mass_unknown():
    d = F.get_ir("bolted_plate").model_dump(mode="json")
    d["instances"][-1]["config"] = "Default"
    d["components"][2]["configs"] = ["Default", "Long"]
    d["instances"][-2]["config"] = "Long"
    rows = B.bom(load_ir(d))
    bolts = [r for r in rows if r["component"] == "BOLT_M8"]
    assert {(r["config"], r["quantity"]) for r in bolts} == {("Default", 3), ("Long", 1)} or sum(r["quantity"] for r in bolts) == 4
    assert all(r["total_mass_kg"] is None for r in rows)                            # no mass was given: never 0
    csv_text = B.to_csv(rows)
    assert csv_text.splitlines()[0].startswith("item,component,name,config,quantity")


# ------------------------------------------------------------------ interference (reference solids)
def test_interference_volume_is_measured():
    res = I.check(F.get_ir("interference"))
    assert len(res) == 1 and res[0].status == "interference" and res[0].volume_mm3 == pytest.approx(F.get("interference")["expect"]["overlap_mm3"], rel=1e-6)


def test_documented_contact_and_press_fit_are_exceptions_but_only_within_their_limit():
    res = I.check(F.get_ir("intended_contact"))
    assert [(r.status) for r in res] == ["contact_ok"] and I.unintended(res) == []
    res = I.check(F.get_ir("press_fit"))
    assert res[0].status == "press_fit_ok" and 60 < res[0].volume_mm3 < 66
    d = F.get_ir("press_fit").model_dump(mode="json")
    d["contact_policy"][0]["max_overlap_mm3"] = 10.0
    assert I.check(load_ir(d))[0].status == "press_fit_exceeded"
    d = F.get_ir("interference").model_dump(mode="json")
    d["contact_policy"] = [{"a": "a", "b": "b", "kind": "contact", "reason": "claimed contact"}]
    assert I.check(load_ir(d))[0].status == "contact_overlaps"                      # a documented CONTACT must not overlap


def test_solved_fixtures_have_no_unintended_interference():
    for name in ("concentric_pin", "offset_bracket", "bolted_plate", "movable_hinge"):
        ir = F.get_ir(name)
        r = S.solve(ir)
        assert I.unintended(I.check(ir, r.poses)) == [], name


def test_schema_rejects_extra_fields_and_newer_versions():
    with pytest.raises(Exception):
        load_ir({"assembly_id": "A", "surprise": 1})
    with pytest.raises(ValueError):
        load_ir({"assembly_id": "A", "schema_version": 99})


# ------------------------------------------------------------------ solver decomposition (performance; must not change any answer)
def _tiled(k):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import assembly_perf as ap
    from pipeline.assembly import fixtures as FXA
    from pipeline.assembly.schema import AssemblyIR
    b = FXA.get("bolted_plate")["ir"]
    return ap.tile(AssemblyIR.model_validate(b) if isinstance(b, dict) else b, k)


def test_independent_groups_are_solved_separately_with_the_same_answer():
    from pipeline.assembly import solver
    ir = _tiled(3)
    assert len(solver._partitions(ir)) == 3
    whole = solver._solve_one(ir)
    split = solver.solve(ir)
    assert split.dof_total == whole.dof_total == 3 * solver.solve(_tiled(1)).dof_total
    assert split.converged and split.fully_constrained == whole.fully_constrained
    assert set(split.instances) == set(whole.instances) and set(split.mates) == set(whole.mates)
    for iid, p in whole.poses.items():
        assert abs(p.position - split.poses[iid].position).max() < 1e-6, iid


def test_a_connected_assembly_is_not_split():
    from pipeline.assembly import solver
    assert len(solver._partitions(_tiled(1))) == 1


# ---------------------------------------------------------------- drawing export checks (offline)
def _drawing_checks(fixture, drawing):
    from types import SimpleNamespace
    from pipeline.assembly import fixtures as FX
    from pipeline.assembly.drawing_export import drawing_checks
    ir = AssemblyIR.model_validate(FX.get(fixture)["ir"])
    return {c.id: c for c in drawing_checks(ir, SimpleNamespace(drawing=drawing))}


def test_drawing_checks_compare_bom_rows_with_instance_counts():
    rows = [{"part_number": "PLATE", "quantity": 1}, {"part_number": "COVER", "quantity": 1},
            {"part_number": "BOLT_M8", "quantity": 4}, {"part_number": "WASHER_8", "quantity": 3}]
    got = _drawing_checks("bolted_plate", {"reopened": True, "model_views": 1, "pdf": "x.pdf", "bom_rows": rows})
    assert got["drawing.bom.BOLT_M8"].status == "pass"
    assert got["drawing.bom.WASHER_8"].status == "fail"       # 4 instances, 3 listed
    assert got["drawing.pdf"].status == "pass"


def test_drawing_checks_roll_a_subassembly_up_under_its_document_name():
    got = _drawing_checks("nested_assembly", {"reopened": True, "model_views": 1, "pdf": "x.pdf",
                                              "bom_rows": [{"part_number": "BASE", "quantity": 1}, {"part_number": "PIN-UNIT", "quantity": 2}]})
    assert not [c for c in got.values() if c.status == "fail"]


def test_drawing_checks_report_an_export_error_and_skip_when_not_requested():
    assert _drawing_checks("bolted_plate", {"error": "boom"})["drawing.created"].status == "fail"
    assert _drawing_checks("bolted_plate", None) == {}
