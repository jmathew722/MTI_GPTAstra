"""Weldments API (docs/weldments/API.md) through TestClient with the MOCK worker (no SolidWorks, no API cost)."""
import io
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
os.environ["MCAGENT_DATA"] = tempfile.mkdtemp(prefix="mcagent_weld_")
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
import app as appmod  # noqa: E402
from pipeline.weldments import fixtures  # noqa: E402

client = TestClient(appmod.app)
TERMINAL = ("completed", "completed_with_warnings", "failed", "cancelled", "needs_input")


def wait(run_id, revision=None, states=TERMINAL, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        r = client.get(f"/api/weldments/runs/{run_id}", params={"revision": revision} if revision else None)
        assert r.status_code == 200, r.text
        if r.json()["state"] in states and r.json()["sealed"] or r.json()["state"] == "needs_input":
            return r.json()
        time.sleep(0.2)
    raise AssertionError("run did not finish")


def start(ir=None, worker="mock"):
    body = {"worker": worker, "ir": json.loads((ir or fixtures.frame_ir()).model_dump_json())}
    r = client.post("/api/weldments/runs", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_capability_reports_mock_and_the_flag():
    c = client.get("/api/weldments/capability").json()
    assert c["mock"] is True and c["flag"] is True and "solidworks" in c and "profile_library" in c


def test_create_run_status_events_and_listing():
    run = start()
    assert run["state"] == "queued" and run["revision"] == 1
    snap = wait(run["run_id"])
    assert snap["state"] == "completed_with_warnings" and snap["worker"]["kind"] == "mock"
    assert len(snap["members"]) == 5 and snap["validation"]["score"] is None and snap["validation"]["provisional"]
    assert snap["progress"] == 1.0 and snap["sequence"] > 5
    rows = client.get("/api/weldments/runs").json()
    assert any(r["run_id"] == run["run_id"] and r["worker"] == "mock" and r["member_count"] == 5 for r in rows)
    ev = client.get(f"/api/weldments/runs/{run['run_id']}/events", params={"since": 0})
    assert ev.status_code == 200 and "text/event-stream" in ev.headers["content-type"]
    seqs = [int(l[4:]) for l in ev.text.splitlines() if l.startswith("id: ")]
    assert seqs == sorted(seqs) and seqs[0] == 1
    later = client.get(f"/api/weldments/runs/{run['run_id']}/events", params={"since": seqs[-2]})
    assert [int(l[4:]) for l in later.text.splitlines() if l.startswith("id: ")] == [seqs[-1]]


def test_final_model_404_with_reason_for_mock_but_member_previews_and_artifacts_serve():
    run = start()
    snap = wait(run["run_id"])
    r = client.get(f"/api/weldments/runs/{run['run_id']}/model.stl")
    assert r.status_code == 404 and "mock" in r.json()["detail"]
    pv = client.get(f"/api/weldments/runs/{run['run_id']}/model.stl", params={"preview": 1})
    assert pv.status_code == 200 and pv.headers["x-stl-final"] == "false" and len(pv.content) > 84
    m = client.get(f"/api/weldments/runs/{run['run_id']}/members/Rail-1.stl")
    assert m.status_code == 200 and len(m.content) > 84
    assert client.get(f"/api/weldments/runs/{run['run_id']}/members/Nope.stl").status_code == 404
    csv = next(a for a in snap["artifacts"] if a["kind"] == "cut_list_csv")
    r = client.get(csv["url"])
    assert r.status_code == 200 and r.text.splitlines()[0].startswith("item,") and r.headers["x-artifact-sha256"] == csv["sha256"]
    assert not any(a["final"] for a in snap["artifacts"])


def test_artifact_download_only_for_registered_ids_and_no_traversal():
    run = start()
    wait(run["run_id"])
    base = f"/api/weldments/runs/{run['run_id']}/artifacts"
    assert client.get(f"{base}/manifest.json").status_code == 404          # a real file, not a registered artifact
    assert client.get(f"{base}/..%2F..%2Fmanifest.json").status_code == 404
    assert client.get(f"{base}/ir").status_code == 200


def test_unknown_run_and_bad_run_id_are_404_not_a_part_run_fallback():
    assert client.get("/api/weldments/runs/w-deadbeef-001").status_code == 404
    assert client.get("/api/weldments/runs/..%2F..%2Fx").status_code == 404
    assert client.get("/api/weldments/runs/not-a-run").status_code == 404


def test_missing_specs_pause_and_correction_resolves_them_as_a_new_revision():
    run = start(fixtures.incomplete_ir())
    snap = wait(run["run_id"])
    assert snap["state"] == "needs_input" and {n["field_path"] for n in snap["needs_input"]} >= {"units", "members[A].profile"}
    assert client.get(f"/api/weldments/runs/{run['run_id']}/model.stl").status_code == 404
    patches = [{"path": "units", "old": None, "new": "inch"},
               {"path": "members[A].profile", "old": None, "new": {"standard": "ansi inch", "shape": "square tube", "size": "3 x 3 x 0.25"}},
               {"path": "instances[A-1].end", "old": None, "new": [10.0, 0.0, 0.0]}]
    r = client.post(f"/api/weldments/runs/{run['run_id']}/corrections", json={"base_revision": 1, "patches": patches})
    assert r.status_code == 200 and r.json()["revision"] == 2 and r.json()["full_rebuild"]
    snap2 = wait(run["run_id"], 2)
    assert snap2["state"] == "completed_with_warnings" and snap2["latest_revision"] == 2
    assert client.get(f"/api/weldments/runs/{run['run_id']}", params={"revision": 1}).json()["state"] == "needs_input"


def test_stale_correction_is_409_and_invalid_patch_is_422():
    run = start()
    wait(run["run_id"])
    ok = client.post(f"/api/weldments/runs/{run['run_id']}/corrections",
                     json={"base_revision": 1, "patches": [{"path": "joints[J1].type", "old": "butt", "new": "miter"}]})
    assert ok.status_code == 200
    stale = client.post(f"/api/weldments/runs/{run['run_id']}/corrections",
                        json={"base_revision": 1, "patches": [{"path": "joints[J2].type", "old": "butt", "new": "miter"}]})
    assert stale.status_code == 409 and stale.json()["latest_revision"] == 2
    wait(run["run_id"], 2)
    bad = client.post(f"/api/weldments/runs/{run['run_id']}/corrections",
                      json={"base_revision": 2, "patches": [{"path": "joints[J2].type", "old": "WRONG", "new": "miter"}]})
    assert bad.status_code == 422


def test_cancel_a_finished_run_is_harmless_and_retry_needs_a_failed_run():
    run = start()
    wait(run["run_id"])
    assert client.post(f"/api/weldments/runs/{run['run_id']}/cancel").json()["state"] == "completed_with_warnings"
    assert client.post(f"/api/weldments/runs/{run['run_id']}/retry").status_code == 409


def test_failed_run_can_be_retried_into_a_new_revision():
    run = start(fixtures.wrong_count_ir())
    snap = wait(run["run_id"])
    assert snap["state"] == "failed" and snap["error"]["stage"] == "verify"
    r = client.post(f"/api/weldments/runs/{run['run_id']}/retry")
    assert r.status_code == 200 and r.json()["revision"] == 2
    assert wait(run["run_id"], 2)["state"] == "failed"                  # same input, same verdict; history kept
    assert client.get(f"/api/weldments/runs/{run['run_id']}", params={"revision": 1}).json()["state"] == "failed"


def test_requesting_solidworks_when_it_is_unavailable_is_409(monkeypatch):
    from pipeline.weldments import worker_solidworks as ws
    monkeypatch.setattr(ws.SolidWorksWorker, "available", lambda self: (False, "SolidWorks is not running"))
    r = client.post("/api/weldments/runs", json={"worker": "solidworks", "ir": json.loads(fixtures.frame_ir().model_dump_json())})
    assert r.status_code == 409 and "not available" in r.json()["detail"]


def test_run_needs_a_source_or_a_plan_and_rejects_an_invalid_plan():
    assert client.post("/api/weldments/runs", json={"worker": "mock"}).status_code == 400
    assert client.post("/api/weldments/runs", json={"worker": "mock", "ir": {"schema_version": 99}}).status_code == 422
    assert client.post("/api/weldments/runs", json={"session": "s1", "part": "ghost", "worker": "mock"}).status_code == 400


def test_page_render_for_an_uploaded_pdf_and_no_page_for_a_plan_only_run():
    fitz = pytest.importorskip("fitz")
    doc = fitz.open()
    doc.new_page(width=300, height=200).insert_text((20, 40), "WELD FRAME")
    doc.new_page(width=300, height=200)
    sid = "wtest" + "1" * 7
    odir = appmod._session_dir(sid) / appmod.ORIGINALS_DIRNAME
    odir.mkdir(parents=True, exist_ok=True)
    (odir / "Frame1.pdf").write_bytes(doc.tobytes())
    r = client.post("/api/weldments/runs", json={"session": sid, "part": "Frame1", "worker": "mock",
                                                  "ir": json.loads(fixtures.frame_ir().model_dump_json())})
    assert r.status_code == 200
    run = r.json()["run_id"]
    wait(run)
    snap = client.get(f"/api/weldments/runs/{run}").json()
    assert snap["pages"] == 2 and snap["source_name"] == "Frame1.pdf"
    png = client.get(f"/api/weldments/runs/{run}/source/page/2.png")
    assert png.status_code == 200 and png.content[:4] == b"\x89PNG"
    assert client.get(f"/api/weldments/runs/{run}/source/page/3.png").status_code == 404
    plan_only = start()
    wait(plan_only["run_id"])
    assert client.get(f"/api/weldments/runs/{plan_only['run_id']}/source/page/1.png").status_code == 404


def test_part_runs_are_untouched_and_weldment_runs_do_not_appear_in_the_part_run_history():
    start()
    hist = client.get("/api/run-history")
    assert hist.status_code == 200
    assert "w-" not in json.dumps(hist.json())


def test_flag_off_adds_no_routes(monkeypatch):
    import weldments_api as wa
    from fastapi import FastAPI
    monkeypatch.setenv("MCAGENT_WELDMENTS", "0")
    probe = FastAPI()
    wa.install(probe, appmod)
    assert not [r for r in probe.routes if "weldments" in getattr(r, "path", "")]
    monkeypatch.setenv("MCAGENT_WELDMENTS", "1")
    probe2 = FastAPI()
    wa.install(probe2, appmod)
    assert [r for r in probe2.routes if "weldments" in getattr(r, "path", "")]


def test_capability_reports_the_output_location():
    c = client.get("/api/weldments/capability").json()
    assert c["store_root"] and Path(c["store_root"]).is_dir()


def test_a_weldment_drawing_never_appears_in_the_2d_to_3d_part_list():
    """QA 2026-12-02: a drawing imported on the Weldments page is tagged purpose=weldment and is listed only for that workflow."""
    sid = client.post("/api/session").json()["session"]
    ok = client.post("/api/parts", data={"session": sid, "part": "weld_frame", "purpose": "weldment"}, files={"original": ("weld_frame.pdf", b"%PDF-1.4 x", "application/pdf")})
    assert ok.status_code == 200, ok.text
    ok2 = client.post("/api/parts", data={"session": sid, "part": "plain_part"}, files={"original": ("plain_part.pdf", b"%PDF-1.4 y", "application/pdf")})
    assert ok2.status_code == 200, ok2.text
    names = lambda purpose=None: [p["name"] for p in client.get("/api/parts", params={"session": sid, **({"purpose": purpose} if purpose else {})}).json()["parts"]]
    assert names() == ["plain_part"]                         # the 2D to 3D list
    assert names("weldment") == ["weld_frame"]               # the Weldments list
    assert sorted(names("all")) == ["plain_part", "weld_frame"]
    assert [p["purpose"] for p in client.get("/api/parts", params={"session": sid, "purpose": "all"}).json()["parts"]] == ["part", "weldment"]
    # re-importing the same name as a normal part moves it back
    client.post("/api/parts", data={"session": sid, "part": "weld_frame"}, files={"original": ("weld_frame.pdf", b"%PDF-1.4 x", "application/pdf")})
    assert names("weldment") == [] and sorted(names()) == ["plain_part", "weld_frame"]


def test_a_plan_file_source_has_no_drawing_pages():
    from pipeline.weldments.extract import pdf_pages
    d = Path(tempfile.mkdtemp())
    (d / "plan.json").write_text("{}", encoding="utf-8")
    (d / "scan.png").write_bytes(b"\x89PNG")
    assert pdf_pages(d / "plan.json") == 0 and pdf_pages(d / "scan.png") == 1
