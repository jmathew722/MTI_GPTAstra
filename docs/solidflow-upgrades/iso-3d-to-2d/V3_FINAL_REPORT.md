# V3 final report: drawing-quality hard gates (3D -> 2D)

Date 2026-12-10, branch `Improvementsv13`, SOLIDWORKS 2025 SP5, no API spend ($0, cached/CAD-only). Full ledger: `01_ISO_3D_to_2D_FINAL/01_ISO_3D_to_2D/EXECUTION_LEDGER.md` (V3 section). Evidence: `docs/solidflow-upgrades/iso-3d-to-2d/v3-evidence/` (PDFs, sheet PNGs, defect overlays, gate JSON, before/after table).

## Verdict
**Partially complete.** The gate system, deterministic top-right isometric layout, native read-back, production block, defect overlay and UI panel are implemented and tested. **Only 1 of 6 live parts (157-C) passes all eight gates;** the other five are correctly BLOCKED. The package's remaining targets (collision-free dimension lanes everywhere, generated hole-depth callouts) are not met.

## Source gap
The V3-specific files (`DRAWING_QUALITY_CONTRACT.md`, `REFERENCE_DRAWING_REVIEW.md`, seven reference images) were not in the repository. The gates DQ01-DQ08 are derived from the execute prompt and documented in `DRAWING_QUALITY_CONTRACT.md`. Only the A001151E reference/generated pair was available and was inspected.

## What changed
* `reverse/drawing_quality.py`: DQ01-DQ08, measured evidence only, unmeasured = fail, no aggregate score, `drawing_quality.json` + overlay PNG.
* `reverse/planner.py`: iso anchored top-right of sheet 1 first, orthographic group centred in the free area, lane band; flag `SOLIDFLOW_DQ_LAYOUT`.
* `reverse/drawing.py`: snaps the real isometric outline into the corner (undone if it would overlap).
* `reverse/section_views.py`: sections slide along their parent alignment and keep their label on the sheet.
* `reverse/engine.py`: per-view read-back after reopen (outline, display mode, edges flag, orientation), annotation inventory, gate evaluation, production block; flag `SOLIDFLOW_DQ_GATES`.
* UI: Drawing quality card (gate table, blocked banner, defect overlay, JSON), `service.py` fields.
* Tests: `tests/test_drawing_quality.py` (36). Two existing tests were adapted to evaluate the planner in the layout mode it now uses (`tests/test_reverse.py`, `reverse/iso_layout.py`).

## Measured
| | Before (old layout) | After |
|---|---|---|
| Parts passing all 8 gates (6 live parts) | 0 | 1 (157-C) |
| Blocking P0 defects, total | 86 | 56 |
| DQ01 (iso, top-right, Shaded With Edges, after reopen + PDF) | pass 6/6 | pass 6/6 |

The first baseline (default B profile on a C template) had the isometric mid-sheet and all views clustered lower-left; that failure mode is now measured (DQ08 / plan vs sheet).

## Remaining defects and limitations
* DQ02: extension/dimension lines through text and stacked callouts on dense parts (122-D, 25207, 4071-C).
* DQ04: blind-hole depth and counterbore callouts still `review_required` for several parts; tolerances/finish/threads/datums stay review items (never invented).
* DQ03: 122-D / 25207 dimension text beyond the border (fixed 30 mm lane band).
* No native rebuild-measure-reposition loop beyond the existing 3-iteration collision repair; no per-dimension lane solver.
* Not run: reference-mode with PDF lineage discovery, holdout split, Playwright/screenshots of the new UI panel, ISO-profile (A3) live build.
* `GetOrientationName` is language dependent and empty for projected views; thresholds are house rules; no ISO compliance is claimed.

## Rollback
`SOLIDFLOW_DQ_LAYOUT=0` (previous placement) and/or `SOLIDFLOW_DQ_GATES=0` (no gate evaluation). Artifacts of earlier runs are untouched; the new JSON/PNG are additive.
