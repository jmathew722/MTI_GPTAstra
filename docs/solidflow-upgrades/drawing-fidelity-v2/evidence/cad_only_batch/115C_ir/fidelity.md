# Drawing fidelity report: 115C_ir

- State: **NEEDS_REVIEW** (2 P0 issue(s): CLIPPING)
- Mode: manufacturing_optimized
- Score: **93.3** / 100  (CAD-only: no source drawing)
- P0 issues: CLIPPING

## Categories

| Category | Weight | Passed / applicable | Points |
|---|---:|---:|---:|
| geometry_views | 20 | 4 / 4 | 25.0 |
| dimensions | 25 | 34 / 37 | 28.72 |
| machining_notes | 20 | 0 / 0 | n/a (redistributed) |
| hidden_centerlines | 15 | 3 / 3 | 18.75 |
| leaders_text | 10 | 6 / 6 | 12.5 |
| layout | 10 | 2 / 3 | 8.33 |

## Failed requirements

- `L009` (dimensions): blind-hole depth: the native callout is checked by the engineer (no section view is generated in this version)
- `L027` (dimensions): blind-hole depth: the native callout is checked by the engineer (no section view is generated in this version)
- `L028` (dimensions): counterbore diameter and depth need a section or detail view
- `LAYOUT-no-clipping-or-text-overlap` (layout): None

## Exterior radius

- 4X R0.250: drawn as a supplemental native radius dimension

Software QA is not engineering approval. VERIFIED needs score >= 95 and zero P0 issues; this part is PRELIMINARY / FOR REVIEW until an engineer dispositions it.
