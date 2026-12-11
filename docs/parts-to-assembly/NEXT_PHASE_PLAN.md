# Parts to Assembly: next-phase design plan (v16.1)

Status of v16 (2026-12-11): Level 3 VERIFIED / 76.67, Level 4 VERIFIED / 100.0 (separate evaluator). This plan closes the gaps v16 reported, in dependency order. Every item has a measurable exit gate; nothing is tuned to the reference.

## Architecture recap
validate -> drawing evidence (OpenAI + deterministic) -> B-rep descriptors -> BOM mapping -> numerical placement solver -> frame fit -> rank-based mate compiler -> native SolidWorks build/verify -> native exploded view -> exports -> evaluator (separate stage).

## Gaps and design

| # | Gap found in v16 | Design | Exit gate |
|---|---|---|---|
| 1 | v16 reported Level 3 pose 4/12 and attributed it to an unstated hole-subset choice. **Root cause found while executing this plan:** the hub has exactly four holes, all used (no subset choice); the offset was the evaluator aligning the reference with 24 axis rotations and centroids only, which cannot see a turn about a shared axis. v16's explanation was wrong. | (a) `score.align_and_match` refines the rotation over all matched centroids (rigid Kabsch, proper rotations, accepted only if total cost drops); re-scoring the frozen v16 outputs gives pose 12/12. (b) The detector stays as a general guard: new `ambiguity.py`: after the solve, find hole patterns (>=3 bores, same radius, parallel axes) where only some holes are used by a coaxial fastener/boss. Record an `assumptions` entry per pattern (part, radius, holes available/used, "subset not stated by inputs"). Never changes the pose; never reads the reference. | Frozen v16 L3 re-scored: pose 12/12 (score 90.0); detector reports nothing on L3/L4 (correct: no unused equivalent holes); unit tests for the detector and for the Kabsch refinement. |
| 2 | Drawing statements of kind `contact` ("flange faces meet", "nuts seat below") were never measured, so Level 3 drawing compliance was unmeasured (0/10). | `dimension_checks` also measures each resolved `contact` record on the solved model (exact minimum distance, tolerance 0.05 mm) and reports it with id and text. | L3 `QA/dimension_checks.json` non-empty, all pass; evaluator no longer lists drawing compliance as unmeasured. |
| 3 | Native "Animate Explode" observation measured 0 mm travel; the gate passed on viewport change alone. | The explode report states per-animation component travel and an explicit `limitations` list; an animation with travel <= 1 mm is reported as "toggle verified, animation not observed moving", never as a verified animation. | `QA/explode_report.json` carries `animation_evidence` + `limitations`; docs and final report repeat it. |
| 4 | Pack and Go API fails on this install. | Keep the verified flat-copy + `ReplaceReferencedDocument` fallback; report it as a limitation (already gated by reopen). No change. | Documented. |
| 5 | JS unit / e2e suites were not rerun after v16 edits. | Rerun `FINAL_UI` JS unit; e2e for the new tab. | Counts recorded in the test report. |
| 6 | The UI job runner had only been exercised with the mock worker. | Smoke the real runner path in-process (`JobManager` + `engine.run_job` on Level 3 with `--no-record`-equivalent options is too slow for CI): verify the import path and request contract by test. | Test that `JobManager._default_runner()` returns `engine.run_job` and that its signature accepts the manager's call. |

## Execution order
1 -> 2 -> 3 (code + offline tests) -> docs/STATE -> regression -> live re-run of Level 3 then Level 4 with OBS (old Output moved aside, never deleted) -> freeze -> separate evaluation -> commit and push.

## Non-goals
No benchmark-specific constants, no reference reads before the freeze, no claim of generality beyond the synthetic CC0 set, no claim of manufacture readiness.

## Execution result (2026-12-11)
Items 1-3 and 5-6 executed; item 4 unchanged by design. Additional defects found by running the real UI and closed: COM init on the worker thread, mesh path resolution, blank Status/Mates cells, distance-reading ambiguity. Final live results and the disclosure about the evaluator alignment fix are in `docs/test-reports/2026-12-11-parts-to-assembly-test-report.md`.

## Remaining backlog (not done)
- Observe native "Animate Explode" moving components (UI automation of the Animation Controller): currently reported as a limitation.
- Parts-to-Assembly on real (non-synthetic) assemblies: untested; needs a real parts folder + assembly drawing.
- A second live job while one is running queues (by design); no priority scheduling.
