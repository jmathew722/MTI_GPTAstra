# Drawing fidelity report: 117-C_ir

- State: **NEEDS_REVIEW** (13 P0 issue(s): CLIPPING)
- Mode: manufacturing_optimized
- Score: **93.7** / 100  (CAD-only: no source drawing)
- P0 issues: CLIPPING

## Categories

| Category | Weight | Passed / applicable | Points |
|---|---:|---:|---:|
| geometry_views | 20 | 4 / 4 | 25.0 |
| dimensions | 25 | 55 / 59 | 29.13 |
| machining_notes | 20 | 0 / 0 | n/a (redistributed) |
| hidden_centerlines | 15 | 8 / 8 | 18.75 |
| leaders_text | 10 | 14 / 14 | 12.5 |
| layout | 10 | 2 / 3 | 8.33 |

## Failed requirements

- `L019` (dimensions): blind-hole depth: the native callout is checked by the engineer (no section view is generated in this version)
- `L058` (dimensions): blind-hole depth: the native callout is checked by the engineer (no section view is generated in this version)
- `L064` (dimensions): RuntimeError: the cut edges needed for this dimension are not visible in the section
- `L075` (dimensions): RuntimeError: the cut edges needed for this dimension are not visible in the section
- `LAYOUT-no-clipping-or-text-overlap` (layout): None

Software QA is not engineering approval. VERIFIED needs score >= 95 and zero P0 issues; this part is PRELIMINARY / FOR REVIEW until an engineer dispositions it.
