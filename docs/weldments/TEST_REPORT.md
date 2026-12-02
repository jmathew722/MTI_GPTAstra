# Weldments test report (2026-12-02)

Machine: Windows 11, SolidWorks 2025 SP5 open and ready, Python 3.12 (system, and `FINAL_UI/.venv`). No API call was made (cost $0.00): every run used a hand-authored plan; vision extraction was not exercised.

## Automated (commands, all from the repo)

| Suite | Command | Result |
|---|---|---|
| Baseline, before any edit | `cd 2D-3D-CAD-Test-Generation && PYTHONUTF8=1 python -m pytest tests -q` | **1601 passed, 67 skipped, 0 failed** (331 s) |
| After the port and the new package | same | **1748 passed, 68 skipped, 0 failed** (226 s) |
| Weldment unit tests (included above) | `python -m pytest tests/test_weldments.py -q` | 41 passed |
| Branch tests ported (included above) | `tests/test_ir_weldment.py test_member_score.py test_plan_checks.py test_staged.py test_weldment_members.py` | all pass |
| UI server incl. weldment API | `cd FINAL_UI && .venv/Scripts/python.exe -m pytest tests/server -q` | **180 passed** (14 are `test_weldments_api.py`; 166 existing, all still pass) |
| Markdown links | `python scripts/maintenance/check_md_links.py` | no broken links |

The +147 passed are the ported branch tests (weldment IR, member score, plan checks, staged, weldment members, the branch's updated extractor / planner / defaults / expr / compile / mti tests) and `test_weldments.py`.
Two test edits were needed because of deliberate non-ports: the planner pin assertions stay at `gpt-6-astra` (the branch's GPT-6.2 pin was not ported), and `tests/test_ir_compile_solidworks.py` keeps both sides' tests.
Not run: UI unit (node) and Playwright suites (frontend is fork B's; pre-existing failures there are recorded in STATE.md).

What the weldment tests cover: IR schema + old-version refusal, duplicate / dangling ids, specification gate; store (deterministic ids, sealing, relative paths, hashes, traversal rejection, registered-only artifacts, sequenced replayable sanitized events);
orchestrator with the mock worker (happy path, monotonic progress, needs_input -> correction -> new revision, invalid fixture that cannot pass, cancel before and during a run, worker failure + retry, sealed revision, unsupported profile);
scoring (unknown is never pass, critical unknown -> provisional, critical failure blocks, weld size never assumed, contact is not a weld, native checks pass only with native evidence, stale mesh and fused body rejected);
corrections (new revision, old byte-identical, stale 409, wrong `old`, invalid result, weld-only reuse by hash, correction cannot flip a failing check); STL parser and independently expected bounds; API through TestClient (status, SSE replay, artifacts, 404/409/422, flag off).
Expected values (5 pieces; 3 x 21 x 27 in box; 2 + 3 pieces by length) come from the fixture's stated dimensions, not from the code under test.

## Native (real SolidWorks), `weldment_run.py --worker solidworks`

All built with Weldment feature + Structural Members, saved, **closed, reopened from disk**, interrogated, STL exported from the reopened document, STL parsed. Artifacts under `FINAL_OUTPUTs/weldments/<run>/rev-NNN/` (`native/*.SLDPRT`, `mesh/model.STL` + `model.stl.json`, `cut_list/`, `validation/validation_report.json`, `manifest.json`).

| Run | Plan (stated dimensions) | Native result | Expected independently |
|---|---|---|---|
| `w-00b0b930-001` rev 1 | 27 x 21 in frame, 3 x 3 x 0.25 square tube, 1 cross bar (5 members) | 5 bodies, volume 256.32 in3, STL 1600 triangles, extents 685.8 x 76.2 x 533.4 mm, cut list (2 x 27 in, 3 x 15 in), 0 rebuild issues | 5 pieces; 27 x 3 x 21 in = 685.8 x 76.2 x 533.4 mm; volume 2 x 27 + 3 x 15 = 99 in x 2.58905 in2 (tube section table, measured live in E046) = 256.31 in3 |
| `w-d92a1665-001` rev 1 | 36 x 24 in frame, 4 x 2 x 0.25 rectangular tube, 2 cross bars (6 members) | 6 bodies, 352.11 in3, 1920 triangles, 914.4 x 50.8 x 609.6 mm, cut list (2 x 36 in, 4 x 16 in) | 36 x 2 x 24 in = 914.4 x 50.8 x 609.6 mm; 136 in of tube x 2.5891 = 352.1 in3 |
| `w-d92a1665-001` rev 2 | correction: cross bar 1 moved 2 in (`instances[Cross-bar-1].start[0]/end[0]`, -6 -> -4) | full native rebuild, new SLDPRT hash `7d11108e6400` vs `18d59bad2793`, same box and volume (a bar moved inside the frame), rev 1 untouched (state, hash) | geometry change -> full rebuild, as the invalidation rule says |
| API run (temp store) | same 27 x 21 plan through `POST /api/weldments/runs` | `completed_with_warnings`, score 95.0, 5 bodies, `GET .../model.stl` 200 with `X-Stl-Final: true` | - |

All verdicts: `completed_with_warnings`, score 95.0, no critical failure. The only non-pass checks are the four weld-size checks (`JNT-J*-weld-size`: `unknown`, the fixture states no size and none was assumed) and the weld-model checks `not_applicable`.
STL notes recorded in `model.stl.json`: unit inferred as **mm** by scale against the native box; SolidWorks translated the mesh to positive space (bounds start at 0) while the native box is centered; SolidWorks default tessellation (not changed). The STL is a union of touching bodies: it has 2 welded-vertex components and is not edge-closed, which is expected for butt-jointed members and is reported, not asserted as watertight.
After all runs `GetDocumentCount` = 0 (no document left open), the lease file is gone, and the SolidWorks session was left as found.

## Not tested / pending (named, not claimed)

- **Vision extraction of a real weldment drawing** (`--drawing`): paid, and none of MTI's weldment drawings (SB18956 / SB18461 / SB18966) are in this repository (`MTI_BENCH_DATA` is unset). The extractor path (`extract.py`) is covered only by import and by `plan_to_ir` logic through the plan tests; it has never produced an IR from a live drawing.
- **Practice weldments**: none exist in `data/inputs`; the two frames above are the practice weldments, hand-authored (`pipeline/weldments/fixtures.py`).
- **Cancellation during a native build**, queueing of two simultaneous SolidWorks runs: implemented (lease, `worker.queue`), unit-tested only with the mock worker.
- **SLDASM output**, **modeled welds**, profiles other than ANSI-inch tube: not built (limits documented).
- **Frontend** (routes, viewers, tabs): fork B. No screenshot was taken here.
