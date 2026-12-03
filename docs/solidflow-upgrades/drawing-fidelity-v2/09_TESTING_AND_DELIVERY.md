# Implementation, tests and final delivery

## Phase gates
A. Baseline: inspect git status, repository architecture, existing tests, dependency versions, SolidWorks installation and source fixture availability. Save baseline run artifacts; record unrelated user changes and do not overwrite.
B. Contracts/extraction: implement schema, reference extraction, model analyzer and matching; unit tests first.
C. Native generation: hidden views and annotations, live rebuild and attachment verification. Test exact source wording and CAD-derived supplemental radius.
D. Layout/QA: deterministic optimizer, scoring, correction, exports and integration tests.
E. UI: existing route, progress, results and export integration; browser/UI tests and live demo.
F. End-to-end: actual A001151E original PDF + matching part; at least one other simple part with PDF, one CAD-only part, and one batch. Re-run existing 2D-to-3D regression. If any fixture/runtime missing, run available tests and mark live gate BLOCKED, never claim success.

## Required test matrix
| Test | Pass criterion |
|---|---|
| Source PDF extraction | Every applicable source requirement captured; unresolved OCR flagged |
| Fraction/tolerance roundtrip | Source text and semantics retained, no rounding drift |
| Transform/projection | Verified source projection and sheet unit conversions |
| Hidden geometry | Native lower view reveals applicable bores, steps, terminations |
| Four-hole pattern | Pitch and edge offsets audited, no unintended duplicate |
| Side-port note | Arrow associated with correct port, exact verified wording |
| Grinding note | Correct surface anchor |
| Outside radius | Verified CAD/source radius attached to exterior arc or explicit review |
| Horizontal dimensions | Linear labels horizontal including vertical measurements |
| Layout stress | No text overlap/clipping/title-block collisions; readable page |
| Strict vs optimized | Exact scale preserved where known; deviations reported; optimized common scale |
| Mismatched part/PDF | P0 issue, no verified release |
| Missing PDF | No invented machining intent; CAD-only status |
| Unsupported API | Explicit capability blocker, no fake successful output |
| Repeat generation | No duplicated dimensions or notes; deterministic layout within tolerance |
| Native reopen | SLDDRW opens, rebuilds, retains editable annotations and anchors |
| Export | Valid PDF, correct run hashes and no stale files |
| Batch/cancel | Isolation, accurate progress and cleanup |
| Existing pipeline | 2D-to-3D and other existing regression tests pass |

## Evidence folder
Use current run storage conventions, e.g. `drawing_upgrade_validation/<run_id>/`: baseline/ (PDF, screenshot, native drawing if available); final/ (SLDDRW, PDF, full page and closeup PNGs); analysis/ (spec, model index, matching, plan, QA report, comparison overlay); tests/ (commands, logs, pass/fail, runtime version); implementation_report.md (actual files changed, decisions, blockers, before/after score, known limitations). Screenshot source reference, full final page, lower hidden-line view, side-port leader, exterior radius, note placement and results UI. Never manufacture screenshots from mock UI and call them live. Use actual SolidWorks PDF export, reopen native drawing, check dimensions and compare visual output.

## Definition of done
All applicable P0 requirements verified, score target met, native drawing + PDF generated and inspected, tests pass, UI integrated without regression, implementation report delivered. If live Windows SolidWorks or original fixture unavailable, deliver code/tests and explicit blocked checklist, not a false completion declaration. Do not commit/push unrelated changes. Summarize actual commands, outcomes and remaining tasks.
