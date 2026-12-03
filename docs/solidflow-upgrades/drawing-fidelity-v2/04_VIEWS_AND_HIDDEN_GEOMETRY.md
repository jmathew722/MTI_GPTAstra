# Native views, projection and hidden lines

## View plan
Use original primary/side/lower view orientation, source projection convention and view alignment. Identify which projected view reveals blind holes and stepped bores. Preserve view parent-child alignment in native drawing. Use reference scale if specified and verified in exact mode; use common template-supported scale in optimized mode. Do not distort model views independently. Optional isometric view remains shaded under existing SolidFlow convention unless reference reproduction forbids adding it.

## Hidden geometry strategy
- Primary and side views default to hidden-lines-removed unless source or manufacturing clarity requires hidden edges.
- For lower projected view of A001151E, enable hidden-lines-visible where actual internal features are required. Prefer native display state and selective hidden-edge visibility where supported; suppress unrelated clutter without suppressing required bore boundaries.
- Verify actual model depth, counterbore steps, blind termination, drill tip only if represented, through-holes, intersection of side port with bores and cosmetic thread conventions. Do not fabricate a drill cone or hidden line for unmodeled geometry. A cut that ends flat must not be rendered as a cone merely to match a screenshot.
- Use native center marks/centerlines with proper line styles, not hidden line styling. Use native layer/style settings and plot weights; verify dashed strokes survive PDF export.
- If native selective display is unavailable, use full hidden-lines-visible in the necessary view and report clutter; consider a properly labeled section/detail only in optimized mode when required. Never silently replace a reference view with a section. Do not raster overlay internal geometry or draw disconnected sketch lines to fake model edges.

## SolidWorks API implementation
Inspect installed interop/type libraries and existing wrappers for view display modes, projected views, hidden-edge/show-hide controls, center marks, view transforms and rebuild methods. Use actual supported methods/enums; do not invent signatures. Record version and tested call patterns. Rebuild after mode changes, reacquire view entities, verify actual hidden-edge display and rendered output. If a capability is unsupported, emit explicit diagnostic and hold P0 release.

## Tests
Fixture: stepped blind hole with flat termination, modeled drill-point hole, through-hole, intersecting port, cosmetic-thread hole, four-hole pattern. Check correct view, projected depth and style, no hidden lines in unrelated views unless required, no duplicates. Inspect native drawing and PDF at print scale. For A001151E compare lower view to source with geometric registration, not raw pixel equality.
