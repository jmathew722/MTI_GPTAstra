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


---
# V3 execution (2026-12-10, drawing-quality hard gates)

**Input gap (stated, not hidden):** `DRAWING_QUALITY_CONTRACT.md`, `REFERENCE_DRAWING_REVIEW.md` and the seven reference images were NOT in the repo. Only two images exist (`SolidFlow_Drawing_Upgrade (1)/.../references/{generated,reference}_A001151E.png`; both inspected). The gate list DQ01-DQ08 is therefore derived from the V3 execute prompt and written down in `DRAWING_QUALITY_CONTRACT.md` (repo-authored). HEAD at start of V3: `3e23fcd` on `Improvementsv13`.

## Baseline (reproduced before any V3 change)
| Item | Result |
|---|---|
| Run | live SOLIDWORKS 2025 SP5, 115C / 117-C on the ANSI C template, original code (`outputs/dq_v3/baseline`, local) |
| Finding 1 | A drawing built with the default ANSI **B** planner profile on a **C** template placed views for a 432x279 mm sheet on a 559x432 mm one: everything clustered lower-left, isometric mid-sheet (first baseline run). Reproduced; the v8 driver passes the `_c` profile explicitly. |
| Finding 2 | Baseline 115C on the correct profile: 1:1, 31.8% utilisation, dimensions `1.875`/`2.750` colliding at the left, extension lines through text, no hole depths (4 hole-depth/counterbore characteristics `review_required`). |
| Finding 3 | Section views were created at a free spot and SOLIDWORKS then snapped them back onto the parent's alignment line **inside the parent view** (root cause: the fallback ignored that aligned views can only slide along one axis). |
| Finding 4 | The shaded isometric is exported as a **raster image** and the diameter symbol as a **~56-segment vector glyph**: neither is extractable text, so a text-only PDF check cannot verify DQ01/DQ06. |

## Implemented (actual files)
| Area | Files | Evidence |
|---|---|---|
| Hard gates DQ01-DQ08, no aggregate score, unmeasured = fail | `reverse/drawing_quality.py` (new), `DRAWING_QUALITY_CONTRACT.md` | `tests/test_drawing_quality.py` 36 tests incl. injected defects: missing iso, iso not top-right, 3 wrong display styles, wrong orientation, unshaded PDF, iso on title block, overlapping dimensions, line through text, clipped text, title-block collision, missing hole depth / X-Y location, detached leader, dangling dimension, literal markup (4 forms), no diameter symbol, wrong projection side, misaligned view, non-verbatim note, clustered views, missing evidence |
| Deterministic layout solver | `reverse/planner.py::_layout_dq`: isometric anchored in the top-right corner of sheet 1 first (largest of 5 sizes that lets the orthographic group fit), group placed on a 5 mm grid nearest the centre of the free area, 30 mm lane band; never "iso on a second sheet" | `test_planner_always_reserves_a_top_right_isometric_on_sheet_1` (4 part sizes) |
| Native repair of the real iso outline | `reverse/drawing.py::snap_iso_top_right` (re-reads the outline, moves the view, undoes the move if it would overlap) | live: iso outline inside the corner on every part |
| Section placement | `reverse/section_views.py::_slide_along_alignment` + `SECTION_LABEL_BAND` | unit test; live: 115C section label no longer leaves the sheet |
| Native read-back after reopen | `reverse/engine.py::_reopen_check` (role, outline, `GetDisplayMode2`, `GetDisplayEdgesInShadedMode`, `GetOrientationName`), `_annotation_inventory` | live reopen_check.json: iso `display_mode=3, edges_in_shaded=true, orientation="*Isometric"` |
| Production block | `engine._publish`: status cannot stay `passed` while a gate fails; `verification.production = {allowed, blocked_by}` | `test_engine_service_and_ui_are_wired_to_the_gates` |
| UI | `FINAL_UI/web/static/js/pages/reverse.js::dqBlock` (gate table, blocked banner, defect overlay image, JSON download), `reverse/service.py` (fields + artifact aliases) | `node --check`; wiring test. **No browser screenshot of the new panel was taken** (see blocked) |
| Defect overlay | `drawing_quality.render_overlay` -> `drawing_quality_overlay.png` (red P0, amber P1, gate+code printed) | `v3-evidence/*/drawing_quality_overlay.png` |
| Flags / rollback | `SOLIDFLOW_DQ_GATES=0`, `SOLIDFLOW_DQ_LAYOUT=0` | `test_planner_legacy_layout_restorable` |

## Live A/B (6 parts, same code, `SOLIDFLOW_DQ_LAYOUT` 0 vs 1; table in `docs/solidflow-upgrades/iso-3d-to-2d/v3-evidence/README.md`)
Blocking (P0) defects over the 6 parts: **86 -> 56**. Parts passing all 8 gates: **0 -> 1** (157-C). Caveats on what the A/B isolates: both arms contain the section "slide along alignment" fix (it is not behind a flag) and the DQ gates; the "before" arm ran before the `SECTION_LABEL_BAND` refinement, the "after" arm after it. So the delta is the DQ planner layout **plus** the section label band, not the planner alone. DQ01 passed in both arms because the old planner already scanned top-right first; the planner's measurable gains are corner anchoring, group centring, the lane band and scale choice (e.g. 117-C 2:1 -> 1:1 so its lanes fit).

