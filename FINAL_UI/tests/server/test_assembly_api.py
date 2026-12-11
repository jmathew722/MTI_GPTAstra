"""Assembly API (docs/assembly/API.md) and the weldment profile / analyze routes through TestClient with the MOCK worker (no SolidWorks, no API cost)."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("cadquery")
from fastapi.testclient import TestClient  # noqa: E402

REPO = Path(__file__).resolve().parents[3] / "2D-3D-CAD-Test-Generation"
os.environ.setdefault("MCAGENT_REPO", str(REPO))
os.environ["MCAGENT_DATA"] = tempfile.mkdtemp(prefix="mcagent_asm_")
os.environ["MCAGENT_ASSEMBLY"] = "1"
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
import app as appmod  # noqa: E402
from pipeline.assembly import fixtures  # noqa: E402
from pipeline.weldments import fixtures as wfx  # noqa: E402

import assembly_api  # noqa: E402
from fastapi import FastAPI  # noqa: E402

# A dedicated app: another test module may already have imported `app` with the flag off, and the flag is read when the routes are installed.
_app = FastAPI()
assembly_api.install(_app, appmod)
client = TestClient(_app)
TERMINAL = ("completed", "completed_with_warnings", "failed", "cancelled", "needs_input")


def wait(run_id, revision=None, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        r = client.get(f"/api/assemblies/runs/{run_id}", params={"revision": revision} if revision else None)
        assert r.status_code == 200, r.text
        if r.json()["state"] in TERMINAL:
            return r.json()
        time.sleep(0.2)
    raise AssertionError("run did not finish")


def start(fixture=None, ir=None, worker="mock"):
    body = {"worker": worker}
    if fixture:
        body["fixture"] = fixture
    if ir is not None:
        body["ir"] = ir
    r = client.post("/api/assemblies/runs", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_capability_fixtures_and_library():
    c = client.get("/api/assemblies/capability").json()
    assert c["mock"] is True and c["flag"] is True and "concentric" in c["mates"] and "solidworks" in c
    fx = client.get("/api/assemblies/fixtures").json()
    assert {f["id"] for f in fx} >= {"concentric_pin", "offset_bracket", "bolted_plate", "nested_assembly", "movable_hinge", "conflicting_mates", "missing_config", "interference"}
    assert client.get("/api/assemblies/fixtures/nope").status_code == 404
    one = client.get("/api/assemblies/fixtures/concentric_pin").json()
    assert one["ir"]["assembly_id"] == "PIN-IN-BLOCK"
    lib = client.get("/api/assemblies/library", params={"root_index": 0})
    assert lib.status_code in (200, 404)                                       # 404 when this machine has no allowlisted root
    assert client.get("/api/assemblies/library", params={"root_index": 99}).status_code == 404


def test_analyze_reports_dof_conflicts_bom_and_interference_without_cad():
    ir = fixtures.get("concentric_pin")["ir"]
    a = client.post("/api/assemblies/analyze", json={"ir": ir}).json()
    assert a["blocking"] is False and a["solve"]["dof_total"] == 1 and a["solve"]["fully_constrained"] is False
    assert a["solve"]["instances"]["pin"]["status"] == "intended_motion"
    assert {r["component"]: r["quantity"] for r in a["bom"]} == {"BLOCK": 1, "PIN": 1}
    c = client.post("/api/assemblies/analyze", json={"ir": fixtures.get("conflicting_mates")["ir"]}).json()
    assert c["solve"]["conflicts"] == ["K2"]
    i = client.post("/api/assemblies/analyze", json={"ir": fixtures.get("interference")["ir"]}).json()
    assert i["interference_unintended"][0]["volume_mm3"] == pytest.approx(6000.0, rel=1e-6)
    m = client.post("/api/assemblies/analyze", json={"ir": fixtures.get("missing_config")["ir"]}).json()
    assert m["blocking"] is True and any(f["code"] == "MISSING_CONFIG" for f in m["findings"]) and "solve" not in m
    assert client.post("/api/assemblies/analyze", json={"ir": {"assembly_id": "X", "surprise": 1}}).status_code == 422


def test_run_with_the_mock_worker_is_honest_about_what_it_did_not_build():
    run = start("offset_bracket")
    assert run["state"] == "queued" and run["revision"] == 1
    snap = wait(run["run_id"])
    assert snap["state"] == "completed_with_warnings" and snap["worker"]["kind"] == "mock"
    assert snap["analysis"]["fully_constrained"] is True and snap["analysis"]["dof_total"] == 0
    assert snap["native"] is None and snap["validation"]["summary"]["provisional"] is True and snap["validation"]["summary"]["score"] is None
    assert any(c["status"] == "unknown" and c["id"].startswith("placement.") for c in snap["validation"]["checks"])
    assert all(not a["final"] for a in snap["artifacts"] if a["kind"] in ("native", "stl"))
    assert client.get(f"/api/assemblies/runs/{run['run_id']}/model.stl").status_code == 404          # a mock run has no verified model
    pv = client.get(f"/api/assemblies/runs/{run['run_id']}/model.stl", params={"preview": 1})
    assert pv.status_code == 200 and pv.headers["X-Stl-Final"] == "false"
    rows = client.get("/api/assemblies/runs").json()
    assert any(r["run_id"] == run["run_id"] and r["worker"] == "mock" for r in rows)
    bom = client.get(f"/api/assemblies/runs/{run['run_id']}/artifacts/bom_csv")
    assert bom.status_code == 200 and bom.text.splitlines()[0].startswith("item,component,name,config,quantity")
    assert client.get(f"/api/assemblies/runs/{run['run_id']}/artifacts/nope").status_code == 404


def test_blocking_findings_pause_the_run_and_a_correction_resumes_it():
    run = start("missing_config")
    snap = wait(run["run_id"])
    assert snap["state"] == "needs_input" and snap["needs_input"] and "MISSING_CONFIG" in snap["needs_input"][0]["question"]
    r = client.post(f"/api/assemblies/runs/{run['run_id']}/corrections",
                    json={"base_revision": 1, "patches": [{"path": "instances[a].config", "new": "Long", "rationale": "the long variant is intended"}]})
    assert r.status_code == 200, r.text
    assert r.json()["revision"] == 2
    snap2 = wait(run["run_id"], 2)
    assert snap2["state"] in ("completed", "completed_with_warnings") and snap2["overrides"][0]["path"] == "instances[a].config"
    stale = client.post(f"/api/assemblies/runs/{run['run_id']}/corrections", json={"base_revision": 1, "patches": [{"path": "instances[a].config", "new": "Default"}]})
    assert stale.status_code == 409 and stale.json()["latest_revision"] == 2
    bad = client.post(f"/api/assemblies/runs/{run['run_id']}/corrections", json={"base_revision": 2, "patches": [{"path": "instances[a].nope", "new": 1}]})
    assert bad.status_code == 422
    inv = client.post(f"/api/assemblies/runs/{run['run_id']}/corrections", json={"base_revision": 2, "patches": [{"path": "instances[a].pose.rotation", "new": [[1, 0, 0], [0, 1, 0], [0, 0, -1]]}]})
    assert inv.status_code in (200, 422)                                                              # a mirror becomes a blocking finding on the next run, never applied silently


def test_conflicting_mates_run_flags_the_conflict_and_withholds_it():
    run = start("conflicting_mates")
    snap = wait(run["run_id"])
    assert snap["analysis"]["conflicts"] == ["K2"]
    k2 = next(m for m in snap["mates"] if m["id"] == "K2")
    assert k2["solver"]["status"] == "conflicting"


def test_events_stream_replays_and_cancel_is_safe_on_a_finished_run():
    run = start("concentric_pin")
    wait(run["run_id"])
    ev = client.get(f"/api/assemblies/runs/{run['run_id']}/events", params={"since": 0})
    assert ev.status_code == 200 and "data:" in ev.text and "id: 1" in ev.text
    c = client.post(f"/api/assemblies/runs/{run['run_id']}/cancel")
    assert c.status_code == 200 and c.json()["state"] in ("completed", "completed_with_warnings")
    assert client.get("/api/assemblies/runs/a-00000000-001").status_code == 404
    assert client.get("/api/assemblies/runs/not-an-id").status_code == 404


def test_weldment_profile_catalog_and_layout_analysis():
    cat = client.get("/api/weldments/profiles", params={"units": "mm"}).json()
    assert cat["units"] == "mm"
    tube = next(p for p in cat["profiles"] if p["shape"] == "square tube" and p["size"] == "3 x 3 x 0.25")
    assert tube["buildable"] and tube["verified"] and tube["w"] == pytest.approx(76.2)
    assert any(not p["buildable"] and p["shape"] == "pipe" for p in cat["profiles"])
    assert client.get("/api/weldments/profiles", params={"units": "furlongs"}).status_code == 400
    ir = json.loads(wfx.t_junction_ir().model_dump_json())
    out = client.post("/api/weldments/analyze", json={"ir": ir, "reference_check": True}).json()
    stem = out["trim"]["Stem"]
    assert stem["centerline_length"] == pytest.approx(12.0) and stem["finished_length"] == pytest.approx(10.5)
    assert stem["ends"][0]["treatment"] == "butt" and stem["ends"][0]["trim"] == pytest.approx(1.5)
    assert out["reference"]["Stem"]["measured_finished"] == pytest.approx(10.5, abs=1e-6)               # the independent solid agrees with the formula
    assert out["cut_list"][1]["mass_each_kg"] is None                                                   # no density given: mass stays unknown
    withd = client.post("/api/weldments/analyze", json={"ir": ir, "density_kg_m3": 7850}).json()
    assert withd["cut_list"][1]["mass_each_kg"] > 0
    bad = client.post("/api/weldments/analyze", json={"ir": {"nope": 1}})
    assert bad.status_code == 422
    miss = client.post("/api/weldments/analyze", json={"ir": json.loads(wfx.missing_profile_ir().model_dump_json())}).json()
    assert miss["needs_input"] and "profile" in miss["needs_input"][0]["field_path"]


def test_assembly_routes_are_absent_when_the_flag_is_off(monkeypatch):
    monkeypatch.setenv("MCAGENT_ASSEMBLY", "0")
    app = FastAPI()
    assembly_api.install(app, appmod)
    paths = {getattr(r, "path", "") for r in app.router.routes}
    assert any(p.startswith("/api/weldments/profiles") for p in paths)
    assert not any(p.startswith("/api/assemblies") for p in paths)
