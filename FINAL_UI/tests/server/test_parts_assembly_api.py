"""Parts -> Assembly API (FINAL_UI/server/parts_assembly_api.py) through TestClient with the MOCK worker: no CAD, no API cost.

Uses a stub app module (PROJECT_DIR / DATA_DIR) and a temp store, so it never touches the real data folder or the real benchmark tree
(a synthetic benchmark tree with an Evaluator_Only folder and a symlink is built per test)."""
import json
import os
import sys
import tempfile
import time
import types
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

REPO = Path(__file__).resolve().parents[3] / "2D-3D-CAD-Test-Generation"
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
sys.path.insert(0, str(REPO))
pytest.importorskip("pipeline.parts_to_assembly.job")
import parts_assembly_api as pa  # noqa: E402

STEP = b"ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n"
PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


def bom_csv(n=4):
    return "id,file,description,quantity\n" + "".join(f"P{i + 1:03d},P{i + 1:03d}.step,Part {i + 1},1\n" for i in range(n))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    store = tmp_path / "store"
    bench = tmp_path / "Benchmarks"
    for lvl, n in ((3, 4), (4, 5)):
        base = bench / f"Level_{lvl}"
        (base / "Input_Parts").mkdir(parents=True)
        (base / "Assembly_Drawing").mkdir()
        (base / "BOM").mkdir()
        (base / "Evaluator_Only").mkdir()
        (base / "Evaluator_Only" / "secret_truth.txt").write_text("EVALUATOR SECRET", encoding="utf-8")
        for i in range(n):
            (base / "Input_Parts" / f"P{i + 1:03d}.step").write_bytes(STEP)
        (base / "Assembly_Drawing" / "Assembly.pdf").write_bytes(PDF)
        (base / "BOM" / "components.csv").write_text(bom_csv(n), encoding="utf-8")
    (bench / "Evaluator_Only").mkdir()
    (bench / "Evaluator_Only" / "BOM").mkdir()
    monkeypatch.setenv("MCAGENT_PARTS_ASSEMBLY_STORE", str(store))
    monkeypatch.setenv("MCAGENT_PARTS_ASSEMBLY_BENCH", str(bench))
    monkeypatch.setenv("MCAGENT_PARTS_ASSEMBLY", "1")
    pa._CACHE.clear()
    mod = types.SimpleNamespace(PROJECT_DIR=REPO, DATA_DIR=tmp_path / "data")
    app = FastAPI()
    pa.install(app, mod)
    client = TestClient(app)
    client.tmp, client.store, client.bench = tmp_path, store, bench
    yield client
    pa._CACHE.clear()


def files(n=4, step=STEP, names=None):
    out = [("parts", ((names[i] if names else f"P{i + 1:03d}.step"), step, "application/octet-stream")) for i in range(n)]
    out.append(("drawing", ("Assembly.pdf", PDF, "application/pdf")))
    out.append(("bom", ("components.csv", bom_csv(n).encode(), "text/csv")))
    return out


def post(c, fl=None, data=None, headers=None):
    d = {"level": "3", "worker": "mock", "exploded": "1", "recording": "0", "max_cost_usd": "5"}
    d.update(data or {})
    return c.post("/api/parts-assembly/jobs", files=fl if fl is not None else files(), data=d, headers=headers or {})


def wait(c, jid, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        j = c.get(f"/api/parts-assembly/jobs/{jid}").json()
        if j["state"] in pa.TERMINAL:
            return j
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def no_abs_paths(c, text):
    for p in (str(c.tmp), str(c.tmp).replace("\\", "/"), str(REPO), "\\\\"):
        assert p not in text, f"absolute path leaked: {p}"


def test_capability_labels_mock_and_lists_stages(env):
    c = env.get("/api/parts-assembly/capability").json()
    assert c["workers"]["mock"]["available"] is True and "never verified" in c["workers"]["mock"]["label"]
    assert [s["id"] for s in c["stages"]][0] == "validate" and len(c["stages"]) == 11
    assert c["limits"]["max_occurrences"] == 35 and c["limits"]["preferred_occurrences"] == 25
    assert "OBS Studio" in c["recording"]["note"]
    no_abs_paths(env, json.dumps(c))


def test_solidworks_worker_rejected_when_unavailable(env, monkeypatch):
    import importlib.util
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda n, *a, **k: None if n.endswith("parts_to_assembly.engine") else real(n, *a, **k))
    pa._CACHE.pop("sw", None)
    cap = env.get("/api/parts-assembly/capability").json()["workers"]["solidworks"]
    assert cap["available"] is False and cap["reason"]
    r = post(env, data={"worker": "solidworks"})
    assert r.status_code == 409 and "SolidWorks is not available" in r.json()["detail"]
    assert not (env.store / "jobs").exists() or not list((env.store / "jobs").iterdir())


