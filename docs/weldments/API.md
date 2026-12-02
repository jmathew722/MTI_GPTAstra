# Weldments API (contract v1)

Router: `FINAL_UI/server/weldments_api.py`, mounted by `app.py` behind `MCAGENT_WELDMENTS` (default on; `0` removes every
route below and leaves the rest of the app untouched). Run type `weldment`: its own store, its own state, never a part-run
fallback. All ids are server-issued; no client path is ever opened. Revisions are integers (1, 2, ...); omitted `revision` = the latest.

## Routes

| Method + path | Purpose |
|---|---|
| `GET  /api/weldments/capability` | `{solidworks, mock:true, profile_library, flag:true, store_root}` |
| `POST /api/weldments/runs` | create a run. Body `{session, part}` (an uploaded part: its `.originals/<part>.pdf` or crops) **or** `{source_id}`; `worker?: "auto"\|"mock"\|"solidworks"`; `ir?` (hand-authored IR, no API cost); `options:{export_stl, export_cut_list, native_mode:"auto"\|"part"\|"assembly"}` -> `{run_id, revision, state}` |
| `GET  /api/weldments/runs` | `[{run_id, revision, source_name, state, created_at, member_count, score, cost_usd\|null, worker}]` newest first |
| `GET  /api/weldments/runs/{run_id}?revision=N` | full snapshot (below) |
| `GET  /api/weldments/runs/{run_id}/events?since=N` | SSE. Replays events with `seq > since`, then live; `: heartbeat` every 15 s; stream ends after a terminal state. Each frame: `id: <seq>` + `data: <event json>` |
| `POST /api/weldments/runs/{run_id}/cancel` | cooperative cancel -> `{state}` |
| `POST /api/weldments/runs/{run_id}/retry` | new revision from the failed/cancelled one -> `{run_id, revision, state}` |
| `POST /api/weldments/runs/{run_id}/corrections` | body `{base_revision, patches:[{path, old, new, unit, rationale, evidence}]}` -> `{run_id, revision, state, invalidated:[stage...], full_rebuild:bool}`; `409` `{detail, latest_revision}` when `base_revision` is stale; `422` on an invalid patch |
| `GET  /api/weldments/runs/{run_id}/artifacts/{artifact_id}?revision=N` | a registered artifact (download). Unknown id -> 404 |
| `GET  /api/weldments/runs/{run_id}/model.stl?revision=N` | the FINAL verified STL only (hash-matched to the native revision). Otherwise `404 {reason}` |
| `GET  /api/weldments/runs/{run_id}/members/{instance_id}.stl?revision=N` | per-member preview mesh (preview, not final) |
| `GET  /api/weldments/runs/{run_id}/source/page/{n}.png` | page `n` (1-based) of the drawing, rendered |

## Snapshot (`GET .../runs/{id}`)

```
{ run_id, revision, latest_revision, revisions:[1,2..], state, source_name, source_sha256, pages,
  stages:[{id,label,status,weight}],          # ids: import, extract, ir, members, assemble, native_save, verify, publish
  progress: 0..1 | null, elapsed_s, eta_s|null,
  cost:{actual_usd|null, estimated_usd|null, rate_date|null},
  members:[{id, instance_id, profile, size, material, length, units, status, evidence}],
  joints:[{id, a, b, type, weld:{type,size,length,pitch,side,process,raw}|null, status, evidence}],
  cut_list:[{id, members:[instance_id], description, profile, size, material, quantity, raw_length|null, finished_length|null, units, angles, status}],
  validation:{checks:[{id,entity,expected,observed,units,tol,status,severity,evidence}], coverage, score|null, provisional, critical_failed, rubric_version, categories},
  needs_input:[{field_path, question, evidence}],
  artifacts:[{id, kind, name, size, sha256, url, final, preview}],
  worker:{kind:"mock"|"solidworks", connected, queue}, native:{type:"SLDPRT"|"SLDASM", reopened, bodies, sha256}|null,
  warnings:[str], error:{stage,message}|null, sequence }
```

Check `status`: `pass|fail|unknown|not_applicable`; `severity`: `critical|major|minor|info`. Stage `status`: `pending|running|passed|failed|skipped|blocked`.
`state`: `queued|running|needs_input|failed|cancelled|completed|completed_with_warnings`.
`score` is `null` when a critical check is unknown; `provisional:true` with the evaluated score and `coverage` then.

## Event

`{run_id, revision, seq, ts, stage, status, state, member_id|null, progress:{done,total}|null, message, artifact_ids:[], cost:{actual_usd|null}}`

## Artifact kinds

`source`, `extraction`, `ir`, `member_preview` (preview:true), `native` (final), `native_package`, `stl` (final:true only when verified), `cut_list_csv`, `cut_list_json`, `validation_report`, `log`, `step`.

## Storage

`<store_root>/weldments/<run_id>/rev-NNN/{manifest.json,input,extraction,ir,members,native,mesh,cut_list,validation,logs}`; `store_root` defaults to `MCAGENT_DATA` (UI) or `output/` (CLI). Manifest paths are relative; every file has `sha256` and `size`; a revision is never overwritten.
