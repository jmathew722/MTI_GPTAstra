# OBS recording: plan

Status: implemented 2026-12-03 (branch `ImprovementsV10`). Results of the five-part acceptance run: [README.md, Acceptance run](README.md#acceptance-run-2026-12-03).

## 1. What was wrong with the old recording (measured, not guessed)

Measured on this machine (Windows 11, display scaled to 125 %, SOLIDWORKS 2025 maximised at 1920x1080 physical pixels), 10 s of the live window with the
built-in recorder (`pipeline/solidworks_recorder.py`, backend `printwindow`), evidence in `outputs/recording_obs_20261203/baseline_old/`:

| # | Defect | Evidence | Cause |
|---|---|---|---|
| 1 | **The video is cropped.** The right-hand task pane, the right part of the model and the status bar are missing. | Output `1536x822`; the window is 1904x1020 | The Python process is DPI-unaware, so Win32 reports the *virtualised* window rectangle (1536x864 of 1920x1080) and PrintWindow renders only that part. |
| 2 | **Only the 2D->3D build is ever recorded.** The 3D->2D pipeline (opening the part, building the sheet, dimensions, layout, export) had no recording at all. | `grep record reverse/*.py` finds nothing; the recorder is wired only into `ir_pipeline` | The recorder was designed around the `compile_solidworks` hooks (`on_ready`, `on_built`). |
| 3 | **It changes the user's window.** It maximises SolidWorks, hides the design tree and re-frames the camera, then restores them. | `solidworks_camera.CameraController.prepare/restore` | It needs a good-looking viewport, so it edits the session it records. |
| 4 | **Frames are repeats.** 156 of 157 frames were "held" copies of the first one. | manifest `held_frames: 156` | PrintWindow of an OpenGL window is ~63 ms per grab; the loop repaints and re-encodes the previous picture. |
| 5 | **Overlay burned into the picture** ("SolidWorks build", a clock). | poster frame | `_overlay()` draws on every frame. |

User-visible symptoms: "not capturing the full recording", a different framing from the real window, and (with the older approach) the picture
jumping between windows when another window was in front.

## 2. Design

OBS Studio 33.0.1 (installed with `winget install OBSProject.OBSStudio`, user scope, portable layout) records the SolidWorks window with its
**Window Capture source, method "Windows Graphics Capture" (WGC)**. WGC captures the window's own surface at native resolution, with no focus, no raising,
no resizing, no cursor, and it keeps recording when another window covers SolidWorks.

```
pipeline run (2D->3D build  |  3D->2D part run)
   |  make_recorder(engine = obs | builtin | auto)       pipeline/obs_recorder.py
   v
ObsRecorder.start()
   1. find + validate ONE window: main window of the SolidWorks process that is running the pipeline   (validate_window: pid, exe, class, visible, unowned)
   2. ensure_running(): start OBS if its websocket does not answer (portable, minimised WITHOUT activation, own profile "SolidFlow")
   3. scene "SolidFlow" with ONE window_capture source bound to  "<title>:<class>:<exe>"  (method WGC, cursor off, client_area off)
   4. canvas = the source's native size (even numbers, long edge <= 2560), source scaled "inner" into it, 30 fps
   5. StartRecord  -> first-frame check (GetSourceScreenshot must not be black)
   watcher thread (1 s): follow title changes (the title changes whenever the active document changes) by updating the same source;
                         note a lost window; never move/resize/raise anything
ObsRecorder.stop()  (always, in finally)
   StopRecord -> wait until OBS has finished writing the mkv -> remux to mp4 (video only, no audio) -> read back -> publish atomically
   -> manifest solidworks_recording.json (+ poster)
```

Control channel: **obs-websocket v5** (built into OBS 28+), implemented with a 100-line client on the `websockets` package already required by the UI
(no new dependency). Port and password live in `config/obs/obs_local.json` (generated on first use, gitignored), are written into OBS's own portable
config, and are never logged or printed.

Isolation: OBS runs with `--portable`, so its profile, scene collection and websocket settings live in the OBS install folder
(`<install>/config/obs-studio`), not in `%APPDATA%\obs-studio`. A user's own OBS is untouched.

### Rules

* **Never moves, resizes, raises or activates a window.** One documented exception: a *minimised* SolidWorks window has no surface; it is restored
  **without activation** and the manifest carries the warning `OBS_MINIMIZED`.
* **One window only.** No desktop, monitor, region or foreground-window capture. The source is bound to the validated window; the watcher keeps it
  bound across title changes and flags `OBS_WINDOW_LOST` if the window closes (the recording is then `partial`).
* **Never fails or blocks the run.** Every failure becomes a manifest status + code (`recording_failed`, `partial`, `skipped`) that the UI shows; the part
  build or drawing run is unaffected. `stop()` is called from `finally` / `__exit__`.
* **Honest validation before publication** (`probe_video`): size, fps, frame count, duration against the run's elapsed time (`OBS_TOO_SHORT` when it is
  shorter than 90 % of the run), black share of nine evenly spaced frames (`OBS_BLACK`), distinct samples. Status is `ready` only when all pass.
