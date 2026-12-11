# v15.2 completion plan: the deferred Assembly / Weldments work

Date 2026-12-10, branch `Improvementsv13`. Scope: every item left deferred in [FINAL_REPORT.md](FINAL_REPORT.md) section 4. Each work package states its design, its acceptance test and its honest fallback. A package is "done" only when its acceptance test ran and the evidence is in `docs/assembly/evidence/`.

| WP | Deferred item | Design | Acceptance (measured) | If it cannot be met |
|---|---|---|---|---|
| WP1 | Native weldment corner treatments (miter, trim to member) | Probe `IFeatureManager.InsertWeldmentTrimFeature2` live; resolve its body / face selections from the built structural members; run it after the Structural Member features; read back every member's bounding box and the native cut list (finished / overall length) | Native cut list lengths for `miter_frame` and `t_junction` equal the independent plan (`trim.plan_trims`) within 0.05 mm; the member volume equals the reference solid within 0.5 % | Keep square build + `TRIM-native-miter` fail; record the exact API error in the error log |
| WP2 | OBS recording of an assembly run | `ObsRecorder` around the SolidWorks build in `worker_solidworks`, flag `SOLIDFLOW_ASM_RECORD=1` / run option `record`; marks per mate; manifest registered as an artifact | An mp4 of a live `bolted_plate` run exists, non-empty, first-frame check passed, listed in the run manifest with sha256 | Record the recorder error code; no fake video |
| WP3 | Performance report | `tools/assembly_perf.py`: API latency (p50 / p95) for analyze / run create / snapshot, solver scaling with 10 / 50 / 100 instances, UI load time (navigation timing) at 1440x900, live fixture durations by stage | `docs/assembly/PERFORMANCE_REPORT.md` with the measured numbers and the machine | n/a (all local) |
| WP4 | Assembly drawing export (Subproject 01 hand-off, optional) | `pipeline/assembly/drawing_export.py`: native assembly drawing (isometric of the saved `.SLDASM`, BOM table from the IR BOM, balloon-free) through the SolidWorks API, read back after reopen; per-component part drawings delegated to `reverse.cli`; entirely optional: assembly runs never import it | A `.SLDDRW` + PDF for `bolted_plate` whose reopened drawing has one view and a BOM table with 4 rows and the right quantities | Report the failing API call; assembly stays unaffected |
| WP5 | Held-out real assemblies | Look for local `.SLDASM` of MTI parts (Drive is not synced, Composio not authorised in this session) | n/a | **BLOCKED**: no real assembly is available; recorded, generality is not claimed |
| WP6 | Integration | UI: Record option, "Export drawing" action, performance link; API + tests; docs, ledger, release gate, CHANGELOG, STATE, NEEDFIXES updated; full regression; commit + push | All tests green; links check; push | - |

Order: WP1 (highest risk, probes), WP2, WP3, WP4, WP5 (documented), WP6. No paid API call is made by any package.

## Status (2026-12-10)

| WP | Status |
|---|---|
| WP1 native miter | Done: planar layouts; `miter_frame` 30 pass / 0 fail, `t_junction` 21 / 0 |
| WP2 recording | Done: `bolted_plate` mp4 evidence |
| WP3 performance | Done: [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md) |
| WP4 drawing export | Done: `bolted_plate` 59 pass / 0 fail, `nested_assembly` 24 / 0 with `export_drawing` |
| WP5 real MTI assemblies | Blocked (no local source), documented |
| WP6 integration | Docs, tests, regression, commit and push: see the commit |
