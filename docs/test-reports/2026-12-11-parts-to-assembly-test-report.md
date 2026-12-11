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
