# Native dimensions and attached machining annotations

## Completeness planner
For each reference requirement assign one primary display view and native annotation. Audit overall length/width/height, horizontal/vertical hole center spacing, edge-to-center offsets, bore diameter/depth, counterbore diameter/depth, thread callout, exterior radius and surface notes. For small-hole pattern check horizontal pitch (already apparently present), vertical pitch, horizontal edge offset and vertical edge offset; verify origin convention. For large bores check spacing and horizontal/vertical position. Analyze constraints to identify missing locating dimensions without overdimensioning. Preserve explicit reference dimensions even if redundant by design, unless user-approved change; flag accidental generated duplicates.

Use model-associated dimension types (linear, radial, diametric, ordinate or angular as source requires). Attach to real edges, center marks or feature geometry. Preserve exact fractional/decimal representation, units, tolerance formatting, trailing zeros, quantity prefixes, depth and thread notation. Prefer native hole callouts when they can faithfully represent source. Otherwise use an editable native attached note for source machining wording; do not overwrite measured dimension values to disguise disagreement. A note must never say merely 'reference source PDF'. Do not add generic diameter beside a complete machining note unless distinct requirement exists.

## Leader policies
| Annotation | Anchor |
|---|---|
| Small-hole drill group | representative actual hole edge, group quantity verified |
| Drill/counterbore note | applicable bore edge or visible counterbore feature in intended view |
| Side-port drilling/thread note | side-port circle/edge, with arrow pointing to the hole |
| GR. FLAT or other machining note | relevant machined surface edge, not center of empty sheet |
| External radius | actual outside fillet arc, quantity only when confirmed |
| Global note | designated notes area; no fabricated leader |

Leader heads touch intended feature within geometric tolerance; tails align to text block. Avoid crossing unrelated geometry, dimensions and text. Prefer one elbow and short horizontal landing when suitable. Keep native dimension arrows and extension lines for normal measurements; use native displaced-text leader when needed, not arbitrary leader notes masquerading as dimensions. All linear dimension values, including vertical dimensions, use horizontal text orientation/custom positions as requested. Keep angular/radial notation legible and preserve required symbols. For exterior fillet missing in source, derive only from actual model and label supplemental in QA; if radius ambiguous do not invent it. Exact mode flags non-source additions for approval; optimized mode may include verified supplemental radius.

## API verification
Discover supported annotation positioning, dimension text orientation, leader attachment, text format and display dimension operations from installed SolidWorks API and existing wrappers. Verify after rebuild by reading position, attachment and measured values. If native dimension cannot express source text faithfully, preserve source callout separately and report difference. No free-floating feature-specific notes; no detached arrows, fake geometry or raster-only export.
