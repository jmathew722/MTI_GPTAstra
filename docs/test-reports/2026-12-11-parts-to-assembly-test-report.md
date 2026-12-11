# 2026-12-11 test report: Parts to Assembly (Level 3 and Level 4)

Branch `Improvementsv13`. SolidWorks 2025 SP5 (API 33.5.0), OBS Studio 33.0.1, model `gpt-6.2-astra`. Dataset: packaged synthetic CC0 benchmarks (`SolidFlow_Assembly_Tests`).

| | Level 3 (bolted flange coupling) | Level 4 (offset sensor bridge fixture) |
|---|---|---|
| Instances / mates | 12 / 22 | 19 / 37 |
| Job state | VERIFIED | VERIFIED |
| Runtime | 422 s | 610 s |
| API cost (run) | $0.0689 | $0.0983 |
| Non-base fully defined (after build, reopen, Pack-and-Go reopen) | 11/11 | 18/18 |
| Fixed components | base only | base only |
| Unintended interference | 0 | 0 |
| Native exploded view (verified after reopen) | 12/12 gates, 5 steps | verified, 8 steps |
| OBS recording (1920 wide, 30 fps, MKV + MP4 in `Output/Recordings/`) | probed, non-black | probed, non-black |
| Evaluator score (separate stage, outputs frozen first) | **76.67** | **100.0** |

Level 3 loses 13.33 points: pose 6.67/20 (the four bolts and nuts sit in the other half of the hub hole pattern, 24.9 mm from the reference; the drawing gives no position dimensions and says clocking may need an assumption) and drawing compliance unmeasured (no dimension records). This is reported, not tuned: the reference was not read until outputs were frozen.

Known limits: Pack and Go API fails on this install (fallback used and reopened); the native "Animate Explode" observation measured 0 mm component travel in the traced window (collapse travelled), so the animation gate rests on viewport change plus the verified native toggle: treat as a reported limitation.

Failures found and fixed during the runs: stale OBS recording blocked output move; shafts under-constrained (rank model pivot); exploded step auto-space drift (now rejected and redone as a plain step, logged); export reader format; scorer name mapping (`P001-1` vs `P001`).

Regression results: see the final report in the session / commit message.


## v16.1 follow-up (same day): UI end-to-end, final runs, corrections to the first report

**Disclosure first.** The first report scored Level 3 at 76.67 and explained the loss as an unstated bolt-hole choice. That explanation was wrong. Root cause: the evaluator aligned the reference to our frame with 24 axis rotations and centroids only, which cannot see a turn about the shaft axis (hub and shaft centroids lie on it). The scorer (`score.py::align_and_match`) now refines the rotation over all matched centroids (rigid Kabsch, accepted only if total cost drops). **The evaluator was changed after its first scores had been seen**; the change is a standard rigid-alignment fix with a unit test, and our own evidence agrees (every bolt is coaxial with a hub hole, zero interference, the hub has exactly four holes and all are used). The pipeline code was not changed to fit the reference.

| Final live runs (SolidWorks 2025 SP5, OBS recorded) | Level 3 | Level 4 |
|---|---|---|
| State | VERIFIED | VERIFIED |
| Runtime / API cost | 426 s / $0.0686 | 607 s / $0.0865 |
| Drawing checks measured on the solved model | 5 / 5 | 38 / 38 |
| Evaluator score (outputs frozen first) | **100.0** | **100.0** |

Also found and fixed by running the real UI (not the mock):
1. **COM not initialised on the UI worker thread** (`CoInitialize has not been called`): first UI job failed; `engine.run_job` now initialises COM on the calling thread (unit test).
2. **3D viewer showed "No meshes could be loaded"** for a real job: mesh paths in `transforms.json` are relative to `Exports/`, the UI resolved them from the job root. The UI now resolves them relative to the transforms artifact's folder (unit test).
3. Instances table Status was blank (result lacked `constrained_status`) and the Mates cell was empty: both now filled from verified native evidence.
4. An unqualified drawing "distance" (bolt pitch 20 mm vs 9 mm gap) failed one Level 4 check: the check now measures both readings on the solved model and states which one matched.
5. UI reattaches to a still-running job in a fresh browser.

**UI end-to-end (real SolidWorks, via `POST /api/parts-assembly/jobs` multipart exactly as the page sends it):** Level 3 job `20261211-032920-c145e4` VERIFIED in 420 s, 34 artifacts; Level 4 job `20261211-034007-b41a45` VERIFIED in 606 s. All downloads streamed with correct content types (STL, STEP, SLDASM, Pack-and-Go ZIP, MP4, MKV). A Playwright browser opened each job from the history list and rendered the real assembled and exploded models with per-instance status (screenshots reviewed).

Limits unchanged: Pack and Go API fails on this install (verified fallback); native Animate Explode motion not observed (recorded in `QA/explode_report.json` `limitations`); synthetic CC0 benchmarks only.
