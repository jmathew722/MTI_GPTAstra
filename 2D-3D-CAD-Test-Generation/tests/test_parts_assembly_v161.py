"""v16.1: silent-choice detector, contact-record checks, scorer rotation refinement, UI runner contract. No SolidWorks."""
import inspect
import numpy as np

from pipeline.parts_to_assembly import ambiguity, engine, job, score


class _Scene:
    def __init__(self, cyls):
        self._c = cyls
        self.T = {k: np.eye(4) for k in cyls}

    def cyls(self, occ):
        return self._c[occ]


def _cyl(x, y, r, bore, z=(0, 0, 1)):
    return {"axis": np.array(z, float), "pt": np.array([x, y, 0.0]), "r": r, "bore": bore}


def test_detects_partial_use_of_a_hole_pattern():
    holes = [_cyl(20 * np.cos(a), 20 * np.sin(a), 4.0, True) for a in np.linspace(0, 2 * np.pi, 8, endpoint=False)]
    bolts = [_cyl(20, 0, 3.9, False), _cyl(0, 20, 3.9, False), _cyl(-20, 0, 3.9, False), _cyl(0, -20, 3.9, False)]
    out = ambiguity.detect_choices(_Scene({"P1": holes, "P2": bolts}), {"P1": {"name": "Plate"}, "P2": {"name": "Bolts"}})
    assert len(out) == 1 and out[0]["holes"] == 8 and out[0]["used"] == 4 and "assumption" in out[0]


def test_no_finding_when_every_hole_is_used():
    holes = [_cyl(x, y, 4.0, True) for x, y in ((20, 0), (0, 20), (-20, 0), (0, -20))]
    bolts = [_cyl(x, y, 3.9, False) for x, y in ((20, 0), (0, 20), (-20, 0), (0, -20))]
    assert ambiguity.detect_choices(_Scene({"P1": holes, "P2": bolts}), {"P1": {"name": "Plate"}, "P2": {"name": "Bolts"}}) == []


def test_runner_contract_for_the_ui_job_manager():
    assert job._default_runner() is engine.run_job
    params = list(inspect.signature(engine.run_job).parameters)
    assert params[:4] == ["out_dir", "request", "events", "cancel"]


def test_enrich_reports_records_animation_limitation(tmp_path):
    from pipeline.parts_to_assembly import contract as C
    qa = tmp_path / "QA"; qa.mkdir()
    C.write_json_atomic(qa / "explode_verification.json", {"view": "V", "steps": 3, "auto_space_used": True, "gates": {},
                                                           "animation": {"Animate collapse": {"max_component_travel_mm": 57.0}, "Animate explode": {"max_component_travel_mm": 0.0}}})
    v = {"gates": {"full_definition_after_build": True, "full_definition_after_reopen": True, "only_base_fixed": True},
         "after_build": {"fixed_components": ["P001-1"], "not_fully_constrained": []}}
    engine.enrich_reports(tmp_path, v, {"ok": True}, {})
    rep = C.read_json(qa / "explode_report.json")
    assert rep["animation_evidence"]["Animate collapse"]["moved"] and not rep["animation_evidence"]["Animate explode"]["moved"]
    assert len(rep["limitations"]) == 1 and "Animate explode" in rep["limitations"][0]


def test_scorer_refines_rotation_about_a_shared_axis():
    # hub/shaft centroids lie on the axis and cannot reveal a turn about it; off-axis bolts do. The reference below is ours turned 45 deg about Z.
    import cadquery as cq

    def body(label, shape, com):
        b = score.Body.__new__(score.Body)
        b.label, b.shape, b.com, b.vol = label, shape, np.array(com, float), float(shape.Volume())
        b.same_class = lambda other, _s=shape: abs(_s.Volume() - other.shape.Volume()) < 1.0
        return b
    hub = cq.Workplane("XY").circle(30).extrude(10).val()
    bolt = cq.Workplane("XY").circle(3).extrude(20).val()
    ang = np.radians([0, 90, 180, 270]); ours_pos = [(20 * np.cos(a), 20 * np.sin(a), 0) for a in ang]
    c, s_ = np.cos(np.radians(45)), np.sin(np.radians(45)); Rz = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1]])
    ours = [body("P001", hub, (0, 0, 0))] + [body(f"P00{i + 2}", bolt, p) for i, p in enumerate(ours_pos)]
    ref = [body("r0", hub, (0, 0, 0))] + [body(f"r{i + 1}", bolt, Rz @ np.array(p)) for i, p in enumerate(ours_pos)]
    m = score.align_and_match(ours, ref, "P001")
    base = ours[0]
    err = max(float(np.linalg.norm(ours[a].com - (m["R"] @ (ref[b].com - ref[m["ref_base"]].com) + base.com))) for a, b in m["pairs"])
    assert err < 1e-6


