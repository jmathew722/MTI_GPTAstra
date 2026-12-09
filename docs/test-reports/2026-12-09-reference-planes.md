# 2026-12-09 test report: reference planes (datum) for inclined features

Branch `ImprovementsV12`. Design: `docs/superpowers/specs/2026-12-09-reference-plane-datum-design.md`. Error log: E067.

## What ran

| # | Run | Result |
|---|---|---|
| 1 | Original failure (before): sheet-metal Thelio plate | Not this feature: planner skipped all 12 features (bends unsupported), "plan produced no solid". Spend was $5.02 of $20, not the cause. |
| 2 | Live probe of `InsertRefPlane` (SolidWorks 2025 SP5) | Angle constraint 16 works only with hinge line mark 0 + base plane mark 1; every other combination returns an untilted plane (E067). |
| 3 | Golden plan `tests/golden/ir/datum_branch.json`, CadQuery reference + native SolidWorks | 10/10 features built; every per-feature volume within tolerance; bbox ok; volume ok. |
| 4 | User drawing (inclined 40 deg branch on a base plate), paid extraction + plan, run 1 | Planner used `datum` on its own. CadQuery reference built; the run then stopped on a `KeyError: None` in the containment check (a datum start has no axis). Fixed. |
| 5 | Same plan rebuilt offline in SolidWorks | 14/15 built; fillet F013 skipped: the wall-face probe point fell outside a face trimmed by a later cut. Fixed (two probes). |
| 6 | Full pipeline, fresh plan, run 2 (`output/branch_run2`) | Gate 1 OK, 16 features planned, **16/16 built in SolidWorks**, `sw_ok` true, bbox ok, volume ok (62.186 in3 vs reference). Extraction-to-Model Fidelity **97.5** (coverage 0.8, no API cost for scoring). The second, independent plan also used a datum. |

Cost: extraction $0.23 + two plans ($0.44 + $0.66 incl. repair retries) = about $1.3 on this part. Ledger after: roughly $6.4 of $20.

## Tests

`python -m pytest tests -q`: **1848 passed, 68 skipped** (19 new in `tests/test_ir_datum.py`: frame math, every Gate 1 rule, the CadQuery reference with point sampling that proves the bore is inclined, deterministic script).

## Fixes made while iterating

1. `plan_checks.check_containment`: skip a start with no axis (datum).
2. `cq_runtime._faces_for(wall)`: second probe from the face's UV bounds. `positionAt(0.5, 0.5)` can land off a face a later cut trimmed.
3. `compile_solidworks.hide_helper_planes`: helper and datum planes are hidden after the build (still in the tree).

## Limits (unchanged, recorded)

Holes, patterns, slot/path/tube profiles on a datum; datums chained off datums or faces; the 8.2 deg plate taper and 56 deg countersink are built as printed but the 3D -> 2D side was not touched. Fidelity coverage is 0.8, so 97.5 is not a claim of a perfect part: it is the scorer's value for features it could measure.
