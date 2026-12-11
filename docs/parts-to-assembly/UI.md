# Parts -> Assembly: UI and HTTP API

The UI half of the Parts -> Assembly feature. The CAD engine lives in `2D-3D-CAD-Test-Generation/pipeline/parts_to_assembly/` (job contract: `contract.py`, `job.py`); this page and API only talk to that contract. Architecture notes: `SolidFlow_Assembly_Tests/Architecture/14_UI_INTEGRATION.md`, `15_STL_VIEWER.md`, `16_EXPORT_SYSTEM.md`, `19_JOB_CONTRACT.md`.

## Flag and storage

- `MCAGENT_PARTS_ASSEMBLY` (default **on**; `0`, `false`, `off`, `no` remove every route). Read when the routes are installed (server start).
- Store: `<MCAGENT_DATA>/parts_assembly/` (override with `MCAGENT_PARTS_ASSEMBLY_STORE`). `jobs/<job_id>/` is the engine's job folder; `inputs/<id>/` holds the staged uploads. Nothing here reads a part, weldment or assembly-design run folder.
- Packaged benchmarks: `SolidFlow_Assembly_Tests/Benchmarks/Level_*/` next to the repository (override `MCAGENT_PARTS_ASSEMBLY_BENCH`). Only `Input_Parts`, `Assembly_Drawing` and `BOM` are read; `Evaluator_Only` is never opened, listed or copied.

## Routes (`FINAL_UI/server/parts_assembly_api.py`, prefix `/api/parts-assembly`)

| Route | Purpose |
|---|---|
| `GET /capability` | workers (`solidworks` available + reason, `mock` always), stages and labels, limits, recording note |
| `GET /benchmarks` | packaged sets: id, level, part count, part names, drawing and BOM names, label "original synthetic benchmark - not third-party CAD" |
| `GET /benchmarks/{id}/bom`, `/drawing` | read-only packaged BOM text / drawing PDF (for the form preview) |
| `POST /jobs` | multipart (`parts` repeatable, `drawing`, `bom`, `level`, `recording`, `exploded`, `model`, `max_cost_usd`, `worker`) or JSON `{"benchmark": "Level_3", ...}`. Optional `Idempotency-Key` header |
| `GET /jobs`, `GET /jobs/{id}` | list; state, progress, elapsed, cost, last event, per-stage rows, queue info (QUEUED), result |
| `GET /jobs/{id}/events?since=N` | polling: `{events, last_seq}`, `seq` strictly increasing |
| `GET /jobs/{id}/stream?since=N` | SSE (`id:` = seq, honours `Last-Event-ID`, ends with `event: end`). The page itself polls `GET /jobs/{id}` |
| `POST /jobs/{id}/cancel`, `/retry` | cancel (no-op on terminal jobs); retry a FAILED / CANCELLED / REVIEW_REQUIRED job from its staged inputs (new job id) |
| `GET /jobs/{id}/artifacts` | the job's `artifacts.json` manifest with `url`, `available`, `media_type` |
| `GET /jobs/{id}/artifacts/{artifact_id:path}` | the file, only if registered in the manifest and still inside the job folder. `?inline=1` for in-page video. HTTP Range supported |

