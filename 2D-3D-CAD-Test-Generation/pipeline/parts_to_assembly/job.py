"""Job manager (Architecture/19): idempotent creation, one COM worker at a time, cancellation, monotonic events, allowlisted artifacts."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

from . import contract as C


class JobError(Exception):
    pass


def validate_request(req: dict) -> dict:
    r = dict(C.REQUEST_DEFAULTS); r.update({k: v for k, v in (req or {}).items() if k in C.REQUEST_DEFAULTS})
    if int(r["level"]) not in (3, 4):
        raise JobError("level must be 3 or 4")
    r["level"] = int(r["level"])
    for k in ("parts_dir", "drawing_pdf", "bom_csv"):
        if not isinstance(r[k], str) or not r[k]:
            raise JobError(f"{k} is required")
    if r["worker"] not in ("solidworks", "mock"):
        raise JobError("worker must be solidworks or mock")
    try:
        r["max_cost_usd"] = float(r["max_cost_usd"])
    except (TypeError, ValueError):
        raise JobError("max_cost_usd must be a number")
    if not (0 <= r["max_cost_usd"] <= 20):
        raise JobError("max_cost_usd must be between 0 and 20")
    r["recording"] = bool(r["recording"]); r["exploded"] = bool(r["exploded"])
    if r["model"] is not None and not re.fullmatch(r"[A-Za-z0-9._:\-]{1,80}", str(r["model"])):
        raise JobError("invalid model id")
    return r


def request_key(req: dict) -> str:
    return hashlib.sha256(json.dumps(req, sort_keys=True, default=str).encode()).hexdigest()[:16]


def idle_seconds(last_event, now=None):
    """Seconds since the last progress event of a job (None when there is no parseable event). Used to show a stalled job (for example SolidWorks waiting
    on a dialog) instead of a normal RUNNING state forever."""
    import datetime as _dt
    ts = (last_event or {}).get("ts")
    if not ts:
        return None
    try:
        t = _dt.datetime.strptime(str(ts), "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return None
    n = now or _dt.datetime.now(_dt.timezone.utc)
    return max(0, int((n - t).total_seconds()))


class JobManager:
    """``root/<job_id>/`` per job. ``runner(out_dir, request, events, cancel)`` does the work and returns the result dict (also written to result.json)."""

    def __init__(self, root: Path, runner: Optional[Callable] = None, mock_runner: Optional[Callable] = None):
        self.root = Path(root); self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock(); self._com = threading.Lock()
        self._threads: dict[str, threading.Thread] = {}; self._cancel: dict[str, threading.Event] = {}
        self._runner = runner; self._mock = mock_runner or mock_runner_default
        self._reconcile_orphans()

    def _reconcile_orphans(self) -> None:
        """A job left QUEUED/RUNNING by a previous server process has no worker any more. Mark it FAILED (with an event and a result) so it neither blocks an
        identical resubmission as 'already active' nor shows as running forever. Never touches a terminal job."""
        for d in sorted(self.root.iterdir()) if self.root.is_dir() else []:
            j = C.read_json(d / "job.json")
            if not j or j.get("state") not in ("QUEUED", "RUNNING") or d.name in self._threads:
                continue
            msg = "The server restarted while this job was running; it did not complete. Submit it again."
            try:
                C.EventLog(d).emit("failed", "failed", msg)
            except Exception:      # noqa: BLE001 - the state change below is what matters
                pass
            if not (d / "result.json").is_file():
                C.write_json_atomic(d / "result.json", {"job_id": d.name, "state": "FAILED", "error": msg, "warnings": [], "artifacts": []})
            self._set(d, "FAILED", finished=C.now_iso())

    def _dir(self, job_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", job_id or ""):
            raise JobError("bad job id")
        return self.root / job_id

    def submit(self, request: dict, idempotency_key: Optional[str] = None) -> dict:
        req = validate_request(request)
        key = idempotency_key or request_key(req)
        with self._lock:
            for d in self.root.iterdir() if self.root.is_dir() else []:
                j = C.read_json(d / "job.json")
                if j and j.get("idempotency_key") == key and j.get("state") in ("QUEUED", "RUNNING") and d.name in self._threads and self._threads[d.name].is_alive():
                    return {"job_id": d.name, "state": j["state"], "idempotent": True}
            jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]; out = self._dir(jid); out.mkdir(parents=True)
            C.write_json_atomic(out / "job.json", {"request": req, "state": "QUEUED", "created": C.now_iso(), "idempotency_key": key})
            ev = threading.Event(); self._cancel[jid] = ev
            t = threading.Thread(target=self._work, args=(jid, out, req, ev), daemon=True, name=f"p2a-{jid}"); self._threads[jid] = t; t.start()
        return {"job_id": jid, "state": "QUEUED", "idempotent": False}

    def _set(self, out: Path, state: str, **kw):
        j = C.read_json(out / "job.json", {}) or {}
        j["state"] = state; j.update(kw); C.write_json_atomic(out / "job.json", j)

    def _work(self, jid: str, out: Path, req: dict, cancel: threading.Event):
        events = C.EventLog(out)
        try:
            with self._com:                       # one live CAD worker at a time (a second job waits in QUEUED)
                if cancel.is_set():
                    self._set(out, "CANCELLED"); events.emit("validate", "cancelled", "cancelled before start"); return
                self._set(out, "RUNNING", started=C.now_iso())
                runner = self._mock if req["worker"] == "mock" else (self._runner or _default_runner())
                res = runner(out, req, events, cancel)
                state = res.get("state", "FAILED") if isinstance(res, dict) else "FAILED"
                if cancel.is_set() and state not in C.TERMINAL: state = "CANCELLED"
                self._set(out, state, finished=C.now_iso())
        except Exception as e:      # noqa: BLE001
            events.emit("validate", "failed", f"{type(e).__name__}: {e}")
            C.write_json_atomic(out / "result.json", {"job_id": jid, "state": "FAILED", "error": f"{type(e).__name__}: {e}", "warnings": [], "artifacts": []})
            self._set(out, "FAILED", finished=C.now_iso())

    def get(self, jid: str) -> dict:
        out = self._dir(jid)
        j = C.read_json(out / "job.json")
        if j is None: raise JobError("unknown job")
        res = C.read_json(out / "result.json")
        evs = self.events(jid, 0)
        last = evs[-1] if evs else None
        return {"job_id": jid, "state": j.get("state"), "request": j.get("request"), "created": j.get("created"), "last_event": last,
                "progress": (last or {}).get("progress"), "elapsed_ms": (last or {}).get("elapsed_ms"), "cost_usd": (last or {}).get("cost_usd"), "result": res}

    def events(self, jid: str, since: int = 0) -> list[dict]:
        p = self._dir(jid) / "events.jsonl"
        out = []
        if p.is_file():
            for line in p.read_text(encoding="utf-8").splitlines():
                try: e = json.loads(line)
                except Exception: continue
                if e.get("seq", 0) > since: out.append(e)
        return out

    def cancel(self, jid: str) -> dict:
        self._dir(jid); ev = self._cancel.get(jid)
        if ev: ev.set()
        return {"job_id": jid, "cancel_requested": True}

    def artifact(self, jid: str, artifact_id: str) -> Optional[Path]:
        return C.artifact_path(self._dir(jid), artifact_id)

    def list(self) -> list[dict]:
        out = []
        for d in sorted(self.root.iterdir(), reverse=True):
            j = C.read_json(d / "job.json")
            if j: out.append({"job_id": d.name, "state": j.get("state"), "level": (j.get("request") or {}).get("level"), "created": j.get("created")})
        return out

    def join(self, jid: str, timeout: float = 30):
        t = self._threads.get(jid)
        if t: t.join(timeout)


def _default_runner():
    from .engine import run_job            # the live engine (imports CAD lazily)
    return run_job


def mock_runner_default(out: Path, req: dict, events: C.EventLog, cancel: threading.Event) -> dict:
    """Deterministic stand-in with the same events/files as the live engine; never final, labelled mock."""
    for i, st in enumerate(C.STAGES):
        if cancel.is_set():
            events.emit(st, "cancelled", "cancelled"); return {"state": "CANCELLED"}
        if st == "recording" and not req.get("recording"):
            events.emit(st, "skipped", "recording not requested", progress=(i + 1) / len(C.STAGES)); continue
        if st == "explode" and not req.get("exploded"):
            events.emit(st, "skipped", "exploded view not requested", progress=(i + 1) / len(C.STAGES)); continue
        events.emit(st, "running", C.STAGE_LABELS[st], progress=i / len(C.STAGES)); time.sleep(0.05)
        events.emit(st, "done", C.STAGE_LABELS[st], progress=(i + 1) / len(C.STAGES))
    skip = tuple(s for s, on in (("recording", req.get("recording")), ("explode", req.get("exploded", True))) if not on)
    res = C.mock_job(out, level=req["level"], n=6 if req["level"] == 3 else 8, skip_stages=skip)
    res["job_id"] = out.name; res["warnings"] = ["mock worker: preview only, no CAD was run"]; res["mock"] = True
    C.write_json_atomic(out / "result.json", res)
    return res
