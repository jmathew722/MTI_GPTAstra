"""Weldment run type: IR, store, orchestrator (mock worker), scoring, corrections, mesh checks.

Cross-platform (no SolidWorks). The mock worker is labelled mock: these tests prove the orchestration,
gates and bookkeeping, NOT native CAD. Expected counts / bounds come from the fixture's own stated
dimensions (a 27 x 21 in frame of 3 in tube: 5 pieces, overall 3 x 21 x 27), never from the code under test.
"""
import json
import threading
import time

import pytest

pytest.importorskip("cadquery")
pytest.importorskip("numpy")

from pipeline.weldments import corrections, fixtures, mesh, scoring
from pipeline.weldments.base import Cancelled, WorkerContext, WorkerError, WorkerResult
from pipeline.weldments.orchestrator import Orchestrator, cut_list_groups
from pipeline.weldments.schema import (Instance, MemberDef, ProfileRef, WeldmentIR, WELD_IR_VERSION, load_ir)
from pipeline.weldments.snapshot import snapshot
from pipeline.weldments.store import RevisionSealed, RunStore, StoreError, safe_join
from pipeline.weldments.worker_mock import MockWorker


@pytest.fixture
def orch(tmp_path):
    return Orchestrator(RunStore(tmp_path), workers={"mock": MockWorker})


def run_fixture(orch, ir, worker="mock"):
    rid, rev = orch.create(source_bytes=b"fx", name="fx.json", worker=worker, ir=ir)
    return rid, rev, orch.execute(rid, rev)


# --------------------------------------------------------------------------- IR
def test_frame_fixture_is_buildable_and_counts_are_independent():
    ir = fixtures.frame_ir()
    assert ir.spec_gate() == []
    assert len(ir.instances) == 5                                   # 2 rails + 2 ends + 1 cross bar
    assert ir.expected.overall_box == [3.0, 21.0, 27.0]


def test_ir_roundtrip_and_future_version_is_refused():
    ir = fixtures.frame_ir()
    assert load_ir(json.loads(ir.model_dump_json())).assembly_id == ir.assembly_id
    d = json.loads(ir.model_dump_json())
    d["schema_version"] = WELD_IR_VERSION + 1
    with pytest.raises(ValueError):
        load_ir(d)


def test_duplicate_ids_and_dangling_references_are_rejected():
    ir = json.loads(fixtures.frame_ir().model_dump_json())
    ir["instances"].append(dict(ir["instances"][0]))
    with pytest.raises(ValueError):
        WeldmentIR.model_validate(ir)
    ir = json.loads(fixtures.frame_ir().model_dump_json())
    ir["joints"][0]["a"] = "nope"
    with pytest.raises(ValueError):
        WeldmentIR.model_validate(ir)


def test_spec_gate_names_every_missing_required_value_and_never_defaults():
    qs = {u.field_path for u in fixtures.incomplete_ir().spec_gate()}
    assert qs == {"units", "members[A].profile", "instances[A-1].start/end"}


def test_a_line_not_parallel_to_a_principal_plane_is_blocked():
    ir = fixtures.frame_ir()
    ir.instances[0].end = (10.0, 1.0, 1.0)
    assert any("principal plane" in u.question for u in ir.spec_gate())


# ------------------------------------------------------------------------ store
def test_run_ids_are_deterministic_and_revisions_are_sealed(tmp_path):
    st = RunStore(tmp_path)
    a, _ = st.create_run(None, "x.pdf", "mock", {}, source_bytes=b"same")
    b, _ = st.create_run(None, "x.pdf", "mock", {}, source_bytes=b"same")
    assert a.endswith("-001") and b.endswith("-002") and a[:10] == b[:10]
    st.seal(a, 1, "failed")
    with pytest.raises(RevisionSealed):
        st.update(a, 1, state="running")


