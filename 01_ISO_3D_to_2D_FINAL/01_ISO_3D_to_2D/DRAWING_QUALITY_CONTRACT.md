# Drawing quality contract (repo-authored, 2026-12-10)

The V3 package's own contract file was not supplied. This file is the contract as implemented, derived from the V3 execute prompt. Code: `2D-3D-CAD-Test-Generation/reverse/drawing_quality.py`. Tests: `tests/test_drawing_quality.py` (every gate has an injected-defect test). Report per part: `drawing_quality.json` (+ `drawing_quality_overlay.png`).

Eight MANDATORY gates. **No aggregate score.** One failed or *unmeasured* gate sets `production_ready = false`, status `BLOCKED`, and the run's verification status can no longer be `passed`.

| Gate | Requirement | Evidence (measured, never assumed) |
|---|---|---|
| DQ01 | Exactly one native isometric, top-right of sheet 1, Shaded With Edges | Reopened SLDDRW: `GetDisplayMode2`, `GetDisplayEdgesInShadedMode`, `GetOrientationName`, `GetOutline`; exported PDF raster coverage inside the outline |
| DQ02 | No text/text overlap, no text inside a view outline, no line through text | PDF text boxes + vector strokes |
| DQ03 | Nothing clipped, outside the border, or on the title block | PDF text + reopened view outlines vs plan regions |
| DQ04 | Every applicable characteristic covered (hole X/Y, diameter, depth, counterbore) | `dimension_coverage.json`; tolerances/finish/thread spec/datums stay review items (never invented) |
| DQ05 | No dangling dimension; every machining note has a leader | `annotation_inventory.json` (native read-back) |
| DQ06 | No literal markup; diameter symbols really drawn | PDF text + vector glyph detection |
| DQ07 | Projected views on the correct side and aligned; required notes verbatim | Reopened outlines; `fidelity.json` source text vs PDF text |
| DQ08 | Views not clustered; sheet used evenly | Reopened outlines vs usable area |

Flags: `SOLIDFLOW_DQ_GATES=0` disables the gate evaluation; `SOLIDFLOW_DQ_LAYOUT=0` restores the previous planner placement. Thresholds are house layout rules, not drafting-standard claims. Passing is not manufacturing approval or ISO compliance; drawings stay PRELIMINARY / FOR REVIEW.