def test_run_job_initialises_com_on_the_calling_thread(monkeypatch, tmp_path):
    """The UI runs jobs on a worker thread: run_job must CoInitialize there (v16.1 found 'CoInitialize has not been called' in the first UI job)."""
    import sys
    import types
    calls = []
    fake = types.SimpleNamespace(CoInitialize=lambda: calls.append("init"), CoUninitialize=lambda: calls.append("uninit"))
    monkeypatch.setitem(sys.modules, "pythoncom", fake)
    monkeypatch.setattr(engine, "_run_job", lambda *a, **k: {"state": "VERIFIED"})
    assert engine.run_job(tmp_path, {}, None) == {"state": "VERIFIED"}
    assert calls == ["init", "uninit"]


def test_orphaned_jobs_are_failed_on_manager_start(tmp_path):
    """A job left RUNNING by a dead server process must not block an identical resubmission or show as running forever."""
    from pipeline.parts_to_assembly import contract as C
    jid = "20261211-000000-abcdef"
    d = tmp_path / jid; d.mkdir()
    C.write_json_atomic(d / "job.json", {"request": {}, "state": "RUNNING", "created": C.now_iso(), "idempotency_key": "k"})
    done = tmp_path / "20261211-000001-ffffff"; done.mkdir()
    C.write_json_atomic(done / "job.json", {"request": {}, "state": "VERIFIED", "created": C.now_iso()})
    m = job.JobManager(tmp_path)
    assert C.read_json(d / "job.json")["state"] == "FAILED"
    assert "restarted" in C.read_json(d / "result.json")["error"]
    assert C.read_json(done / "job.json")["state"] == "VERIFIED"            # terminal jobs are untouched
    assert m.get(jid)["state"] == "FAILED"


def test_ui_smoke_evaluate_is_strict():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("smoke", Path(__file__).resolve().parents[1] / "tools" / "parts_assembly_ui_smoke.py")
    smoke = importlib.util.module_from_spec(spec); spec.loader.exec_module(smoke)
    good = {"state": "VERIFIED", "result": {"gates": {g: True for g in smoke.REQUIRED_GATES} | {"recording": True}, "interference_count": 0,
                                            "full_definition": {"pass": True, "fixed_components": ["P001-1"], "not_fully_constrained": []}}}
    ok = [{"id": "a", "ok": True, "detail": ""}]
    assert all(c[1] for c in smoke.evaluate(good, ok))
    bad_dl = smoke.evaluate(good, ok + [{"id": "b", "ok": False, "detail": "size"}])
    assert not all(c[1] for c in bad_dl)
    two_fixed = {**good, "result": {**good["result"], "full_definition": {"pass": True, "fixed_components": ["P001-1", "P002-1"], "not_fully_constrained": []}}}
    assert not all(c[1] for c in smoke.evaluate(two_fixed, ok))
    assert not all(c[1] for c in smoke.evaluate({**good, "state": "FAILED"}, ok))
    assert not all(c[1] for c in smoke.evaluate(good, []))                         # nothing downloaded is not a pass


def test_idle_seconds():
    import datetime as dt
    now = dt.datetime(2026, 12, 12, 1, 0, 0, tzinfo=dt.timezone.utc)
    assert job.idle_seconds({"ts": "2026-12-12T00:55:00+0000"}, now) == 300
    assert job.idle_seconds({"ts": "garbage"}, now) is None and job.idle_seconds(None, now) is None


def test_import_setting_is_turned_off_read_back_and_restored():
    """STEP import must not depend on the session's 3D Interconnect preference: off for the build (read back), the user's value restored after."""
    from pipeline.parts_to_assembly import sw_worker

    class FakeSw:
        def __init__(self, v): self.v = {}; self.initial = v
        def GetUserPreferenceToggle(self, k): return self.v.get(k, self.initial)
        def SetUserPreferenceToggle(self, k, val): self.v[k] = bool(val); return True
    n = sw_worker.Native.__new__(sw_worker.Native)
    n.say = lambda *a, **k: None
    n.sw = FakeSw(True)
    info = n.configure_import()
    assert info["toggle"] == "swMultiCAD_Enable3DInterconnect" and info["before"] is True and info["after"] is False and info["ok"] is True
    assert n.restore_import() is True and n.sw.v[info["value"]] is True          # the user's setting is back
    n2 = sw_worker.Native.__new__(sw_worker.Native); n2.say = lambda *a, **k: None; n2.sw = None
    assert n2.configure_import()["ok"] is False and n2.restore_import() is None  # reported, never silent, nothing to restore