def test_manifest_has_relative_paths_hashes_and_registration_requires_a_file(tmp_path):
    st = RunStore(tmp_path)
    rid, rev = st.create_run(None, "x.pdf", "mock", {}, source_bytes=b"data")
    man = st.manifest(rid, rev)
    a = man["artifacts"][0]
    assert a["path"] == "input/x.pdf" and len(a["sha256"]) == 64 and a["size"] == 4
    assert str(tmp_path) not in json.dumps(man)                      # no absolute machine path in a portable manifest
    with pytest.raises(StoreError):
        st.register(rid, rev, "log", "logs/missing.txt")


@pytest.mark.parametrize("bad", ["../x", "..\\x", "/etc/passwd", "C:\\Windows\\win.ini", "a/../../b", "", "a\x00b"])
def test_safe_join_rejects_traversal(tmp_path, bad):
    with pytest.raises(StoreError):
        safe_join(tmp_path, bad)


def test_artifact_lookup_only_serves_registered_ids(tmp_path):
    st = RunStore(tmp_path)
    rid, rev = st.create_run(None, "x.pdf", "mock", {}, source_bytes=b"data")
    (st.rev_dir(rid, rev) / "logs" / "secret.txt").write_text("s")
    with pytest.raises(StoreError):
        st.artifact(rid, rev, "secret.txt")
    assert st.artifact(rid, rev, "source")[1].read_bytes() == b"data"


def test_events_are_sequenced_replayable_and_sanitized(tmp_path):
    st = RunStore(tmp_path)
    rid, rev = st.create_run(None, "x.pdf", "mock", {}, source_bytes=b"d")
    for i in range(3):
        st.emit(rid, rev, status="info", message=f"m{i} sk-ABCDEFGH12345 C:\\Users\\bob\\x")
    evs = st.events(rid, rev)
    assert [e["seq"] for e in evs] == [1, 2, 3]
    assert [e["seq"] for e in st.events(rid, rev, since=2)] == [3]
    assert "sk-ABC" not in evs[0]["message"] and "bob" not in evs[0]["message"]


# --------------------------------------------------------------- orchestrator
def test_happy_path_with_mock_is_completed_with_warnings_and_never_final(orch):
    rid, rev, state = run_fixture(orch, fixtures.frame_ir())
    assert state == "completed_with_warnings"
    snap = snapshot(orch.store, rid, rev)
    assert snap["worker"]["kind"] == "mock"
    assert snap["validation"]["score"] is None and snap["validation"]["provisional"]       # a mock never earns a total
    assert not any(a["final"] for a in snap["artifacts"])                                  # no verified model without native CAD
    assert snap["native"] is None
    assert snap["progress"] == 1.0 and [s["status"] for s in snap["stages"]].count("failed") == 0
    assert len(snap["members"]) == 5 and all(m["status"] == "built" for m in snap["members"])
    assert any("MOCK" in w for w in snap["warnings"])
    kinds = {a["kind"] for a in snap["artifacts"]}
    assert {"ir", "member_preview", "cut_list_csv", "cut_list_json", "validation_report"} <= kinds


def test_progress_is_monotonic_and_stages_run_in_order(orch):
    rid, rev, _ = run_fixture(orch, fixtures.frame_ir())
    evs = orch.store.events(rid, rev)
    seqs = [e["seq"] for e in evs]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    done = [e["progress"]["done"] for e in evs if e.get("progress") and e["stage"] and e["status"] in ("passed", "skipped")]
    assert done == sorted(done)


def test_incomplete_plan_pauses_for_input_and_builds_nothing(orch):
    rid, rev, state = run_fixture(orch, fixtures.incomplete_ir())
    assert state == "needs_input"
    snap = snapshot(orch.store, rid, rev)
    assert {n["field_path"] for n in snap["needs_input"]} >= {"units", "members[A].profile"}
    assert not any(a["kind"] in ("native", "stl", "member_preview") for a in snap["artifacts"])
    assert snap["progress"] < 1.0 and snap["state"] == "needs_input"


