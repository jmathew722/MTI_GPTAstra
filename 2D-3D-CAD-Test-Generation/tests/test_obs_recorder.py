"""OBS recording: the websocket client, config files, the recorder (with a fake OBS), engine choice and the 3D->2D hook. No OBS, SolidWorks or network."""
from __future__ import annotations

import base64
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from pipeline import obs_recorder as obs


# ----------------------------------------------------------------------------------------------- helpers

def _ffmpeg():
    return obs.ffmpeg_exe()


def make_mkv(path: Path, seconds: float = 2.0, size: str = "320x240") -> Path:
    exe = _ffmpeg()
    if not exe:
        pytest.skip("ffmpeg (imageio-ffmpeg) is not installed")
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([exe, "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size={size}:rate=30", "-pix_fmt", "yuv420p", str(path)],
                   check=True, timeout=120)
    return path


class FakeObs:
    """The part of obs-websocket the recorder uses. ``stop_path`` is what StopRecord answers."""

    def __init__(self, stop_path: Path | None = None, size=(1904, 1020), fail_on: str = ""):
        self.calls: list[tuple[str, dict]] = []
        self.stop_path, self.size, self.fail_on = stop_path, size, fail_on
        self.closed = False
        self.inputs = set()

    def connect(self):
        return {"obsWebSocketVersion": "5.5.0"}

    def request(self, rtype, data=None, timeout=None):
        self.calls.append((rtype, dict(data or {})))
        if rtype == self.fail_on:
            raise obs.ObsError(f"{rtype}: refused", "OBS_START_FAILED")
        if rtype == "GetSceneList":
            return {"scenes": [{"sceneName": obs.SCENE}]}
        if rtype == "GetSceneItemList":
            return {"sceneItems": []}
        if rtype == "GetInputSettings":
            if obs.INPUT_NAME in self.inputs:
                return {}
            raise obs.ObsError("not found")
        if rtype == "CreateInput":
            self.inputs.add(obs.INPUT_NAME)
            return {"sceneItemId": 7}
        if rtype == "GetSceneItemTransform":
            return {"sceneItemTransform": {"sourceWidth": self.size[0], "sourceHeight": self.size[1]}}
        if rtype == "GetVersion":
            return {"obsVersion": "33.0.1"}
        if rtype == "StopRecord":
            return {"outputPath": str(self.stop_path) if self.stop_path else ""}
        if rtype == "GetRecordStatus":
            return {"outputActive": False}
        return {}

    def close(self):
        self.closed = True


# ----------------------------------------------------------------------------------------------- protocol + config

def test_authentication_follows_the_obs_websocket_v5_formula(monkeypatch):
    sent = []

    class Ws:
        def __init__(self): self.q = [json.dumps({"op": 0, "d": {"obsWebSocketVersion": "5.5.0", "rpcVersion": 1, "authentication": {"challenge": "CHAL", "salt": "SALT"}}}),
                                      json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}})]
        def recv(self, timeout=None): return self.q.pop(0)
        def send(self, m): sent.append(json.loads(m))
        def close(self): pass

    import websockets.sync.client as wsc
    monkeypatch.setattr(wsc, "connect", lambda *a, **k: Ws())
    c = obs.ObsClient(4455, "pw")
    c.connect()
    secret = base64.b64encode(hashlib.sha256(b"pwSALT").digest()).decode()
    want = base64.b64encode(hashlib.sha256((secret + "CHAL").encode()).digest()).decode()
    ident = sent[0]
    assert ident["op"] == 1 and ident["d"]["authentication"] == want and ident["d"]["eventSubscriptions"] == 0


def test_window_string_escapes_colons_and_hashes():
    assert obs._obs_escape("A:b#c") == "A#3Ab#23c"


def test_local_config_is_generated_once_and_reused(tmp_path, monkeypatch):
    monkeypatch.setattr(obs, "LOCAL_CONFIG", tmp_path / "obs" / "obs_local.json")
    assert obs.load_local_config() == {}
    a = obs.load_local_config(create=True)
    assert a["port"] == obs.DEFAULT_PORT and len(a["password"]) >= 16
    assert obs.load_local_config(create=True) == a                      # not regenerated: the running OBS keeps working


def test_local_config_file_is_gitignored():
    root = Path(__file__).resolve().parents[2]
    text = (root / ".gitignore").read_text(encoding="utf-8")
    assert "config/obs/obs_local.json" in text


