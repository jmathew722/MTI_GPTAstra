# Execution ledger

Status: **IMPLEMENTED, live-verified on SolidWorks 2025 SP5; see RELEASE_GATE.md for gate status.** Branch `Improvementsv13`.

| Phase | Status | Actual files | Test evidence | Blockers |
|---|---|---|---|---|
| 01_RESEARCH | Done (measured live; see RESEARCH_LOG.md) | `RESEARCH_LOG.md` | live probes -> live fixtures | Vendor URLs not individually recorded |
| 02_DOMAIN_MODEL | Done | `pipeline/assembly/{schema,transforms,bom,validate}.py` | `tests/test_assembly_core.py` (25) | - |
| 03_ASSEMBLY_PIPELINE | Done | `pipeline/assembly/{solver,interference,orchestrator,worker_*,parts,verify,store,snapshot,fixtures}.py`, `tools/assembly_live.py` | 11/11 live fixtures (`docs/assembly/evidence/summary.md`) | Drawing hand-off (Subproject 01) deferred by design |
| 04_WELDMENT_PIPELINE | Done except native miter | `pipeline/weldments/{profiles,paths,trim}.py`, orchestrator / fixtures patches | `tests/test_weldments_v15.py` (23), native T-junction | Native miter / corner treatments not built (reported) |
| 05_UI_AND_MIGRATION | Done | `FINAL_UI/server/assembly_api.py`, `web/static/js/**/asm*`, `weld*`, `css/assembly.css`, `index.html`, `router.js`, `sidebar.js`, `weldments.js` | server 8, unit 30, e2e `42-assembly-ui` 4, `36-weldments-ui` 18 | 1920x1080 screenshots not captured |
| 06_VALIDATION | Done; totals in RELEASE_GATE.md | `docs/assembly/FINAL_REPORT.md` | - | - |

## Baseline
Branch `Improvementsv13`, HEAD `8668948` at the start of the work. Windows 11, Python 3.12, SolidWorks 2025 SP5 (33.5.0). Baseline: existing weldment tests green before the changes.

## Decisions
| ID | Date | Decision | Why | Rollback |
|---|---|---|---|---|
| D1 | 2026-12-10 | Assembly is its own run type (own store, `a-` ids, own routes) | Never read or write a part / weldment run folder (CLAUDE.md weldment rules 14-15) | Unset the flag |
| D2 | 2026-12-10 | Independent mate solver instead of trusting SolidWorks DOF | `GetRemainingDOFs` unreliable | n/a |
| D3 | 2026-12-10 | Weldment members built at finished extents | SolidWorks merges overlapping members | Remove `effective_ir` call in the orchestrator |
| D4 | 2026-12-10 | Miter built square and reported | Not verified natively | Reported as a failing check, never hidden |
| D5 | 2026-12-10 | Assembly -> drawing export (Subproject 01) not wired | Optional in the brief; assemblies must not depend on it | - |
| D6 | 2026-12-10 | Feature flag `MCAGENT_ASSEMBLY` default OFF | Release gate | Unset |

## Run evidence
- Live batch: `python tools/assembly_live.py --out ../outputs/assembly_live --all` -> 11 fixtures, exit 0; summary in `docs/assembly/evidence/summary.md` (concentric_pin 21.7 s, offset_bracket 23.0 s, bolted_plate 57.6 s, nested_assembly 31.2 s, movable_hinge 29.8 s, conflicting_mates 16.6 s, redundant_mates 17.9 s, missing_config 0.5 s needs_input, interference 15.7 s, intended_contact 16.0 s, press_fit 16.6 s). Cost: none (no model calls).
- Weldment T-junction native run: all checks pass; native cut list 36.0 / 10.5 in = independent finished lengths.
- UI: real server `MCAGENT_ASSEMBLY=1`, mock worker, Playwright chromium.
- Defect found by the browser run and fixed: editor built before the draft IR existed, which broke app boot (FINAL_REPORT section 2).

## v15.2 (2026-12-10)
- WP1 native miter, WP2 recording, WP3 performance, WP4 drawing export done with live evidence; WP5 real MTI assemblies blocked. See `docs/assembly/V15_2_COMPLETION_PLAN.md`.
