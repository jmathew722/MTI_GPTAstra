# Subproject 01: ISO-aware 3D -> 2D: final implementation report

Branch `Improvementsv13` (from `ImprovementsV12` @ `094e867`), 2026-12-10. Plan: `01_ISO_3D_to_2D_FINAL/01_ISO_3D_to_2D/` (ledger and research log updated there). Windows 11, SOLIDWORKS 2025 SP5 (33.5.0), Python 3.12.

## What this delivers, honestly
The supplied plan asked for a very large rebuild. The repository already had a substantial 3D -> 2D pipeline (planner, native SolidWorks drawing worker, PDF/QA checks, fidelity v2 with a P0 gate, reference extraction and replication). The audit found the missing layer was **independent, versioned standards review and a drawing data model**, so that is what was built and integrated, behind a flag, without touching the part IR, the 2D -> 3D pipeline or the native drawing operations.

### Implemented (with evidence)
| Deliverable | Files | Evidence |
|---|---|---|
| **Versioned rule registry** (18 rules: ID, standard + topic, applicability, class, severity, our-words requirement, `verification_status`, test ID). No standard text copied. | `2D-3D-CAD-Test-Generation/config/iso_rules/registry.json` | meta-test: every rule has a check, a valid status and an existing test |
| **DrawingIR/1** (lineage, standard profile incl. projection method, sheets, views with the direction each shows, dimensions with tolerance provenance, annotations with exact text/height/box, reference evidence, layout constraints, explicit gaps; atomic save; content hash) | `reverse/drawing_ir.py` | roundtrip + builder tests; built from 6 real frozen runs and 2 live runs |
| **Independent review engine** (18 geometric/data checks on the IR and the exported PDF text; statuses pass/fail/review/not_applicable/blocked; separate `conformance` and `layout` reports; feature x view coverage matrix; no blended grade; no "ISO compliant" claim) | `reverse/iso_review.py` | 32 unit tests |
| **Layout/scale analysis** (replays the project planner over a finer ladder: is the chosen scale the largest preferred one that fits; utilisation at each) | `reverse/iso_layout.py` | test + frozen-set results below |
| **Integration** behind `SOLIDFLOW_ISO_REVIEW=1` (default **off**): the worker writes `drawing_ir.json` + `iso_review.json`, the job JSON carries a summary, artifacts are downloadable | `reverse/engine.py`, `reverse/service.py` | live SolidWorks run + HTTP end-to-end run (below) |
| **UI**: "Drawing standards review" block in the 3D -> 2D Verification tab: counts with denominators, utilisation, scale verdict, uncovered features, open-findings table with each rule's verification basis, JSON downloads. Appears only when a run produced the review. | `FINAL_UI/web/static/js/pages/reverse.js` | screenshots `docs/solidflow-upgrades/iso-3d-to-2d/screenshots/` (desktop) |

### Live SolidWorks evidence (G4 partial)
* `SOLIDFLOW_ISO_REVIEW=1 python tools/v9_accept.py --run-id 2026-12-10_iso block cbore`: **exit 0**, 2 drawings built and reopened (`115C_ir` block 30.1 s, `117-C_ir` cbore 26.9 s), `drawing_ir.json` + `iso_review.json` produced for both. Cost $0.00 (cached extractions; budget ledger unchanged). Evidence: `outputs/solidflow_upgrade/2026-12-10_iso/`, log `outputs/iso_run/live.log`.
* `tools/reverse_http_e2e.py` with the flag: real uvicorn server, real upload, real SolidWorks worker, artifact download: **14 PASS, 0 FAIL** (`outputs/iso_run/http_e2e.log`); the job's `iso_review.json` exists and the UI renders it.

### Findings the review makes (measured, frozen drawings)
Frozen set: 9 runs in `FINAL_UI/data/outputs/3d-to-2d/`; **6 produced a PDF and were reviewed; 3 never built a drawing, so all 15 rules are `blocked` (not passed)**. Results in `outputs/iso_run/baseline_review.json`. Per reviewed drawing: 10-12 of 12-14 evaluable rules passed, 0-1 failed, 2-3 need review, 1-3 blocked; 3 rules n/a (ISO-only rules on ANSI profiles). Recurring real findings: dimension coverage gaps (counterbore diameter/depth and blind-hole depth have no native dimension: the worker already reports "needs a section or detail view"), text below 2.5 mm, text boxes overlapping, a right view not sharing an edge or centre line with the front view (4071-C), uncovered boss dimensions.
Sheet utilisation (orthographic views only, lower bound): 1.2%-20.9%. Cause analysis: in 4 of 6 the scale is **fixed by the reference drawing** on purpose (replication mode), in 1 the planner already chose the largest preferred scale that fits (4071-C), in 1 no preferred scale fits better. The hypothesis that the planner under-scales was **not** supported.
One false positive of the review itself was found and fixed on the first run (a replicated Bottom view below the front view is correct in third angle; the check now uses the direction the view shows).

