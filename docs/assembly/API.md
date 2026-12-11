# Assembly API (contract v1)

Router `FINAL_UI/server/assembly_api.py`, mounted by `app.py`. The assembly routes exist only when **`MCAGENT_ASSEMBLY=1`** (default off until the release gates pass); the two read-only
weldment routes at the end are always on. Run type `assembly`: its own store (`<DATA>/assemblies/<run>/rev-NNN`), never a part or weldment run. All ids are server-issued. Component
files are referenced by path and must lie under an allowlisted root (`MCAGENT_ASSEMBLY_ROOTS`, `;` separated; default `data/inputs` and `FINAL_OUTPUTs`).

## Routes

| Method + path | Purpose |
|---|---|
| `GET  /api/assemblies/capability` | `{solidworks, solidworks_reason, mock:true, reference_interference, flag:true, contract:1, mates:[...], roots:[...], store_root}` |
| `GET  /api/assemblies/fixtures` | `[{id, description, expect}]`: built-in example plans |
| `GET  /api/assemblies/fixtures/{id}` | `{ir, expect}`: an AssemblyIR to load into the editor |
| `GET  /api/assemblies/library?root_index=0&sub=` | `{root, folder, files:[{name, path, kind:"part"\|"assembly", size}], truncated}` SLDPRT/SLDASM under an allowlisted root |
| `POST /api/assemblies/analyze` | body `{ir, interference?:true}` -> `{findings:[{code,severity,message,entity}], blocking, solve?, bom?, interference_reference?, interference_unintended?}`. Instant, no CAD, no cost. `solve` = `{converged, residual, dof_total, fully_constrained, conflicts, redundant, notes, instances:{id:{dof,translational,rotational,status,allowed}}, mates:{id:{status,removes_dof,residual,note}}, poses:{id:{position,rotation}}}` |
| `POST /api/assemblies/runs` | body `{ir?` or `fixture?, worker?:"auto"\|"mock"\|"solidworks", options?}` (options: `record`, `export_drawing`) -> `{run_id, revision, state}` (422 invalid plan, 409 SolidWorks unavailable) |
| `GET  /api/assemblies/runs` | `[{run_id, revision, source_name, state, created_at, member_count, score, cost_usd, worker}]` newest first |
| `GET  /api/assemblies/runs/{run_id}?revision=N` | full snapshot (below) |
| `GET  /api/assemblies/runs/{run_id}/events?since=N` | SSE (same framing as weldments): `id: <seq>` + `data: <event>`; heartbeat comment every 15 s |
| `POST /api/assemblies/runs/{run_id}/cancel` / `retry` | cooperative cancel / new revision from a failed or cancelled one |
| `POST /api/assemblies/runs/{run_id}/corrections` | body `{base_revision, patches:[{path, new, rationale}]}`; path like `instances[pin].pose.position` or `mates[M2].offset_mm`; `409 {detail, latest_revision}` when stale; `422` invalid |
| `GET  /api/assemblies/runs/{run_id}/artifacts/{artifact_id}?revision=N` | a registered artifact (download) |
| `GET  /api/assemblies/runs/{run_id}/model.stl?revision=N&preview=0` | the FINAL verified STL only (hash-matched to the reopened SLDASM); `preview=1` also serves the mock worker's reference-solid preview |
| `GET  /api/weldments/profiles?units=inch\|mm` | profile catalog: `{profiles:[{id,standard,shape,size,buildable,verified,w,h,t,ro,ri,area,units,note}], orientation, mass}` |
| `POST /api/weldments/analyze` | body `{ir, density_kg_m3?, reference_check?}` -> `{needs_input, paths:{findings,joints,groups,free_ends,tolerance,units}, trim:{instance:{centerline_length,finished_length,overall_length,ends:[{end,joint,treatment,trim,angle_deg,against,note}],section}}, cut_list:[...], cut_list_csv, convention, reference?}`. No CAD, no cost |

## Snapshot (`GET .../runs/{id}`)

```
{ run_id, revision, latest_revision, revisions, state, source_name, source_sha256,
  stages:[{id,label,status,weight}],              # import, ir, validate, analyze, components, build, verify, publish
  progress, elapsed_s, cost, assembly_id,
  components:[{id,name,source_kind,config,configs,path,references:[{id,kind}],built}],
  instances:[{id,component,name,config,fixed,pose,pose_solved,solver:{dof,status,translational,rotational,allowed},native:{name,status,delta_mm,delta_rad}|null,state}],
  mates:[{id,type,a,b,align,offset_mm,angle_rad,solver:{status,removes_dof,note},native:{status,residual_mm,flipped,note}|null}],
  analysis:{converged,dof_total,fully_constrained,conflicts,redundant,residual,notes},
  findings:[...], bom:[{item,component,name,config,quantity,kind,material,part_number,source,mass_kg,total_mass_kg}], bom_native:[{component,name,quantity}],
  interference:{reference:[{a,b,volume_mm3,status,note}]|null, unintended:[...]|null, native:{count,pairs:[{components,volume_mm3}],method}|null},
  validation:{checks:[{id,entity,expected,observed,units,tol,status,severity,evidence}], summary, state, reasons},
  needs_input:[{field_path,question}], artifacts:[{id,kind,name,size,sha256,final,preview,url}], worker, native:{type,reopened,components,mates,sha256,path}|null,
  warnings, error, overrides, sequence, items }
```

Instance `solver.status`: `fixed | fully_constrained | under_constrained | intended_motion | over_constrained`. Mate `solver.status`: `satisfied | redundant | conflicting`. Mate `native.status`: `added | withheld | failed | skipped | mismatch`.
A check's `status` is `pass | fail | unknown | not_applicable`; `state` is `queued | running | needs_input | failed | cancelled | completed | completed_with_warnings`. A mock run never has a final artifact and its native checks are `unknown`.

## Artifact kinds

`ir`, `validation_findings`, `analysis`, `bom_json`, `bom_csv`, `validation_report`, `native` (final only when the SLDASM reopened), `native_package` (SLDASM + component files + BOM + report), `stl` (final only when hash-matched), `preview_model` (mock), `log`.