def test_portable_config_seeds_user_ini_profile_scene_and_websocket(tmp_path):
    inst = tmp_path / "obs"
    cfg = {"port": 4477, "password": "pw-test-1234567890"}
    root = obs.prepare_portable_config(inst, cfg)
    assert "FirstRun=true" in (root / "user.ini").read_text(encoding="utf-8")            # no auto-configuration wizard (a modal that blocks recording)
    assert (root / "basic" / "profiles" / obs.PROFILE / "basic.ini").is_file()
    assert (root / "basic" / "scenes" / f"{obs.SCENE}.json").is_file()
    ws = json.loads((root / "plugin_config" / "obs-websocket" / "config.json").read_text(encoding="utf-8"))
    assert ws["server_port"] == 4477 and ws["server_password"] == cfg["password"] and ws["auth_required"] is True
    # idempotent, and a changed password is written through (the config file is ours)
    obs.prepare_portable_config(inst, {"port": 4477, "password": "other-password-123456"})
    ws2 = json.loads((root / "plugin_config" / "obs-websocket" / "config.json").read_text(encoding="utf-8"))
    assert ws2["server_password"] == "other-password-123456"


def test_find_install_honours_the_env_override(tmp_path, monkeypatch):
    exe = tmp_path / "obs" / "bin" / "64bit" / "obs64.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setenv(obs.OBS_DIR_ENV, str(tmp_path / "obs"))
    assert obs.find_install() == tmp_path / "obs"


# ----------------------------------------------------------------------------------------------- the recorder

def test_recorder_publishes_a_verified_mp4_and_a_manifest(tmp_path):
    mkv = make_mkv(tmp_path / "raw" / "obs_out.mkv", seconds=2.0)
    fake = FakeObs(stop_path=mkv)
    out = tmp_path / "part"
    rec = obs.ObsRecorder(out, part="P1", run_id="run-1", client_factory=lambda: fake, final_hold_s=0.0)
    assert rec.start() is True
    rec.after_feature("F1", "boss", "ok")
    m = rec.finish_build()
    assert m["status"] == "ready" and m["engine"] == "obs" and m["backend"] == "obs-wgc"
    assert m["video"] == "solidworks_recording.mp4" and (out / "solidworks_recording.mp4").is_file()
    assert m["width"] == 320 and m["height"] == 240 and 55 <= m["frames"] <= 65 and abs(m["duration_s"] - 2.0) < 0.2
    assert m["verified"] is True and m["probe"]["black_fraction"] == 0.0
    assert m["obs_version"] == "33.0.1" and m["sha256"]
    assert m["chapters"][0]["id"] == "F1"
    assert fake.closed is True
    kinds = [c[0] for c in fake.calls]
    assert kinds.index("StartRecord") < kinds.index("StopRecord")
    assert "SetRecordDirectory" in kinds and "SetVideoSettings" in kinds


def test_the_scene_is_set_up_from_the_windows_native_size_and_scales_inner(tmp_path):
    fake = FakeObs(stop_path=None, size=(1904, 1020))
    rec = obs.ObsRecorder(tmp_path / "p", part="P", run_id="r", client_factory=lambda: fake)
    rec.start()
    vs = [d for t, d in fake.calls if t == "SetVideoSettings"][0]
    assert (vs["baseWidth"], vs["baseHeight"]) == (1904, 1020) and vs["fpsNumerator"] == obs.FPS
    tr = [d for t, d in fake.calls if t == "SetSceneItemTransform"][0]["sceneItemTransform"]
    assert tr["boundsType"] == "OBS_BOUNDS_SCALE_INNER"                  # never cropped, only letterboxed
    ci = [d for t, d in fake.calls if t == "CreateInput"][0]
    assert ci["inputKind"] == "window_capture" and ci["inputSettings"]["method"] == 2 and ci["inputSettings"]["cursor"] is False
    rec.stop()


def test_a_second_run_reuses_the_source_instead_of_recreating_it(tmp_path):
    fake = FakeObs(stop_path=None)
    fake.inputs.add(obs.INPUT_NAME)
    fake_calls_before = len(fake.calls)
    rec = obs.ObsRecorder(tmp_path / "p", part="P", run_id="r", client_factory=lambda: fake)
    rec.start()
    kinds = [c[0] for c in fake.calls[fake_calls_before:]]
    assert "CreateInput" not in kinds and "SetInputSettings" in kinds     # re-creating raced with OBS releasing the old source ('already exists')
    rec.stop()


def test_a_huge_window_is_scaled_to_the_maximum_edge_with_even_sizes(tmp_path):
    fake = FakeObs(size=(5121, 2881))
    rec = obs.ObsRecorder(tmp_path / "p", part="P", run_id="r", client_factory=lambda: fake)
    rec.start()
    vs = [d for t, d in fake.calls if t == "SetVideoSettings"][0]
    assert max(vs["baseWidth"], vs["baseHeight"]) <= obs.MAX_EDGE and vs["baseWidth"] % 2 == 0 and vs["baseHeight"] % 2 == 0
    rec.stop()


