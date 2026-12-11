"""Parts -> Assembly native half: mock-COM and pure-math tests (no SolidWorks needed)."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from pipeline.parts_to_assembly import explode as X, sw_worker as W
from pipeline.parts_to_assembly.contract import EventLog


def rot(axis, deg):
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    x, y, z = a
    return np.array([[c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
                     [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
                     [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)]])


def test_design_to_world_is_a_proper_rotation_and_round_trips():
    assert abs(np.linalg.det(W.M_DW) - 1) < 1e-12
    T = np.eye(4)
    T[:3, :3] = rot([1, 2, 3], 37)
    T[:3, 3] = [10, 20, 30]
    Rw, tw = W.design_to_world(T)
    assert np.allclose(tw, [10, 30, -20])            # design Z up -> world Y up
    assert np.allclose(W.world_to_design(Rw, tw), T)


def test_transform_array_stores_rotation_by_columns_and_reads_back():
    R = rot([1, 1, 0], 90)           # asymmetric: a row-major/column-major mix-up would show
    t = np.array([100.0, -50.0, 25.0])
    a = W.transform_array(R, t)
    assert len(a) == 16 and a[9:12] == pytest.approx([0.1, -0.05, 0.025]) and a[12:] == [1.0, 0.0, 0.0, 0.0]
    assert a[:9] == pytest.approx(list(R.T.reshape(9)))
    R2, t2 = W.pose_from_array(a)
    assert np.allclose(R2, R) and np.allclose(t2, t)


def test_pose_error():
    R = rot([0, 0, 1], 0.02)
    dp, da = W.pose_error(R, [0, 0, 0.5], np.eye(3), [0, 0, 0])
    assert dp == pytest.approx(0.5) and da == pytest.approx(0.02, abs=1e-6)


def cyl(fid, o, axis, r, bore=True, box=None, area=100.0):
    return {"id": fid, "kind": "cylinder", "origin_mm": o, "axis": axis, "radius_mm": r, "bore": bore, "area_mm2": area, "box_mm": box or [-r, -r, 0, r, r, 5]}


def pln(fid, p, n, area=400.0, box=None):
    return {"id": fid, "kind": "plane", "point_mm": p, "outward": n, "area_mm2": area, "box_mm": box or [p[0] - 5, p[1] - 5, p[2], p[0] + 5, p[1] + 5, p[2]]}


def test_concentric_and_coincident_geometry_checks():
    hole = cyl("A.F1", [0, 0, 0], [0, 0, 1], 4.0)
    shaft = cyl("B.F2", [0, 0, 0], [0, 0, 1], 4.0, bore=False)
    R, t = np.eye(3), np.zeros(3)
    c = W.check_mate_geometry({"type": "concentric"}, W.face_world(hole, R, t), W.face_world(shaft, R, [0.005, 0, 3]))
    assert c["ok"] and c["axis_offset_mm"] == pytest.approx(0.005)
    c = W.check_mate_geometry({"type": "concentric"}, W.face_world(hole, R, t), W.face_world(shaft, R, [0.5, 0, 3]))
    assert not c["ok"]
    top = pln("A.F3", [0, 0, 10], [0, 0, 1])
    under = pln("B.F4", [0, 0, 0], [0, 0, -1])
    ok = W.check_mate_geometry({"type": "coincident", "align": "anti"}, W.face_world(top, R, t), W.face_world(under, R, [0, 0, 10]))
    assert ok["ok"] and ok["relation"] == "anti"
    wrong = W.check_mate_geometry({"type": "coincident", "align": "aligned"}, W.face_world(top, R, t), W.face_world(under, R, [0, 0, 10]))
    assert not wrong["ok"]                                             # right place, wrong relation
    off = W.check_mate_geometry({"type": "coincident", "align": "anti"}, W.face_world(top, R, t), W.face_world(under, R, [0, 0, 10.2]))
    assert not off["ok"]


def test_match_faces_is_geometric_not_by_index():
    inv = [pln("P.F000", [0, 0, 0], [0, 0, -1], 400, [-10, -10, 0, 10, 10, 0]), pln("P.F001", [0, 0, 20], [0, 0, 1], 400, [-10, -10, 20, 10, 10, 20]),
           pln("P.F002", [0, 0, 5], [0, 0, 1], 400, [-10, -10, 5, 10, 10, 5]),            # same area and normal as F001, different height
           cyl("P.F003", [0, 0, 0], [0, 0, 1], 4, True, [-4, -4, 0, 4, 4, 20], 502.0)]
    sw = [dict(r, index=i) for i, r in enumerate(reversed(inv))]                  # SolidWorks lists them in the opposite order
    m = W.match_faces(inv, sw)
    assert m["unmatched"] == [] and m["ambiguous"] == []
    assert m["map"] == {"P.F000": 3, "P.F001": 2, "P.F002": 1, "P.F003": 0}


def test_match_faces_rejects_wrong_orientation_and_radius():
    inv = [pln("P.F000", [0, 0, 0], [0, 0, -1]), cyl("P.F001", [0, 0, 0], [0, 0, 1], 4, True)]
    sw = [dict(pln("x", [0, 0, 0], [0, 0, 1]), index=0), dict(cyl("y", [0, 0, 0], [0, 0, 1], 4.5, True), index=1)]
    m = W.match_faces(inv, sw)
    assert sorted(m["unmatched"]) == ["P.F000", "P.F001"] and m["map"] == {}


def test_separated_offset_points_away_and_up():
    T = np.eye(4)
    T[:3, 3] = [100, 0, 0]
    off = W.separated_offset_design(T, [0, 0, 0], 200)
    assert off[0] > 0 and off[2] > 0 and np.linalg.norm(off) >= 30


# ----------------------------------------------------------------------------------------------------- native session with fake COM
class FakeComp:
    def __init__(self, name, fixed=False, status=3, pose=None):
        self._name, self._fixed, self._status = name, fixed, status
        self.pose = pose if pose is not None else W.design_to_world(np.eye(4))

    Name2 = property(lambda s: s._name)
    def IsFixed(self): return self._fixed
    def IsSuppressed(self): return False
    def GetConstrainedStatus(self): return self._status

    @property
    def Transform2(self):
        R, t = self.pose
        return type("T", (), {"ArrayData": W.transform_array(R, t)})()


class FakeFeature:
    def __init__(self, name, tn, err=0, sub=None):
        self.Name, self._tn, self._err, self._sub, self._next = name, tn, err, list(sub or []), None
    def GetTypeName2(self): return self._tn
    def GetErrorCode2(self): return self._err
    def IsSuppressed(self): return False
    def GetFirstSubFeature(self): return self._sub[0] if self._sub else None
    def GetNextSubFeature(self): return self._next
    def GetNextFeature(self): return self._next


def chain(feats):
    for a, b in zip(feats, feats[1:]):
        a._next = b
    return feats[0] if feats else None


class FakeAsm:
    def __init__(self, comps): self._c = comps
    def GetComponents(self, top): return self._c
    def ResolveAllLightweight(self): pass


class FakeDoc:
    def __init__(self, first): self._f = first
    def FirstFeature(self): return self._f
    def ForceRebuild3(self, x): pass


def make_native(tmp_path, n_occ=3, comp_status=None):
    plan = tmp_path / "plan" / "QA"
    plan.mkdir(parents=True)
    occs = {f"P{i}": {"part_id": f"P{i}", "name": f"part {i}"} for i in range(1, n_occ + 1)}
    poses = {o: np.eye(4).tolist() for o in occs}
    mates = [{"occ": f"P{i}", "type": "coincident", "with": "P1", "a_face": "P1.F000", "b_face": f"P{i}.F000", "align": "anti", "lock_rotation": False, "intent": "seat"} for i in range(2, n_occ + 1)]
    (plan / "inventory.json").write_text(json.dumps({"parts": {o: {"faces": [pln(f"{o}.F000", [0, 0, 0], [0, 0, 1])], "volume_mm3": 1.0} for o in occs}}))
    (plan / "bom_mapping.json").write_text(json.dumps({"base": "P1", "occurrences": occs}))
    (plan / "mate_plan.json").write_text(json.dumps({"base": "P1", "order": list(occs), "occurrences": occs, "poses_design": poses, "mates": mates}))
    (plan / "inputs_manifest.json").write_text(json.dumps({"files": {}}))
    out = tmp_path / "out"
    ev = EventLog(out)
    n = W.Native(out, tmp_path / "plan", ev, connect=lambda: (None, None, lambda o, i: o))
    n.typed = lambda o, i: o
    for i, o in enumerate(occs):
        n.comp_name[o] = f"{o}-1"
    return n, occs


def test_check_passes_for_a_fully_defined_assembly(tmp_path):
    n, occs = make_native(tmp_path)
    comps = [FakeComp("P1-1", fixed=True, status=3), FakeComp("P2-1", status=3), FakeComp("P3-1", status=3)]
    mg = FakeFeature("MateGroup", "MateGroup", sub=[FakeFeature("Coincident1", "MateCoincident"), FakeFeature("Coincident2", "MateCoincident")])
    n.asm, n.mdoc = FakeAsm(comps), FakeDoc(chain([mg]))
    mg._sub[0]._next = mg._sub[1]
    n.say = lambda *a, **k: None
    res = n.check("t")
    assert res["pass"] and res["mate_count"] == 2 and res["fixed_components"] == ["P1-1"] and res["not_fully_constrained"] == []


def test_check_fails_for_underconstrained_extra_fixed_and_bad_mate(tmp_path):
    n, occs = make_native(tmp_path)
    n.say = lambda *a, **k: None
    comps = [FakeComp("P1-1", fixed=True), FakeComp("P2-1", status=2), FakeComp("P3-1", status=3)]
    mg = FakeFeature("MateGroup", "MateGroup", sub=[FakeFeature("Coincident1", "MateCoincident", err=3), FakeFeature("Coincident2", "MateCoincident")])
    mg._sub[0]._next = mg._sub[1]
    n.asm, n.mdoc = FakeAsm(comps), FakeDoc(chain([mg]))
    r = n.check("t")
    assert not r["pass"] and r["not_fully_constrained"] == ["P2-1"] and len(r["mates_with_error_or_suppressed"]) == 1
    comps = [FakeComp("P1-1", fixed=True), FakeComp("P2-1", fixed=True), FakeComp("P3-1")]
    n.asm = FakeAsm(comps)
    mg2 = FakeFeature("MateGroup", "MateGroup", sub=[FakeFeature("c1", "MateCoincident"), FakeFeature("c2", "MateCoincident")])
    mg2._sub[0]._next = mg2._sub[1]
    n.mdoc = FakeDoc(mg2)
    assert not n.check("t")["pass"]                                    # two fixed components


def test_check_fails_when_the_solved_pose_differs_from_the_plan(tmp_path):
    n, occs = make_native(tmp_path)
    n.say = lambda *a, **k: None
    comps = [FakeComp("P1-1", fixed=True), FakeComp("P2-1", pose=(W.M_DW, np.array([0.0, 0.0, 0.05]))), FakeComp("P3-1")]
    mg = FakeFeature("MateGroup", "MateGroup", sub=[FakeFeature("c1", "MateCoincident"), FakeFeature("c2", "MateCoincident")])
    mg._sub[0]._next = mg._sub[1]
    n.asm, n.mdoc = FakeAsm(comps), FakeDoc(mg)
    r = n.check("t")
    assert not r["pass"] and r["pose_error_vs_plan"]["max_position_mm"] == pytest.approx(0.05)


def test_add_mate_tries_the_other_alignment_and_undoes_a_wrong_one(tmp_path):
    n, occs = make_native(tmp_path)
    n.say = lambda *a, **k: None
    undone = []
    calls = []

    class Asm:
        def AddMate5(self, mt, al, *a):
            calls.append(al)
            return (object(), 1)

    class Doc:
        def ClearSelection2(self, x): pass
        def EditRebuild3(self): pass
        def EditUndo2(self, k): undone.append(k)

    class Ent:
        def Select4(self, *a): return True
    n.asm, n.mdoc = Asm(), Doc()
    n.comps = {o: FakeComp(f"{o}-1") for o in occs}
    n.find_face = lambda occ, fid: Ent()
    n.typed = lambda o, i: o
    results = iter([{"ok": False}, {"ok": True}])
    n.mate_readback = lambda occ, m: next(results)
    m = n.mates_by_occ["P2"][0]
    assert n.add_mate("P2", m, 0) is True
    assert calls == [1, 0] and undone == [1]                           # anti first (planned), then aligned after undoing the wrong one
    assert n.mate_log[-1]["ok"] and not n.mate_log[0].get("ok", False)


def test_add_mate_fails_honestly_when_no_alignment_verifies(tmp_path):
    n, occs = make_native(tmp_path)
    n.say = lambda *a, **k: None

    class Asm:
        def AddMate5(self, *a): return (object(), 1)

    class Doc:
        def ClearSelection2(self, x): pass
        def EditRebuild3(self): pass
        def EditUndo2(self, k): pass

    class Ent:
        def Select4(self, *a): return True
    n.asm, n.mdoc, n.comps = Asm(), Doc(), {o: FakeComp(f"{o}-1") for o in occs}
    n.find_face = lambda occ, fid: Ent()
    n.mate_readback = lambda occ, m: {"ok": False}
    assert n.add_mate("P2", n.mates_by_occ["P2"][0], 0) is False


def test_gates_are_honest():
    base = {"parts_import": {"P1": {"ok": True}}, "max_pose_error": {"position_mm": 0.0, "rotation_deg": 0.0}, "after_build": {"pass": True}, "after_reopen": {"pass": True, "fixed_components": ["P1-1"]},
            "base_component": "P1-1", "interference_ok": True, "saved": True, "pack_and_go": {"pass": True}, "recording_requested": False}
    g = W.assemble_gates(base)
    assert all(v for k, v in g.items() if k not in ("mates_applied_and_verified", "recording"))
    assert g["recording"] is None
    bad = dict(base, interference_ok=False, pack_and_go={"pass": False}, recording_requested=True, recording={"verified": False})
    g = W.assemble_gates(bad)
    assert not g["no_interference"] and not g["pack_and_go"] and g["recording"] is False
    assert not W.assemble_gates(dict(base, max_pose_error={"position_mm": 0.5, "rotation_deg": 0}))["pose_matches_plan"]


# ----------------------------------------------------------------------------------------------------- explode planner (cadquery)
cq = pytest.importorskip("cadquery")


def boxes():
    plate = cq.Workplane("XY").box(100, 100, 10).translate((0, 0, 5)).val()
    bolt = cq.Workplane("XY").cylinder(40, 4).translate((0, 0, 30)).val()          # stands on top of the plate (z 10..50): free to lift
    nut = cq.Workplane("XY").cylinder(6, 7).translate((30, 0, 13)).val()
    return {"P1": plate, "P2": bolt, "P3": nut}


def test_plan_explode_lifts_free_parts_and_keeps_base_still():
    sh = boxes()
    plan = X.plan_explode(sh, ["P1", "P2", "P3"], "P1", {"P2": 2, "P3": 2}, {"P2": [], "P3": []})
    assert plan["all_components_covered"] and plan["base_stationary"] == "P1"
    assert not plan["swept_path_collisions"] and not plan["endpoint_intersections"]
    moved = {c for s in plan["steps"] for c in s["components"]}
    assert moved == {"P2", "P3"}
    assert all(s["axis"] == "Z" and s["sign"] == 1 for s in plan["steps"])         # preferred axis (mate axis Z), up


def test_plan_explode_respects_dependency_order_and_layers():
    sh = {"P1": cq.Workplane("XY").box(100, 100, 10).translate((0, 0, 5)).val(),
          "P2": cq.Workplane("XY").box(40, 40, 10).translate((0, 0, 15)).val(),       # sits on the plate
          "P3": cq.Workplane("XY").box(20, 20, 10).translate((0, 0, 25)).val()}       # sits on P2: located by it
    plan = X.plan_explode(sh, ["P1", "P2", "P3"], "P1", {"P2": 2, "P3": 2}, {"P2": [], "P3": ["P2"]})
    r_of = {c["part"]: i for i, rnd in enumerate(plan["rounds"]) for c in rnd}
    assert r_of["P3"] < r_of["P2"]                                                  # the dependent leaves first
    dist = {c: s["distance_mm"] for s in plan["steps"] for c in s["components"]}
    assert dist["P3"] > dist["P2"] and plan["all_components_covered"] and not plan["swept_path_collisions"]
    t = X.exploded_transforms({"order": ["P1", "P2", "P3"], "poses_design": {o: np.eye(4).tolist() for o in ("P1", "P2", "P3")}}, plan["steps"])
    assert t["P1"][2][3] == 0 and t["P3"][2][3] == pytest.approx(dist["P3"])


def test_plan_explode_raises_when_nothing_can_move():
    a = cq.Workplane("XY").box(20, 20, 20).val()
    ring = cq.Workplane("XY").box(60, 60, 20).cut(cq.Workplane("XY").box(20, 20, 40)).val()          # P2 trapped in a closed pocket? use a sealed shell
    sealed = {"P1": cq.Workplane("XY").box(60, 60, 60).cut(cq.Workplane("XY").box(20, 20, 20)).val(), "P2": a}
    # P2 sits inside the cavity of P1 with a closed hull: no straight exit exists in any axis direction
    with pytest.raises(RuntimeError):
        X.plan_explode(sealed, ["P1", "P2"], "P1", {}, {})


def test_world_dir_maps_design_axes_to_solidworks_axes():
    i, rev, w = X.world_dir(2, 1)
    assert (i, rev) == (1, False) and np.allclose(w, [0, 1, 0])                       # design +Z -> world +Y
    i, rev, w = X.world_dir(1, 1)
    assert (i, rev) == (2, True) and np.allclose(w, [0, 0, -1])                       # design +Y -> world -Z (reverse flag)


def test_mate_axes_prefer_the_concentric_axis_and_build_dependencies():
    faces = {"P2.F1": {"kind": "cylinder", "axis": [0, 0, 1]}, "P3.F1": {"kind": "plane", "outward": [1, 0, 0]}}
    plan = {"base": "P1", "order": ["P1", "P2", "P3"], "poses_design": {o: np.eye(4).tolist() for o in ("P1", "P2", "P3")},
            "mates": [{"occ": "P2", "type": "concentric", "with": "P1", "b_face": "P2.F1", "a_face": "x"}, {"occ": "P3", "type": "coincident", "with": "P2", "b_face": "P3.F1", "a_face": "y"}]}
    pref, dep = X.mate_axes(plan, faces)
    assert pref == {"P2": 2, "P3": 0} and dep == {"P2": [], "P3": ["P2"]}


def test_load_posed_shapes_applies_a_rigid_pose(tmp_path):
    f = tmp_path / "b.step"
    cq.exporters.export(cq.Workplane("XY").box(10, 20, 30), str(f))
    a = math.radians(30)
    R = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    T = np.eye(4)
    T[:3, :3] = R
    T[:3, 3] = [100, 50, 7]
    sh = X.load_posed_shapes({"order": ["P1"], "poses_design": {"P1": T.tolist()}}, {"P1": str(f)}, {"P1": {"part_id": "P1"}})["P1"]
    c = np.array(sh.Center().toTuple())
    assert np.allclose(c, T[:3, 3], atol=1e-6) and sh.Volume() == pytest.approx(6000, rel=1e-6)
    # the local x axis (box length 10) now points along R[:,0]: its extent in that direction is 10
    corners = np.array([v.toTuple() for v in sh.Vertices()])
    assert np.ptp((corners - c) @ R[:, 0]) == pytest.approx(10, abs=1e-6) and np.ptp((corners - c) @ R[:, 1]) == pytest.approx(20, abs=1e-6)