def test_needs_input_is_resolved_by_a_correction_revision_and_old_one_is_history(orch):
    rid, rev, _ = run_fixture(orch, fixtures.incomplete_ir())
    patches = [{"path": "units", "old": None, "new": "inch"},
               {"path": "members[A].profile", "old": None, "new": {"standard": "ansi inch", "shape": "square tube", "size": "3 x 3 x 0.25"}},
               {"path": "instances[A-1].end", "old": None, "new": [10.0, 0.0, 0.0]}]
    res = corrections.correct(orch.store, rid, rev, patches)
    assert res["revision"] == 2 and res["full_rebuild"]
    assert orch.execute(rid, 2) == "completed_with_warnings"
    old = orch.store.manifest(rid, 1)
    assert old["state"] == "needs_input" and old["sealed"] and old["superseded_by"] == 2


def test_invalid_fixture_cannot_pass_critical_extraction_mismatch_fails(orch):
    rid, rev, state = run_fixture(orch, fixtures.wrong_count_ir())
    assert state == "failed"
    snap = snapshot(orch.store, rid, rev)
    assert "EXT-count" in snap["validation"]["critical_failed"]
    assert snap["error"]["stage"] == "verify" and not any(a["final"] for a in snap["artifacts"])


def test_cancel_before_start_and_during_run(orch):
    rid, rev = orch.create(source_bytes=b"c", name="c.json", worker="mock", ir=fixtures.frame_ir())
    assert orch.cancel(rid, rev) == "cancelled"
    assert orch.store.manifest(rid, rev)["sealed"]

    class Slow:
        kind = "mock"

        def available(self):
            return True, ""

        def run(self, ctx):
            for _ in range(100):
                ctx.check_cancel()
                time.sleep(0.02)
            raise AssertionError("not cancelled")

    o2 = Orchestrator(orch.store, workers={"mock": Slow})
    rid, rev = o2.create(source_bytes=b"d", name="d.json", worker="mock", ir=fixtures.frame_ir())
    t = o2.start_async(rid, rev)
    time.sleep(0.4)
    o2.cancel(rid, rev)
    t.join(10)
    assert orch.store.manifest(rid, rev)["state"] == "cancelled"


def test_worker_failure_marks_the_stage_and_retry_makes_a_new_revision(orch):
    class Boom:
        kind = "mock"

        def available(self):
            return True, ""

        def run(self, ctx):
            raise WorkerError("members", "profile library missing")

    o2 = Orchestrator(orch.store, workers={"mock": Boom})
    rid, rev = o2.create(source_bytes=b"e", name="e.json", worker="mock", ir=fixtures.frame_ir())
    assert o2.execute(rid, rev) == "failed"
    snap = snapshot(o2.store, rid, rev)
    assert snap["error"] == {"stage": "members", "message": "profile library missing"}
    new = o2.retry(rid, rev)
    assert new == 2 and orch.store.manifest(rid, 1)["state"] == "failed"
    assert o2.store.manifest(rid, 2)["base_revision"] == 1
    with pytest.raises(StoreError):
        o2.retry(rid, 2)                                              # queued revision is not retryable


def test_a_sealed_revision_cannot_be_executed_again(orch):
    rid, rev, _ = run_fixture(orch, fixtures.frame_ir())
    with pytest.raises(StoreError):
        orch.execute(rid, rev)


def test_unsupported_profile_pauses_instead_of_guessing_the_nearest(orch):
    ir = fixtures.frame_ir()
    ir.members[0].profile = ProfileRef(standard="ansi inch", shape="square tube", size="7 x 7 x 0.5")
    rid, rev, state = run_fixture(orch, ir)
    assert state == "needs_input"
    assert any("RAIL" in n["field_path"] for n in snapshot(orch.store, rid, rev)["needs_input"])


# ----------------------------------------------------------------------- scoring
def _checks(res_kind="mock", **kw):
    ir = fixtures.frame_ir()
    return ir, scoring.build_checks(ir, WorkerResult(kind=res_kind, **kw))


def test_unknown_is_never_a_pass_and_a_critical_unknown_makes_the_total_provisional():
    ir, checks = _checks("solidworks")                    # a "native" run that produced nothing
    summ = scoring.evaluate(checks)
    assert "NAT-reopen" in summ["critical_failed"] or summ["critical_unknown"]
    state, _ = scoring.final_state(summ, checks)
    assert state == "failed"
    # unknown critical -> provisional
    c = scoring.Check("X", "native_stl", "x", status="unknown", severity="critical")
    s2 = scoring.evaluate([c, scoring.Check("Y", "extraction", "y", status="pass", severity="critical")])
    assert s2["provisional"] and s2["score"] is None and s2["provisional_score"] == 100.0