## Not done / blocked (honest)
* **5 of 6 parts still BLOCKED.** Remaining P0 classes: DQ02 dimension/extension lines through text (new lane solver needed: per-side lane widths from the real dimension count), DQ04 blind-hole depth and counterbore characteristics still `review_required` (needs generated hidden-line/section depth callouts), 122-D dimensions leaving the left border (lane band is fixed at 30 mm; stacks need more).
* Not built: a native rebuild-measure-reposition loop for DQ02 (the pre-existing 3-iteration collision repair is unchanged); a per-dimension lane assignment; machining-note leader repair (DQ05 passed everywhere only because standard mode generates no machining notes; with a reference PDF it is untested here).
* **No reference-mode / PDF-lineage run** and **no holdout split** were executed: reference replication keeps its own layout; this work did not touch it.
* **UI panel not screenshot-verified**; no Playwright run.
* Orientation read-back relies on `IView.GetOrientationName`, which is language dependent and empty for projected views (documented); DQ01 treats an empty iso orientation as a defect.
* ISO clause text unavailable (see RESEARCH_LOG); thresholds are house rules; nothing claims ISO compliance.
* Parts: A001651E (the supplied reference part's ring) is no longer in `FINAL_OUTPUTs`; A001151E (the supplied reference pair) was run.


---
# V3 closure execution (2026-12-10, second pass: DQ02 / DQ03 / DQ04)

Design: `docs/superpowers/specs/2026-12-10-dq-lane-solver-and-coverage-design.md` (written before the code; section 4 records what the live runs forced). Evidence: `docs/solidflow-upgrades/iso-3d-to-2d/v3-evidence/` (`after_closure_2026-12-10_final`).

## Implemented
| Class | Change | Files |
|---|---|---|
| DQ04 depth/counterbore without a section | every hole that needs a section gets one (rows covered greedily, cap 6); callout evidence from the exported PDF for Hole Wizard callouts | `reverse/sections.py`, `reverse/callout_depth.py`, `engine._publish` |
| DQ04 "bosses" | convex cylinders classified boss vs corner round; rounds covered by the exterior radius dimension when its read-back equals their radius; real bosses get native diameter + length dimensions | `reverse/dimension.py` (`boss_kind`, `_boss_dims`, `link_rounds`), `reverse/qa.py` |
| DQ04 odd bolt circles | radius from the pattern centre (outer circle) to a hole, read back against pcd/2 | `dimension._bolt_circle_radius` |
| DQ03 lanes | per-side lane widths estimated from the inventory; DQ layout reserves them | `planner.estimate_lanes`, `_layout_dq(lanes=)` |
| DQ02 repair | ring search over a 4 mm grid within 100 mm, strict all-stroke prediction first, tabu list for rejected moves, 12 rounds | `reverse/lane_solver.py`, `refrun._layout_loop` |
| Section placement | lane-aware adjacency; unaligned free-space fallback via documented `IView.RemoveAlignment`; 30 mm clear band; label band; real view axes | `reverse/section_views.py`, `dimension.ViewCtx.real_axes` |
| DQ01 integrity (found while testing) | raster pixel health (calibrated on live exports); loop exports raster-free; verified final export with up to 3 retries | `drawing_quality.raster_health`, `refrun._iso_display`, `engine._export_final_pdf` |
| Connector | hidden attached instance is made visible; `SOLIDFLOW_SW_PID` selects an instance | `pipeline/solidworks_builder.py` |

## Live results (same 6 parts; 12 live arms were run during this pass)
| Gate | Before closure (V3 first pass, stored) | After closure (final arm, current gates) |
|---|---|---|
| DQ01 isometric incl. raster health | 6/6 (old weaker check) | 6/6 |
| DQ02 collisions | 1/6 | 2/6 (115C, 157-C) |
| DQ03 clipping | 4/6 | 5/6 (122-D open) |
| DQ04 coverage | 1/6 | 4/6 (115C, 117-C, 122-D, 157-C) |
| DQ05-DQ08 | 6/6 | 6/6 |
| All eight gates | 1/6 | **2/6** (115C, 157-C) |

## Defects found in the existing system by this pass (all fixed, all with tests)
1. The first DQ01 passed corrupt (black/empty) isometric rasters. 2. Those rasters came from a HIDDEN SOLIDWORKS instance. 3. Section cut lines used a standard-view axis table that is wrong for the turned projected view (coincident cut lines). 4. The repair loop re-proposed the identical rejected move every round. 5. The section free-space fallback demanded a 60 mm band and could place nothing on a busy sheet.

## Still failing (honest)
* **117-C** DQ02: one section-letter / "2X" callout overlap (2 P0). **122-D** (34 x 16 in plate, 1:4, 16+ callouts): 18 lines through text, 2 texts across the border; the repair loop plateaus at ~16 collisions. **4071-C**: 5 lines through "4.000"-type dimension texts, one counterbore hole (H010) without a section or callout evidence. **25207**: non-prismatic body (no straight-edged or circular extent), off-axis cylinders, bosses with no in-plane view: stays a review item by design; section cut-line letters still coincide in 2 pairs.
* Root cause of the remaining DQ02: dimension LINE offsets are assigned in creation order (overall dimensions get the innermost lane) so extension lines of inner dimensions cross the overall dimension's text. Next design step: a post-creation lane re-assignment (small spans nearest, overall outermost) before the export loop; not built.
* The hung SOLIDWORKS automation instance (PID 13700, left hung by an interrupted probe) could not be removed: a process kill was denied. The default `GetActiveObject` instance is therefore unusable on this machine until it is closed; all later runs used `SOLIDFLOW_SW_PID=19528`.

## Test status at the end of the closure pass
Per-file run of the whole suite: **1938 passed, 0 failed, 68 skipped**; one test (`test_the_hole_series_claim_is_rechecked_against_the_installed_type_library`, a live type-library query through the default SOLIDWORKS instance) could not run because that instance (PID 13700) is hung; it is BLOCKED, not passed. Run per file because that one test stalls a single pytest process.