def test_benchmarks_list_inputs_only_and_never_evaluator(env):
    r = env.get("/api/parts-assembly/benchmarks")
    assert r.status_code == 200
    b = {x["id"]: x for x in r.json()["benchmarks"]}
    assert set(b) == {"Level_3", "Level_4"}
    assert b["Level_3"]["part_count"] == 4 and b["Level_4"]["part_count"] == 5
    assert b["Level_3"]["drawing"] == "Assembly.pdf" and b["Level_3"]["bom"] == "components.csv"
    assert "not third-party CAD" in b["Level_3"]["label"]
    text = r.text
    assert "Evaluator" not in text and "secret" not in text.lower()
    no_abs_paths(env, text)
    assert env.get("/api/parts-assembly/benchmarks/Evaluator_Only/bom").status_code == 404
    assert env.get("/api/parts-assembly/benchmarks/..%2FLevel_3/bom").status_code == 404
    assert env.get("/api/parts-assembly/benchmarks/Level_3/bom").text.startswith("id,file")
    assert env.get("/api/parts-assembly/benchmarks/Level_3/drawing").content.startswith(b"%PDF")


def test_benchmark_symlink_is_skipped(env):
    link = env.bench / "Level_3" / "Input_Parts" / "P999.step"
    try:
        os.symlink(env.bench / "Level_3" / "Evaluator_Only" / "secret_truth.txt", link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted here")
    b = {x["id"]: x for x in env.get("/api/parts-assembly/benchmarks").json()["benchmarks"]}
    assert "P999.step" not in b["Level_3"]["parts"] and b["Level_3"]["part_count"] == 4


def test_benchmark_job_copies_only_input_folders(env):
    r = env.post("/api/parts-assembly/jobs", json={"benchmark": "Level_3", "worker": "mock"})
    assert r.status_code == 200, r.text
    j = wait(env, r.json()["job_id"])
    assert j["state"] == "VERIFIED" and j["mock"] is True and j["request"]["level"] == 3, json.dumps(j, default=str)[:1500]
    staged = [p.name for p in (env.store / "inputs").rglob("*") if p.is_file()]
    assert "secret_truth.txt" not in staged and "Assembly.pdf" in staged and "components.csv" in staged and staged.count("P001.step") == 1
    assert env.post("/api/parts-assembly/jobs", json={"benchmark": "Evaluator_Only"}).status_code == 404
    assert env.post("/api/parts-assembly/jobs", json={"benchmark": "../Level_3"}).status_code == 404
    assert env.post("/api/parts-assembly/jobs", json={"level": 3}).status_code == 400


def test_lifecycle_state_progress_events_and_no_paths(env):
    r = post(env)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mock"] is True and body["idempotent"] is False
    jid = body["job_id"]
    j = wait(env, jid)
    assert j["state"] == "VERIFIED" and j["mock"] is True and j["progress"] == 1.0 and j["result"]["state"] == "VERIFIED"
    assert j["inputs"]["drawing"] == "Assembly.pdf" and j["inputs"]["bom"] == "components.csv" and len(j["inputs"]["parts"]) == 4
    assert [s["id"] for s in j["stages"]][0] == "validate" and all(s["status"] in ("done", "skipped") for s in j["stages"])
    assert next(s for s in j["stages"] if s["id"] == "recording")["status"] == "skipped"
    for k in ("parts_dir", "drawing_pdf", "bom_csv"):
        assert k not in j["request"]
    no_abs_paths(env, json.dumps(j))
    ev = env.get(f"/api/parts-assembly/jobs/{jid}/events").json()
    seqs = [e["seq"] for e in ev["events"]]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs) and ev["last_seq"] == seqs[-1]
    half = seqs[len(seqs) // 2]
    later = env.get(f"/api/parts-assembly/jobs/{jid}/events", params={"since": half}).json()
    assert [e["seq"] for e in later["events"]] == [s for s in seqs if s > half]
    assert env.get(f"/api/parts-assembly/jobs/{jid}/events", params={"since": seqs[-1]}).json()["events"] == []
    lst = env.get("/api/parts-assembly/jobs").json()["jobs"]
    assert any(x["job_id"] == jid and x["state"] == "VERIFIED" for x in lst)
    no_abs_paths(env, json.dumps(lst))


def test_sse_stream_replays_and_ends(env):
    jid = post(env).json()["job_id"]
    wait(env, jid)
    with env.stream("GET", f"/api/parts-assembly/jobs/{jid}/stream") as r:
        body = "".join(r.iter_text())
    assert "id: 1\n" in body and "event: end" in body and "VERIFIED" in body
    with env.stream("GET", f"/api/parts-assembly/jobs/{jid}/stream", headers={"Last-Event-ID": "5"}) as r:
        body2 = "".join(r.iter_text())
    assert "id: 5\n" not in body2 and "id: 6\n" in body2


def test_options_are_validated(env):
    assert post(env, data={"level": "5"}).status_code == 400
    assert post(env, data={"level": "x"}).status_code == 400
    assert post(env, data={"max_cost_usd": "99"}).status_code == 400
    assert post(env, data={"max_cost_usd": "abc"}).status_code == 400
    assert post(env, data={"worker": "evil"}).status_code == 400
    assert post(env, data={"model": "bad model;rm"}).status_code == 400
    ok = post(env, data={"level": "4", "recording": "1", "exploded": "0", "model": "gpt-6.2-astra"})
    assert ok.status_code == 200
    j = wait(env, ok.json()["job_id"])
    assert j["request"]["level"] == 4 and j["request"]["recording"] is True and j["request"]["exploded"] is False
    assert next(s for s in j["stages"] if s["id"] == "explode")["status"] == "skipped"
    assert next(s for s in j["stages"] if s["id"] == "recording")["status"] == "done"


@pytest.mark.parametrize("bad", ["../evil.step", "..\\evil.step", "a/b.step", "C:evil.step", ".hidden.step", "x\x01y.step", "evil..step", "a;b.step"])
def test_upload_rejects_unsafe_names(env, bad):
    fl = files()
    fl[0] = ("parts", (bad, STEP, "application/octet-stream"))
    r = post(env, fl)
    assert r.status_code == 400, (bad, r.status_code, r.text)
    assert not any(env.store.rglob("evil*"))
    assert not (env.store / "inputs").exists() or not any(p.is_file() for p in (env.store / "inputs").rglob("*"))


def test_upload_rejects_extensions_signatures_duplicates_and_missing(env):
    fl = files()
    fl[0] = ("parts", ("evil.exe", STEP, "application/octet-stream"))
    assert post(env, fl).status_code == 400
    fl = files()
    fl[4] = ("drawing", ("Assembly.txt", PDF, "text/plain"))
    assert post(env, fl).status_code == 400
    fl = files()
    fl[5] = ("bom", ("components.xlsx", b"x", "application/octet-stream"))
    assert post(env, fl).status_code == 400
    fl = files()
    fl[4] = ("drawing", ("Assembly.pdf", b"not a pdf at all", "application/pdf"))
    r = post(env, fl)
    assert r.status_code == 400 and "not a PDF" in r.json()["detail"]
    r = post(env, files(step=b"just text"))
    assert r.status_code == 400 and "STEP" in r.json()["detail"]
    r = post(env, files(names=["A.step", "a.STEP", "C.step", "D.step"]))
    assert r.status_code == 400 and "duplicate" in r.json()["detail"]
    assert post(env, files()[:-1]).status_code == 400                    # no BOM
    assert post(env, [("drawing", ("Assembly.pdf", PDF, "application/pdf")), ("bom", ("c.csv", b"id,file,description,quantity\n", "text/csv"))]).status_code == 400   # no parts
    fl = files()
    fl[5] = ("bom", ("components.csv", b"\xff\xfe\x00bad", "text/csv"))
    assert post(env, fl).status_code == 400
    assert post(env, [("parts", ("a.step", b"", "application/octet-stream"))] + files()[4:]).status_code == 400   # empty file
    assert env.post("/api/parts-assembly/jobs", content=b"x", headers={"content-type": "text/plain"}).status_code == 415


def test_upload_size_limits(env, monkeypatch):
    monkeypatch.setattr(pa, "MAX_BOM_BYTES", 20)
    assert post(env).status_code == 413
    monkeypatch.setattr(pa, "MAX_BOM_BYTES", 1 << 20)
    monkeypatch.setattr(pa, "MAX_PART_BYTES", 30)
    assert post(env).status_code == 413
    monkeypatch.setattr(pa, "MAX_PART_BYTES", 1 << 20)
    monkeypatch.setattr(pa, "MAX_TOTAL_BYTES", 150)
    assert post(env).status_code == 413
    monkeypatch.setattr(pa, "MAX_TOTAL_BYTES", 1 << 30)
    monkeypatch.setattr(pa, "MAX_PARTS", 3)
    assert post(env).status_code == 400
    inputs = env.store / "inputs"
    assert not inputs.exists() or not any(p.is_file() for p in inputs.rglob("*"))      # a rejected upload leaves nothing behind


def test_idempotent_creation(env):
    first = post(env, headers={"Idempotency-Key": "same-key-1"}).json()
    second = post(env, headers={"Idempotency-Key": "same-key-1"}).json()
    if second["idempotent"]:
        assert second["job_id"] == first["job_id"]
    wait(env, first["job_id"])
    assert post(env, headers={"Idempotency-Key": "bad key!"}).status_code == 400
    # identical content while a job is active: same job (key derived from content + options)
    a = post(env, files(5)).json()
    b = post(env, files(5)).json()
    assert b["idempotent"] is True and b["job_id"] == a["job_id"]
    wait(env, a["job_id"])
    c = post(env, files(5)).json()                                           # the first is terminal: a new job is allowed
    assert c["job_id"] != a["job_id"]
    wait(env, c["job_id"])


def test_one_cad_job_at_a_time_second_is_queued(env):
    a = post(env, files(4)).json()["job_id"]
    b = post(env, files(5)).json()["job_id"]
    jb = env.get(f"/api/parts-assembly/jobs/{b}").json()
    assert jb["state"] in ("QUEUED", "RUNNING") and jb["active"] is True
    if jb["state"] == "QUEUED":
        assert "queue" in jb and isinstance(jb["queue"]["ahead"], int)
    assert wait(env, a)["state"] == "VERIFIED" and wait(env, b)["state"] == "VERIFIED"


def test_cancel_and_retry(env):
    jid = post(env).json()["job_id"]
    c = env.post(f"/api/parts-assembly/jobs/{jid}/cancel").json()
    assert c["cancel_requested"] is True
    j = wait(env, jid)
    assert j["state"] == "CANCELLED"
    assert env.post(f"/api/parts-assembly/jobs/{jid}/cancel").json()["cancel_requested"] is False       # already terminal
    r = env.post(f"/api/parts-assembly/jobs/{jid}/retry")
    assert r.status_code == 200 and r.json()["retry_of"] == jid and r.json()["job_id"] != jid
    assert wait(env, r.json()["job_id"])["state"] == "VERIFIED"
    assert env.post(f"/api/parts-assembly/jobs/{r.json()['job_id']}/retry").status_code == 409          # a verified job is not retried
    assert env.post("/api/parts-assembly/jobs/nope/cancel").status_code == 404


def test_unknown_and_malformed_job_ids(env):
    for jid in ("nope", "..", "a b", "x" * 80, "20990101-000000-abcdef"):
        assert env.get(f"/api/parts-assembly/jobs/{jid}").status_code == 404
        assert env.get(f"/api/parts-assembly/jobs/{jid}/artifacts").status_code == 404


def test_artifacts_manifest_download_and_media_types(env):
    jid = post(env).json()["job_id"]
    wait(env, jid)
    m = env.get(f"/api/parts-assembly/jobs/{jid}/artifacts").json()["artifacts"]
    by = {a["id"]: a for a in m}
    assert {"transforms.json", "assembled.stl", "exploded.stl", "assembly.step", "Assembly.SLDASM", "PackAndGo.zip", "QA/final_report.md"} <= set(by)
    assert len([a for a in m if a["type"] == "mesh"]) == 6
    assert all(a["available"] and a["sha256"] and a["size"] for a in m) and "path" not in m[0]
    no_abs_paths(env, json.dumps(m))
    want = {"assembled.stl": "model/stl", "assembly.step": "application/step", "PackAndGo.zip": "application/zip", "transforms.json": "application/json",
            "QA/final_report.md": "text/markdown", "Assembly.SLDASM": "application/octet-stream"}
    for aid, mt in want.items():
        r = env.get(by[aid]["url"])
        assert r.status_code == 200 and r.headers["content-type"].startswith(mt), (aid, r.headers["content-type"])
        assert r.headers["x-content-type-options"] == "nosniff" and "attachment" in r.headers["content-disposition"]
    tf = env.get(by["transforms.json"]["url"]).json()
    assert tf["units"] == "mm" and len(tf["occurrences"]) == 6 and len(tf["occurrences"][0]["assembled"]) == 16
    mesh = env.get(f"/api/parts-assembly/jobs/{jid}/artifacts/{tf['occurrences'][0]['mesh']}")
    assert mesh.status_code == 200 and mesh.headers["content-type"].startswith("model/stl")
    assert "inline" in env.get(by["transforms.json"]["url"] + "?inline=1").headers["content-disposition"]


def test_artifact_allowlist_blocks_traversal_and_unregistered(env):
    jid = post(env).json()["job_id"]
    wait(env, jid)
    base = f"/api/parts-assembly/jobs/{jid}/artifacts/"
    secret = env.store / "jobs" / "secret.txt"
    secret.write_text("TOP SECRET", encoding="utf-8")
    for bad in ("job.json", "events.jsonl", "result.json", "artifacts.json", "meshes", "meshes/../job.json", "..%2Fsecret.txt", "%2e%2e/secret.txt", "..%5Cjob.json", "../secret.txt",
                "/etc/passwd", "C:/Windows/win.ini", "meshes/NOPE.stl", "", "%00"):
        r = env.get(base + bad)
        assert r.status_code in (404, 405) and "TOP SECRET" not in r.text, (bad, r.status_code)
    other = post(env, files(5)).json()["job_id"]
    wait(env, other)
    assert env.get(f"/api/parts-assembly/jobs/{other}/artifacts/meshes/P001-1.stl").status_code == 200
    # an artifact path that is registered but escapes the job folder is refused even if the manifest is tampered with
    man = env.store / "jobs" / jid / "artifacts.json"
    doc = json.loads(man.read_text(encoding="utf-8"))
    doc["artifacts"].append({"id": "evil", "type": "log", "label": "x", "path": "../secret.txt", "sha256": "0", "size": 1, "verified": False})
    man.write_text(json.dumps(doc), encoding="utf-8")
    assert env.get(base + "evil").status_code == 404
    rows = env.get(f"/api/parts-assembly/jobs/{jid}/artifacts").json()["artifacts"]
    assert next(a for a in rows if a["id"] == "evil")["available"] is False


def test_http_range_for_video(env):
    jid = post(env).json()["job_id"]
    wait(env, jid)
    d = env.store / "jobs" / jid
    (d / "Recordings").mkdir()
    (d / "Recordings" / "assembly.mp4").write_bytes(bytes(range(256)) * 8)
    doc = json.loads((d / "artifacts.json").read_text(encoding="utf-8"))
    doc["artifacts"].append({"id": "Recordings/assembly.mp4", "type": "recording_mp4", "label": "mp4", "path": "Recordings/assembly.mp4", "sha256": "0", "size": 2048, "verified": False})
    (d / "artifacts.json").write_text(json.dumps(doc), encoding="utf-8")
    url = f"/api/parts-assembly/jobs/{jid}/artifacts/Recordings/assembly.mp4"
    full = env.get(url + "?inline=1")
    assert full.status_code == 200 and full.headers["content-type"] == "video/mp4" and full.headers.get("accept-ranges") == "bytes" and "inline" in full.headers["content-disposition"]
    part = env.get(url, headers={"Range": "bytes=10-19"})
    assert part.status_code == 206 and part.content == bytes(range(10, 20)) and part.headers["content-range"] == "bytes 10-19/2048"
    tail = env.get(url, headers={"Range": "bytes=2040-"})
    assert tail.status_code == 206 and len(tail.content) == 8
    assert env.get(url, headers={"Range": "bytes=5000-6000"}).status_code == 416


def test_clean_redacts_secrets_and_paths():
    s = pa.clean("key sk-abcdef1234567890 and OPENAI_API_KEY=abc123 at C:\\Users\\bob\\x\\file.step and /home/bob/x.stl, Bearer abcdefgh12345678")
    assert "sk-abcdef" not in s and "abc123" not in s and "bob" not in s and "abcdefgh12345678" not in s
    assert pa.clean({"a": ["token: xyz", 3]}) == {"a": ["[redacted]", 3]}
    assert pa.clean("/api/parts-assembly/jobs/x") == "/api/parts-assembly/jobs/x"


def test_event_messages_are_redacted(env):
    jid = post(env).json()["job_id"]
    wait(env, jid)
    from pipeline.parts_to_assembly import contract as C
    C.EventLog(env.store / "jobs" / jid).emit("export", "running", "using api_key=sk-LIVEKEY123456789 from C:\\Users\\me\\.env")
    txt = env.get(f"/api/parts-assembly/jobs/{jid}/events").text + env.get(f"/api/parts-assembly/jobs/{jid}").text
    assert "LIVEKEY" not in txt and "C:\\\\Users" not in txt and "[redacted]" in txt


def test_flag_off_removes_routes(env, monkeypatch):
    monkeypatch.setenv("MCAGENT_PARTS_ASSEMBLY", "0")
    app = FastAPI()
    pa.install(app, types.SimpleNamespace(PROJECT_DIR=REPO, DATA_DIR=env.tmp / "data"))
    assert TestClient(app).get("/api/parts-assembly/capability").status_code == 404
