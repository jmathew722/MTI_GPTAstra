"""Unit tests for the non-SolidWorks half of pipeline.parts_to_assembly (validate, drawing, mathutil, contract/job, exports, score).
A tiny synthetic assembly (plate with a hole, bolt, nut) is generated with CadQuery; no benchmark data is used and no SolidWorks / API call is made."""
from __future__ import annotations

import csv
import json
import os
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from pipeline.parts_to_assembly import contract as C, drawing as D, exports as X, job as J, mathutil as M, score as S, validate as V

cq = pytest.importorskip("cadquery")


# ------------------------------------------------------------------ synthetic assembly
def _write_parts(d: Path):
    d.mkdir(parents=True, exist_ok=True)
    plate = cq.Workplane("XY").box(60, 40, 10).faces(">Z").workplane().hole(8)                       # plate, hole along Z, centred on origin
    bolt = cq.Workplane("XY").circle(4).extrude(30).faces(">Z").workplane().polygon(6, 13).extrude(5)  # shank 30 + head 5 (dia 13 hex)
    nut = cq.Workplane("XY").polygon(6, 13).extrude(6).faces(">Z").workplane().hole(8)
    for n, s in (("P001", plate), ("P002", bolt), ("P003", nut)):
        cq.exporters.export(s, str(d / f"{n}.step"))
    with open(d / "bom.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["id", "file", "description", "quantity"])
        w.writerow(["P001", "P001.step", "Base plate", 1]); w.writerow(["P002", "P002.step", "Hex bolt", 1]); w.writerow(["P003", "P003.step", "Hex nut", 1])
    (d / "drawing.pdf").write_bytes(b"%PDF-1.4\n%synthetic\n")
    return d


def _T(tx=0.0, ty=0.0, tz=0.0, rz=0.0):
    c, s = np.cos(rz), np.sin(rz)
    return [[c, -s, 0, tx], [s, c, 0, ty], [0, 0, 1, tz], [0, 0, 0, 1]]


@pytest.fixture
def job_dir(tmp_path):
    parts = _write_parts(tmp_path / "parts")
    val = V.validate(parts, parts / "drawing.pdf", parts / "bom.csv")
    occs = V.occurrences(val["bom"])
    out = tmp_path / "out"; (out / "QA").mkdir(parents=True)
    # plate top at z=5 (centred); bolt shank through the hole head down on top at z = 5.. (head bottom z=5 after flipping not needed: keep simple poses)
    poses = {"P001": _T(), "P002": _T(0, 0, -25), "P003": _T(0, 0, 5)}
    C.write_json_atomic(out / "QA" / "inputs_manifest.json", {"parts_dir": str(parts), **val})
    C.write_json_atomic(out / "QA" / "mate_plan.json", {"base": "P001", "occurrences": occs, "poses_design": poses, "assumptions": []})
    return SimpleNamespace(out=out, parts=parts, poses=poses, occs=occs)


# ------------------------------------------------------------------ validate
def test_validate_ok_and_hashes(job_dir):
    val = V.validate(job_dir.parts, job_dir.parts / "drawing.pdf", job_dir.parts / "bom.csv")
    assert val["occurrences"] == 3 and set(val["files"]) == {"P001", "P002", "P003"} and len(val["hashes"]["P001"]) == 64
    assert any("only 3" in w for w in val["warnings"])


def test_validate_bad_bom(tmp_path):
    parts = _write_parts(tmp_path / "p")
    bad = tmp_path / "bad.csv"; bad.write_text("id,file,description,quantity\nP001,P001.step,x,0\n", encoding="utf-8")
    with pytest.raises(V.InputError, match="quantity"):
        V.validate(parts, parts / "drawing.pdf", bad)
    empty = tmp_path / "empty.csv"; empty.write_text("id,file,description,quantity\n", encoding="utf-8")
    with pytest.raises(V.InputError, match="empty"):
        V.validate(parts, parts / "drawing.pdf", empty)
    dup = tmp_path / "dup.csv"; dup.write_text("id,file,description,quantity\nP001,P001.step,a,1\nP001,P001.step,b,1\n", encoding="utf-8")
    with pytest.raises(V.InputError, match="duplicate"):
        V.validate(parts, parts / "drawing.pdf", dup)
    with pytest.raises(V.InputError, match="not found"):
        V.validate(parts, tmp_path / "missing.pdf", parts / "bom.csv")


def test_validate_traversal_and_missing_file(tmp_path):
    parts = _write_parts(tmp_path / "p"); (tmp_path / "evil.step").write_bytes(b"x" * 10)
    b = tmp_path / "trav.csv"; b.write_text("id,file,description,quantity\nP001,../evil.step,a,1\n", encoding="utf-8")
    with pytest.raises(V.InputError, match="outside"):
        V.validate(parts, parts / "drawing.pdf", b)
    b2 = tmp_path / "miss.csv"; b2.write_text("id,file,description,quantity\nP001,nope.step,a,1\n", encoding="utf-8")
    with pytest.raises(V.InputError, match="no STEP file"):
        V.validate(parts, parts / "drawing.pdf", b2)


def test_validate_symlink_refused(tmp_path):
    parts = _write_parts(tmp_path / "p"); real = tmp_path / "real.step"; real.write_bytes((parts / "P001.step").read_bytes())
    link = parts / "L001.step"
    try:
        os.symlink(real, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this machine")
    b = tmp_path / "l.csv"; b.write_text("id,file,description,quantity\nL001,L001.step,a,1\n", encoding="utf-8")
    with pytest.raises(V.InputError, match="symlink"):
        V.validate(parts, parts / "drawing.pdf", b)


def test_quantity_expansion_and_cap(tmp_path):
    occ = V.occurrences([{"id": "B1", "description": "Bolt", "quantity": 3}, {"id": "N1", "description": "Nut", "quantity": 1}])
    assert list(occ) == ["B1#1", "B1#2", "B1#3", "N1"] and occ["B1#2"]["name"] == "Bolt 2" and occ["N1"]["quantity_index"] == 0
    parts = _write_parts(tmp_path / "p"); b = tmp_path / "many.csv"
    b.write_text("id,file,description,quantity\nP001,P001.step,plate,40\n", encoding="utf-8")
    with pytest.raises(V.InputError, match="maximum"):
        V.validate(parts, parts / "drawing.pdf", b)


# ------------------------------------------------------------------ drawing
BOM = [{"id": "P001", "description": "Base plate", "quantity": 1}, {"id": "P002", "description": "Hex bolt", "quantity": 1}, {"id": "P003", "description": "Hex nut", "quantity": 1}]


def test_regex_evidence_synthetic_text():
    text = "Base plate bottom datum Z = 0, top Z = 10\nHex bolt head seats on Base plate\nHex nut seats below Hex bolt head"
    recs = D.regex_evidence([{"page": 1, "text": text}], BOM)
    coords = [r for r in recs if r["kind"] == "coordinate"]
    assert {(r["face"], r["axis"], r["value"]) for r in coords} >= {("bottom", "Z", 0.0)}
    assert any(r["kind"] == "contact" and r["relation"] == "on" and "bolt" in r["subject"].lower() for r in recs)
    assert [r["id"] for r in recs] == [f"E{i + 1:03d}" for i in range(len(recs))]


def test_merge_validate_and_relations(tmp_path):
    occs = V.occurrences(BOM)
    parsed = [{"page": 1, "kind": "contact", "subject": "Hex bolt", "target": "Base plate", "text": "x"},
              {"page": 1, "kind": "contact", "subject": "Gizmo", "target": "Base plate", "text": "unknown subject"},
              {"page": 1, "kind": "coordinate", "subject": "Base plate", "axis": "Q", "value": 1, "face": "top", "text": "bad axis"},
              {"page": 1, "kind": "wobble", "subject": "Base plate", "text": "bad kind"},
              {"page": 1, "kind": "distance", "subject": "Base plate", "target": "Hex nut", "value": 12.5, "text": "gap"}]
    acc, rej = D.merge_validate(tmp_path / "none.pdf", [], parsed, occs)
    assert [r["kind"] for r in acc] == ["contact", "distance"] and len(rej) == 3
    assert {r["reason"].split(" ")[0] for r in rej} >= {"subject", "coordinate", "unknown"}
    rels, notes = D.build_relations(acc, occs)
    assert [(r.kind, r.value) for r in rels] == [("contact", None), ("distance", 12.5)]


def test_build_relations_equal_faces_make_contact():
    occs = V.occurrences(BOM)
    recs = [{"id": "E1", "kind": "coordinate", "subject": "Base plate", "face": "top", "axis": "Z", "value": 5.0}, {"id": "E2", "kind": "coordinate", "subject": "Hex nut", "face": "bottom", "axis": "Z", "value": 5.0}]
    rels, _ = D.build_relations(recs, occs)
    assert len(rels) == 1 and rels[0].kind == "contact" and rels[0].subject == "Hex nut"


class _FakeClient:
    def __init__(self, records):
        blk = SimpleNamespace(type="tool_use", name=D.TOOL_NAME, input={"records": records})
        self.resp = SimpleNamespace(content=[blk], usage=SimpleNamespace(input_tokens=10, output_tokens=5))
        self.messages = SimpleNamespace(create=lambda **kw: self.resp)


def test_llm_evidence_fake_client(monkeypatch):
    from pipeline import budget
    monkeypatch.setattr(budget, "preflight", lambda *a, **k: 0.0); monkeypatch.setattr(budget, "charge", lambda *a, **k: 0.0123)
    recs, meta = D.llm_evidence([{"page": 1, "text": "Hex bolt seats on Base plate", "image": None}], BOM, client=_FakeClient([{"kind": "contact", "subject": "Hex bolt", "target": "Base plate", "text": "t"}]))
    assert len(recs) == 1 and meta["cost_usd"] == 0.0123 and meta["records"] == 1


def test_llm_evidence_budget_exceeded_propagates(monkeypatch):
    from pipeline import budget

    def boom(*a, **k):
        raise budget.BudgetExceeded("cap")
    monkeypatch.setattr(budget, "preflight", boom)
    called = []
    client = _FakeClient([]); client.messages = SimpleNamespace(create=lambda **kw: called.append(1))
    with pytest.raises(budget.BudgetExceeded):
        D.llm_evidence([{"page": 1, "text": "x", "image": None}], BOM, client=client)
    assert not called          # the request is never sent


# ------------------------------------------------------------------ mathutil
def test_mathutil_rigid_helpers():
    R = M.rot_axis_angle([0, 0, 1], np.pi / 2)
    assert np.allclose(R @ [1, 0, 0], [0, 1, 0]) and M.is_rotation(R)
    a, b = M.unit([1, 2, 3]), M.unit([-3, 0.5, 2]); assert np.allclose(M.rot_between(a, b) @ a, b)
    assert np.allclose(M.rot_between([0, 0, 1], [0, 0, -1]) @ [0, 0, 1], [0, 0, -1])        # antiparallel case is a proper rotation
    T = M.T_from(R, [1, 2, 3]); assert np.allclose(M.inv(T) @ T, np.eye(4)) and np.allclose(M.apply_pt(T, [1, 0, 0]), [1, 3, 3])
    assert np.allclose(M.apply_dir(T, [1, 0, 0]), [0, 1, 0])
    assert abs(M.line_distance([0, 0, 0], [0, 0, 1], [3, 4, 9], [0, 0, 1]) - 5) < 1e-9 and abs(M.angle_deg([1, 0, 0], [0, 1, 0]) - 90) < 1e-9
    assert not M.is_rotation(np.diag([1, 1, -1.0]))                                          # a mirror is not a rotation


# ------------------------------------------------------------------ contract / job
def test_contract_atomic_artifact_and_allowlist(tmp_path):
    (tmp_path / "a").mkdir(); (tmp_path / "a" / "f.txt").write_text("hi"); (tmp_path / "secret.txt").write_text("no")
    assert C.artifact(tmp_path, "missing.txt", "log") is None and C.artifact(tmp_path, "a/f.txt", "log")["size"] == 2
    C.write_manifest(tmp_path, [C.artifact(tmp_path, "a/f.txt", "log", verified=True)])
    assert C.artifact_path(tmp_path, "a/f.txt") == (tmp_path / "a" / "f.txt").resolve()
    assert C.artifact_path(tmp_path, "secret.txt") is None and C.artifact_path(tmp_path, "../secret.txt") is None   # only registered ids are served


def test_event_log_monotonic(tmp_path):
    ev = C.EventLog(tmp_path); [ev.emit("validate", "running", str(i)) for i in range(3)]
    assert [e["seq"] for e in map(json.loads, (tmp_path / "events.jsonl").read_text().splitlines())] == [1, 2, 3]
    assert C.EventLog(tmp_path).seq == 3


def test_mock_job_complete(tmp_path):
    res = C.mock_job(tmp_path, level=3, n=4)
    assert set(C.RESULT_KEYS) <= set(res) and (tmp_path / "transforms.json").is_file()
    tj = json.loads((tmp_path / "transforms.json").read_text()); assert tj["units"] == "mm" and len(tj["occurrences"]) == 4 and len(tj["occurrences"][0]["assembled"]) == 16


def test_job_validate_request():
    ok = J.validate_request({"level": "4", "parts_dir": "a", "drawing_pdf": "b", "bom_csv": "c", "worker": "mock"})
    assert ok["level"] == 4 and ok["worker"] == "mock"
    for bad in ({"level": 5}, {"level": 3}, {"level": 3, "parts_dir": "a", "drawing_pdf": "b", "bom_csv": "c", "worker": "x"},
                {"level": 3, "parts_dir": "a", "drawing_pdf": "b", "bom_csv": "c", "max_cost_usd": 99}, {"level": 3, "parts_dir": "a", "drawing_pdf": "b", "bom_csv": "c", "model": "a b;rm"}):
        with pytest.raises(J.JobError):
            J.validate_request(bad)


def test_job_lifecycle_idempotent_cancel_allowlist(tmp_path):
    mgr = J.JobManager(tmp_path / "jobs")
    req = {"level": 3, "parts_dir": "p", "drawing_pdf": "d", "bom_csv": "b", "worker": "mock"}
    r = mgr.submit(req); mgr.join(r["job_id"], 30)
    g = mgr.get(r["job_id"])
    assert g["state"] == "VERIFIED" and g["result"]["mock"] is True and g["progress"] == 1.0
    seqs = [e["seq"] for e in mgr.events(r["job_id"])]; assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    assert mgr.events(r["job_id"], since=seqs[-1]) == []
    assert mgr.artifact(r["job_id"], "assembly.step") and mgr.artifact(r["job_id"], "../job.json") is None
    with pytest.raises(J.JobError):
        mgr.get("../x")
    assert mgr.list()[0]["job_id"] == r["job_id"]
    r2 = mgr.submit(dict(req, bom_csv="other")); assert mgr.cancel(r2["job_id"])["cancel_requested"]; mgr.join(r2["job_id"], 30)
    assert mgr.get(r2["job_id"])["state"] in ("CANCELLED", "VERIFIED")


def test_job_failure_is_reported(tmp_path):
    def boom(out, req, events, cancel):
        raise RuntimeError("nope")
    mgr = J.JobManager(tmp_path / "jobs", runner=boom)
    r = mgr.submit({"level": 3, "parts_dir": "p", "drawing_pdf": "d", "bom_csv": "b", "worker": "solidworks"}); mgr.join(r["job_id"], 30)
    g = mgr.get(r["job_id"]); assert g["state"] == "FAILED" and "nope" in g["result"]["error"]


# ------------------------------------------------------------------ exports
def test_exports_roundtrip(job_dir):
    out = job_dir.out; ev = C.EventLog(out)
    arts = X.export_all(out, out, ev)
    types = sorted(a["type"] for a in arts)
    assert types == ["mesh", "mesh", "mesh", "step", "stl_assembled", "transforms"] and all(a["verified"] for a in arts)   # no exploded transforms yet -> no exploded STL
    rep = json.loads((out / "QA" / "export_report.json").read_text()); assert rep["all_verified"] and not rep["exploded"]
    n, bb = X.read_stl(out / "Exports" / "Assembly_assembled.stl"); assert n > 0
    assert abs(bb[2] - (-25)) < 0.01 and abs(bb[5] - 11) < 0.01                       # bolt bottom z = -25, nut top z = 5 + 6
    step = (out / "Exports" / "Assembly.step").read_text(errors="ignore"); assert "Hex bolt" in step and "Base plate" in step
    tj = json.loads((out / "Exports" / "transforms.json").read_text()); assert tj["units"] == "mm" and tj["handedness"] == "right"
    o = {x["id"]: x for x in tj["occurrences"]}; assert o["P002"]["assembled"][11] == -25 and o["P001"]["fixed"] and (out / "Exports" / o["P002"]["mesh"]).is_file()
    # the local mesh is in the part frame (not the assembled pose)
    _, lb = X.read_stl(out / "Exports" / "meshes" / "P002.stl"); assert abs(lb[2]) < 0.01 and abs(lb[5] - 35) < 0.01
    assert C.artifact_path(out, "Exports/Assembly.step") is not None


def test_exports_with_exploded_and_zip(job_dir):
    out = job_dir.out
    expl = {o: np.array(T).copy().tolist() for o, T in job_dir.poses.items()}; expl["P002"][2][3] = -80; expl["P003"][2][3] = 60
    C.write_json_atomic(out / "QA" / "exploded_transforms.json", expl)
    arts = X.export_all(out, out)
    assert "stl_exploded" in {a["type"] for a in arts}
    tj = json.loads((out / "Exports" / "transforms.json").read_text()); assert tj["bbox_exploded_mm"][2] < tj["bbox_assembled_mm"][2] and tj["bbox_exploded_mm"][5] > tj["bbox_assembled_mm"][5]
    z = X.zip_bundle(out, ["Exports/Assembly.step", "Exports/transforms.json"], out / "Exports" / "bundle.zip")
    with zipfile.ZipFile(z) as zf:
        assert sorted(zf.namelist()) == ["Exports/Assembly.step", "Exports/transforms.json"]
    outside = out.parent / "outside.txt"; outside.write_text("x")
    with pytest.raises(ValueError):
        X.zip_bundle(out, [str(outside)], out / "bad.zip")


def test_exports_need_plan(tmp_path):
    with pytest.raises(RuntimeError):
        X.export_all(tmp_path, tmp_path)


# ------------------------------------------------------------------ score
def _freeze(out: Path, native=True, interference=0, exploded=True):
    qa = out / "QA"
    if native:
        C.write_json_atomic(qa / "native_verification.json", {"full_definition": {"pass": True, "fixed_components": ["P001"], "not_fully_constrained": [], "overdefined": []},
                                                              "mates_planned": 4, "mates_built": 4, "mate_errors": [], "dimension_checks": [{"id": "D1", "expected": 5, "measured": 5, "tolerance": 0.1, "pass": True}]})
        with open(qa / "component_status.csv", "w", newline="") as f:
            w = csv.writer(f); w.writerow(["occ", "part_id", "fixed", "status"]); w.writerows([["P001", "P001", "true", "fixed"], ["P002", "P002", "false", "fully constrained"], ["P003", "P003", "false", "fully constrained"]])
        C.write_json_atomic(qa / "interference_report.json", {"count": interference, "pairs": [{"a": "P001", "b": "P002", "volume_mm3": 1.0}] * interference})
        C.write_json_atomic(qa / "explode_report.json", {"native": exploded, "verified": exploded, "name": "Exploded", "steps": 2 if exploded else 0})
        for t, rel in (("native_assembly", "A.SLDASM"), ("pack_and_go", "PackAndGo.zip")):
            (out / rel).write_bytes(b"x");
    arts = [a for a in (C.read_json(out / "artifacts.json", {"artifacts": []})["artifacts"])]
    for t, rel in (("native_assembly", "A.SLDASM"), ("pack_and_go", "PackAndGo.zip")):
        if (out / rel).is_file():
            arts.append(C.artifact(out, rel, t, rel, True))
    C.write_manifest(out, arts)
    C.write_json_atomic(out / "job.json", {"request": {"level": 3, "recording": False, "exploded": True}})
    time.sleep(0.05); C.write_json_atomic(qa / "outputs_frozen.json", {"frozen": True})


def _reference(tmp_path, moved=False, extra_rot=False):
    """Reference = the same three parts in a different global frame (rotated 90 deg about Z and shifted), as another CAD system would write it."""
    ev = tmp_path / "evaluator"; ev.mkdir()
    shapes = []
    for pid, T in (("P001", _T()), ("P002", _T(0, 0, -25)), ("P003", _T(0, 0, 5 + (3.0 if moved else 0)))):
        s = cq.importers.importStep(str(tmp_path / "parts" / f"{pid}.step")).val()
        shapes.append(X.move_shape(s, np.array(T)))
    comp = cq.Compound.makeCompound([X.move_shape(s, np.array(_T(100, 50, 7, np.pi / 2))) for s in shapes])
    cq.exporters.export(cq.Workplane("XY").add(comp), str(ev / "Reference_Assembly.step"))
    return ev


def test_score_refuses_without_or_after_freeze(job_dir, tmp_path):
    out = job_dir.out; ev = _reference(job_dir.out.parent)
    with pytest.raises(S.Refused, match="missing"):
        S.run(out, ev, 3)
    _freeze(out)
    (out / "late.txt").write_text("written after the freeze"); future = time.time() + 5; os.utime(out / "late.txt", (future, future))
    with pytest.raises(S.Refused, match="newer"):
        S.run(out, ev, 3)
    assert S.main(["--output", str(out), "--evaluator", str(ev), "--level", "3"]) == 2
    assert not (out / "QA" / "score.json").exists()


def test_score_hash_mismatch_refused(job_dir):
    out = job_dir.out; ev = _reference(out.parent); _freeze(out)
    C.write_json_atomic(out / "QA" / "outputs_frozen.json", {"tree_sha256": "0" * 64})
    with pytest.raises(S.Refused, match="no longer matches"):
        S.run(out, ev, 3)


def test_score_unscored_without_reference(job_dir, tmp_path):
    out = job_dir.out; _freeze(out); empty = tmp_path / "empty_ref"; empty.mkdir()
    r = S.run(out, empty, 3)
    assert r["status"] == "UNSCORED" and r["total"] is None and "reason" in r
    assert (out / "QA" / "score.json").is_file() and S.main(["--output", str(out), "--evaluator", str(empty), "--level", "3"]) == 3


@pytest.mark.parametrize("level", [3, 4])
def test_score_matches_reference_in_other_frame(job_dir, level):
    out = job_dir.out; ev = _reference(out.parent); _freeze(out)
    r = S.run(out, ev, level)
    assert r["status"] in ("PASS", "FAIL"), r["hard_fails"]
    assert r["hard_fails"] == [] and r["categories"]["completeness"]["matched_by_class"] == 3
    pose = r["categories"]["pose"]; assert pose["pass_count"] == 3 and pose["max_translation_mm"] < 0.05     # frame, rotation and base alignment handled
    assert r["categories"]["recording"]["applicable"] is False and r["categories"]["mates"]["relationship_f1"] == 1.0
    assert r["total"] is not None and r["total"] > 85 and (out / "QA" / "score_report.md").is_file()
    assert r["categories"]["exports"]["fraction"] < 1.0       # the synthetic job has no native exports registered beyond the two stubs


def test_score_detects_moved_part_and_hard_fails(job_dir):
    out = job_dir.out; ev = _reference(out.parent, moved=True); _freeze(out, interference=1, exploded=False)
    r = S.run(out, ev, 4)
    assert r["status"] == "FAIL"
    assert any("interference" in h for h in r["hard_fails"]) and any("exploded" in h for h in r["hard_fails"])
    nut = next(x for x in r["categories"]["pose"]["rows"] if x["occ"] == "P003"); assert nut["translation_mm"] > 2.9 and not nut["pass"]
    assert r["categories"]["pose"]["fraction"] < 1.0 and r["categories"]["mates"]["relationship_f1"] < 1.0      # the nut no longer touches the plate in the reference


def test_score_unmeasured_native_results_earn_zero(job_dir):
    out = job_dir.out; ev = _reference(out.parent); _freeze(out, native=False)
    r = S.run(out, ev, 3)
    assert r["categories"]["full_definition"]["unmeasured"] and r["categories"]["interference"]["fraction"] == 0.0 and r["unmeasured"]
    assert r["status"] == "FAIL" and any("exploded" in h for h in r["hard_fails"])
