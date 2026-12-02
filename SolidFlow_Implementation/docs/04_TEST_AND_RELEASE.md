# 04 — Mandatory verification and live execution

## Preflight
Record git status, existing tests, OS, SolidWorks version, license/COM readiness, active document type, paths to reference inputs and API provider/model (never key). Attach to existing SolidWorks instance where supported; use dedicated copies and preserve user session. Check new API key via minimal authorized request, record redacted result and actual cost. Confirm local database checksum and availability. If not on Windows/SolidWorks or key missing, mark live tests BLOCKED, run independent tests, give exact next action. No simulated pass counts as live pass.

## Test matrix (execute each applicable row)
| ID | Case | Required evidence |
|---|---|---|
| D01 | Native part + exact reference PDF | SLDDRW/PDF reopen, exact notes, all source dimensions mapped, correct sheet/view scale |
| D02 | Dense notes and dimensions near page edges | No clipping or unintended overlaps; before/after overlay |
| D03 | Multiple sheets, detail/section, tolerances/GD&T | Complete per-sheet reconciliation |
| D04 | Scanned/ambiguous text | OCR uncertainty flagged; no invented notes |
| D05 | Missing or conflicting reference | No false verified status; manual selection or generated mode |
| D06 | Model dimension mismatch | Explicit failure, no false text override |
| M01 | Catalog import | 139 records, 11 classes, exact names, original SHA-256 |
| M02 | 2D→3D with explicit MTI grade | Native readback after reopen, STL sidecar and rendered screenshot |
| M03 | 3D→2D existing MTI material | Correct configuration, preserved note, native readback |
| M04 | Unknown/ambiguous/placeholder material | No silent substitution |
| M05 | Change material, same geometry | Viewer refresh; mass properties updated where applicable |
| M06 | No swatch and multi-body/weldment if present | Explicit fallback, correct per-body mappings |
| C01 | New key, actual provider call | Redacted log with model, usage, price config, API cost |
| C02 | Retry/cache/error/missing usage | Accurate ledger; no duplicate charges or false zero |
| C03 | Material price removed | UI/export/backend regression; API cost retained |
| R01 | Existing single, batch, demo flows and UI launch | Run all applicable actual inputs; per-part status and logs |
| R02 | Save/reopen/export and cancellation | Native file integrity, no source overwrite, no orphaned jobs |

Run existing automated suites, add focused unit tests (XML parsing, exact name, alias ambiguity, coordinates, dimension matching, notes fidelity, layout collision, cost arithmetic), integration tests with mocked COM and real COM tests separately. Use at least one real reference from each available drawing family and run all supplied test cases; do not claim unavailable case types passed. Save screenshots of actual UI, drawing previews, material properties in SolidWorks and STL viewer. Test production launch from clean process, not just hot reload. Run batch after individual cases pass, with documented API spend budget.

## Release gates
- Zero missing or mismatched readable source notes and required dimensions; no fabricated placeholders; no unauthorized extra dimensions in reference mode.
- Correct sheet count, size, projection and view scale; zero unintended clipping/overlap in verified PDF; exact content preserved and layout deviations reported.
- Native SLDDRW and SLDPRT (where generated) saved/reopened; actual material assignment matches selected database entry for relevant configurations/bodies; STL geometry loads and appearance matches sidecar.
- Material pricing absent; API cost and progress intact. Existing regression suite passes or failures explicitly listed.
- Actual live run required for verified release. Status per test: PASS/FAIL/BLOCKED/NOT APPLICABLE, with evidence and reason. Never convert blocked to passed.

## Output evidence
Use existing output convention or create `outputs/solidflow_upgrade/<run_id>/` with `drawings/`, `parts/`, `stl/`, `overlays/`, `screenshots/`, `logs/`, `reports/`. Include per-case manifest, native and PDF files, material readback JSON, API ledger, test results, before/after screenshots, and implementation report. Report actual launch command, dependencies, config changes, rollback steps, residual issues and all unexecuted tests. Keep logs free of secrets; do not commit proprietary inputs or artifacts without permission.
