# Execution ledger

Branch `Improvementsv13` (created from `ImprovementsV12` @ `094e867`, 2026-12-10). Windows 11, Python 3.12, SOLIDWORKS 2025 SP5 (33.5.0) running; GPT-6.2 Astra pin; no API spend in this subproject (cached extractions: $0.00, budget ledger unchanged at $10.80). Feature flag `SOLIDFLOW_ISO_REVIEW` (default **off**).

## G0 baseline (before any edit)
| Item | Value |
|---|---|
| HEAD | `094e867` on `ImprovementsV12` (clean for tracked source; untracked: the supplied plan folder, run outputs) |
| 3D->2D tests | `pytest tests/test_reverse.py tests/test_reverse_v2.py tests/test_reverse_v9.py tests/test_fidelity.py` -> **116 passed, 1 skipped** (25.5 s) |
| Frozen baseline drawings | 9 runs in `FINAL_UI/data/outputs/3d-to-2d/` (115C x4, 4071-C, 165-C, SB11780, 134B x2): 6 produced a PDF; 3 never built a drawing (failed/canceled) |
| Existing 3D->2D modules (mapped, extended not replaced) | `reverse/engine.py` (worker pipeline), `planner.py` (view/scale), `layout.py` + `qa.py` (collisions, PDF checks), `fidelity.py`/`fidelity_report.py` (reference fidelity, P0 gate), `standards.py` (probed SW APIs), `refextract.py`/`reflayout.py`/`replicate.py` (reference PDF), `service.py` + `FINAL_UI/server/reverse_api.py` + `web/static/js/pages/reverse.js` (UI) |
| Proposed vs actual layout | Plan's `DrawingIR`, rule registry, review and layout analysis did **not** exist. Mapped: IR -> `reverse/drawing_ir.py`; rules -> `config/iso_rules/registry.json` + `reverse/iso_review.py`; layout solver -> existing `planner.py`/`layout.py` reused through `reverse/iso_layout.py`; UI -> `reverse.js` block; artifacts -> `drawing_ir.json`, `iso_review.json` |

## Phases
| Phase | Status | Actual files | Evidence | Blockers |
|---|---|---|---|---|
| 01_RESEARCH | **Done with gaps** | `RESEARCH_LOG.md`, `config/iso_rules/registry.json` (18 rules, versioned, no standard text) | 3 web searches (ISO 5455, 5457, 5456-2) logged with URLs and access status; local API probes reused | No licensed ISO text: all clause-level claims unverified; ISO 3098 height not found; ISO 129-1/7200/1101/5459/286/2768/6410/21920 not accessed. GD&T/fits/surface texture not generated |
| 02_MODEL_AND_DRAWING_IR | **Done** | `reverse/drawing_ir.py` (`DrawingIR/1`: lineage, standard profile, sheets, views, dimensions, annotations, reference evidence, layout constraints, gaps; atomic save; content hash) | 6 unit tests; built from 6 real frozen runs and 2 live runs | Model-hash lineage only as recorded by the worker; reference-PDF auto-discovery by lineage not added (existing reference flow kept); template hash only if the worker records it |
| 03_VIEW_LAYOUT_AND_DIMENSIONING | **Partly done** | `reverse/iso_review.py` (18 independent checks, coverage matrix, utilisation), `reverse/iso_layout.py` (scale analysis through the existing planner) | 32 tests; frozen-set results in FINAL_REPORT | **Not done:** applying a re-planned scale/placement to the native drawing, new view-selection logic, new dimension generation. These change the SolidWorks worker and were not attempted without live tests per change |
| 04_SOLIDWORKS_DRAWING_COMPILER | **Not changed (by design) + integrated** | `reverse/engine.py` (flagged hook), `reverse/service.py` (artifact aliases) | Live: `tools/v9_accept.py block cbore` exit 0, both drawings reopened, `iso_review.json` + `drawing_ir.json` produced for each | No new native API used; no new compiler operations |
| 05_UI_AND_REVIEW | **Partly done** | `FINAL_UI/web/static/js/pages/reverse.js` (`isoBlock`: counts with denominators, utilisation, scale verdict, uncovered features, open-findings table, JSON downloads) | `node --check`; HTTP end-to-end run with the flag (see FINAL_REPORT) | Not done: click-to-focus an issue in the drawing preview, approve/reject/edit placement, reference-vs-generated overlay changes, narrow-width screenshots |
| 06_VALIDATION | **Partly done** | `tests/test_iso_review.py` (32), live runs, frozen-set review | See FINAL_REPORT | No holdout/tuning split was possible (thresholds are fixed by rule, not tuned); fault-injection/cancel/crash tests not added for the new stage (it is post-processing and advisory) |

## Decisions
1. The plan assumed new drawing capabilities; the repo already has a strong reverse pipeline (planner, QA, fidelity v2, standards). Decision: add the **missing layer** (versioned rule registry, DrawingIR, independent review, layout analysis) and integrate it, rather than a parallel compiler.
2. The review is **advisory**: it never changes a verification status, and the flag is off by default.
3. Every rule carries a `verification_status`; none says "ISO compliant".
4. The check for projection placement uses the direction a view shows, after a false positive on a replicated reference (RESEARCH_LOG).
5. `SF-NOTE-EXACT` compares against the PDF text independently of the worker's own `verbatim_placed` claim.

## Commands / results (exit codes)
See `docs/solidflow-upgrades/iso-3d-to-2d/FINAL_REPORT.md` for the command list and logs under `outputs/iso_run/`.
