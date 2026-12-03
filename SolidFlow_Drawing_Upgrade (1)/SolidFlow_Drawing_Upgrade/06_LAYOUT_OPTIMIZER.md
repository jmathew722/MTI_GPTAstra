# Sheet utilization and annotation layout

## Modes
- Reference Exact: reproduce source view arrangement, relative coordinates, scale and formatting. Only repair overlaps/clipping with minimal necessary displacement; report deviations. If source scale unknown, derive from known physical geometry and PDF page size only when calibrated; otherwise mark unknown. Required template may conflict; report conflict rather than silently rescale.
- Manufacturing Optimized: preserve source semantic content and native projection; choose common scale and view positions that maximize usable sheet area while maintaining readable annotation lanes. Horizontal text and custom positions apply in both modes; report deliberate deviation in exact mode.

## Geometry and constraints
Represent printable sheet polygon minus border, title block, revision table and reserved notes zones. Use actual view outline including projected geometry and native annotation bounding boxes after rebuild. Obtain rendered text extents from API if available or PDF glyph bounds; estimated font metrics only for initial planning. Normalize to sheet meters. Keep all content within safe area. Suggested initial configurable margins: 5 mm inside usable border, 2 mm annotation clearance, 6 mm between dimension lanes, 10 mm view-to-view clearance; adapt to template, font and scale. These are layout defaults, not drafting-standard claims.

## Solver
1. Enumerate template-supported scales and aligned view-group placements. Reserve annotations before selecting scale.
2. Generate candidate positions for each dimension/label using outside lanes on left/right/top/bottom and source anchor preference. Route leaders with orthogonal or conventional angled segments and short landing. Group associated machining notes with view.
3. Reject any candidate intersecting text, title block or unrelated view geometry. Allow intended leader-to-feature contact, dimension extension contact and conventional dimension crossings only when unavoidable and not ambiguous.
4. Place highest priority notes first, then overall dimensions, locators, feature dimensions, supplemental notes. Use deterministic greedy + bounded backtracking or existing constraint solver. Optimize view group translation/scale jointly. Evaluate collisions on actual rebuilt output.
5. If infeasible, expand spacing, reduce scale, or choose larger approved sheet only when allowed; preserve source scale in exact mode and flag unsatisfied layout.

Cost = hard violations (reject) + weighted leader crossings + displaced source coordinates + leader length + excess whitespace + imbalance. In optimized mode increase weight on readable occupied area; in exact mode increase source-coordinate fidelity. Never maximize utilization by reducing text size below template minimum. Measure geometry occupancy separately from annotation envelope; use 65–85% occupied envelope as soft initial target, not hard pass threshold. Do not fill page with unnecessary annotations.

## Iteration
Rebuild, export temporary PDF, inspect measured text/line boxes, repair collisions, reacquire anchors. Default max 3 correction passes; stop on no improvement or repeated state hash. Record before/after metrics, scale, sheet size, bounds, crossing counts and exact-mode deviations. Final check: no clipped notes, no overlapping text, horizontal linear labels, properly attached leaders, no title-block overlap, projection alignment retained.