def test_start_failure_is_reported_in_the_manifest_and_never_raises(tmp_path):
    fake = FakeObs(fail_on="StartRecord")
    out = tmp_path / "p"
    rec = obs.ObsRecorder(out, part="P", run_id="r", client_factory=lambda: fake)
    assert rec.start() is False
    m = rec.stop()                                                        # must not raise, must not touch OBS again
    assert m["status"] == "failed" and m["code"] == "OBS_START_FAILED" and not (out / "solidworks_recording.mp4").exists()


def test_missing_output_file_is_obs_no_frames(tmp_path):
    fake = FakeObs(stop_path=tmp_path / "does-not-exist.mkv")
    rec = obs.ObsRecorder(tmp_path / "p", part="P", run_id="r", client_factory=lambda: fake)
    rec.start()
    m = rec.stop()
    assert m["status"] == "failed" and m["code"] == "OBS_NO_FRAMES"


def test_a_recording_much_shorter_than_the_run_is_partial_not_ready(tmp_path, monkeypatch):
    mkv = make_mkv(tmp_path / "raw.mkv", seconds=1.0)
    fake = FakeObs(stop_path=mkv)
    rec = obs.ObsRecorder(tmp_path / "p", part="P", run_id="r", client_factory=lambda: fake, final_hold_s=0.0)
    rec.start()
    rec._t0 -= 30.0                                                       # the run lasted 30 s, the file holds 1 s
    m = rec.stop()
    assert m["status"] == "partial" and m["code"] == "OBS_TOO_SHORT" and m["verified"] is False


