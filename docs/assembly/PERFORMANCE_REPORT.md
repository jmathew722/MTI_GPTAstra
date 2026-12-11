# Performance report (v15.2)

Measured 2026-12-10 on: Windows-11-10.0.26300-SP0, Python 3.12.10, 16 logical CPUs. Reproduce: `python tools/assembly_perf.py --out docs/assembly/evidence/perf_backend.json`, `node FINAL_UI/tests/e2e/helpers/ui_perf.js <url> <out.json>`, `python tools/assembly_live.py`. Raw data: `evidence/perf_backend.json`, `evidence/perf_ui.json`, `evidence/summary.json`. No paid calls.

## 1. Mate solver scaling (found and fixed by this measurement)

The first measurement showed the independent solver was too slow: **10 instances 1979 ms, 20 instances 12 578 ms** (and a 30-instance solve took 66 s under the profiler). Causes: the finite-difference Jacobian rebuilt and re-validated every instance's pose for every column, and one connected pass was O(mates^2). Fixes in `pipeline/assembly/solver.py`: rebuild only the perturbed instance, skip the rotation validity check for rotations the solver built itself, a 3-vector cross product, and **independent groups are solved separately** (`_partitions`; grounded instances do not connect groups). `tests/test_assembly_core.py::test_independent_groups_are_solved_separately_with_the_same_answer` proves the answer is unchanged (same DOF, same poses to 1e-6).

| Instances | Mates | Median (ms) | p95 (ms) | Converged |
|---|---|---|---|---|
| 10 | 19 | 246.22 | 257.04 | True |
| 20 | 38 | 491.47 | 493.34 | True |
| 50 | 95 | 1224.67 | 1273.04 | True |
| 100 | 190 | 2461.42 | 2473.38 | True |
| 200 | 380 | 4940.97 | 4969.93 | True |

The sizes are k side-by-side copies of the 10-instance `bolted_plate` (independent groups). **A single connected group still costs O(mates^2) in the incremental conflict / redundancy pass; a connected 100-instance assembly was not measured.** Real assemblies are usually one connected group, so treat the 10-instance figure (about 0.25 s) as the reference and expect growth beyond a few dozen connected instances.

## 2. API latency (in-process, FastAPI TestClient, mock worker)

| Call | n | p50 (ms) | p95 (ms) |
|---|---|---|---|
| GET /api/assemblies/capability | 30 | 2.7 | 3.75 |
| GET /api/assemblies/fixtures | 30 | 4.63 | 4.93 |
| POST analyze (bolted_plate, 10 inst) | 20 | 431.16 | 453.16 |
| POST weldments/analyze (T-junction) | 20 | 3.6 | 13.04 |
| POST weldments/analyze + reference | 10 | 17.22 | 19.03 |
| GET weldments/profiles | 30 | 2.63 | 3.25 |
| mock run end-to-end (bolted_plate) | 8 | 2676.93 | 2771.33 |

A mock run end to end is dominated by the CadQuery reference build of the 10 components and the reference interference check, not by the API.

## 3. Weldment analysis

| Step | p50 (ms) | p95 (ms) |
|---|---|---|
| t_junction (2 members): paths + trim + cut list | 0.98 | 1.95 |
| t_junction: independent reference solids | 14.83 | 14.91 |
| miter_frame (4 members): paths + trim + cut list | 2.15 | 2.38 |
| miter_frame: independent reference solids | 75.7 | 82.55 |
| frame (5 members): paths + trim + cut list | 2.69 | 3.01 |
| frame: independent reference solids | 22.81 | 23.11 |

## 4. UI (headless Chromium 1440x900, real server, 8 cold loads, 5 mock runs)

| Measure | Value |
|---|---|
| Assembly page ready (run button visible and session set), p50 / p95 | 386 / 529 ms |
| DOMContentLoaded p50 | 337 ms |
| First contentful paint p50 | 92 ms |
| Transferred on a cold load (all resources) | 2419 KB |
| Click Run (mock, bolted_plate) to 'Completed', p50 | 2584 ms |

## 5. Live SolidWorks 2025 SP5 (full orchestrator, one run per fixture)

| Fixture | State | Seconds | Components / mates |
|---|---|---|---|
| concentric_pin | completed | 21.7 | 2 / 2 |
| offset_bracket | completed | 23.0 | 2 / 3 |
| bolted_plate | completed | 57.6 | 10 / 19 |
| nested_assembly | completed | 31.2 | 3 / 4 |
| movable_hinge | completed | 29.8 | 3 / 4 |
| conflicting_mates | completed | 16.6 | 2 / 1 |
| redundant_mates | completed | 17.9 | 2 / 2 |
| missing_config | needs_input | 0.5 | - / - |
| interference | completed | 15.7 | 2 / 0 |
| intended_contact | completed | 16.0 | 2 / 0 |
| press_fit | completed | 16.6 | 2 / 0 |

OBS recording overhead: `bolted_plate` took 57.6 s without and 75.8 s with the recording (the recorded run includes starting OBS and a 2 s final hold); one measurement each, so treat it as indicative. The weldment live runs took 19-24 s each (`miter_frame` 18.8 s, `t_junction` 21-24 s).

## 6. Not measured
- A connected assembly above 10 instances (see section 1).
- Memory use; browsers other than Chromium; GPU rendering of the 3D viewer (headless uses software GL).
- Concurrent runs: SolidWorks runs are serialised by a lease (one at a time).