Upload rules (all enforced server side, each has a test): extensions `.step .stp .sldprt` (parts), `.pdf`, `.csv`; limits 200 MB per part, 60 MB drawing, 1 MB BOM, 1 GB total, at most 60 parts; a plain base name only (no `/`, `\`, `:`, `..`, leading dot, control characters; a name with a folder component is refused, not flattened); duplicate names (case-insensitive) refused; PDF and STEP signatures checked; BOM must be UTF-8. A rejected upload leaves nothing behind. Uploads are staged in `inputs/<id>/` (not inside the job folder, because the engine creates the job folder only inside `submit`). Identical content + options while a job is active returns that job (`idempotent: true`).

Responses never carry absolute paths or secret-looking text (`clean()`): the client sees file names only; event messages are redacted. `solidworks` is accepted only when the engine module is installed and a running SolidWorks is reachable (409 otherwise); the page labels the mock worker "Preview (mock) - no CAD run, never verified". One live CAD job runs at a time (the engine's lock); a second shows QUEUED with queue information.

`ui_request.json` (written next to `job.json`) records the request options and input names for display, because `contract.mock_job` rewrites `job.json` with defaults.

## Page behaviour (`#/parts-assembly`)

Left column: parts folder picker (`webkitdirectory`, drag and drop, or plain file picker) with a manifest table (non-part files are marked "ignored" and not uploaded; unsafe or empty files "rejected" and block the run); drawing PDF with a first-page preview (pdf.js, already vendored); BOM CSV parsed client side (columns `id,file,description,quantity`) with the sum of quantities against the rule 4 to 35 occurrences (up to 25 preferred) and warnings for BOM files that were not uploaded (blocking) or uploaded files not in the BOM (warning); Level 3 / Level 4 selector (hints only; the engine validates the drawing content in its first stage); locked "Full-definition verification (mandatory)"; "Automatic exploded view" (default on); "OBS recording" (default off, optional, needs OBS Studio with WebSocket v5 on the server machine); worker; maximum cost; estimates labelled "Rough estimate (not measured)"; "Use packaged benchmark" fills the form. Run / Cancel / Retry, the progress bar with elapsed time and API cost, and the per-stage list (labels from the engine) with blockers. The Run button is gold only here; it is `aria-disabled` with the reason printed beside it.

Right column: 3D viewer, "Pipeline Results / Corrections" (collapsible: instances, full definition, mate errors, interference count, gates, dimension checks, assumptions with REVIEW_REQUIRED flags, corrections with before/after/evidence/cost, warnings, scores), and Export. Export lists the registered artifacts by type (native assembly, Pack and Go, STEP, combined STL, exploded STL, MP4/MKV recording, QA report); absent ones are disabled with the reason; a file that is not `verified` (and every mock file) is badged "not verified". An MP4 plays inline.

State chips: VERIFIED, REVIEW_REQUIRED, FAILED, CANCELLED, RUNNING, QUEUED. A mock run shows PREVIEW instead of VERIFIED. Navigating away stops polling and frees the viewer; the job keeps running on the server and the page reconnects from `localStorage` (`mca.pa.job`).

## How the viewer consumes `transforms.json`

1. After the job reaches a terminal state the page reads the artifact manifest and fetches the `transforms` artifact.
2. `McA.pasview.validateTransforms` requires `units: "mm"`, `handedness: "right"`, unique ids, safe relative mesh paths and, per occurrence, `assembled` and `exploded` as 16 finite numbers, row-major, bottom row `0 0 0 1`, rotation block orthonormal with determinant +1 (no mirror, no scale). Any violation makes the whole file invalid: the red banner lists the problems, no half-assembled model is shown, nothing is repaired. Meshes that fail to load are listed in an amber banner and the rest is shown.
3. Each occurrence's STL (`mesh`, local coordinates, mm) is fetched from the artifacts endpoint and placed with `Matrix4.set(...)` (row-major) under one root rotated -90 degrees about X (CAD is Z-up, three.js Y-up; a proper rotation, never a mirror).
4. Assembled / exploded uses translation lerp + rotation slerp (`McA.pasview.interpolate`), labelled "illustrative interpolation (not the native SolidWorks animation path)". Reduced-motion users get an instant switch.
5. Click or hover (canvas or component list) selects/highlights; orbit, pan, zoom, Fit, Reset isometric, Shaded / Shaded with edges. Geometries, materials, edge lines, renderer, controls and listeners are disposed on job change and when leaving the page. The viewer shows bytes only; it infers nothing about assembly correctness. The combined STL is a separate download.

## Files

`FINAL_UI/server/parts_assembly_api.py`, `web/static/js/logic/pasview.js` (pure rules), `web/static/js/features/pasviewer.js` (three.js), `web/static/js/pages/parts-assembly.js` (page), `web/static/css/parts-assembly.css` (all selectors scoped to `#page-parts-assembly`); small additive edits in `server/app.py`, `web/index.html`, `web/static/js/core/router.js`.

## Tests

```bash
cd FINAL_UI
PYTHONUTF8=1 python -m pytest tests/server/test_parts_assembly_api.py -q        # API, mock worker, no CAD
cd tests/unit && node --test pasview.test.js                                     # BOM, matrices, chips, exports
cd tests/e2e && SPECS="43-parts-assembly-ui" ./run_all.sh 8261                   # isolated server + Playwright (mock job -> viewer -> exploded -> exports)
```

Full suites: `python -m pytest tests/server -q`, `cd tests/unit && node --test`, `cd tests/e2e && ./run_all.sh 8261`.

## Known limits

- No live-CAD proof from this UI work: every test uses the mock worker. The `solidworks` worker is offered only when the engine and a running SolidWorks are detected.
- Progress is polled every 900 ms (the SSE route exists and is tested but the page does not use it yet).
- Browser folder pickers expose base names only, so two files with the same name in different subfolders are refused as duplicates.
- Estimates are heuristics, not measurements, and say so.
- Headless browsers without WebGL show the component list and results but not the 3D canvas (an explanatory message appears).
- Job inputs are never auto-deleted; `inputs/` and `jobs/` grow until cleaned manually.