## Not implemented / deferred / blocked (stated plainly)
| Plan item | Status | Why |
|---|---|---|
| Applying a re-planned scale or view placement to the native drawing; a new constraint solver | **Deferred** | The measured utilisation gap comes from reference-fixed scales, not planner error; a rescale mutates the native drawing and needs per-change live tests. |
| New view selection (auxiliary, section, detail), new native dimension generation for counterbore/blind-hole depth | **Not done** | The worker already reports these as "needs a section or detail view"; creating sections is a SolidWorks-worker change not attempted here. |
| ISO profile live gate (an ISO first-angle A3 drawing end to end) | **BLOCKED** | Only ANSI templates were exercised live; ISO rules are therefore `not_applicable` in every live result. `solidflow-a3` exists but was not run. |
| ISO clause verification, ISO 3098 height, ISO 5457 margins, GD&T, datums, fits, surface texture | **Not verified / not generated** | No licensed standards available; the contract forbids inventing these. |
| Click-to-focus issue in the preview, approve/reject/edit, overlay changes, narrow-width screenshots | **Not done** | Desktop screenshots only (the narrow capture failed). |
| Reference PDF auto-discovery by lineage | **Not added** | The existing reference flow is unchanged. |
| Fault-injection (worker crash, cancel, batch resume) for the new stage | **Not added** | The stage is advisory post-processing; failure is caught and recorded as `ISO_REVIEW_FAILED` (low) and never hides the drawing. |
| Holdout set | **None** | Thresholds are fixed by rule, not tuned; no tuning occurred, so there is no holdout split to report. |
| `DrawingIR.dimensions.displayed_value_mm` / `attached` | **Mostly unread** | The IR does not yet read values back from the native drawing; `SF-DIM-VALUE-MODEL` relies on the worker's measured-vs-source evidence and `SF-DIM-DANGLING` reports `blocked`. |

## Release gate (RELEASE_GATE.md)
| Gate | Result |
|---|---|
| G0 baseline + mapping | **PASS** (ledger) |
| G1 schemas, compatibility, flag, research traceability | **PASS with gaps**: schemas and flag done; threat model: the review reads only worker-written JSON and a PDF and executes nothing from them; no ISO text verified |
| G2 unit/contract tests | **PASS**: 32 new tests; full Python suite **1881 passed, 68 skipped** (was 1848/68 before this work, +33); UI node unit 324 passed (1 skipped), UI server 197 passed. One existing UI unit test asserted the old recording-hint wording and was updated. |
| G3 golden fixtures / holdout / fault tests | **PARTIAL**: 6 real frozen drawings reviewed; no holdout; no fault injection |
| G4 licensed live CAD | **PARTIAL**: 2 live drawings + 1 HTTP end-to-end run; no complex/multi-sheet part, no ISO template |
| G5 UI end-to-end + screenshots + accessibility + performance | **PARTIAL**: desktop screenshots, HTTP end-to-end; no narrow screenshot, no accessibility audit |
| G6 runbook, migration, rollback | **PASS for the flag path**: see `RUNBOOK.md` (rollback = unset the flag; artifacts retained) |
**Release status: not released.** The flag stays off by default.

## Reproduce
```
cd 2D-3D-CAD-Test-Generation
python -m pytest tests/test_iso_review.py -q                      # 32 tests, no SolidWorks
python -m reverse.iso_review <path to .../<part>/active>          # review any finished drawing, no SolidWorks, no API
SOLIDFLOW_ISO_REVIEW=1 python tools/v9_accept.py --run-id <id> block cbore   # live SolidWorks
SOLIDFLOW_ISO_REVIEW=1 python tools/reverse_http_e2e.py --part <.SLDPRT> --out <dir>   # HTTP end to end
```
