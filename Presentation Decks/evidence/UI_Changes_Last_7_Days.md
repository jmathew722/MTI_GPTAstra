# UI and pipeline changes, last 7 days

Window: **Wed 2026-11-25 00:00 to Wed 2026-12-02 ~03:00, America/New_York (EST, UTC-5)**. Source: `git log --since='2026-11-25' --all`,
`git diff 53cb980..HEAD -- FINAL_UI/web` (54 files, +8,546/-100 lines), STATE.md / CHANGELOG.md / docs/test-reports, and the running app
(build of branch `ImprovementsV9`, commit `16ce4d7`, served on port 8251 for this session). Evidence IDs refer to `Screenshot_Manifest.csv`.

Status legend: **LIVE** = seen working in the running app during this session (screenshot captured) · **SHIPPED** = in the committed build, covered by tests, not exercised live here ·
**PARTIAL** = works with stated gaps · **NOT SHOWN** = exists in code, no live evidence captured.

## 1. UI changes (FINAL_UI/web)

| # | Change (commit) | Status | Evidence |
|---|---|---|---|
| 1 | Grading spectrum 0-100 across Scoring, Projects, Workspace, Pipeline Results; Fidelity-score chip (2f52a59, 319856d) | LIVE | `10_ui_chips_api_cost_fidelity_status.png` (93.2 Excellent), `10_ui_scoring_page.png` |
| 2 | Scoring tab, project previews, newest-first order, run time/cost estimates (dc2875b) | LIVE | `10_ui_projects.png`, `10_ui_scoring_page.png`, `10_ui_runtime_cost_after.png` |
| 3 | Always-fresh UI assets; larger violet/gold action buttons (008e7f1) | LIVE | every workspace capture (gold Run Pipeline) |
| 4 | Material library folder control + Material results section (8c91b28); MTI catalog (139 materials, 11 classes) in the selector (Dec 2) | LIVE | `10_ui_part_setup_material_selection.png`, `10_ui_material_selection_open.png` |
| 5 | Material verification in the STL viewer ("Preview: material not verified" banner; verified state after assignment) | LIVE (unverified state) / SHIPPED (verified state) | `10_ui_stl_viewer_material_banner.png`; verified-state screenshots in `10_ui_material_verified_AISI1018_viewer_FROM_D_RUN.png` come from the materials test run earlier on Dec 2 (same app, port 8241), not from the demo part |
| 6 | Collapsible Material Selection and Runtime & cost, results drawer starts closed (92cfc60) | LIVE | `10_ui_runtime_cost_after.png`, `05_2d3d_results_open.png` |
| 7 | Pipeline Results sections: Overview, Extraction, Build plan, Verification, Material, Engineering flags, Model check, Must-Meet Specs, Corrections, Files, Cost, Console, Events, Scoring Rubric | LIVE | `05_2d3d_results_*.png` |
| 8 | Engineering flags with drawing-linked "Show on drawing" and annotated PDF (23-engineering-markup) | LIVE on A001921E (Nov 25 run) | `10_ui_engineering_markup_A001921E.png`. The Dec 2 demo part A001151E has 0 located findings (engineering_markup status `not_needed`) |
| 9 | 3D to 2D page: viewers, setup rail (template, reference drawing, advanced, runtime), batch queue, review workflow (94d19fa, d1253fa) | LIVE | `06_3d2d_setup_*.png`, `08_3d2d_complete_full.png`, `10_ui_3d2d_*` |
| 10 | Reference drawing: auto-find, upload, saved source, confidence, provenance (v7) | LIVE | `06_3d2d_reference_match_mode.png`, `06_3d2d_provenance.png` |
| 11 | Source PDF toggle; side-by-side / overlay / difference viewer (v7, v8) | LIVE | `09_3d2d_source_pdf_vs_generated.png`, `09_3d2d_drawing_*.png` |
| 12 | Cost, runtime and estimate panels for 3D to 2D (v8, feab97d); API cost chip | LIVE | `10_ui_3d2d_stage_tracker_10_stages.png`, `10_ui_3d2d_batch_queue.png` |
| 13 | Export gating: "Draft: review required", acknowledgement checkbox, SLDDRW / PDF / report / ZIP (v7) | LIVE | `09_3d2d_export_ack_checked.png`; downloaded files match the job output byte for byte (see run report) |
| 14 | Part Setup: save part to session, Upload drawing / folder; Run options (no-cache, record) | LIVE | `02_2d3d_saved_ready.png` |
| 15 | **Weldments** and **Weldment Pipeline Results** tabs (ced7fd5, Dec 2) | LIVE (real SolidWorks worker, plan-file input) | `10_ui_weldments_*`, `10_ui_weldresults_*` |
| 16 | Part cost / material price estimates removed; header chip relabelled "API cost" (Dec 2) | LIVE | `10_ui_chips_api_cost_fidelity_status.png` ("MATERIAL (physical data, no price)") |
| 17 | Batch folders, Run All Parts, Retry failed | SHIPPED, NOT SHOWN (Run All is a paid multi-part action; not run for this demo) | - |
| 18 | Recording (SolidWorks window) option | SHIPPED, NOT SHOWN | - |
| 19 | Learning loop save | NOT AVAILABLE: UI says "server has no learning-loop endpoint (gap G3)" | `05_2d3d_results_flags.png` |

## 2. Pipeline and backend improvements behind those screens

- v7/v8 reference-driven 3D to 2D: reference resolution, drawing replication (source frame, DrawingSpec, native sheet geometry, verbatim notes, source placement), measured layout loop, comparison, QA gate (e96d3fc, 54fea45).
- v9 fidelity fixes (Dec 2, E060-E063): all source views reproduced (A001151E 1/3 to 3/3), no placeholder note text, clipping fixed at source, uncertain text surfaced.
- Cost accounting: usage from token counts x versioned pricing (`config/pricing.json`, rates of 2026-11-27); unknown stays "unavailable", never $0.
- Materials: MTI library resolver (no fuzzy auto-match), SetMaterialPropertyName2 with read-back after reopen, STL `*.material.json` sidecar bound to the STL hash.
- Weldments: structural members (Weldments toolset), cut list, member scoring, plan self-checks, revisioned corrections; real worker verified (see run report).
- Tests: pipeline suite 1,776 passed / 68 skipped / 0 failed (Dec 2). The deck's "1,018 tests" figure is a Nov 2 historical value.

## 3. Not implemented, partial, or branch-only (do not present as done)

- Reverse pipeline never reaches `verified`: A001151E ends **review required** (coverage 63.3%, 23 open items, 1 value mismatch, section/detail views not rebuilt).
- Mixed per-body materials cannot be set: the SolidWorks 2025 API reads a body's material but has no setter. One material per part.
- Weldments: only square/rectangular tube from the ANSI inch library; welds are recorded in the plan and exports but **not modeled** in the CAD or STL; the live run used a hand-authored plan file, not a drawing (extraction of a real weldment drawing was not run); output is a part file, no assembly file.
- GD&T / diameter glyphs are not printed by the export font; fillets/chamfers/bosses left for review in the reverse path.
- Observed UI defects during the demo (not fixed, for the record): Engineering-flag rows in the 2D to 3D drawer render as "MEDIUM" badges with empty bodies for A001151E; the Source PDF pane labels the matched reference "A001171E.PDF" while its SHA-256 equals `data/inputs/simple_parts/A001151E.PDF`; the weldment run selector label still reads "Running - rev 1" after completion.
