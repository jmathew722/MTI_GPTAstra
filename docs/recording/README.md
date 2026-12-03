# Recording the SolidWorks window ("Record Pipeline Run")

Two engines, one interface (`pipeline/obs_recorder.py::make_recorder`):

| Engine | What it is | When |
|---|---|---|
| `obs` | OBS Studio 33 (Window Capture, Windows Graphics Capture) controlled over obs-websocket | default (`auto`) when OBS is installed |
| `builtin` | the original PrintWindow recorder (`pipeline/solidworks_recorder.py`) | fallback, labelled, or forced |

Choose with `GPTASTRA_RECORD_ENGINE=obs|builtin|auto` (default `auto`). The UI shows the engine that will be used next to the **Record Pipeline Run** checkbox
(`GET /api/recording/capability` -> `engine`, `obs`, `reason`).

## Where it records

* **3D -> 2D**: tick **Record this run as a video** in Setup > Drawing quality (or send `record=true` with `POST /api/reverse/jobs`). Every part of the job gets its own
  video of the whole part run (preflight to publish). It is listed under Files and plays in the page.
* **2D -> 3D**: `--record-solidworks` / the run option, as before (the SolidWorks build). The same engine selection applies.

Files per part: `solidworks_recording.mp4`, `solidworks_recording.json` (details, chapters, validation), `solidworks_recording_poster.jpg`.

## One-time setup

```powershell
winget install --id OBSProject.OBSStudio -e --scope user      # OBS Studio (portable layout, no admin)
python -m pipeline.obs_recorder setup                          # creates the dedicated "SolidFlow" profile, scene collection and websocket settings
python -m pipeline.obs_recorder status                         # which engine will be used and why
python -m pipeline.obs_recorder quit                           # stop the OBS this tool started
```

* OBS runs in `--portable` mode: its settings live in the OBS install folder, **not** in `%APPDATA%\obs-studio`, so your own OBS is untouched.
* The websocket port and a random password are in `2D-3D-CAD-Test-Generation/config/obs/obs_local.json` (gitignored; never printed or logged).
* On the first start Windows may ask whether OBS may use the network (obs-websocket listens on every interface). **Cancel / Block is fine**: the recorder only
  uses the loopback address.
* Needs `websockets` (in `requirements.txt`) and `imageio-ffmpeg` (already required) for the mp4 remux. No other dependency.

## Guarantees and limits

See [OBS_RECORDING_PLAN.md](OBS_RECORDING_PLAN.md). In short: one validated window, native resolution, nothing moved, resized or raised (a minimised window is restored
without activation and reported), every recording checked against the run (`OBS_TOO_SHORT`, `OBS_BLACK`), a failed recording never fails the run, no audio.
Windows opened by SolidWorks as separate top-level dialogs are not part of the captured window.

## Check a batch

```powershell
cd 2D-3D-CAD-Test-Generation
python tools\obs_batch_check.py --base http://127.0.0.1:8291 --out ..\outputs\recording_obs_<date>\run1 PART1.SLDPRT PART2.SLDPRT ...
```

