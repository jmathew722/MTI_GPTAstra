# Release and rollback

Status 2026-12-10 (branch `Improvementsv13`). Detail and evidence: `docs/assembly/FINAL_REPORT.md`.

- [x] G0: baseline and actual architecture mapping recorded (`EXECUTION_LEDGER.md`, `docs/assembly/ARCHITECTURE.md`).
- [x] G1: schemas, compatibility, feature flag, research traceability (`RESEARCH_LOG.md`). Threat model: routes are read-only except run / correction / cancel; paths are allowlisted (library roots); nothing unregistered is served; reviewed in the API tests (404 / 409 / 422 cases). No separate threat-model document was written.
- [x] G2: unit and contract tests passed (core 25, weldments 23, server 8, JS unit 30; full pipeline regression totals below).
- [x] G3: golden fixtures and fault tests passed (11 fixtures incl. conflicting, redundant, missing configuration, interference, press fit). **No held-out set of real assemblies** (not available): generality is not claimed.
- [x] G4: licensed live CAD run passed on SolidWorks 2025 SP5; native files, STL, BOM and reports independently checked by read-back; screenshots of the real feature trees.
- [~] G5: UI end-to-end run (4 specs + adapted weldments spec) and screenshots at 1440x900 and 390x844 done; axe check ran for the adapted weldments spec; 1920x1080 set captured; **no measured performance report**.
- [~] G6: runbook and rollback documented (`docs/assembly/README.md`); rollback by unsetting the flag was not exercised as a separate test beyond the flag-off API test (`test_assembly_routes_are_absent_when_the_flag_is_off`) and the legacy-route redirect check.

Regression totals (2026-12-10): pipeline pytest per file, all 98 files green (including `test_assembly_core` 25 and `test_weldments_v15` 23); `FINAL_UI/tests/server` 205 passed; JS unit 354 passed; markdown link check 0 broken. Playwright full run (excluding live / recording specs): 114 passed, 7 failed on the first pass. On re-run in isolation `42-assembly-ui` (4), `06-08-demo` and `35-v8` cost tests pass (order / state dependent in the full run). **Still failing: `33-v6-workspace-collapsibles` tests 102, 104, 107** (the 2D -> 3D material accordion expects "Steel 1018" and gets "No material specified": materials data in this temp data dir; not touched by this release; confirmed pre-existing: the same three fail on the pre-change baseline commit 8668948).

Release only behind the disabled-by-default flag `MCAGENT_ASSEMBLY`. Rollback disables the new routes; historical run artifacts remain and are read again when the flag returns; never delete outputs as rollback.

Blocked / deferred: native weldment miter, assembly drawing export, performance report, held-out real assemblies (see `NEEDFIXES/NEEDFIXES.md` A-1 to A-5).


## v15.2 addendum (2026-12-10)
- Native miter, recording, performance and drawing export gates: met (evidence under `docs/assembly/evidence/`). Held-out real assemblies: **not met, blocked** (no local MTI assembly).
