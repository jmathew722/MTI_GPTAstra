# Changelog

## v16.3 (2026-12-12, branch `Improvementsv14`): naming, operability, test infrastructure
- **Changed (UI):** sidebar brand line is now "Solid Flow / Universal SolidWorks Pipeline" (one string in `web/index.html`); the two workspace entries are named **2D -> 3D Workspace** and **3D -> 2D Workspace** (sidebar, page titles, accessible names). See `FINAL_UI/docs/NAVIGATION.md`.
- **Added:** stalled-job reporting (`stalled_s` on the job API, amber note on the page after 3 minutes without an event); a running Parts -> Assembly job shows its dot on a collapsed Assembly group; `tools/parts_assembly_ui_smoke.py` (submit a packaged benchmark through the real UI API, poll, assert VERIFIED + gates + only the base fixed + zero interference, download and hash every artifact; mock runs are PREVIEW, never a pass); plan `FINAL_UI/docs/IMPROVEMENT_PLAN_v16_3.md`.
- **Changed (worker, NOT YET VERIFIED LIVE):** the native build now turns the SolidWorks user preference 3D Interconnect off for the build (constant looked up by name in the installed type library, value read back, the user's setting restored afterwards). Reason: on fresh SolidWorks sessions the first STEP import produced a linked part (`P001.step<1> ->`) and the job hung at SaveAs3 for 25+ minutes; SolidWorks then crashed (`mfc140u.dll` access violation, Windows event log 12/12 00:33). The link between 3D Interconnect and the hang is a **hypothesis**: after the crash SolidWorks refused to start again (Student licence dialog "not commissioned properly") in four attempts, so the fix has only unit tests (fake SolidWorks), no live run.
- **Tests:** the isolated, seeded runner `tests/e2e/run_all.sh` is the one full-suite command (it now sets `MCAGENT_ASSEMBLY=1`, which the 36 / 37 / 42 specs need); seeded run: 220 passed, 6 failed, 14 skipped before the fixes below; the 6 were 5 stale/flag-dependent specs (24/51 hint wording and 30/101 material legend both follow deliberate earlier product decisions: aligned and recorded; 42a/b/c needed the flag) and 1 console-404 assertion in my own spec (scoped). The re-run of the affected files is green (39/39 for 36/37/42/43/44/15-16). Python 2050 passed / 69 skipped, server 232, JS 370.
- **Known open:** native Animate Explode motion; Pack and Go API; the live SolidWorks job through the UI on a fresh session (see above); the Assembly API is OFF by default (`MCAGENT_ASSEMBLY=1` to enable the Assembly Design / Weldments pages).

## v16.2 (2026-12-12, branch `Improvementsv14`): sidebar reorganised
- **Changed:** the left navigation is now grouped by pipeline: Home; PIPELINES (Workspace > Pipeline Results, 3D -> 2D, Assembly > Parts -> Assembly / Assembly Design / Weldments > Weldment Pipeline Results); LIBRARY (Projects > Recent Files, Scoring); Help and Settings pinned. Parents that are pages stay links with a caret for their children; the group holding the current page opens itself; open state is remembered per group; keyboard (arrows, Home/End, Escape), a scrolling list so nothing overlaps at 1366x768, a collapsed icon rail that keeps every page reachable, and phone drawer. Design and old-to-new mapping: `FINAL_UI/docs/NAVIGATION.md`. Routes, page ids and `#sb-asm-*` ids unchanged.
- **Fixed:** the Assembly caret never rotated and stayed visible in the icon rail (the icon loader replaces placeholder spans with SVG, so class selectors never matched); orphaned Parts-to-Assembly jobs left RUNNING by a dead server process now fail on manager start instead of blocking identical resubmissions as "already active".
- **Tests:** new `44-sidebar-navigation.spec.ts` (6); 31 / 36 / 42 adapted to the new order; axe (16, 36o) clean; `test_orphaned_jobs_are_failed_on_manager_start`.
- **Verification limits (read before trusting "everything runs"):** the browser suite was compared with the previous commit's own frontend: the same specs fail there (33/102, 104, 107, 42b flaky; 35/181-182 need a seeded session part), so no regression, but those remain unresolved and 96 specs are skipped by serial groups. A live SolidWorks job through the redesigned UI could **not** be repeated: after SolidWorks was force-restarted it refused to launch ("This version of SOLIDWORKS has not been commissioned properly", a Student-licence problem outside this repo). The last live UI jobs (both levels VERIFIED) predate the sidebar change; the sidebar change is frontend-only and the page, API and engine were not touched apart from the orphan-job fix.

## v16 (2026-12-11, branch `Improvementsv13`): Parts to Assembly
- **Added:** `pipeline/parts_to_assembly/` (universal parts folder + assembly drawing PDF + BOM -> native, fully defined SolidWorks assembly: validate, drawing evidence (PyMuPDF + OpenAI `submit_drawing_evidence`, budget-guarded, plus a deterministic parser), B-rep geometry descriptors (CadQuery/OCP), numerical placement solver with exact interference, rank-based mate compiler, native SW build + read-back verification, native exploded view `Automatic_Service_Exploded`, exports, separate evaluator `score.py`); `run_benchmark.py`; UI tab **Parts to Assembly** (`FINAL_UI/server/parts_assembly_api.py`, `web/static/js/pages/parts-assembly.js`, STL viewer); docs `docs/parts-to-assembly/`. No benchmark-specific relationships, dimensions or mates are coded.
- **Measured (live, SolidWorks 2025 SP5, OBS recorded):** Level 3 (12 instances, 22 mates) VERIFIED 407-422 s, API cost $0.069; Level 4 (19 instances, 37 mates) VERIFIED 610 s, $0.098. Both: only the base fixed, every other component `swFullyConstrained` after build, reopen and Pack-and-Go reopen, 0 interference, native exploded view verified after reopen. Separate evaluation: Level 3 **76.67**, Level 4 **100.0** (see `QA/score.json` in each Output).
- **Limits:** Level 3 bolt/nut hole subset (hub clocking) is not determined by the inputs; our choice differs from the reference by 45 deg (pose 6.67/20). The Pack and Go API fails on this install (flat copy + ReplaceReferencedDocument used, reopened). Synthetic CC0 benchmarks only; not a claim of generality on MTI assemblies.

## v15.2 (2026-12-10, branch `Improvementsv13`): Assembly and Weldments, deferred work completed
- **Added:** native weldment **miter** for planar layouts (`pipeline/weldments/native_corners.py`: corner-treated structural-member group, `ApplyCornerTreatment` + `CornerTreatmentType = 1`); OBS **recording** of an assembly run (run option `record`, `SOLIDFLOW_ASM_RECORD=1`, UI checkbox); optional assembly **drawing export** (`pipeline/assembly/drawing_export.py`: isometric + BOM + PDF, read back after reopen; option `export_drawing`); `tools/assembly_perf.py`, `tools/weld_live.py`, `docs/assembly/PERFORMANCE_REPORT.md`; plan `docs/assembly/V15_2_COMPLETION_PLAN.md`.
- **Changed:** the mate solver solves independent connected groups separately (20 instances 12.6 s to 0.49 s; same answers); miter members are verified against overall length and trimmed reference solids; a stale same-named document from another run is closed before the reopen check.
- **Measured (live, SolidWorks 2025 SP5):** `miter_frame` 30 pass / 0 fail (4 bodies, 45 deg, 26 / 18 in); `t_junction` 21 / 0; recorded `bolted_plate` 52 / 0 (1920x1020 mp4); drawing export `bolted_plate` 59 / 0 and `nested_assembly` 24 / 0.
- **Limits:** native miter is planar-only, one profile per group; cope / extend not native; real MTI assemblies unavailable (Drive not synced), so generality is not claimed. No paid API call was made.
- **Tests:** `test_assembly_core.py` 30, `test_weldments_v15.py` 26.

## v15 (2026-12-10, branch `Improvementsv13`): Assembly and Weldments
- **Added:** an **Assembly** area (sidebar group, route `#/assembly?mode=design|weldments`) with Assembly Design and Weldments. `pipeline/assembly/` (AssemblyIR v1, independent mate solver with DOF / redundant / conflicting detection, BOM, reference interference, mock + SolidWorks workers, own run store), `FINAL_UI/server/assembly_api.py` (flag `MCAGENT_ASSEMBLY`, default OFF), weldment `profiles.py` / `paths.py` / `trim.py` (profile registry, joint analysis, trim / corner plan, independent cut list), `tools/assembly_live.py`. Docs `docs/assembly/`.
- **Changed:** the Weldments page moved under Assembly (`#/weldments` redirects); weldment runs now build members at their finished extents and publish `cut_list/trim_plan.json` + `cut_list_independent.csv`; `RunStore` takes class attributes / `new_manifest(run_type, stages)`.
- **Measured (live, SolidWorks 2025 SP5):** 11/11 assembly fixtures reach the expected outcome; native T-junction weldment cut list equals the independent finished lengths.
- **Limits (v15; see v15.2 for what was closed):** native miter / corner treatments were built square and reported; assembly drawing export was not wired. See `docs/assembly/FINAL_REPORT.md`.
- **Fixed:** the Assembly page built its editor before the draft IR existed, which broke app boot (found by the first browser run).
- **Tests:** `test_assembly_core.py` (25), `test_weldments_v15.py` (23), `tests/server/test_assembly_api.py` (8), `asmview` / `weldlayout` unit (30), e2e `42-assembly-ui` (4); `36-weldments-ui` adapted to the new layout.

## v14.1 (2026-12-10, branch `Improvementsv13`): DQ02 / DQ03 / DQ04 closure
- **Added:** `reverse/lane_solver.py` (ring search + iteration budget), `reverse/callout_depth.py` (blind-depth evidence from the printed Hole Wizard callout), `planner.estimate_lanes`, `dimension.boss_kind/_boss_dims/_bolt_circle_radius/link_rounds`, `ViewCtx.real_axes`, `drawing_quality.raster_health`, `SOLIDFLOW_SW_PID`.
- **Fixed:** DQ01 passed corrupt (black/empty) isometric rasters; the connector attached to a hidden SOLIDWORKS instance; section cut lines used the wrong axis on the turned right view; the repair loop retried rejected moves; the section free-space fallback needed a 60 mm band.
- **Measured (6 live parts):** all-8-gates 1 -> 2; DQ02 1 -> 2; DQ03 4 -> 5; DQ04 1 -> 4. Four parts remain blocked (see `V3_FINAL_REPORT.md` addendum). Flag `SOLIDFLOW_DQ_SOLVER=0` restores the previous repair search.
- **Tests:** `tests/test_dq_closure.py` (18), `tests/test_drawing_quality.py` (39).

## v14 (2026-12-10, branch `Improvementsv13`): drawing-quality hard gates DQ01-DQ08 (3D -> 2D)
- **Added:** `reverse/drawing_quality.py` (eight mandatory gates on the reopened drawing + exported PDF; unmeasured = fail; no aggregate score), `drawing_quality.json` + defect overlay PNG, UI "Drawing quality" card, production block in `engine._publish`.
- **Changed:** planner anchors the isometric in the top-right corner of sheet 1 and centres the orthographic group (`SOLIDFLOW_DQ_LAYOUT=0` restores the old layout); sections slide along their parent alignment and keep their label on the sheet; reopen read-back records outline / display mode / orientation per view.
- **Measured (6 live parts):** parts passing all gates 0 -> 1, blocking defects 86 -> 56; five parts remain BLOCKED (dimension lines through text, hole-depth callouts, lane width). Report `docs/solidflow-upgrades/iso-3d-to-2d/V3_FINAL_REPORT.md`.
- **Tests:** `tests/test_drawing_quality.py` (36). Flags: `SOLIDFLOW_DQ_GATES`, `SOLIDFLOW_DQ_LAYOUT`.

## v10.3 (2026-12-08, branch `ImprovementsV10`): download the Engineering Markup as a PDF (plan `docs/product/engineering-markup-pdf-plan.md`)
- **Added (UI):** a "download as PDF" control for the automatic Engineering Markup in three places: the 2D Drawing toolbar, the Export card ("Engineering markup (PDF)") and Results > Drawing flags ("Download markup as PDF"). Enabled only when a marked PDF exists; otherwise disabled with the reason (no flags, stale drawing revision, failed generation, not generated yet). `features/markuppdf.js`, pure state in `logic/markupview.js` (`pdfAction`, `pdfName`).
- **Added (API):** `GET /api/parts/{session}/{part}/engineering-markup.pdf?download=true` sends an attachment named `<part>_engineering_markup.pdf`; the PDF is a copy with a provenance footer (PRELIMINARY / FOR REVIEW, part, run, drawing hash, generated/exported time, page n of N) and metadata; the stored artifact is untouched. 404 carries a reason in `detail`; a corrupt stored PDF is a 500. `pipeline.engineering_markup.export_pdf_bytes` / `pdf_filename`.
- **Tests:** `tests/server/test_app_markup_pdf.py` (7), `tests/test_engineering_markup.py` (+1), `tests/unit/markupview.test.js` (+2), `tests/e2e/tests/41-markup-pdf.spec.ts` (7, plus a real-part test behind `MARKUP_REAL_SESSION`/`MARKUP_REAL_PART`).

## v10.2 (2026-12-03, branch `ImprovementsV10`): OBS recording
- **Added:** `pipeline/obs_recorder.py` (OBS Studio over obs-websocket: dedicated portable profile, one WGC window source, native size, 30 fps, mkv -> mp4, read-back validation, atomic publish, labelled fallback to the built-in recorder), `reverse/recording.py` (3D -> 2D: one video per part run, `record` job option / UI checkbox "Record this run as a video", Files tab player), `tools/obs_batch_check.py`, `/api/recording/capability` -> `engine`, `obs`.
- **Fixed (measured):** the built-in recorder cropped the window on a scaled display, recorded only the 2D -> 3D build, and re-framed the window; see `docs/recording/OBS_RECORDING_PLAN.md`.
- **Fixed:** the 3D -> 2D page keeps refreshing until the recording is listed (it is published just after the part ends).
- **Tests:** `tests/test_obs_recorder.py` (22), `FINAL_UI/tests/e2e/tests/40-obs-recording.spec.ts`, capability tests in `tests/server/test_app_recording.py`. New dependency: `websockets>=12`.

## v10.1 (2026-12-03, branch `ImprovementsV10`): drawing fidelity v2 (spec `docs/solidflow-upgrades/drawing-fidelity-v2/`)
- **Hidden geometry:** selective native hidden lines per view (`fidelity.hidden_policy`; `IView.SetDisplayMode3` mode 1 = hidden shown, read back; dashed strokes counted in the exported PDF). No sketch geometry is ever drawn to imitate hidden edges (E065).
- **Notes with leaders:** each source machining note is matched to the holes it describes (drill diameter, C'BORE / THRU / thread wording, depth and quantity against the model) and inserted verbatim with a leader attached to the hole circle or surface edge, read back (`GetAttachedEntityCount3`, `GetLeader`) (E066). Conflicts with the model are reported, never overridden.
- **Dimensions:** pitch / edge-offset audit per hole pattern; a blind depth or counterbore is covered only by an attached note that states the model's own numbers; exterior corner radius from the part's arcs, drawn natively as a supplemental dimension in Manufacturing Optimized (a candidate for approval in Reference Exact). Vertical dimensions read horizontally (OffsetText + broken leader, horizontal text), proven on the exported PDF (E064).
- **Modes and score:** Reference Exact (default with a reference) / Manufacturing Optimized (default without), `layout_mode` on submit; drawing-specific 0-100 score (spec weights), P0 gate, `fidelity.json` + `fidelity.md`, state VERIFIED / NEEDS_REVIEW / FAILED. VERIFIED also needs the replication gate to pass.
- **UI:** Drawing quality section in the 3D -> 2D setup, fidelity summary + category table + eight pipeline stages in the Verification tab, fidelity report downloads.
- **Tests:** `tests/test_reverse_v2.py` (27), `FINAL_UI/tests/server/test_v2_fidelity_reverse.py` (5). Report: `docs/solidflow-upgrades/drawing-fidelity-v2/IMPLEMENTATION_REPORT.md`.

## v10 (2026-12-02, branch `ImprovementsV10`): full QA pass
- **Fixed:** Must-Meet Specs editable before the first run; Weldments run list no longer stuck on "Running"; weldment drawings no longer listed under 2D to 3D (`purpose`); plan-file sources report 0 pages; capability reports `store_root`; a reference match is labelled with the part's own file name (`also_named` lists the others); no stale failed run above a fresh 3D to 2D setup; run-card accessibility; unique tracker stage attributes.
- **Tests:** `tests/e2e/run_all.sh` (isolated, seeded, hermetic, shardable); stale specs updated to the v8/v9 UI; new regression tests. Report: `docs/test-reports/2026-12-02-qa-report.md`.

## v9 (2026-12-02, branch `ImprovementsV9`): 3D -> 2D drawing fidelity (live-run fixes)
- **Views:** projected views are sized from their base (`planner.role_dims`), and replication accepts the depth view below a plan base: A001151E now reproduces 3 of 3 source views (centre dev <= 0.43 mm; before: 1 of 3). E060.
- **Notes:** no placeholder/heading text typed onto the sheet (E062, `placeholder_notes` guard); note font fitted to the source box width so border labels are not clipped (E063); text at the source's own page edge is reported as `source_clipping`; low-confidence text is surfaced as `uncertain_text` and kept exactly as read.
- **Reference:** printed revision shown with the match (`reference.revision`, never from the filename).
- **API check:** `IDrawingDoc.AutoDimension` does nothing in a drawing view (E061); not wired. Report: `docs/solidflow-upgrades/V9_FIDELITY_REPORT.md`; tools `tools/v9_accept.py`, `v9_report.py`, `v9_render_check.py`, `probe_autodim.py`. No run reached `verified`.

## v9 (2026-12-02, branch `ImprovementesV9`): Weldments
### Added
- **Weldment pipeline** (`2D-3D-CAD-Test-Generation/pipeline/weldments/`, `weldment_run.py`): versioned Weldment IR, run / revision store with atomic manifest, orchestrator
  (state machine, events, cancel, retry), mock and SolidWorks workers, rubric scoring with critical gates, revisioned corrections. Native build = Weldment feature + one Structural
  Member per layout line, **saved, closed, reopened, interrogated, and the final STL exported from the reopened file**, cut list read back. Docs: `docs/weldments/`.
- **API** `FINAL_UI/server/weldments_api.py` (`/api/weldments/*`, flag `MCAGENT_WELDMENTS`, default on). Contract: `docs/weldments/API.md`.
- Weldment code from branch `claude/charming-brahmagupta-p1yjaw` merged selectively (3-way against `eea7e45`): structural-member IR kind, CadQuery reference, SolidWorks compiler handlers,
  sections table, member scoring, plan self-checks, staged-planning modules, errors E040-E050. See `docs/weldments/MIGRATION_MATRIX.md` for what was NOT ported (GPT-6.2 pin, branch materials module, bench/demo work).
### Verified
- Native: 27 x 21 in frame (5 members) and 36 x 24 in rectangular-tube frame (6 members) built, saved, reopened, STL exported and parsed; a correction rebuilt a new revision natively. `docs/weldments/TEST_REPORT.md`.
### Known limits
- SLDPRT only (no SLDASM); welds recorded not modeled; ANSI inch square/rectangular tube only; vision extraction of a real weldment drawing not run (paid, no MTI weldment drawings in the repo).

## v8 reorganisation (2026-11-27, branch `ImprovementsV8`): repository structure only, no feature changes

- Input drawings moved to `data/inputs/` (`drawing_pdfs`, `verified_drawings`, `view_defined_drawings`, `simple_parts`, `mti_test_set.csv`); docs grouped by topic (`product`, `guides`, `mti`, `scoring`, `solidworks`); two legacy extractions and a stray job id moved to `archive/`.
- New `utils/paths.py` (central locations, `resolve_input` for the pre-v8 folder names), `scripts/maintenance/check_md_links.py` (0 broken links), `docs/README.md`, root `.env.example`.
- 18 tracked SolidWorks lock/autosave files untracked and gitignored.
- New deliverables: `REPOSITORY_MAP.md`, `FILE_MIGRATION_REPORT.md`, `ARCHIVE_MANIFEST.md`, `REGRESSION_TEST_REPORT.md`; `CLAUDE.md` and `README.md` updated.
- Deliberately not moved: the Python packages, `FINAL_UI/`, `FINAL_OUTPUTs/` (see `FILE_MIGRATION_REPORT.md`).

## v8 (2026-11-27, on `ImprovementsV7`): drawing replication and cost accounting
### Added
- **Replication:** sheet at the source's physical size; title-block scale equals the source (root cause: creating a view resets the sheet scale, now re-applied before every save and export); source-coordinate placement with rotation/crop transforms; verbatim editable notes and title block; multi-sheet reconstruction; mixed view scales; versioned `drawingspec/1`; closed loop with side-by-side, overlay and difference images; statuses Verified / Needs Review / Blocked / Failed. Nothing reached Verified in the live runs (ring, 4028-B, counterbores): see `docs/solidflow-upgrades/V8_BACKEND_REPORT.md`.
- **Cost and runtime:** per-request usage with Decimal arithmetic, config-versioned pricing (the GPT-6 Astra rate could not be re-verified against the public price page), pre-run estimates (low/expected/high), monotonic elapsed time, estimate vs actual; shown on the 3D -> 2D rail and the 2D -> 3D workspace.
- **UI:** synchronized side-by-side source/generated viewer, Overlay/Difference, Comparison tab with issue list, validation-report download. See `FINAL_UI/docs/verification/v8/WORKSPACE_V8_REPORT.md`.
### Fixed
- The 3D -> 2D job watchdog compared a monotonic stage timestamp with wall-clock time and cancelled every running stage within seconds (found by the first live run through the UI; regression test added).

## v7 (2026-11-27, branch `ImprovementsV7`)
### Added
- **3D -> 2D reference-driven reconstruction:** Standard vs Match-reference mode; source PDF resolved from an explicit upload or a content-hash-confirmed 2D -> 3D forward run (a filename alone is only a candidate; ambiguous matches are never auto-selected); extraction reuse (zero API calls on a cache hit), supplemental or fresh OpenAI extraction through the budget guard; coverage ledger, spatial/semantic comparison, bounded layout loop, QA gate (`review_required`, never a false pass). See `docs/solidflow-upgrades/V7_BACKEND_REPORT.md`, `V7_CONTRACT.md`.
- **Drawing standards (SolidWorks 2025 APIs verified):** isometric Shaded With Edges, broken leaders on leadered dimensions (notes have no such style in the API: reported), native Auto Arrange with before/after verification, collision detector.
- **Workspace:** compact Setup rail (Template, Parts, Reference, Advanced, Runtime & Cost, Run, Export), `3D Model | Source PDF` toggle, SLDDRW / PDF / ZIP downloads bound to the selected part and run, Batch Queue directly under the viewers (12 px, was 305-384 px). See `FINAL_UI/docs/verification/v7/WORKSPACE_V7_REPORT.md`.
### Known limits
- Every reconstruction ends `review_required`; some drawings keep measured collisions; title-block SCALE reads 2:1 on a 1:2 sheet; only sheet 1 of a multi-page reference is rebuilt; student-licence watermark on PDFs.

## v6 (2026-11-26, branch `Improvementsv6`)
### Added
- **SolidWorks build recording, window-only:** the desktop/screen-rectangle fallback is gone; capture is `PrintWindow(PW_RENDERFULLCONTENT)` of the one validated SolidWorks window (Windows Graphics Capture + overlap
  privacy gate as fallback). Windows covering SolidWorks (Chrome, VS Code, Explorer) never appear in the video. 15 fps (measured ceiling), H.264 MP4, verified before publish.
- **Camera and presentation** (`pipeline/solidworks_camera.py`): maximize the owned window, hide the FeatureManager tree (native `Hide/Show Tree Area` command), standard isometric + fit + margin + centring after
  every committed feature, verified on the rendered picture and native orientation; 3.2 s final hold; everything restored on completion, failure and cancel. `camera_log.json` per run, `camera` block in the manifest.
- **Workspace layout:** see `FINAL_UI/docs/verification/v6/WORKSPACE_REPORT.md` (collapsible Material and Runtime & cost sections, Pipeline Results closed by default and filling to the workspace bottom).
- **Camera cadence:** whole-part zoom-out with the working orientation kept (15 % margin), isometric only after every second successfully completed feature and at the end (held >= 3 s), per-part feature counter, boundaries before each feature / after each sketch is defined / after each commit. See the cadence section of `RECORDING_CAMERA_REPORT.md` (includes what is NOT met).
- Docs: `docs/solidflow-upgrades/RECORDING_CAMERA_REPORT.md`, `RECORDING_VERIFICATION.md`, evidence in `recording-evidence*/`.

## v5 (2026-11-26, branch `ImprovementsV5`)
### Added
- **Material upgrade (2D -> 3D):** strict `material_extraction` contract; catalog loader (demo, company folder `materials.json` / CSV / `.sldmat`, installed SOLIDWORKS libraries); deterministic resolver
  (exact matches only, fuzzy = suggestion, labelled manual override); native SOLIDWORKS 2025 assignment with read-back after save and reopen; mass-based illustrative cost; STL appearance sidecar with a
  stale-colour guard; Material section in Pipeline Results, Part Setup folder control, Projects / Recent columns, batch totals.
- **3D -> 2D pipeline:** `reverse/` package (durable jobs, serialized CAD worker, B-rep inventory, view / sheet planner, native drawing, sections, feature-aware dimensioning with coverage ledger and
  read-back verification, PDF QA, template generator, audited review workflow), native `.drwdot` + `.slddrt` templates (ANSI B / ANSI C / metric A3), HTTP API, `3D -> 2D` page.
- Tools: `tools/material_e2e.py`, `tools/reverse_gates.py`, `tools/reverse_http_e2e.py`, `tools/roundtrip_compare.py`; reproducible browser regression `FINAL_UI/tests/e2e/run_v5_all.sh`.
- Docs: `docs/solidflow-upgrades/*`, `docs/test-reports/2026-11-25-v5-report.md`, evidence folders.
### Changed
- Layout: results-section accent bars no longer overlap text; viewer header badges no longer truncate; automated layout audit added.
- Store robustness: cancel flag file, locked atomic reads / writes, retry resets parts to queued.
### Known limits
- Revolved bosses / shafts, fillets and chamfers are review items; no detail / auxiliary views; a crowded sheet can leave a section without room; the engineering review gate and a comparison with
  engineer-prepared drawings were not run. See `docs/solidflow-upgrades/IMPLEMENTATION_REPORT.md`.

## v4 (2026-11-25)
- Scoring tab, Extraction-to-Model Fidelity rubric, standardized grading spectrum, colour-coded numbers, always-fresh UI assets, Projects previews and batch folders, run estimates. See `STATE.md`.
