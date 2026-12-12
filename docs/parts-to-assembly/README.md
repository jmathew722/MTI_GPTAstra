# Parts to Assembly

Turns a folder of single-solid STEP parts, an assembly drawing (PDF) and a BOM (CSV) into a fully defined native SolidWorks assembly with a native exploded view,
exports and QA evidence. Code: `2D-3D-CAD-Test-Generation/pipeline/parts_to_assembly/`. Specs: `SolidFlow_Assembly_Tests/Architecture/` (01-19). Status below is factual and
only covers what is implemented in this package; results of live runs are added by whoever runs them.

## Stages

| Stage | Module | Needs SolidWorks | Notes |
|---|---|---|---|
| validate | `validate.py` | no | resolves every path inside the parts folder, refuses symlinks / traversal / empty files, expands BOM quantities to occurrences (max 35), hashes inputs |
| geometry | `geometry.py` | no | B-rep descriptors (cylinders, planes, bbox, fingerprint) with CadQuery / OpenCascade, exactly one solid per file |
| drawing | `drawing.py` | no (LLM optional) | PyMuPDF text + page image; typed evidence from the configured model (budget-guarded, token-tracked) and a deterministic text parser; every record is validated against the BOM |
| bom / mates / solve | `engine.py`, `plan.py`, `solver.py` | no | independent constraint solver places every instance; frame fitted to the drawing datum; mates compiled and checked for full definition |
| native / verify / explode / recording | (SolidWorks worker, separate) | yes | native build, read-back verification, native exploded view, OBS recording |
| export | `exports.py` | no | see below |
| score | `score.py` | no | separate final-stage evaluator, never run inside a job |

`contract.py` (job result, event log, artifact manifest, transforms) and `job.py` (idempotent job manager, one live CAD worker at a time, cancellation, allowlisted downloads)
are the interface to the UI/API. `mock_job` / the `mock` worker write a complete synthetic job directory for UI work; it is labelled mock and is never a result.

## Artifact layout (one output directory per job)

```
job.json  events.jsonl  result.json  artifacts.json
QA/        inputs_manifest.json inventory.json drawing_evidence.json bom_mapping.json mate_plan.json solver_report.json
           exploded_transforms.json (explode stage) export_report.json
           native_verification.json component_status.csv interference_report.json explode_report.json recording_report.json  (native stages)
           outputs_frozen.json (written by the operator when outputs are final)  score.json score_report.md (evaluator)
Exports/   Assembly.step  Assembly_assembled.stl  Assembly_exploded.stl  transforms.json  meshes/<occ>.stl
```

`artifacts.json` lists every artifact with type, relative path, SHA256, size and `verified`. Downloads are served only for registered ids (`contract.artifact_path`).

## Exports (`exports.py`)

`export_all(out_dir, plan_dir, ev)` uses only CadQuery / OCP on the input STEP files plus `QA/mate_plan.json` `poses_design` (4x4, mm, Z up, world = M @ local) and, when present,
`QA/exploded_transforms.json` (same shape; exploded outputs are skipped if absent or incomplete). It writes a STEP of one solid per instance named after the BOM description
(a STEP assembly of solids is never called a native assembly), assembled / exploded binary STLs, per-occurrence local-frame meshes and `transforms.json`. Each export is re-read:
STEP solid count, STL triangle count > 0, bbox equal to the expected bbox within 0.01 mm; `verified` records that result. `zip_bundle` writes a Pack-and-Go-style ZIP with relative paths
(files outside the output folder are refused). The native `.SLDASM`, native parts and the real Pack and Go are the SolidWorks worker's job.

## Scoring (`score.py`)

```
python -m pipeline.parts_to_assembly.score --output <Output dir> --evaluator <Evaluator_Only/Level_X> --level 3|4
```

100 points: completeness 10, mates 20, pose 20, full definition 15, interference 10, drawing compliance 10, native exploded view 5, exports 5, recording 5 (removed from the total when not requested).
Guards: needs `QA/outputs_frozen.json`; refuses when any output file is newer than it or when its `tree_sha256` (if present) no longer matches; hashes the Output folder first. No reference STEP -> `UNSCORED`,
no score is invented. Hard fails (missing/extra parts, non-base fixed, under/over-defined, mate errors, unintended interference, missing native exploded view, missing requested recording) set status `FAIL`;
plan assumptions set `REVIEW_REQUIRED`. Pose is compared relative to the base datum (best of 24 axis rotations), solids matched by class (volume + principal moments) so identical hardware is interchangeable.
Level 3 compares relationships and does not score axial pose of axisymmetric parts the plan lists as an assumption (reported separately); level 4 uses 0.10 mm / 0.5 deg. The expected native result files and their keys are
listed in the module docstring of `score.py`; a missing file is `unmeasured` and earns 0.

## Running the tests

```
cd 2D-3D-CAD-Test-Generation
PYTHONUTF8=1 python -m pytest tests/test_parts_assembly_core.py -q
```

The suite uses a synthetic plate / bolt / nut built with CadQuery and needs neither SolidWorks nor an API key (the model call is tested with a fake client and a patched budget guard).

## Assumption policy and limitations

- Nothing is invented: a position not grounded in drawing evidence or a solver-derived relation is recorded in `assumptions` and flagged; the evaluator reports the chosen assumption against the reference separately.
- Drawing evidence needs selectable text in the PDF; scanned drawings give the model's reading only. Constrained facts come from typed records, never from free text.
- Orientation scoring uses principal axes: it cannot detect clocking of axisymmetric or fully symmetric parts (hex nut rotation, for example) and does not try to.
- Pose scoring uses the plan poses unless `native_verification.json` supplies `poses_native` (read-back); the report states which was used.
- Level 4 explicit dimensions are checked from the native `dimension_checks` and from the reference geometry; the evaluator's JSON is loaded defensively and only entries whose `id` matches a native check are compared.
- `asm.save` for STEP currently emits a CadQuery FutureWarning (still functional on CadQuery 2.8).
- Not covered here: the SolidWorks worker, exploded-view generator and recording (other modules); live results.


## Operating notes (v16.3)
- **One command checks the whole UI path against a running server:** `python tools/parts_assembly_ui_smoke.py --base http://127.0.0.1:8200 --level 3|4` (from `2D-3D-CAD-Test-Generation/`). It submits the packaged benchmark as the page does, polls to a terminal state, then asserts VERIFIED, every gate, only the base fixed, zero interference and that every registered artifact downloads with its registered size and hash. A mock-worker run is reported as PREVIEW, never as a verification.
- **Stalled jobs are visible.** The job API reports `stalled_s` (seconds since the last event); the page shows an amber note after 3 minutes without progress ("SolidWorks may be waiting on a dialog or busy"). Cancelling takes effect at the next safe point; a call blocked inside SolidWorks has to be freed in SolidWorks itself.
- **Restarting the server does not leave ghosts.** A job still QUEUED/RUNNING from a dead server process is marked FAILED when the server starts (it never blocks an identical resubmission).
- **SolidWorks licence.** SolidWorks Student verifies its licence when it starts. Force-killing a running instance (`Stop-Process -Force`) led to one launch that refused to start ("This version of SOLIDWORKS has not been commissioned properly") until a later normal launch succeeded. Close SolidWorks normally when possible, and start it once and let the splash finish before submitting a job.
- **Full browser suite:** use `FINAL_UI/tests/e2e/run_all.sh <port>` (isolated and seeded). Running Playwright against an unseeded server fails the seeded specs and skips many others.