It submits the parts through the UI API with recording on, downloads each video through the same file route the UI uses, reads it back, saves sample frames and writes
`results.md`. Results of the acceptance run: [README.md, Acceptance run](README.md#acceptance-run-2026-12-03).

Tests: `tests/test_obs_recorder.py` (22, fake OBS) and `FINAL_UI/tests/e2e/tests/40-obs-recording.spec.ts` (live part needs `OBS_LIVE=1 OBS_PART=<.SLDPRT>`).

## Acceptance run (2026-12-03)

Windows 11 at 125 % scaling, SOLIDWORKS 2025 Student Edition (window 1904x1020), OBS Studio 33.0.1 (`winget install OBSProject.OBSStudio --scope user`).
Raw artifacts are git-excluded under `outputs/recording_obs_20261203/`; sample frames are in [evidence/](evidence/).

### Before / after on the same part (A001151E, 3D -> 2D, same pipeline)

| | Old recorder (`builtin`, PrintWindow) | OBS (WGC) |
|---|---|---|
| Picture size | **1536x822** (window is 1904x1020) | **1904x1020** |
| Missing | right task pane, right of the model, status bar, bottom of the sheet | nothing |
| Frame rate | 15 fps, **49 captured of 1060 encoded** (rest repeats) | 30 fps constant, real frames |
| Burned-in overlay | yes | none |
| Changes the user's window | yes when its camera step runs (maximise, hide design tree) | never |
| Covers the 3D -> 2D run | no recording existed | yes (preflight to publish) |

Frames: [old](evidence/compare_old_builtin_115C.jpg), [new](evidence/compare_new_obs_115C.jpg). The old recorder was measured with `GPTASTRA_RECORD_CAMERA=0` so the open document was not touched.

### Five parts, 3D -> 2D through the UI API, recording on (job `r3d_b302bdc10967b92e`, Standard mode, $0.00)

| Part | 3D -> 2D | run s | SLDDRW | PDF | video | frames | fps | video s | video - run | black s | verified |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A001151E (115C) | review_required | 67.4 | yes | yes | 1904x1020 | 2083 | 30 | 69.43 | +2.03 | 0.0 | yes |
| A001161E (116-C) | review_required | 44.9 | yes | yes | 1904x1020 | 1409 | 30 | 46.97 | +2.07 | 0.0 | yes |
| A001171E (117-C) | review_required | 110.4 | yes | yes | 1904x1020 | 3372 | 30 | 112.40 | +2.00 | 0.0 | yes |
| A001211E (121-B) | review_required | 64.3 | yes | yes | 1904x1020 | 1992 | 30 | 66.40 | +2.10 | 0.0 | yes |
| A001341E (134B) | review_required | 70.7 | yes | yes | 1904x1020 | 2182 | 30 | 72.73 | +2.03 | 0.0 | yes |

Every video is the run's length plus the 2 s final hold, the whole SolidWorks window at native size, no other application, constant 30 fps, 0 dropped frames, the window never re-bound, no black frames
(every frame tested; 361-706 frame-to-frame changes per video). All five drawings end `review_required` (the normal draft state); this run tests the recording, not drawing quality.
The real UI path (checkbox, run, Files tab player) is `tests/e2e/tests/40-obs-recording.spec.ts` test B: [screenshot](evidence/obs-live-4-recording-in-files.png).

### Defects found and fixed on the way

1. OBS opened its auto-configuration wizard on first start (a modal that blocks recording): `user.ini` is seeded (`FirstRun=true`).
2. The mp4 was half the run's length: `StopRecord` answers before OBS finishes the mkv; now wait until the file stops growing, and remux video only.
3. `CreateInput` failed on the second run ("source already exists"): the source is reused.
4. 0.4-0.5 s of black at every document open/close (2.2-3.7 s per video): re-binding the window on each title change restarted the capture; now only when OBS reports the window lost.
5. 0.3 s of black at the start in 3 of 5 videos: first-frame check before `StartRecord` plus a 1 s settle.
6. The 3D -> 2D page stopped refreshing when the part ended, so the video never appeared: it keeps refreshing (<= ~2.5 min) until the recording is listed.
7. The poster was the idle window after the run: now a frame ~60 % into the video.

### Limits

* Windows asks once whether OBS may use the network (its websocket listens on all interfaces). I closed the prompt (= blocked); the recorder only uses `127.0.0.1` and works.
* A minimised SolidWorks window is restored without activation (`OBS_MINIMIZED`). Separate top-level dialogs are not part of the captured window.
* OBS stays running after a recording; stop it with `python -m pipeline.obs_recorder quit`.
* 2D -> 3D with OBS is wired (`ir_pipeline` uses `make_recorder`) and unit-tested with a fake OBS; a live 2D -> 3D OBS recording was **not** run (it needs a paid planner call).