def test_weights_sum_to_100_and_coverage_counts_only_evaluated_checks():
    assert sum(scoring.WEIGHTS.values()) == 100
    s = scoring.evaluate([scoring.Check("a", "extraction", "e", status="pass", severity="major"),
                          scoring.Check("b", "extraction", "e", status="unknown", severity="major"),
                          scoring.Check("c", "extraction", "e", status="not_applicable", severity="info")])
    assert s["coverage"] == 0.5 and s["score"] == 7.5


def test_a_critical_failure_blocks_even_with_a_high_score():
    checks = [scoring.Check("a", "extraction", "e", status="pass", severity="major")] * 9 + \
             [scoring.Check("b", "member_geometry", "e", status="fail", severity="critical")]
    state, why = scoring.final_state(scoring.evaluate(checks), checks)
    assert state == "failed" and "b" in why[0]


def test_weld_size_is_never_assumed_and_modeled_weld_requirement_fails_honestly():
    ir = fixtures.frame_ir()
    ir.joints[0].weld.represent = "bead"
    checks = {c.id: c for c in scoring.build_checks(ir, WorkerResult(kind="mock"))}
    assert checks["JNT-J1-weld-size"].status == "unknown"
    assert checks["JNT-J1-weld-model"].status == "fail"
    assert "not simulated" in checks["JNT-J1-weld-model"].evidence


def test_geometric_contact_is_reported_as_contact_not_as_a_weld():
    checks = {c.id: c for c in scoring.build_checks(fixtures.frame_ir(welds=False), WorkerResult(kind="mock"))}
    assert checks["JNT-J1-contact"].status == "pass" and "NOT a weld" in checks["JNT-J1-contact"].evidence
    assert checks["JNT-J1-weld"].status == "not_applicable"


def test_native_checks_pass_only_with_native_evidence():
    ir = fixtures.frame_ir()
    box_m = [-0.3429, -0.0381, -0.2667, 0.3429, 0.0381, 0.2667]
    native = {"path": "native/x.SLDPRT", "type": "SLDPRT", "reopened": True, "bodies": 5, "volume_m3": 0.0042,
              "box_m": box_m, "sha256": "ab" * 32, "rebuild_issues": []}
    stl = {"path": "mesh/model.stl", "sha256": "cd" * 32, "native_sha256": "ab" * 32, "units": "mm",
           "stats": {"triangles": 10, "finite": True, "degenerate": 0, "volume": 4.2e6, "extents": [685.8, 76.2, 533.4]}}
    res = WorkerResult(kind="solidworks", native=native, stl=stl,
                       cut_list=[{"quantity": 2, "length": 27.0}, {"quantity": 3, "length": 15.0}],
                       members={i.instance_id: {"built": True, "extent": i.length} for i in ir.instances})
    checks = {c.id: c for c in scoring.build_checks(ir, res)}
    for cid in ("NAT-reopen", "NAT-bodies", "STL-identity", "STL-valid", "CUT-qty", "CUT-lengths", "PLC-box"):
        assert checks[cid].status == "pass", (cid, checks[cid].to_dict())
    stl["native_sha256"] = "00" * 32                                   # a stale mesh must be rejected
    assert {c.id: c for c in scoring.build_checks(ir, res)}["STL-identity"].status == "fail"
    native["bodies"] = 4                                               # an accidentally fused body must be rejected
    assert {c.id: c for c in scoring.build_checks(ir, res)}["NAT-bodies"].status == "fail"