* **Fallback is labelled.** `GPTASTRA_RECORD_ENGINE=auto` (default) uses OBS when installed and reachable, otherwise the built-in recorder and says so
  (`/api/recording/capability` -> `engine`, `reason`). `obs` and `builtin` force an engine. The built-in recorder is unchanged.
* **No audio** is ever recorded into the published video.

### Special cases

| Case | Handling |
|---|---|
| Window minimised | restored without activation, warning `OBS_MINIMIZED`; if it is minimised later the frames show the last picture (reported by the duration/black checks) |
| Another window in front | WGC records the window regardless; nothing is brought forward |
| DPI scaling (125 %) | OBS reports the *physical* size of the window (1904x1020); the canvas follows it, so nothing is cropped |
| Multi-monitor / window dragged to another screen | WGC follows the window; the canvas size is fixed at the start, the source is scaled "inner" into it (letterboxed, never cropped) |
| Window resized during the run | same: scaled inner into the fixed canvas |
| Tool dialogs / pop-ups owned by SolidWorks | drawn inside the SolidWorks window surface or as separate owned windows; separate dialogs are not part of the captured window (documented limitation) |
| OBS not installed / not reachable / wrong password | `OBS_NOT_INSTALLED`, `OBS_NOT_REACHABLE`, `OBS_AUTH`; auto falls back to the built-in recorder |
| First launch of OBS | `user.ini` is seeded (`FirstRun=true`) so the auto-configuration wizard (a modal that blocks recording) never opens; Windows may ask once whether OBS may use the network (obs-websocket listens on all interfaces): **Cancel/Block is fine**, the recorder uses the loopback address |

## 3. Where it is wired

| Pipeline | Hook | Output |
|---|---|---|
| 2D->3D (`--record-solidworks`, UI "Record Pipeline Run") | `ir_pipeline.py` uses `obs_recorder.make_recorder`; `on_ready` starts, `on_built` ends after a short hold (before STL export) | `solidworks_recording.mp4/.json/_poster.jpg` in the part output |
| **3D->2D (new)** | `reverse/jobs.py::run_job` wraps `PartRunner.run()` in `reverse/recording.PartRecording` when the job option `record` is set (UI checkbox **Record this run as a video** under Drawing quality, API field `record`) | the same three files in the part's output folder, registered as artifacts and played under Files |

## 4. Acceptance

Five simple parts, 3D->2D through the UI API with recording on (OBS), videos verified: full duration of the run, SolidWorks window fully in frame at native
size, no other application, steady frame rate, no black frames, playable in the UI. Before/after against the old recorder on one part. See [README.md, Acceptance run](README.md#acceptance-run-2026-12-03).
