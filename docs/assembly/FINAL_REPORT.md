# Final report: Assembly and Weldments (v15)

Date 2026-12-10, branch `Improvementsv13`, SolidWorks 2025 SP5 (Student Edition) on Windows 11. Architecture: [ARCHITECTURE.md](ARCHITECTURE.md). Contract: [API.md](API.md).

## 1. Completed (with evidence)

| Area | Result | Evidence |
|---|---|---|
| AssemblyIR v1, validation, BOM, independent mate solver (DOF, redundant, conflicting, intended motion), reference interference | Implemented | `tests/test_assembly_core.py` 30 pass |
| Weldment profiles, path analysis, trim / corner plan, independent cut list, reference-solid cross-check | Implemented | `tests/test_weldments_v15.py` 26 pass; existing weldment tests still pass (89 across both weldment files and the assembly core) |
| Assembly API (flag `MCAGENT_ASSEMBLY`), isolated run store, SSE events, corrections / revisions, needs_input, mock worker never final | Implemented | `FINAL_UI/tests/server/test_assembly_api.py` 8 pass |
| Native SolidWorks assembly build, 11 fixtures through the real orchestrator | **All 11 reached their expected outcome** | [evidence/summary.md](evidence/summary.md); per-run manifests, validation reports, BOMs in [evidence/live_runs/](evidence/live_runs/) |
| Native weldment T-junction (members built at finished extents; native cut list = independent finished lengths 36.0 / 10.5 in) | Passed | [evidence/weldment_t_junction/](evidence/weldment_t_junction/), [screenshots/solidworks-weldment-t-junction.png](screenshots/solidworks-weldment-t-junction.png) |
| UI: Assembly group, Assembly Design workspace, Weldments migration, results panels | Implemented; exercised in a real browser against the real server | `tests/e2e/tests/42-assembly-ui.spec.ts` 4 pass; `36-weldments-ui.spec.ts` adapted to the new layout, 18 pass; 30 JS unit tests |
| Screenshots | UI 1440x900, 1920x1080 and 390x844; real SolidWorks windows with the feature tree | [screenshots/](screenshots/) |

Live fixtures (every one run on the real SolidWorks, then verified by read-back): `concentric_pin` (2 comp / 2 mates), `offset_bracket` (2 / 3), `bolted_plate` (10 comp / 19 mates, placement delta 0), `nested_assembly` (subassembly, 3 / 4, delta 0), `movable_hinge` (intended rotation kept free), `conflicting_mates` (conflict detected by the solver, the conflicting mate withheld: 1 native mate), `redundant_mates`, `missing_config` (pauses with `needs_input`, builds nothing), `interference` (unintended overlap measured 6000 mm3), `intended_contact`, `press_fit` (allowances documented).

## 2. A defect found by the browser run and fixed

The UI had been written and unit-tested but never loaded in a browser. The first real load showed `McA.pages.assembly.init` building the editor before the draft IR existed (`Cannot read properties of null (reading 'instances')`), which broke **boot for the whole app** (no session was created, every page affected). Fixed by creating the IR before the editor ([pages/assembly.js](../../FINAL_UI/web/static/js/pages/assembly.js) `init`). Existing spec 36 also needed updating: sidebar labels, and selectors that now matched two panels because the Assembly page reuses the `wf-*` classes.

## 3. Limitations (honest)

- **Weldments: native miter is built for planar (z = 0) layouts only**, one profile per miter group, via a corner-treated structural-member group (`ApplyCornerTreatment`, `CornerTreatmentType = 1`). Cope, extend and non-planar layouts still use the square build and report `TRIM-native-miter` as a failed check. The corner path assigns no material. `InsertWeldmentTrimFeature2` is not used.
- **Solver:** independent groups scale about linearly (200 instances in 4.9 s); a single connected group is still roughly O(mates^2) and was not measured above 10 instances.
- **Drawing export** is an overview (isometric + BOM) only: no dimensions, balloons or tolerances.
- Point references are unsupported natively.
- `GetRemainingDOFs` is unreliable on this build: DOF comes from the independent solver; the native `GetConstrainedStatus` is recorded alongside.
- Subassembly mates resolve only with `child` hints when two nested parts share a face or axis.
- The whole-assembly STL requires toggling SolidWorks STL options for the export (restored afterwards).
- The mock worker is a reference preview: all native checks `unknown`, never final, no definitive score.
- Material, price and weight only with an explicit density / material; otherwise unknown, never zero.
- The e2e UI spec uses the mock worker (no SolidWorks); the CAD proof is the live batch, not the browser.

## 4. Deferred items from v15: status in v15.2

Plan: [V15_2_COMPLETION_PLAN.md](V15_2_COMPLETION_PLAN.md).

| Item | Status | Evidence |
|---|---|---|
| Native weldment miter | **Done** (planar layouts) | `miter_frame`: 4 bodies, native cut list ANGLE 45 deg, lengths 26 / 18 in, 30 checks pass; [evidence/weldment_miter_frame/](evidence/weldment_miter_frame/) |
| OBS recording of an assembly run | **Done** | `bolted_plate`: 1920x1020 mp4, 53 s, 52 checks pass; [evidence/recording/](evidence/recording/); run option `record` / `SOLIDFLOW_ASM_RECORD=1` / UI checkbox |
| Performance report | **Done** | [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md); solver partitioning fix (20 instances 12.6 s to 0.49 s) |
| Assembly drawing export | **Done** (optional, overview only) | `bolted_plate` BOM 1 / 1 / 4 / 4, `nested_assembly` BASE 1 / PIN-UNIT 2, read back after reopen + PDF; [evidence/assembly_drawing/](evidence/assembly_drawing/); option `export_drawing` |
| Real MTI assemblies | **Blocked** | Drive is not synced locally, Composio is not authorised, and the only `.SLDASM` files on disk are this tool's own outputs (A09126 has no drawing). Generality on real assemblies is not claimed. |
| Playwright `33-v6-workspace-collapsibles` 102/104/107 | Pre-existing failures | Fail identically on baseline 8668948 |

## 5. Regression

See [RELEASE_GATE](../../02_Assembly_and_Weldments/RELEASE_GATE.md) for the gate-by-gate status and the totals recorded at the end of the run.

## 6. Operator runbook

1. Start the UI with `MCAGENT_ASSEMBLY=1`; open `#/assembly?mode=design`.
2. Pick an example (or paste a plan JSON, or import from the library), choose the worker (Auto uses SolidWorks when it is open), press **Run assembly**. Run stays disabled with a reason while the plan has blocking findings.
3. A paused run (`needs_input`) is answered with a correction (JSON-path patch + rationale); it creates the next revision and the first revision is kept.
4. Results: Component tree, Mates and conflicts, Interference, BOM (CSV), Validation, Artifacts (`.SLDASM`, STL, reports).
5. Several SolidWorks instances: set `SOLIDFLOW_SW_PID`. A stuck instance must be closed by the user; the tool never kills an automation instance.
6. Rollback: unset `MCAGENT_ASSEMBLY`. No outputs are deleted.