# ------------------------------------------------------------------- corrections
def test_correction_creates_a_new_revision_and_leaves_the_old_one_byte_identical(orch):
    rid, rev, _ = run_fixture(orch, fixtures.frame_ir())
    before = (orch.store.rev_dir(rid, 1) / "manifest.json").read_bytes()
    ir_before = (orch.store.rev_dir(rid, 1) / "ir" / "weldment_ir.json").read_bytes()
    res = corrections.correct(orch.store, rid, 1, [{"path": "instances[Rail-1].end[0]", "old": 13.5, "new": 14.0,
                                                    "unit": "inch", "rationale": "sheet 1"}])
    assert res["revision"] == 2 and res["full_rebuild"]
    assert (orch.store.rev_dir(rid, 1) / "ir" / "weldment_ir.json").read_bytes() == ir_before
    new_ir = load_ir(json.loads((orch.store.rev_dir(rid, 2) / "ir" / "weldment_ir.json").read_text()))
    assert new_ir.instance("Rail-1").end[0] == 14.0 and new_ir.overrides[0]["path"] == "instances[Rail-1].end[0]"
    assert orch.execute(rid, 2) in ("completed_with_warnings", "failed")
    assert (orch.store.rev_dir(rid, 1) / "manifest.json").read_bytes() == before


def test_stale_base_revision_and_wrong_old_value_and_invalid_result_are_rejected(orch):
    rid, rev, _ = run_fixture(orch, fixtures.frame_ir())
    corrections.correct(orch.store, rid, 1, [{"path": "joints[J1].type", "old": "butt", "new": "miter"}])
    with pytest.raises(corrections.StaleRevision) as e:
        corrections.correct(orch.store, rid, 1, [{"path": "joints[J2].type", "old": "butt", "new": "miter"}])
    assert e.value.latest == 2
    orch.execute(rid, 2)
    with pytest.raises(corrections.PatchError):
        corrections.correct(orch.store, rid, 2, [{"path": "joints[J2].type", "old": "WRONG", "new": "miter"}])
    with pytest.raises(corrections.PatchError):
        corrections.correct(orch.store, rid, 2, [{"path": "instances[Rail-1].member_id", "old": "RAIL", "new": "NOPE"}])
    assert orch.store.revisions(rid) == [1, 2]                        # nothing was written by the rejected ones


def test_weld_only_correction_reuses_geometry_and_geometry_correction_rebuilds():
    inv = corrections.plan_invalidation(["joints[J1].weld.size"])
    assert not inv["full_rebuild"] and inv["stages"] == ["verify", "publish"]
    assert corrections.plan_invalidation(["instances[A].end[0]"])["full_rebuild"]
    assert corrections.plan_invalidation(["members[A].profile.size", "joints[J1].type"])["full_rebuild"]
    assert corrections.plan_invalidation(["something_unknown"])["full_rebuild"]


def test_a_correction_cannot_make_a_failing_check_pass(orch):
    rid, rev, state = run_fixture(orch, fixtures.wrong_count_ir())
    assert state == "failed"
    corrections.correct(orch.store, rid, 1, [{"path": "joints[J1].type", "old": "butt", "new": "butt"}])
    assert orch.execute(rid, 2) == "failed"                           # still 9 expected vs 5 placed: recomputed, not overridden


def test_correction_patch_path_forms():
    ir = fixtures.frame_ir()
    new, audit = corrections.apply_patches(ir, [{"path": "members[RAIL].material", "new": "A36"}])
    assert new.member("RAIL").material == "A36" and audit[0]["old"] == "A500 steel"
    with pytest.raises(corrections.PatchError):
        corrections.apply_patches(ir, [{"path": "members[NOPE].material", "new": "x"}])
    with pytest.raises(corrections.PatchError):
        corrections.apply_patches(ir, [{"path": "instances[Rail-1].end[9]", "new": 1.0}])


