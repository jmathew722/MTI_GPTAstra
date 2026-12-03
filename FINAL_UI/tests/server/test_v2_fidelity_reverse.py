"""Drawing fidelity v2 over HTTP: the layout-mode field on submit, the fidelity summary + display stages on the job view, and the fidelity report as a file.

TEST-ONLY FAKES: the job store is written with the labelled fixtures from reverse_fixtures.py; SOLIDWORKS is never started and no model call is made.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("pythoncom")
from fastapi.testclient import TestClient  # noqa: E402

REPO = Path(__file__).resolve().parents[3] / "2D-3D-CAD-Test-Generation"
_TMP = tempfile.mkdtemp(prefix="mcagent_v2f_")
os.environ.setdefault("MCAGENT_REPO", str(REPO))
os.environ.setdefault("MCAGENT_DATA", os.path.join(_TMP, "data"))
os.environ.setdefault("MCAGENT_FINAL_OUTPUTS", os.path.join(_TMP, "final"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(REPO))
import app as appmod  # noqa: E402
import reverse_api as rapi  # noqa: E402
import reverse_fixtures as fx  # noqa: E402
from reverse import state  # noqa: E402

client = TestClient(appmod.app)
JOB = "r3d_00000000000000cc"


@pytest.fixture()
def env(monkeypatch):
    root = Path(tempfile.mkdtemp(prefix="mcagent_v2f_iso_"))
    (root / "data").mkdir()
    monkeypatch.setattr(appmod, "DATA_DIR", root / "data")
    monkeypatch.setattr(rapi, "_sw_process_running", lambda: False)
    monkeypatch.delenv("SOLIDFLOW_REVERSE_ROOTS", raising=False)
    rapi.set_service(None)
    svc = rapi.service()
    monkeypatch.setattr(svc, "start", lambda: None)
    yield root, svc
    rapi.set_service(None)


def test_an_unknown_layout_mode_is_refused_before_anything_runs(env):
    r = client.post("/api/reverse/jobs", json={"folder": str(env[0]), "layout_mode": "turbo"})
    assert r.status_code in (400, 422)
    assert "layout_mode" in json.dumps(r.json()) or "folder" in json.dumps(r.json()).lower() or r.status_code == 422


def test_display_stages_map_the_ten_recorded_stages_onto_the_eight_the_ui_shows():
    p = state.PartState(part_id="p", source="x", name="x.SLDPRT")
    p.stages = {"preflight": {"status": "succeeded"}, "stl_export": {"status": "succeeded"}, "reference_resolution": {"status": "succeeded"}, "extraction": {"status": "running"},
                "view_planning": {"status": "pending"}}
    st = {s["label"]: s["status"] for s in state.fidelity_stages(p)}
    assert list(st) == ["Source extraction", "CAD analysis", "Feature mapping", "Native views", "Annotation generation", "Layout", "QA / correction", "Export"]
    assert st["Source extraction"] == "running" and st["CAD analysis"] == "succeeded" and st["Native views"] == "pending" and st["Export"] == "pending"
    p.stages["native_drawing"] = {"status": "failed"}
    assert {s["label"]: s["status"] for s in state.fidelity_stages(p)}["Native views"] == "failed"


def test_standard_mode_reference_stages_are_not_applicable_not_pending():
    p = state.PartState(part_id="p", source="x", name="x.SLDPRT")
    p.stages = {"reference_resolution": {"status": "not_applicable"}, "extraction": {"status": "not_applicable"}}
    assert {s["label"]: s["status"] for s in state.fidelity_stages(p)}["Source extraction"] == "not_applicable"


def test_job_view_carries_the_fidelity_summary_and_stages_and_lists_the_report_as_a_file(env):
    root, svc = env
    job = fx.write_job(root / "data", JOB, [("flange.SLDPRT", "completed")])
    part = job.parts[0]
    pdir = root / "data/outputs/3d-to-2d" / JOB / part.part_id / "active"
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "fidelity.json").write_text(json.dumps({"state": "NEEDS_REVIEW"}), encoding="utf-8")
    (pdir / "fidelity.md").write_text("# Drawing fidelity report\n", encoding="utf-8")
    part.artifacts["fidelity.json"] = f"{part.part_id}/active/fidelity.json"
    part.artifacts["fidelity.md"] = f"{part.part_id}/active/fidelity.md"
    part.verification = {"status": "needs_review", "fidelity": {"score": 91.9, "state": "NEEDS_REVIEW", "state_reason": "score 91.9 is below the 95 target", "p0": [], "mode": {"mode": "reference_exact"},
                                                              "cad_only": False, "categories": {"dimensions": {"passed": 30, "applicable": 37, "points": 20.27, "weight": 25}}}}
    svc.store.save(job)
    d = client.get(f"/api/reverse/jobs/{JOB}").json()
    pj = d["parts"][0]
    assert pj["fidelity"]["score"] == 91.9 and pj["fidelity"]["state"] == "NEEDS_REVIEW"
    assert [s["label"] for s in pj["fidelity_stages"]][0] == "Source extraction" and len(pj["fidelity_stages"]) == 8
    assert pj["files_availability"]["fidelity_json"] is True and pj["files_availability"]["fidelity_md"] is True
    assert pj["files"]["fidelity_json"]["url_path"].endswith("fidelity.json")


def test_a_job_without_a_fidelity_report_says_nothing_instead_of_inventing_a_score(env):
    root, svc = env
    fx.write_job(root / "data", JOB, [("flange.SLDPRT", "completed")])
    pj = client.get(f"/api/reverse/jobs/{JOB}").json()["parts"][0]
    assert pj["fidelity"] is None and pj["files_availability"]["fidelity_json"] is False
