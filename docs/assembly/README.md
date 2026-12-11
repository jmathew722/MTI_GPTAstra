# Assembly and Weldments (v15)

Subproject 02. A new **Assembly** area in Solid Flow with two workspaces: **Assembly Design** (multi-part assemblies with automated mates, DOF analysis, interference, subassemblies, configurations, BOM, native `.SLDASM`) and **Weldments** (the previous Weldments tab, migrated unchanged, plus profile selection, a trim / corner plan and an independent cut list).

| Document | What it is |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Domain model, pipeline, solver, SolidWorks worker, stores, UI, flags |
| [API.md](API.md) | HTTP contract (`/api/assemblies/*`, `/api/weldments/profiles`, `/api/weldments/analyze`) |
| [FINAL_REPORT.md](FINAL_REPORT.md) | What was built, evidence, limitations, blocked and deferred work |
| [evidence/](evidence/) | Live SolidWorks run summaries, manifests, validation reports, BOMs, the T-junction cut list |
| [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md) | Measured solver, API and UI timings |
| [V15_2_COMPLETION_PLAN.md](V15_2_COMPLETION_PLAN.md) | Plan and status of the deferred work |
| [screenshots/](screenshots/) | UI at 1440x900 and 390x844; real SolidWorks windows (feature trees) |

## Run it

```bash
# UI + API (the Assembly routes are OFF unless the flag is set)
cd FINAL_UI && MCAGENT_ASSEMBLY=1 ./run.sh --repo ../2D-3D-CAD-Test-Generation      # Windows: run.ps1 / run.bat with the same env var

# no-SolidWorks, no-cost fixture run (mock worker) from the CLI-less API
curl -X POST localhost:8200/api/assemblies/runs -H 'content-type: application/json' -d '{"fixture":"bolted_plate","worker":"mock"}'

# live SolidWorks (Windows, SolidWorks open): every fixture through the real orchestrator
cd 2D-3D-CAD-Test-Generation && PYTHONUTF8=1 python tools/assembly_live.py --out ../outputs/assembly_live --all
```

`SOLIDFLOW_SW_PID=<pid>` picks a SolidWorks instance when several are open.

## Flags and rollback

| Flag | Default | Effect |
|---|---|---|
| `MCAGENT_ASSEMBLY` | off | Registers `/api/assemblies/*`. Off: the UI shows a clear "unavailable" state, nothing is inert. |
| `SOLIDFLOW_ASM_RECORD` | off | `1` records the SolidWorks window during the native build (same as run option `record`). |
| run option `export_drawing` | off | Also exports an assembly drawing (isometric + BOM) and PDF. |
| (always on) | | `/api/weldments/profiles`, `/api/weldments/analyze` (read-only, no CAD) |

**Rollback** = unset `MCAGENT_ASSEMBLY` and restart. Nothing is deleted: run folders under `<MCAGENT_DATA>/assemblies/` stay and are read again when the flag returns. Weldment run folders are untouched by this release (the trim stage only adds `cut_list/trim_plan.json` and `cut_list/cut_list_independent.csv` to new revisions). The legacy route `#/weldments` redirects to `#/assembly?mode=weldments`.

## Tests

```bash
cd 2D-3D-CAD-Test-Generation && PYTHONUTF8=1 python -m pytest tests/test_assembly_core.py tests/test_weldments_v15.py -q     # 48, no SolidWorks
cd FINAL_UI && .venv/Scripts/python.exe -m pytest tests/server/test_assembly_api.py -q                                       # 8
cd FINAL_UI && node --test tests/unit/asmview.test.js tests/unit/weldlayout.test.js                                          # 30
# UI against a real server (mock worker): MCAGENT_ASSEMBLY=1 PORT=8210 server, then
cd FINAL_UI/tests/e2e && BASE_URL=http://127.0.0.1:8210 ASM_SHOTS=../../../docs/assembly/screenshots npx playwright test tests/42-assembly-ui.spec.ts
```