# --------------------------------------------------------------------------- mesh
def test_stl_parser_stats_units_and_degenerate_detection(tmp_path):
    import numpy as np
    cube = np.array([[[0, 0, 0], [1, 0, 0], [1, 1, 0]], [[0, 0, 0], [1, 1, 0], [0, 1, 0]],
                     [[0, 0, 1], [1, 1, 1], [1, 0, 1]], [[0, 0, 1], [0, 1, 1], [1, 1, 1]],
                     [[0, 0, 0], [0, 1, 1], [0, 0, 1]], [[0, 0, 0], [0, 1, 0], [0, 1, 1]],
                     [[1, 0, 0], [1, 0, 1], [1, 1, 1]], [[1, 0, 0], [1, 1, 1], [1, 1, 0]],
                     [[0, 0, 0], [1, 0, 1], [1, 0, 0]], [[0, 0, 0], [0, 0, 1], [1, 0, 1]],
                     [[0, 1, 0], [1, 1, 0], [1, 1, 1]], [[0, 1, 0], [1, 1, 1], [0, 1, 1]]], dtype=float)
    p = tmp_path / "c.stl"
    mesh.write_binary_stl(p, cube * 25.4)
    s = mesh.stats(mesh.read_stl(p))
    assert s.triangles == 12 and s.finite and s.degenerate == 0 and s.components == 1
    assert abs(s.volume - 25.4 ** 3) / 25.4 ** 3 < 1e-5
    assert mesh.infer_units(s.extents, [0.0254] * 3) == "mm"
    assert mesh.infer_units([1, 1, 1], [0.0254] * 3) == "inch"
    assert mesh.infer_units([5, 5, 5], [0.0254] * 3) is None
    bad = np.concatenate([cube, np.array([[[0, 0, 0], [0, 0, 0], [0, 0, 0]]], dtype=float)])
    mesh.write_binary_stl(p, bad)
    assert mesh.stats(mesh.read_stl(p)).degenerate == 1
    p.write_bytes(b"not an stl at all, definitely")
    with pytest.raises(mesh.MeshError):
        mesh.read_stl(p)


def test_mock_preview_meshes_have_independently_expected_bounds(orch):
    rid, rev, _ = run_fixture(orch, fixtures.frame_ir())
    rd = orch.store.rev_dir(rid, rev)
    s = mesh.stats(mesh.read_stl(rd / "members" / "Rail-1.stl"))      # a 27 in long 3 x 3 tube
    assert sorted(round(e, 2) for e in s.extents) == [3.0, 3.0, 27.0]
    whole = mesh.stats(mesh.read_stl(rd / "mesh" / "preview_model.stl"))
    assert sorted(round(e, 2) for e in whole.extents) == [3.0, 21.0, 27.0]


def test_cut_list_groups_by_fabrication_requirement_not_by_profile(orch):
    ir = fixtures.frame_ir()
    g = cut_list_groups(ir, WorkerResult(kind="mock"))
    # same profile, two different finished lengths (27 rails / 15 ends and bar) -> two groups, 2 + 3 pieces
    assert sorted(x["quantity"] for x in g) == [2, 3] and sorted(x["finished_length"] for x in g) == [15.0, 27.0]
    assert all(x["status"] == "expected" for x in g)                   # nothing verified without a native cut list


def test_the_store_is_independent_of_part_runs(orch):
    rid, rev, _ = run_fixture(orch, fixtures.frame_ir())
    assert (orch.store.base).name == "weldments" and orch.store.runs() == [rid]


def test_weld_only_correction_reuses_the_saved_geometry_by_hash_and_reruns_only_verify(orch):
    rid, rev, _ = run_fixture(orch, fixtures.frame_ir())
    res = corrections.correct(orch.store, rid, 1, [{"path": "joints[J1].weld.size", "old": None, "new": 0.25, "unit": "inch",
                                                    "rationale": "weld table, sheet 1"}])
    assert res["from_stage"] == "verify" and not res["full_rebuild"]
    assert orch.execute(rid, 2, from_stage="verify") == "completed_with_warnings"
    snap = snapshot(orch.store, rid, 2)
    assert snap["reused_from"] == 1
    stages = {s["id"]: s["status"] for s in snap["stages"]}
    assert stages["members"] == "skipped" and stages["verify"] == "passed"
    h1 = {a["id"]: a["sha256"] for a in orch.store.manifest(rid, 1)["artifacts"] if a["kind"] == "member_preview"}
    h2 = {a["id"]: a["sha256"] for a in snap["artifacts"] if a["kind"] == "member_preview"}
    assert h1 == h2 and h1
    weld = next(c for c in snap["validation"]["checks"] if c["id"] == "JNT-J1-weld-size")
    assert weld["status"] == "pass"                                    # the stated size is now evidence, recomputed
