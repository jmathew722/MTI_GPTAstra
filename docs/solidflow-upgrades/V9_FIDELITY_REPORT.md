# V9 report: 3D -> 2D drawing fidelity (fork C, 2026-12-02)

Scope: `SolidFlow_Implementation/docs/02_DRAWING_FIDELITY.md`, `01_ARCHITECTURE.md`, tests D01-D06 and R02 of `04_TEST_AND_RELEASE.md`.
Live environment: SOLIDWORKS 2025 SP5 (33.5.0), open on this machine; OpenAI extraction through the budget guard (key from the secure `.env`, never printed).
Evidence (generated, local): `outputs/solidflow_upgrade/<run>/` with `drawings/<case>/`, `overlays/`, `reports/`, `gates/`. Run ids: `baseline` (before), `final` (after).
Everything stays `PRELIMINARY / FOR REVIEW`: **no run reached `verified`**, and none claims it.

## What v8 already did (kept) and what the live baseline showed

v8 already has reference resolution (hash-confirmed, never by filename), extraction with text-layer positions, a DrawingSpec, source-coordinate placement, measured layout loop,
auto-arrange (`AlignDimensions`), reopen verification, an honest status machine, and the comparison UI (side by side / overlay / difference, counts, issue list, exports).
The live baseline on `A001151E` (`115C_ir`) and `A001171E` (`117-C_ir`) found real defects at the source:

| Defect | Evidence (baseline) | Fix |
|---|---|---|
| Two of three source views not reproduced; the elevation under the plan lost, the plan view in a corner, all notes floating without views | `block`: R001-R003 `view_missing`, `view_center_dev` none | E060: `planner.role_dims` (projected views are sized from their base) + replication accepts the elevation BELOW a plan base |
| Side view planned transposed (2.75 x 1.5, SOLIDWORKS makes it 1.5 x 2.75) and overlapping the isometric in Standard mode | `probe_std` preview | E060 (same) |
| `MODEL No. 90 B` ran off the sheet | `block`: R004 not verbatim, R021 clipping | E063: note font fitted to the source box width |
| Placeholder heading `REFERENCE NOTES FROM SOURCE DRAWING (...); FOR REVIEW:` typed onto the sheet in Match mode | code, `refrun.add_reference_notes` | E062: block holds only the source's note text; `placeholder_notes` guard fails any placeholder wording |
| Source text printed at the source's own page edge counted as our clipping | `block` clipping | `source_clipping` (inherited, reported, still blocks `verified`) |
| Low-confidence OCR text was only stored, not surfaced | `reference_extraction.json` `uncertain` | `uncertain_text` issue per item; blocks `verified`; text kept exactly as read |
| Matched reference had no revision in the UI | spec 01 | `reference.revision` (printed only; `missing` when none) + Revision row in the provenance panel |
| "Auto Dimension" | spec 02 | E061: `IDrawingDoc.AutoDimension` returns Success and adds nothing in a drawing view (probe); it is not wired. Dimensions: feature-aware dimensioner + `InsertModelAnnotations3` + `AlignDimensions` AutoArrange |

## Before / after (same inputs, same cache)

| case | part | before | after |
|---|---|---|---|
| block | 115C_ir | views reproduced 1 of 3, notes verbatim 25/26, clipping 1, critical 2, anchor dev 357.7 mm | views reproduced 3 of 3 (centre dev max 0.43 mm), notes verbatim 24/24, own clipping 0 (1 inherited from the source), critical 1, anchor dev 172.2 mm |
| cbore | 117-C_ir | notes 31/32, critical 5, 2 views missing | notes 32/32, critical 5, 1 view missing |

Overlays: `outputs/solidflow_upgrade/{baseline,final}/drawings/<case>/<part>/comparison/page-001_{side_by_side,overlay,diff}.png`.
300 DPI title-block crops of generated and source sheets and the full-page 300 DPI render check: `outputs/solidflow_upgrade/final/overlays/`, `reports/render_check.json`
(all pages render at 300 DPI; ink in the outer 3 mm of the page: 0 for block / cbore, 0.011 % for b4028).

## Case status (honest)

