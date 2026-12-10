# Release and rollback

- [x] G0: baseline and actual architecture mapping recorded. (EXECUTION_LEDGER.md)
- [ ] G1: schemas, compatibility, feature flags, threat model and research traceability reviewed.
- [x] G2: unit and contract tests passed (32 new; full suite in FINAL_REPORT).
- [~] G3: PARTIAL - 6 real frozen drawings; no holdout; no fault injection.
- [~] G4: PARTIAL - 2 live drawings + HTTP end-to-end; no complex/multi-sheet part, no ISO template. BLOCKED for ISO profile.
- [~] G5: PARTIAL - desktop screenshots + HTTP end-to-end; no narrow screenshot, no accessibility audit.
- [~] G6: runbook written (docs/solidflow-upgrades/iso-3d-to-2d/RUNBOOK.md); rollback = unset flag, not exercised end to end.

Release only behind disabled-by-default flag until all mandatory gates pass. Document exact flag/config, deployment steps and rollback. Rollback disables new route/worker behavior while retaining historical run artifacts and compatible schema reads; never delete outputs as rollback. Back up state before migration. Verify baseline flows again after rollback. Final report must list completed, deferred and blocked work with evidence.


**Status 2026-12-10: NOT RELEASED. Flag stays off by default; mandatory gates G3-G6 are partial or blocked.**


**V3 status 2026-12-10: STILL NOT RELEASED as production-ready.** Gates DQ01-DQ08 implemented and fault-injection tested (36 tests); live A/B on 6 parts: 1 passes all gates, 5 are correctly BLOCKED. Open: DQ02 lane solver, DQ04 depth/counterbore callouts, UI screenshot verification, holdout/reference-lineage runs. Defaults: `SOLIDFLOW_DQ_GATES` on, `SOLIDFLOW_DQ_LAYOUT` on (both can be set to 0 to roll back).