def test_probe_flags_black_video(tmp_path):
    exe = _ffmpeg()
    if not exe:
        pytest.skip("ffmpeg missing")
    black = tmp_path / "black.mp4"
    subprocess.run([exe, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=320x240:d=2:r=30", "-pix_fmt", "yuv420p", str(black)], check=True, timeout=60)
    r = obs.probe_video(black, expected_s=2.0)
    assert r["black_fraction"] == 1.0


def test_stop_is_idempotent_and_close_always_happens(tmp_path):
    fake = FakeObs(stop_path=None)
    rec = obs.ObsRecorder(tmp_path / "p", part="P", run_id="r", client_factory=lambda: fake)
    rec.start()
    rec.stop()
    n = len(fake.calls)
    rec.stop()
    assert len(fake.calls) == n and fake.closed


def test_wait_file_final_waits_for_a_growing_file(tmp_path):
    p = tmp_path / "f.mkv"
    p.write_bytes(b"x")
    assert obs.wait_file_final(p, timeout=5, quiet_s=0.5) is True
    assert obs.wait_file_final(tmp_path / "missing.mkv", timeout=0.6, quiet_s=0.3) is False


def test_remux_drops_audio_and_keeps_every_video_frame(tmp_path):
    exe = _ffmpeg()
    if not exe:
        pytest.skip("ffmpeg missing")
    src = tmp_path / "av.mkv"
    subprocess.run([exe, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=30", "-f", "lavfi", "-i", "sine=duration=3", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(src)], check=True, timeout=120)
    dst = tmp_path / "v.mp4"
    ok, why = obs.remux_mp4(src, dst)
    assert ok, why
    r = obs.probe_video(dst)
    assert 85 <= r["frames"] <= 95 and abs(r["duration_s"] - 3.0) < 0.2
    info = subprocess.run([exe, "-i", str(dst)], capture_output=True, text=True).stderr
    assert "Audio:" not in info


# ----------------------------------------------------------------------------------------------- engine choice

def test_engine_resolution(monkeypatch):
    from pipeline import solidworks_recorder as swrec
    monkeypatch.setattr(obs, "capability", lambda: {"available": True, "installed": True, "running": False, "version": "", "reason": ""})
    monkeypatch.setattr(swrec, "capability", lambda: {"available": True, "backend": "printwindow", "encoder": "x", "reason": ""})
    monkeypatch.delenv(obs.ENGINE_ENV, raising=False)
    assert obs.resolve_engine()["engine"] == "obs"                                       # auto prefers OBS
    monkeypatch.setenv(obs.ENGINE_ENV, "builtin")
    assert obs.resolve_engine()["engine"] == "builtin"
    monkeypatch.setattr(obs, "capability", lambda: {"available": False, "installed": False, "reason": obs.CODES["OBS_NOT_INSTALLED"]})
    monkeypatch.setenv(obs.ENGINE_ENV, "auto")
    pick = obs.resolve_engine()
    assert pick["engine"] == "builtin" and "OBS is not available" in pick["reason"]     # the fallback is labelled
    monkeypatch.setenv(obs.ENGINE_ENV, "obs")
    assert obs.resolve_engine()["engine"] is None                                        # forced engine that is missing: no silent fallback
    monkeypatch.setenv(obs.ENGINE_ENV, "nonsense")
    assert obs.engine_preference() == "auto"


def test_make_recorder_returns_the_matching_class(tmp_path, monkeypatch):
    from pipeline import solidworks_recorder as swrec
    monkeypatch.setattr(obs, "resolve_engine", lambda: {"engine": "builtin", "reason": "", "preference": "builtin", "obs": {}, "builtin": {}})
    r = obs.make_recorder(tmp_path, part="P", run_id="r", source_sha256="", sw_app=None, total_features=3)
    assert isinstance(r, swrec.SolidWorksRecorder)
    monkeypatch.setattr(obs, "resolve_engine", lambda: {"engine": "obs", "reason": "", "preference": "obs", "obs": {}, "builtin": {}})
    assert isinstance(obs.make_recorder(tmp_path, part="P", run_id="r", sw_app=None), obs.ObsRecorder)


# ----------------------------------------------------------------------------------------------- 3D -> 2D hook

def test_reverse_hook_publishes_into_the_part_folder_and_registers_artifacts(tmp_path, monkeypatch):
    from reverse import recording, state

    class Store:
        def __init__(self, root): self.root, self.events = root, []
        def dir(self, jid): return self.root / jid
        def event(self, jid, kind, part="", **kw): self.events.append((kind, part, kw))

    class FakeRec:
        engine = "obs"
        final_hold_s = 0.0
        def __init__(self, out, **kw): self.out = Path(out); self.m = {}
        def start(self): return True
        def mark(self, *a, **k): pass
        def stop(self, outcome="completed", error=""):
            (self.out / "solidworks_recording.mp4").write_bytes(b"mp4")
            (self.out / "solidworks_recording.json").write_text(json.dumps({"status": "ready", "frames": 3, "duration_s": 1.0}), encoding="utf-8")
            self.m = {"status": "ready", "frames": 3, "duration_s": 1.0}
            return self.m
        def read_manifest(self):
            return self.m or json.loads((self.out / "solidworks_recording.json").read_text(encoding="utf-8")) if (self.out / "solidworks_recording.json").exists() else {}

    monkeypatch.setattr("pipeline.obs_recorder.make_recorder", lambda out, **kw: FakeRec(out, **kw))
    store = Store(tmp_path)
    job = state.Job(job_id="j1", template_id="t")
    part = state.PartState(part_id="P1", name="P1", source="x", config="") if "PartState" in dir(state) else None
    if part is None:
        pytest.skip("PartState signature differs")
    part.state = "completed"
    with recording.PartRecording(store, job, part, None):
        pass
    out = recording.engine.part_dir(store.dir("j1"), "P1", "")
    assert (out / "solidworks_recording.mp4").read_bytes() == b"mp4"
    assert part.artifacts["solidworks_recording.mp4"].endswith("solidworks_recording.mp4")
    assert any(k == "recording_ready" for k, _, _ in store.events)
    assert not (store.dir("j1") / "_rec").exists() or not any((store.dir("j1") / "_rec").iterdir())


def test_reverse_hook_never_raises_when_the_recorder_cannot_start(tmp_path, monkeypatch):
    from reverse import recording, state

    class Store:
        def __init__(self, root): self.root = root
        def dir(self, jid): return self.root / jid
        def event(self, *a, **k): pass

    def boom(out, **kw):
        raise RuntimeError("no recorder")

    monkeypatch.setattr("pipeline.obs_recorder.make_recorder", boom)
    job = state.Job(job_id="j2", template_id="t")
    part = state.PartState(part_id="P2", name="P2", source="x", config="")
    with recording.PartRecording(Store(tmp_path), job, part, None):
        pass                                                              # the part run goes on; no exception


def test_reverse_job_option_wins_over_the_environment(monkeypatch):
    from reverse import recording, state
    monkeypatch.setenv("GPTASTRA_RECORD_SOLIDWORKS", "1")
    j = state.Job(job_id="j", template_id="t")
    assert recording.wanted(j) is True
    j.options["record"] = False
    assert recording.wanted(j) is False
    monkeypatch.delenv("GPTASTRA_RECORD_SOLIDWORKS")
    j.options = {}
    assert recording.wanted(j) is False
    j.options["record"] = True
    assert recording.wanted(j) is True
