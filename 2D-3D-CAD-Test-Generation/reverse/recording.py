"""Record a 3D -> 2D part run ("Record Pipeline Run" for the drawing pipeline).

The whole part run is recorded, from preflight to publish, as ONE video of the SolidWorks window (engine: OBS by default, see
``pipeline.obs_recorder``): the model opening, the drawing sheet being built, the dimensions and notes, the layout pass and the export. The recorder
never raises into the job and never moves, resizes or raises a window.

The video and its manifest are written to a scratch folder while the part runs (the engine may rebuild the part's output folder) and copied into
the part's output folder afterwards, where the UI serves them (``solidworks_recording.json`` / ``.mp4`` / poster).
"""
from __future__ import annotations

import os
import shutil
import threading
from pathlib import Path
from typing import Optional

from utils.logger import get_logger

from . import engine, state

log = get_logger()

LABELS = {"preflight": "Preflight", "stl_export": "STL export", "reference_resolution": "Reference resolution", "extraction": "Source extraction",
          "view_planning": "View planning", "native_drawing": "Native drawing", "dimensioning_layout": "Dimensions and layout",
          "comparison_correction": "Comparison and correction", "verification": "Verification", "publish": "Publish"}


def wanted(job: state.Job) -> bool:
    if (job.options or {}).get("record") is not None:
        return bool(job.options.get("record"))
    from pipeline import solidworks_recorder as swrec
    return swrec.wanted()


class PartRecording:
    """Context manager around ``engine.PartRunner(...).run()`` for one part."""

    def __init__(self, store: state.JobStore, job: state.Job, part: state.PartState, sw_app) -> None:
        self.store, self.job, self.part, self.sw_app = store, job, part, sw_app
        self.dir = store.dir(job.job_id) / "_rec" / _safe(part.part_id)
        self.rec = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._seen: set[str] = set()

    def __enter__(self) -> "PartRecording":
        try:
            from pipeline import obs_recorder
            shutil.rmtree(self.dir, ignore_errors=True)
            self.dir.mkdir(parents=True, exist_ok=True)
            sha = str(getattr(self.part, "source_sha256", "") or (self.part.reference or {}).get("source_sha256") or "")
            self.rec = obs_recorder.make_recorder(self.dir, part=self.part.part_id, run_id=f"{self.job.job_id}:{self.part.part_id}",
                                                  source_sha256=sha, sw_app=self.sw_app)
            ok = self.rec.start()
            self.store.event(self.job.job_id, "recording_started" if ok else "recording_failed", self.part.part_id,
                             engine=getattr(self.rec, "engine", "builtin"), code=(self.rec.read_manifest() or {}).get("code", ""))
            if ok:
                self._thread = threading.Thread(target=self._chapters, name="reverse-rec-chapters", daemon=True)
                self._thread.start()
        except Exception as e:          # noqa: BLE001 - a recording problem never fails the part
            log.warning("recording could not start: %s", e)
            self.rec = None
        return self

    def _chapters(self) -> None:
        while not self._stop.wait(0.4):
            try:
                for name, st in list(self.part.stages.items()):
                    if name not in self._seen and name in LABELS and st.get("status") in ("running", "completed", "passed", "ok"):
                        self._seen.add(name)
                        self.rec.mark(name, LABELS[name], st.get("status", "running"))
            except Exception:           # noqa: BLE001
                continue

    def __exit__(self, et, ev, tb) -> bool:
        try:
            self._stop.set()
            if self.rec is None:
                return False
            outcome = {"completed": "completed", "review_required": "completed", "failed": "failed", "canceled": "cancelled"}.get(self.part.state, "completed")
            if et is not None:
                outcome = "failed"
            if hasattr(self.rec, "final_hold_s") and outcome == "completed":
                import time
                time.sleep(min(2.0, float(self.rec.final_hold_s)))        # the finished sheet stays in frame briefly
            self.rec.stop(outcome=outcome, error=(f"{et.__name__}: {ev}" if et else ""))
            self._publish()
        except Exception as e:          # noqa: BLE001
            log.warning("recording could not be finished: %s", e)
        return False

    def _publish(self) -> None:
        out = engine.part_dir(self.store.dir(self.job.job_id), self.part.part_id, self.part.config)
        out.mkdir(parents=True, exist_ok=True)
        for name in ("solidworks_recording.mp4", "solidworks_recording_poster.jpg", "solidworks_recording.json"):
            src = self.dir / name
            if src.is_file():
                tmp = out / (name + ".tmp")
                shutil.copy2(src, tmp)
                os.replace(tmp, out / name)
                try:       # listed as artifacts of the part: the Files tab, the player and the download links use them
                    rel = (out / name).relative_to(self.store.dir(self.job.job_id)).as_posix()
                    self.part.artifacts[name] = rel
                except ValueError:
                    pass
        m = (self.rec.read_manifest() or {}) if self.rec is not None else {}
        shutil.rmtree(self.dir, ignore_errors=True)
        self.store.event(self.job.job_id, "recording_" + str(m.get("status", "done")), self.part.part_id, frames=m.get("frames"),
                         duration_s=m.get("duration_s"), code=m.get("code", ""))


def _safe(s: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in str(s))[:80] or "part"
