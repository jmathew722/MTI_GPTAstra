# Validation, scoring and bounded correction

Integrate with existing SolidFlow scoring rubric and Corrections tab; do not overwrite existing global scoring semantics without migration. Add drawing-specific score out of 100, configurable weights below. Score from per-requirement evidence, not a model's subjective assessment alone.

| Domain | Weight |
|---|---:|
| Geometry and view/projection fidelity | 20 |
| Dimension completeness and accuracy | 25 |
| Machining notes, threads and tolerances | 20 |
| Hidden edges and centerlines | 15 |
| Leader attachment and text orientation | 10 |
| Layout, readability and sheet utilization | 10 |

Each category = weighted satisfied applicable checks / applicable checks × category weight. Unknown required checks fail verification, not silently N/A. Truly inapplicable category redistribute weight proportionally and disclose. Deduplicate requirements so repeated labels do not inflate score. Use separate P0 release gate: missing/incorrect required dimensions, machining notes, unverified source critical values, incorrect hole geometry, detached required leaders, clipping or invalid export block VERIFIED regardless of numerical score. Suggested target >=95 with zero P0; threshold configurable.

## Verification layers
- Semantic: compare source inventory to native annotation list and actual exported text, normalize only equivalent formatting while separately checking exact source text.
- Geometric: validate view transforms, model measurements, hidden-edge coverage and leader anchor entity; use actual view/edge projection. Check nominal and tolerance separately.
- Visual: render source and output at common scale, register views, create overlays/diff and full-page comparison; treat line style/font variation separately from geometry. Raster similarity is not evidence of dimension correctness.
- Layout: inspect native/PDF text extents, clipping, crossings and leader attachment. Verify arrows point at intended features.

Issue fields: ID, requirement ID, severity, view, expected, actual, evidence, candidate repair, status, attempts. Repair order: projection/geometry state -> semantic annotation -> anchor -> layout -> export. Each repair idempotent; update existing native objects using stored IDs instead of adding duplicates. Rebuild and recheck all affected requirements. Max 3 passes default, stop on stagnation, retain best valid snapshot. Never modify source part as correction. State VERIFIED, NEEDS_REVIEW, FAILED or BLOCKED; only VERIFIED when all gates pass. Provide actual diagnostics rather than fabricated scores. Draft exports clearly marked in metadata/UI and not represented as verified.