| ID | Case | Status | Evidence / reason |
|---|---|---|---|
| D01 | Native part + exact reference PDF | **PASS (build, reopen, notes verbatim); not verified** | block, cbore, p116, b4028, ring: SLDDRW + PDF saved and reopened (`reopen_check.json`), notes verbatim 24/24, 32/32, 22/23, 33/33, 42/48. Status stays `needs_review`: non-associative source notes, anchor deviations (limit 1 mm vs 100-270 mm for matched dimensions that cannot move without collisions), critical value mismatches |
| D02 | Dense notes and dimensions near page edges | **PASS** | block title block + edge text: no own clipping; `CHARTPAK LEEDS, MASS. SPH 10732` is at the source's own page edge and is reported as `source_clipping` |
| D03 | Multiple sheets, detail/section, tolerances/GD&T | **PARTIAL** | `multipage` (2 sheets): both sheets built, per-sheet reconciliation reported; 3 source views (sections/details) not rebuilt, 12 of 48 note lines differ (GD&T glyphs the export font cannot print), listed |
| D04 | Scanned / ambiguous text | **PASS** | OCR-uncertain text is flagged `uncertain_text` (e.g. `CRAFTPAK LEEDS, MASS SPS`, `ANGULAR DIM. +- 1/4`), never corrected or invented |
| D05 | Missing or conflicting reference | **PASS** | `wrongref` (A001651E's drawing against A001151E's model): `rejected_unrelated`, "0 of 14 printed dimensions exist on the model", falls back to a standard drawing, no replication report, no `verified`. Missing reference: unit tests `test_resolve_match_without_source_blocks_with_reason_or_falls_back`, `test_resolve_ambiguous_auto_is_not_guessed` |
| D06 | Model dimension mismatch | **PASS** | block R009: reference prints .50, model's true value is 0.4375: `value_differs`, true value shown, **no text override** (grep of `reverse/`: `SetText` only for `NX <MOD-DIAM>` prefixes) |
| R02 | Save/reopen/export, cancellation | **PASS** | `final/gates/gates.md`: 10 of 10 (cancellation between parts, source hash unchanged, user-open part untouched, corrupt file and unwritable folder fail cleanly) |

## Not achieved (do not hide)

* **Exact placement of matched dimensions**: the dimensioner places associative dimensions where they do not collide; moving them to the source position is accepted only when measured collisions do not rise. Anchor deviation therefore stays 90-270 mm for many dimensions (blocks `verified`).
* **Section / detail / auxiliary views are not rebuilt** (`cbore` 1, `multipage` 3 views, `ring` 1). Dimensions on extra sheets are source notes, not associative.
* **GD&T / frame glyphs and the diameter glyph** are not printed by the export font (`p116` 1 note, `multipage`/`ring` 6-12 lines).
* **Dimension completeness**: source dimensions the model cannot reproduce become verbatim non-associative notes (`unresolved_source_item`, 6 on block, 14 on cbore, 15 on b4028). A001151E's forward-built model differs from its drawing (.50 vs .4375, 1.38 vs 1.5), so those are real mismatches, not tool errors.
* **Fillets, chamfers, bosses** are still `review_required`, not dimensioned automatically.
* `p116` view centre deviation 1.17 mm (limit 1.0 mm): open.
* Student-licence watermark on PDFs ("SOLIDWORKS Educational Product") is the installed licence, not a drawing defect.
* Not run: scanned drawings beyond the v8 set (no other native part + reference pair in the repo), a section-heavy reference.

## Tests

* `tests/test_reverse_v9.py` (new, 9 tests): placeholder detection and block, no heading, projected-view sizing, three-view replication with the elevation below the plan, note width fit, inherited edge clipping, revision from the title block only, low-confidence text blocks `verified`.
* `FINAL_UI/tests/unit/referenceview.test.js`: revision row.
* Reverse/reference/replication suites: 135 passed, 1 skipped. Full `tests/` suite (PYTHONUTF8=1, from `2D-3D-CAD-Test-Generation/`): 1776 passed, 68 skipped, 0 failed (includes tests other work added concurrently). `FINAL_UI` `tests/server -k "reverse or reference"`: 50 passed. `node --test tests/unit`: 321 of 323 pass; the 2 failures (`registry`, `store`) are outside this change and also fail on a clean HEAD.
* Playwright (`31-v5`, `34-v7`, `35-v8`, isolated `MCAGENT_DATA`, port 8233): 58 passed; 5 failed in the full run, of which 93, 99 and 122 pass when run alone (order / load) and 181, 182 need a seeded session part (`run_v8_all.sh`), unrelated to this change.

## Reproduce

`cd 2D-3D-CAD-Test-Generation; $env:PYTHONUTF8=1`
`python tools/v9_accept.py --run-id <id> block cbore p116 ring multipage b4028 wrongref` (SOLIDWORKS required; extractions are cached in `outputs/solidflow_upgrade/_extraction_cache`, a PDF without one costs one budgeted call)
`python tools/v9_report.py <id> [baseline-id]`, `python tools/v9_render_check.py <id>`, `python tools/reverse_gates.py --part <SLDPRT> --out <dir>`, `python tools/probe_autodim.py <slddrw> <out>`.
