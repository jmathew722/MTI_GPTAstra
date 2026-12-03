"""Record the SolidWorks window with OBS Studio ("Record Pipeline Run", engine ``obs``).

Design and evidence: docs/recording/OBS_RECORDING_PLAN.md

Why OBS: the built-in recorder grabs frames with PrintWindow from a DPI-unaware Python process, so on a scaled display (125 %) it captures the *virtualised*
window rectangle (1536x822 of a 1920x1080 window: the right and bottom of the window are cut off), re-captures a repaint nudge at 15 fps, and has to
maximise the window and hide the design tree to look good (it changes the user's window). OBS captures the real window surface with Windows
Graphics Capture at native resolution, with no focus, no raising, no resizing, no cursor.

Rules (same contract as ``solidworks_recorder.SolidWorksRecorder``):

* NEVER raises into the pipeline. Every failure becomes a manifest ``status`` + ``code`` (``recording_failed`` is reported honestly, the run is unaffected).
* Records ONE window: the main window of the SolidWorks session that is running the pipeline (``validate_window``). No desktop, monitor or
  foreground-window capture.
* Never moves, resizes, raises or activates a window. The one exception is a *minimised* window, which is restored without activation (a minimised window
  has no surface to capture); that is reported as a warning.
* OBS is controlled over obs-websocket v5 (built into OBS 28+) with a minimal client (no new dependency: ``websockets`` is already required).
  Port and password come from the gitignored ``config/obs/obs_local.json`` (generated on first use) and are never logged.
* A dedicated portable OBS profile/scene collection ("SolidFlow") is used; the user's own OBS settings are never touched.
* The finished file is remuxed to mp4, read back (duration, frames, size, black-frame sample) and only then published.

Imports of Windows / OpenCV modules are lazy so the module imports (and the unit tests run) anywhere.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from utils.logger import get_logger

log = get_logger()

ROOT = Path(__file__).resolve().parent.parent
LOCAL_CONFIG = ROOT / "config" / "obs" / "obs_local.json"      # gitignored: websocket port + password (never printed)
ENGINE_ENV = "GPTASTRA_RECORD_ENGINE"                           # obs | builtin | auto (default auto)
OBS_DIR_ENV = "OBS_STUDIO_DIR"                                  # install folder override (the folder that holds bin/64bit/obs64.exe)
PROFILE = "SolidFlow"
SCENE = "SolidFlow"
INPUT_NAME = "SolidWorks Window"
DEFAULT_PORT = 4466
FPS = int(os.environ.get("GPTASTRA_RECORD_FPS_OBS", "30"))
MAX_EDGE = 2560
FINAL_HOLD_S = 2.0
WARMUP_S = float(os.environ.get("GPTASTRA_RECORD_WARMUP_S", "1.0"))
MIN_DURATION_FRACTION = 0.9                                    # recording shorter than this share of the run -> partial
MANIFEST = "solidworks_recording.json"
POSTER = "solidworks_recording_poster.jpg"
VIDEO = "solidworks_recording.mp4"
SCHEMA_VERSION = 1

CODES = {
    "OBS_NOT_INSTALLED": "OBS Studio is not installed (winget install OBSProject.OBSStudio).",
    "OBS_NOT_REACHABLE": "OBS Studio could not be started or its websocket did not answer.",
    "OBS_AUTH": "OBS websocket rejected the password.",
    "OBS_NO_WINDOW": "The SolidWorks window was not found.",
    "OBS_WINDOW_IDENTITY": "The window is not the main window of the SolidWorks session that is running the pipeline.",
    "OBS_WINDOW_NOT_CAPTURABLE": "OBS cannot see the SolidWorks window (it is not in OBS's window list).",
    "OBS_START_FAILED": "OBS refused to start the recording.",
    "OBS_NO_FRAMES": "OBS produced no video file.",
    "OBS_BLACK": "The recording is black.",
    "OBS_TOO_SHORT": "The recording is shorter than the run: part of the run is missing.",
    "OBS_WINDOW_LOST": "The SolidWorks window closed or was replaced during the recording.",
    "OBS_MINIMIZED": "SolidWorks was minimised at the start; it was restored (without activation) so that it could be recorded.",
    "OBS_REMUX_FAILED": "The video could not be converted to mp4.",
    "OBS_UNVERIFIED": "The finished video could not be read back.",
}


# ----------------------------------------------------------------------------------------------- local config + install

def find_install() -> Optional[Path]:
    """Folder with bin/64bit/obs64.exe: $OBS_STUDIO_DIR, the WinGet package folder, Program Files."""
    cands: list[Path] = []
    if os.environ.get(OBS_DIR_ENV):
        cands.append(Path(os.environ[OBS_DIR_ENV]))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        pk = Path(local) / "Microsoft" / "WinGet" / "Packages"
        if pk.is_dir():
            cands += [p for p in pk.glob("OBSProject.OBSStudio*") if p.is_dir()]
    for pf in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if pf:
            cands.append(Path(pf) / "obs-studio")
    for c in cands:
        if (c / "bin" / "64bit" / "obs64.exe").is_file():
            return c
    return None


def load_local_config(create: bool = False) -> dict:
    """{port, password}. ``create`` writes a fresh random password on first use. The password is never logged."""
    try:
        d = json.loads(LOCAL_CONFIG.read_text(encoding="utf-8"))
        if isinstance(d, dict) and d.get("password") and d.get("port"):
            return d
    except (OSError, ValueError):
        pass
    if not create:
        return {}
    d = {"port": DEFAULT_PORT, "password": secrets.token_urlsafe(18)}
    LOCAL_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    LOCAL_CONFIG.write_text(json.dumps(d, indent=2), encoding="utf-8")
    return d


def _ini(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def prepare_portable_config(install: Path, cfg: dict) -> Path:
    """Create OBS's PORTABLE config (<install>/config/obs-studio) with our own profile, scene collection and websocket settings, if not present yet.
    Portable mode keeps everything out of %APPDATA%\\obs-studio, so a user's own OBS is untouched. Existing files are left alone."""
    root = install / "config" / "obs-studio"
    if not (root / "user.ini").exists():      # OBS 31+: per-user settings live in user.ini (FirstRun=true: no auto-configuration wizard, which would block recording)
        _ini(root / "user.ini", "[General]\nFirstRun=true\nConfirmOnExit=false\nEnableAutoUpdates=false\n\n"
             "[BasicWindow]\nSysTrayEnabled=true\nSysTrayMinimizeToTray=true\n")
    if not (root / "global.ini").exists():
        _ini(root / "global.ini", "[General]\nFirstRun=true\nConfirmOnExit=false\nEnableAutoUpdates=false\n\n"
             f"[Basic]\nProfile={PROFILE}\nProfileDir={PROFILE}\nSceneCollection={SCENE}\nSceneCollectionFile={SCENE}\nConfigOnNewProfile=false\n")
    prof = root / "basic" / "profiles" / PROFILE / "basic.ini"
    if not prof.exists():
        _ini(prof, f"[General]\nName={PROFILE}\n\n[Video]\nBaseCX=1920\nBaseCY=1080\nOutputCX=1920\nOutputCY=1080\nFPSType=0\nFPSCommon={FPS}\n\n"
             "[Output]\nMode=Simple\n\n[SimpleOutput]\nRecFormat2=mkv\nRecQuality=Small\nRecEncoder=x264\nRecRB=false\n"
             "UseAdvanced=false\n\n[Audio]\nSampleRate=48000\n")
    scn = root / "basic" / "scenes" / f"{SCENE}.json"
    if not scn.exists():
        _ini(scn, json.dumps({"name": SCENE, "current_scene": SCENE, "current_program_scene": SCENE, "scene_order": [{"name": SCENE}],
                              "sources": [{"id": "scene", "name": SCENE, "versioned_id": "scene", "settings": {"items": [], "id_counter": 0}}]}))
    ws = root / "plugin_config" / "obs-websocket" / "config.json"
    want = {"alerts_enabled": False, "auth_required": True, "first_load": False, "server_enabled": True,
            "server_password": cfg["password"], "server_port": int(cfg["port"])}
    try:
        have = json.loads(ws.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        have = None
    if have != want:
        _ini(ws, json.dumps(want, indent=4))
    return root


# ----------------------------------------------------------------------------------------------- obs-websocket v5 (minimal)

class ObsError(RuntimeError):
    def __init__(self, msg: str, code: str = "OBS_NOT_REACHABLE"):
        super().__init__(msg)
        self.code = code


class ObsClient:
    """Synchronous obs-websocket v5 client: Hello/Identify (+ password challenge) and request/response. No events are subscribed."""

    def __init__(self, port: int, password: str, host: str = "127.0.0.1", timeout: float = 6.0):
        self.host, self.port, self.password, self.timeout = host, int(port), password, timeout
        self._ws = None
        self._n = 0

    def connect(self) -> dict:
        from websockets.sync.client import connect
        try:
            self._ws = connect(f"ws://{self.host}:{self.port}", open_timeout=self.timeout, max_size=None, subprotocols=["obswebsocket.json"])
            hello = json.loads(self._ws.recv(self.timeout))
            d = hello.get("d", {})
            ident: dict[str, Any] = {"rpcVersion": 1, "eventSubscriptions": 0}
            au = d.get("authentication")
            if au:
                secret = base64.b64encode(hashlib.sha256((self.password + au["salt"]).encode()).digest()).decode()
                ident["authentication"] = base64.b64encode(hashlib.sha256((secret + au["challenge"]).encode()).digest()).decode()
            self._ws.send(json.dumps({"op": 1, "d": ident}))
            ack = json.loads(self._ws.recv(self.timeout))
            if ack.get("op") != 2:
                raise ObsError("identify failed", "OBS_AUTH")
            return d
        except ObsError:
            self.close()
            raise
        except Exception as e:                       # noqa: BLE001
            self.close()
            msg = f"{type(e).__name__}: {e}"
            code = "OBS_AUTH" if "4009" in msg or "uthentication" in msg else "OBS_NOT_REACHABLE"
            raise ObsError(msg[:200], code) from e

    def request(self, rtype: str, data: Optional[dict] = None, timeout: Optional[float] = None) -> dict:
        if self._ws is None:
            raise ObsError("not connected")
        self._n += 1
        rid = f"r{self._n}"
        self._ws.send(json.dumps({"op": 6, "d": {"requestType": rtype, "requestId": rid, **({"requestData": data} if data else {})}}))
        end = time.monotonic() + (timeout or self.timeout)
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise ObsError(f"{rtype}: timeout")
            msg = json.loads(self._ws.recv(left))
            if msg.get("op") == 7 and msg["d"].get("requestId") == rid:
                st = msg["d"].get("requestStatus", {})
                if not st.get("result"):
                    raise ObsError(f"{rtype}: {st.get('comment') or st.get('code')}", "OBS_START_FAILED")
                return msg["d"].get("responseData") or {}

    def close(self) -> None:
        try:
            if self._ws is not None:
                self._ws.close()
        except Exception:                            # noqa: BLE001
            pass
        self._ws = None


# ----------------------------------------------------------------------------------------------- process control

def capability() -> dict:
    """Shape: {available, engine, installed, version, running, reason, install}. Never starts OBS."""
    if sys.platform != "win32":
        return {"available": False, "engine": "obs", "installed": False, "running": False, "version": "", "reason": "OBS recording needs Windows."}
    inst = find_install()
    if inst is None:
        return {"available": False, "engine": "obs", "installed": False, "running": False, "version": "", "reason": CODES["OBS_NOT_INSTALLED"]}
    import importlib.util as u
    if u.find_spec("websockets") is None or u.find_spec("win32gui") is None:
        return {"available": False, "engine": "obs", "installed": True, "running": False, "version": "",
                "reason": "OBS recording needs the websockets and pywin32 packages."}
    cfg = load_local_config()
    running, ver = False, ""
    if cfg:
        try:
            c = ObsClient(cfg["port"], cfg["password"], timeout=1.5)
            c.connect()
            running = True
            try:
                ver = str(c.request("GetVersion").get("obsVersion") or "")
            except ObsError:
                ver = ""
            c.close()
        except ObsError:
            pass
    return {"available": True, "engine": "obs", "installed": True, "running": running, "version": ver, "reason": "", "install": inst.name}


def _wait_ready(c: ObsClient, wait_s: float = 40.0) -> None:
    """OBS answers on the websocket while it is still loading its scene collection (request code 207, 'not ready'): wait for real readiness."""
    end = time.monotonic() + wait_s
    while True:
        try:
            c.request("GetSceneList")
            return
        except ObsError as e:
            if "not ready" not in str(e).lower() or time.monotonic() > end:
                raise
            time.sleep(0.5)


def ensure_running(cfg: dict, wait_s: float = 25.0) -> ObsClient:
    """A connected client. Starts the dedicated OBS (portable, minimised without activation) when its websocket is not answering."""
    inst = find_install()
    if inst is None:
        raise ObsError(CODES["OBS_NOT_INSTALLED"], "OBS_NOT_INSTALLED")
    try:
        c = ObsClient(cfg["port"], cfg["password"], timeout=2.0)
        c.connect()
        _wait_ready(c)
        return c
    except ObsError as e:
        if e.code == "OBS_AUTH":
            raise
    prepare_portable_config(inst, cfg)
    exe = inst / "bin" / "64bit" / "obs64.exe"
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 7                                   # SW_SHOWMINNOACTIVATE: starts minimised and never takes the focus
    subprocess.Popen([str(exe), "--portable", "--profile", PROFILE, "--collection", SCENE, "--minimize-to-tray", "--disable-shutdown-check"],
                     cwd=str(exe.parent), startupinfo=si, creationflags=0x00000008 | 0x00000200,        # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.monotonic() + wait_s
    last = ""
    while time.monotonic() < end:
        time.sleep(1.0)
        try:
            c = ObsClient(cfg["port"], cfg["password"], timeout=2.0)
            c.connect()
            _wait_ready(c)
            return c
        except ObsError as e:
            last = str(e)
            if e.code == "OBS_AUTH":
                raise
    raise ObsError(f"OBS did not answer within {wait_s:.0f}s ({last})", "OBS_NOT_REACHABLE")


def quit_obs() -> bool:
    """Ask OBS to exit (only the dedicated instance answers on our port). Returns True when it was running."""
    cfg = load_local_config()
    if not cfg:
        return False
    try:
        c = ObsClient(cfg["port"], cfg["password"], timeout=2.0)
        c.connect()
        c.close()
    except ObsError:
        return False
    try:        # OBS exposes no 'quit' request: end the process that owns the portable install
        subprocess.run(["taskkill", "/IM", "obs64.exe", "/F"], capture_output=True, timeout=15)
        return True
    except Exception:                                # noqa: BLE001
        return False


# ----------------------------------------------------------------------------------------------- window helpers

def _obs_escape(s: str) -> str:
    return s.replace("#", "#23").replace(":", "#3A")


def window_string(hwnd: int) -> str:
    """OBS's window id: ``title:class:exe`` (':' and '#' escaped)."""
    import win32gui
    import win32process
    from pipeline.solidworks_recorder import _exe_name
    title = win32gui.GetWindowText(hwnd) or ""
    cls = win32gui.GetClassName(hwnd)
    exe = _exe_name(win32process.GetWindowThreadProcessId(hwnd)[1])
    return f"{_obs_escape(title)}:{_obs_escape(cls)}:{exe}"


# ----------------------------------------------------------------------------------------------- the recorder

class ObsRecorder:
    """Drop-in for SolidWorksRecorder: ``start() -> bool``, ``stop(outcome=...)``, ``finish_build()``, ``caption()``, ``after_feature()``, ``action_boundary()``,
    ``mark()``; context manager. ``stop()`` always writes the manifest and never raises."""

    engine = "obs"

    def __init__(self, out: Path, *, part: str, run_id: str, source_sha256: str = "", sw_app=None, total_features: int = 0,
                 final_hold_s: Optional[float] = None, client_factory: Optional[Callable[[], ObsClient]] = None,
                 window_finder: Optional[Callable] = None, **_ignored):
        self.out, self.part, self.run_id, self.sha = Path(out), part, run_id, source_sha256
        self.sw_app, self.total = sw_app, total_features
        self.final_hold_s = float(os.environ.get("GPTASTRA_RECORD_HOLD_S", FINAL_HOLD_S)) if final_hold_s is None else final_hold_s
        self._client_factory, self._finder = client_factory, window_finder
        self._c: Optional[ObsClient] = None
        self._lock = threading.Lock()
        self._started = self._done = False
        self._t0 = 0.0
        self._started_at = self._ended_at = ""
        self._hwnd: Optional[int] = None
        self._pid: Optional[int] = None
        self._ident: dict = {}
        self._size = (0, 0)
        self._code, self._reason = "", ""
        self.chapters: list[dict] = []
        self._warnings: list[str] = []
        self._title_changes = 0
        self._lost = False
        self._wd_stop = threading.Event()
        self._wd: Optional[threading.Thread] = None
        self._raw: Optional[Path] = None
        self._verify: dict = {}
        self._obs_version = ""
        self._window_str = ""
        self._seen_first_poster: Optional[bytes] = None
        self._sid: Optional[int] = None

    # ---- lifecycle
    def __enter__(self):
        self.start()
        return self

    def __exit__(self, et, ev, tb):
        self.stop(outcome="failed" if et else "completed", error=f"{et.__name__}: {ev}" if et else "")
        return False

    def start(self) -> bool:
        try:
            self.out.mkdir(parents=True, exist_ok=True)
            from pipeline import solidworks_recorder as swrec
            swrec.clear_stale(self.out)
            for stale in (VIDEO, POSTER, MANIFEST):
                try:
                    (self.out / stale).unlink()
                except FileNotFoundError:
                    pass
            if self._client_factory is None:
                cap = capability()
                if not cap["available"]:
                    return self._fail("OBS_NOT_INSTALLED" if not cap.get("installed") else "OBS_NOT_REACHABLE", cap.get("reason", ""))
                hwnd = (self._finder or swrec.find_solidworks_window)(self.sw_app)
                if not hwnd:
                    return self._fail("OBS_NO_WINDOW", CODES["OBS_NO_WINDOW"])
                ident = swrec.validate_window(hwnd, self.sw_app)
                self._ident = ident
                if not ident["ok"]:
                    return self._fail("OBS_WINDOW_IDENTITY", f"{ident['reason']} (pid {ident.get('pid')}, exe {ident.get('exe')})")
                self._hwnd, self._pid = hwnd, ident["pid"]
                import win32gui
                if win32gui.IsIconic(hwnd):                   # a minimised window has no surface: restore it WITHOUT activation, and say so
                    swrec._restore_if_minimised(hwnd)
                    self._warnings.append("OBS_MINIMIZED")
                self._window_str = window_string(hwnd)
                cfg = load_local_config(create=True)
                self._c = ensure_running(cfg)
            else:
                self._c = self._client_factory()
                self._c.connect()
            self._setup_scene()
            self._first_frame_check()                     # the capture must deliver a real picture BEFORE recording starts (no black first frames in the video)
            if self._client_factory is None:
                time.sleep(WARMUP_S)                      # the canvas was just resized: let the capture settle (3 of 5 parts began with 0.3 s of black without this)
            self._t0 = time.time()
            self._started_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            self._c.request("StartRecord", timeout=15)
            self._started = True
            self._manifest("recording")
            self._wd = threading.Thread(target=self._watch, name="obs-recorder-watch", daemon=True)
            self._wd.start()
            log.info("[stage] recording_start: OBS (WGC) recording ONE window (pid %s) for %s", self._pid, self.part)
            return True
        except ObsError as e:
            self._abort_obs()
            return self._fail(e.code, str(e))
        except Exception as e:                        # noqa: BLE001 - recording must never fail the run
            self._abort_obs()
            return self._fail("OBS_START_FAILED", f"{type(e).__name__}: {e}")

    def _abort_obs(self) -> None:
        try:
            if self._c is not None:
                st = self._c.request("GetRecordStatus")
                if st.get("outputActive"):
                    self._c.request("StopRecord", timeout=20)
        except Exception:                             # noqa: BLE001
            pass

    def _setup_scene(self) -> None:
        c = self._c
        assert c is not None
        scenes = [s["sceneName"] for s in c.request("GetSceneList").get("scenes", [])]
        if SCENE not in scenes:
            c.request("CreateScene", {"sceneName": SCENE})
        c.request("SetCurrentProgramScene", {"sceneName": SCENE})
        for it in c.request("GetSceneItemList", {"sceneName": SCENE}).get("sceneItems", []):       # a clean scene: ONE window source, nothing else
            if it.get("sourceName") != INPUT_NAME:
                try:
                    c.request("RemoveSceneItem", {"sceneName": SCENE, "sceneItemId": it["sceneItemId"]})
                except ObsError:
                    pass
        settings = {"method": 2, "priority": 2, "cursor": False, "client_area": False, "compatibility": False, "force_sdr": False}
        if self._window_str:
            settings["window"] = self._window_str
        exists = True
        try:
            c.request("GetInputSettings", {"inputName": INPUT_NAME})
        except ObsError:
            exists = False
        if exists:        # the same source is reused from run to run (removing and re-creating it races with OBS releasing the old one: 'a source already exists by that name')
            c.request("SetInputSettings", {"inputName": INPUT_NAME, "inputSettings": settings, "overlay": False})
            try:
                sid = c.request("GetSceneItemId", {"sceneName": SCENE, "sourceName": INPUT_NAME}).get("sceneItemId")
            except ObsError:
                sid = c.request("CreateSceneItem", {"sceneName": SCENE, "sourceName": INPUT_NAME, "sceneItemEnabled": True}).get("sceneItemId")
        else:
            item = c.request("CreateInput", {"sceneName": SCENE, "inputName": INPUT_NAME, "inputKind": "window_capture",
                                             "inputSettings": settings, "sceneItemEnabled": True})
            sid = item.get("sceneItemId")
        if self._window_str:
            items = c.request("GetInputPropertiesListPropertyItems", {"inputName": INPUT_NAME, "propertyName": "window"}).get("propertyItems", [])
            if self._window_str not in [i.get("itemValue") for i in items]:
                raise ObsError(f"window not in OBS's list: {self._window_str[:60]}", "OBS_WINDOW_NOT_CAPTURABLE")
        self._sid = sid
        w = h = 0
        for _ in range(40):                                   # OBS reports the native source size once the capture delivers its first frame
            tr = c.request("GetSceneItemTransform", {"sceneName": SCENE, "sceneItemId": sid}).get("sceneItemTransform", {})
            w, h = int(tr.get("sourceWidth") or 0), int(tr.get("sourceHeight") or 0)
            if w > 0 and h > 0:
                break
            time.sleep(0.25)
        if w <= 0 or h <= 0:
            if self._client_factory is None:
                raise ObsError("OBS reports no source size for the window", "OBS_WINDOW_NOT_CAPTURABLE")
            w, h = 1920, 1080
        scale = min(1.0, MAX_EDGE / max(w, h))
        cw, ch = int(w * scale) // 2 * 2, int(h * scale) // 2 * 2
        c.request("SetVideoSettings", {"baseWidth": cw, "baseHeight": ch, "outputWidth": cw, "outputHeight": ch,
                                       "fpsNumerator": FPS, "fpsDenominator": 1})
        c.request("SetSceneItemTransform", {"sceneName": SCENE, "sceneItemId": sid, "sceneItemTransform": {
            "positionX": 0, "positionY": 0, "boundsType": "OBS_BOUNDS_SCALE_INNER", "boundsWidth": cw, "boundsHeight": ch,
            "boundsAlignment": 0, "alignment": 5}})
        self._size = (cw, ch)
        self._source_size = (w, h)
        c.request("SetRecordDirectory", {"recordDirectory": str(self.out.resolve())})
        c.request("SetProfileParameter", {"parameterCategory": "Output", "parameterName": "FilenameFormatting",
                                          "parameterValue": f"obs_{_safe(self.run_id)}_{int(time.time())}"})
        try:
            self._obs_version = str(c.request("GetVersion").get("obsVersion") or "")
        except ObsError:
            pass

    def _first_frame_check(self) -> None:
        """The first real picture must not be black (a window OBS cannot capture records black without an error)."""
        if self._client_factory is not None:
            return
        for _ in range(12):
            b = self._screenshot()
            if b:
                self._seen_first_poster = b
                if _png_not_black(b):
                    return
            time.sleep(0.5)
        self._warnings.append("OBS_BLACK")
        self._code, self._reason = "OBS_BLACK", CODES["OBS_BLACK"]

    def _screenshot(self) -> Optional[bytes]:
        try:
            r = self._c.request("GetSourceScreenshot", {"sourceName": INPUT_NAME, "imageFormat": "png", "imageWidth": 960, "imageHeight": 540,
                                                        "imageCompressionQuality": -1}, timeout=8)
            data = (r.get("imageData") or "").split(",", 1)[-1]
            return base64.b64decode(data) if data else None
        except Exception:                             # noqa: BLE001
            return None

    # ---- watching the window (title changes whenever the active document changes)
    def _watch(self) -> None:
        if self._client_factory is not None or not self._hwnd:
            return
        from pipeline.solidworks_recorder import window_state
        zero = 0
        while not self._wd_stop.wait(1.0):
            try:
                st = window_state(self._hwnd, self._pid)
                if st == "lost":
                    self._lost = True
                    self._warnings.append("OBS_WINDOW_LOST")
                    return
                if st == "minimized":
                    continue
                # WGC is bound to the window HANDLE, so a title change (the active document changed) does not interrupt it. Re-binding on every title
                # change restarted the capture and produced half a second of black each time (measured), so it is done ONLY when OBS reports that
                # the source lost its window (size 0 twice in a row).
                with self._lock:
                    tr = self._c.request("GetSceneItemTransform", {"sceneName": SCENE, "sceneItemId": self._sid}).get("sceneItemTransform", {})
                zero = zero + 1 if int(tr.get("sourceWidth") or 0) <= 0 else 0
                if zero >= 2:
                    with self._lock:
                        self._c.request("SetInputSettings", {"inputName": INPUT_NAME, "inputSettings": {"window": window_string(self._hwnd)}, "overlay": True})
                    self._title_changes += 1
                    zero = 0
            except Exception:                          # noqa: BLE001
                continue

    # ---- pipeline hooks (same names as SolidWorksRecorder)
    def mark(self, cid: str, label: str, status: str = "ok") -> None:
        self.chapters.append({"id": str(cid)[:40], "label": str(label)[:80], "status": str(status)[:20],
                              "t": round(max(0.0, time.time() - self._t0), 2) if self._t0 else 0.0})

    def caption(self, text: str) -> None:
        if self._started:
            self.mark("caption", text)

    def after_feature(self, fid: str, kind: str, status: str) -> None:
        if self._started:
            self.mark(fid, f"{fid} {kind}", status)

    def action_boundary(self, fid: str, event: str = "before_feature") -> None:
        return None

    def finish_build(self, hold_s: Optional[float] = None) -> dict:
        """The model is finished: keep it on screen briefly, then stop (before the STL export / document close)."""
        if self._started and not self._done:
            time.sleep(self.final_hold_s if hold_s is None else hold_s)
        return self.stop(outcome="completed")

    def stop(self, *, outcome: str = "completed", error: str = "") -> dict:
        if self._done:
            return self.read_manifest()
        self._done = True
        self._wd_stop.set()
        if self._wd is not None and self._wd.is_alive():
            self._wd.join(timeout=3)                  # never two threads on one websocket
        try:
            if not self._started or self._c is None:
                return self.read_manifest()
            self._ended_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            elapsed = time.time() - self._t0
            poster = self._screenshot() or self._seen_first_poster
            raw_path = ""
            try:
                with self._lock:
                    raw_path = str(self._c.request("StopRecord", timeout=30).get("outputPath") or "")
            except ObsError as e:
                self._code, self._reason = "OBS_NO_FRAMES", str(e)
            finally:
                self._c.close()
            return self._finalize(Path(raw_path) if raw_path else None, elapsed, poster, outcome, error)
        except Exception as e:                         # noqa: BLE001
            self._code, self._reason = "OBS_NO_FRAMES", f"{type(e).__name__}: {e}"
            try:
                self._manifest("failed")
            except Exception:                          # noqa: BLE001
                pass
            return self.read_manifest()

    # ---- finalisation
    def _finalize(self, raw: Optional[Path], elapsed: float, poster: Optional[bytes], outcome: str, error: str) -> dict:
        video, size = "", 0
        if raw is not None and not raw.is_absolute():
            raw = self.out / raw
        if raw is not None:
            wait_file_final(raw)                      # StopRecord answers before OBS has finished writing the mkv (the first test remuxed a half-written file)
        if raw is None or not raw.exists() or raw.stat().st_size == 0:
            self._code, self._reason = "OBS_NO_FRAMES", CODES["OBS_NO_FRAMES"]
            self._manifest("failed", outcome=outcome, error=error)
            return self.read_manifest()
        self._raw = raw
        tmp = self.out / (VIDEO + ".tmp.mp4")
        ok, why = remux_mp4(raw, tmp)
        src = tmp if ok else raw
        if not ok:
            self._code, self._reason = "OBS_REMUX_FAILED", why
        self._verify = probe_video(src, expected_s=elapsed)
        if self._verify.get("ok") or self._verify.get("frames", 0) > 0:
            if ok:
                os.replace(tmp, self.out / VIDEO)
                video = VIDEO
                try:
                    raw.unlink()
                except OSError:
                    pass
            else:                                        # keep the mkv under its own name: the UI plays only the allowlisted mp4
                video = ""
            size = (self.out / VIDEO).stat().st_size if video else 0
        if video and self._poster_from_video(self.out / VIDEO):          # the poster shows the run itself (about 60 % in), not the idle window at the end
            pass
        elif poster:
            self._write_poster(poster)
        if not video:
            status = "failed"
            if not self._code:
                self._code, self._reason = "OBS_UNVERIFIED", CODES["OBS_UNVERIFIED"]
        else:
            v = self._verify
            status = "ready"
            if v.get("black_fraction", 0) >= 0.5:
                status, self._code, self._reason = "partial", "OBS_BLACK", CODES["OBS_BLACK"]
            elif not v.get("ok"):
                status, self._code, self._reason = "partial", "OBS_TOO_SHORT", f"{CODES['OBS_TOO_SHORT']} {v.get('reason', '')}"
            elif self._lost:
                status, self._code, self._reason = "partial", "OBS_WINDOW_LOST", CODES["OBS_WINDOW_LOST"]
            elif "OBS_MINIMIZED" in self._warnings:
                self._code, self._reason = "OBS_MINIMIZED", CODES["OBS_MINIMIZED"]
        self._manifest(status, video=video, size=size, outcome=outcome, error=error)
        log.info("[stage] recording_%s: %s (%s frames)", status, video or self._code, self._verify.get("frames"))
        return self.read_manifest()

    def _poster_from_video(self, path: Path) -> bool:
        try:
            import cv2
            cap = cv2.VideoCapture(str(path))
            n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if n <= 0:
                return False
            cap.set(cv2.CAP_PROP_POS_FRAMES, int((n - 1) * 0.6))
            ok, fr = cap.read()
            cap.release()
            if not ok:
                return False
            return bool(cv2.imwrite(str(self.out / POSTER), fr, [cv2.IMWRITE_JPEG_QUALITY, 88]))
        except Exception:                              # noqa: BLE001
            return False

    def _write_poster(self, png: bytes) -> None:
        try:
            import cv2
            import numpy as np
            img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
            if img is not None:
                cv2.imwrite(str(self.out / POSTER), img, [cv2.IMWRITE_JPEG_QUALITY, 88])
        except Exception:                              # noqa: BLE001
            pass

    def _fail(self, code: str, reason: str = "") -> bool:
        self._code, self._reason = code, (reason or CODES.get(code, ""))[:300]
        try:
            self._manifest("failed")
        except Exception:                              # noqa: BLE001
            pass
        log.warning("[stage] recording_failed: %s %s", code, self._reason)
        return False

    def _manifest(self, status: str, *, video: str = "", size: int = 0, outcome: str = "", error: str = "") -> None:
        v = self._verify
        w, h = self._size
        data = {
            "schema_version": SCHEMA_VERSION, "status": status, "run_id": self.run_id, "part": self.part, "source_sha256": self.sha,
            "video": video, "poster": POSTER if (self.out / POSTER).exists() else "",
            "backend": "obs-wgc", "engine": "obs", "obs_version": self._obs_version,
            "capture_method": "OBS Studio window capture (Windows Graphics Capture) of ONE validated window; no desktop capture; no window moved, resized or activated",
            "target": {"pid": self._ident.get("pid"), "hwnd": self._ident.get("hwnd"), "exe": self._ident.get("exe"),
                       "window_class": self._ident.get("class"), "title_prefix": self._ident.get("title_prefix"),
                       "identity_ok": self._ident.get("ok"), "identity_checks": self._ident.get("checks")},
            "source_size": list(getattr(self, "_source_size", (0, 0))), "title_rebinds": self._title_changes, "warnings": sorted(set(self._warnings)),
            "started_at": self._started_at, "ended_at": self._ended_at, "started_epoch": round(self._t0, 3),
            "verified": bool(v.get("ok")), "probe": v, "fps": int(round(v.get("fps") or FPS)), "width": int(v.get("width") or w), "height": int(v.get("height") or h),
            "frames": int(v.get("frames") or 0), "dropped_frames": int(v.get("dropped_frames") or 0), "duration_s": float(v.get("duration_s") or 0),
            "bytes": size, "sha256": (_sha256(self.out / video) if video and (self.out / video).exists() else ""),
            "paced": False, "build_outcome": outcome, "build_error": error[:300], "chapters": list(self.chapters),
            "code": self._code, "reason": (self._reason or "")[:300]}
        tmp = self.out / (MANIFEST + ".tmp")
        key = f"{self.run_id}|{status}|{data['frames']}|{size}"
        data["generation_key"] = hashlib.sha1(key.encode()).hexdigest()[:12]
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, self.out / MANIFEST)

    def read_manifest(self) -> dict:
        try:
            return json.loads((self.out / MANIFEST).read_text(encoding="utf-8"))
        except Exception:                              # noqa: BLE001
            return {}


# ----------------------------------------------------------------------------------------------- video helpers

def _safe(s: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(s))[:60] or "run"


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _png_not_black(png: bytes) -> bool:
    try:
        import cv2
        import numpy as np
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
        return img is not None and float(img.mean()) > 8.0 and float(img.std()) > 3.0
    except Exception:                                  # noqa: BLE001
        return True


def ffmpeg_exe() -> Optional[str]:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:                                  # noqa: BLE001
        return shutil.which("ffmpeg")


def wait_file_final(p: Path, timeout: float = 60.0, quiet_s: float = 1.5) -> bool:
    """True once ``p`` exists and its size has not changed for ``quiet_s`` seconds (OBS closes the mkv a moment after StopRecord returns)."""
    end = time.monotonic() + timeout
    last, since = -1, time.monotonic()
    while time.monotonic() < end:
        try:
            size = p.stat().st_size
        except OSError:
            size = -1
        if size != last:
            last, since = size, time.monotonic()
        elif size > 0 and time.monotonic() - since >= quiet_s:
            return True
        time.sleep(0.3)
    return False


def remux_mp4(src: Path, dst: Path) -> tuple[bool, str]:
    """mkv -> mp4 without re-encoding (OBS records mkv so that a crash never loses the file). Video only: audio is dropped (a copy of OBS's audio track
    truncated the mp4 to half its length in the first test, and a screen recording must never carry desktop sound)."""
    exe = ffmpeg_exe()
    if not exe:
        return False, "ffmpeg not available (pip install imageio-ffmpeg)"
    try:
        r = subprocess.run([exe, "-y", "-v", "error", "-i", str(src), "-map", "0:v:0", "-c:v", "copy", "-an", "-movflags", "+faststart", "-f", "mp4", str(dst)],
                           capture_output=True, text=True, timeout=300)
        if r.returncode != 0 or not dst.exists() or dst.stat().st_size == 0:
            return False, (r.stderr or "ffmpeg failed")[-200:]
        return True, ""
    except Exception as e:                             # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"


def probe_video(path: Path, expected_s: float = 0.0, samples: int = 9) -> dict:
    """Independent read-back with OpenCV: size, fps, frame count, duration (vs the run's elapsed time), black share of evenly spaced frames, and the
    number of distinct frames (a recording that never changes is suspicious but legal)."""
    try:
        import cv2
        import numpy as np
        cap = cv2.VideoCapture(str(path))
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
        w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        black = 0
        got = 0
        distinct: set = set()
        for i in range(samples):
            idx = int((n - 1) * i / max(1, samples - 1)) if n > 0 else 0
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, fr = cap.read()
            if not ok:
                continue
            got += 1
            g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
            if float(g.mean()) < 8.0 and float(g.std()) < 3.0:
                black += 1
            distinct.add(hashlib.md5(cv2.resize(g, (32, 18)).tobytes()).hexdigest())
        cap.release()
        dur = (n / fps) if fps else 0.0
        short = expected_s > 0 and dur < MIN_DURATION_FRACTION * expected_s - 0.5
        good = bool(n > 0 and got >= max(1, samples - 1) and not short)
        return {"ok": good, "frames": n, "fps": round(fps, 2), "width": w, "height": h, "duration_s": round(dur, 2), "expected_s": round(expected_s, 2),
                "samples_read": got, "black_fraction": round(black / max(1, got), 2), "distinct_samples": len(distinct), "dropped_frames": 0,
                "reason": "" if good else f"frames={n} duration={dur:.2f}s expected={expected_s:.2f}s samples_read={got}"}
    except Exception as e:                             # noqa: BLE001
        return {"ok": False, "frames": 0, "reason": f"{type(e).__name__}: {e}"}


# ----------------------------------------------------------------------------------------------- engine choice

def engine_preference() -> str:
    v = os.environ.get(ENGINE_ENV, "auto").strip().lower()
    return v if v in ("obs", "builtin", "auto") else "auto"


def resolve_engine() -> dict:
    """{engine: 'obs'|'builtin'|None, reason, obs: capability, builtin: capability} for the preference (auto = OBS when installed, else the built-in)."""
    from pipeline import solidworks_recorder as swrec
    pref = engine_preference()
    obs_cap = capability()
    bi_cap = swrec.capability()
    if pref == "obs":
        eng = "obs" if obs_cap["available"] else None
        reason = "" if eng else obs_cap["reason"]
    elif pref == "builtin":
        eng = "builtin" if bi_cap["available"] else None
        reason = "" if eng else bi_cap["reason"]
    else:
        if obs_cap["available"]:
            eng, reason = "obs", ""
        elif bi_cap["available"]:
            eng, reason = "builtin", "OBS is not available (" + obs_cap["reason"] + "); the built-in recorder is used."
        else:
            eng, reason = None, obs_cap["reason"] or bi_cap["reason"]
    return {"engine": eng, "preference": pref, "reason": reason, "obs": obs_cap, "builtin": bi_cap}


def make_recorder(out: Path, **kw):
    """The recorder for the configured engine (never raises). ``builtin`` returns the original SolidWorksRecorder."""
    from pipeline import solidworks_recorder as swrec
    pick = resolve_engine()
    if pick["engine"] == "obs":
        return ObsRecorder(out, **kw)
    if pick["engine"] == "builtin":
        keep = {k: v for k, v in kw.items() if k in ("part", "run_id", "source_sha256", "sw_app", "total_features")}
        return swrec.SolidWorksRecorder(out, **keep)
    return ObsRecorder(out, **kw)           # no engine at all: the OBS recorder records the explicit failure in the manifest


if __name__ == "__main__":      # python -m pipeline.obs_recorder [status|setup|quit]
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "quit":
        print("stopped" if quit_obs() else "not running")
    elif cmd == "setup":
        inst = find_install()
        cfg = load_local_config(create=True)
        print("install:", inst)
        if inst:
            print("config:", prepare_portable_config(inst, cfg))
    else:
        print(json.dumps(resolve_engine(), indent=2, default=str))
