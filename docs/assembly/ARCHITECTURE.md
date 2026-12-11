# Architecture

Code: `2D-3D-CAD-Test-Generation/pipeline/assembly/`, `pipeline/weldments/{profiles,paths,trim}.py`, `FINAL_UI/server/assembly_api.py`, `FINAL_UI/web/static/js/{pages/assembly.js,ui/asm*.js,ui/weld*.js,logic/asmview.js,logic/weldlayout.js,features/asmrun.js}`.

## 1. AssemblyIR v1 (`schema.py`)

One JSON contract between planner, solver, validators, workers and UI. Millimetres and radians, right-handed, proper rotations only (a mirror is rejected as a blocking finding, never applied). It holds:

- **components** (a part file or a generated primitive part, with named **configurations** and **references**): reference geometry (planes, axes, points) in the component's *own* frame, plus the native signature used to find the same face in SolidWorks.
- **instances** (component + configuration + pose + `fixed`).
- **mates** between two references: `fixed, coincident, concentric, parallel, perpendicular, distance, angle`, with an alignment (`aligned | anti | closest`), plus intended-motion declarations (`dof_policy`) and contact / press-fit allowances (`contact_policy`).
- **subassemblies** (nested IRs, expanded or kept in the BOM by policy), `bom_policy`, `unknowns`, `warnings`, `provenance`.

Numbers are never invented: a missing configuration, reference or pose is a blocking finding that pauses the run (`needs_input`).

## 2. Pipeline (`orchestrator.py`)

`import -> assembly plan -> validate -> solve mates / analyse DOF -> prepare components -> build native assembly -> verify -> publish`

1. **Validate** (`validate.py`): structural and semantic checks (unknown component / reference / configuration, mirrored rotations, duplicate ids). Blocking findings stop the run with `needs_input`.
2. **Solve** (`solver.py`, independent of SolidWorks): six variables per instance, one residual set per mate type, minimum-norm Gauss-Newton, DOF from the nullspace of the constraint Jacobian. *Redundant* = a mate that adds no rank; *conflicting* = one whose residual cannot reach zero with the others satisfied (it is **withheld** from the native build and reported). Intended motion is reported, never "fixed".
3. **BOM** (`bom.py`), **reference interference** (`interference.py`, CadQuery boolean volumes with the documented contact / press-fit allowances).
4. **Worker** (`base.py`): `mock` (reference preview only; every native check is `unknown`, the result is *provisional*, never final, no score) or `solidworks` (`worker_solidworks.py`).
5. **Verify** (`verify.py`, `validate.py`): placement and mate read-back versus the solver, volume, BOM, interference, reopen check; a check that could not be measured is `unknown`, never `pass`.

## 3. SolidWorks worker (what was measured live, SolidWorks 2025 SP5)

- Components are real parts: files supplied by the plan or primitives built by `parts.py` (extrusions, through cuts with `ThroughAllBoth` + flip-and-retry, volume-verified).
- `AddComponent5` places the bounding-box centre, so the worker then writes the exact transform with `Transform2` (row-major `ArrayData`, metres).
- Mates: `AddMate5` through typed COM calls (returns `(mate, error)`); a distance mate's sign is checked by reading the residual back and flipped with `IMate2.Flipped` if it disagrees with the solver. Faces are matched in the component's **local** frame (a part reports faces in its part frame, they do not follow `Transform2`); subassembly children are walked with `GetChildren` + `GetTotalTransform`, ambiguous references carry a `child` hint.
- `GetConstrainedStatus` is recorded; `GetRemainingDOFs` is **not** trusted (observed unreliable) and is stored raw only. DOF comes from the independent solver.
- Native interference via `InterferenceDetectionMgr`; a reopened-file check; one STL for the whole assembly (the STL options are toggled for the export and restored). Workspace documents are closed afterwards; the user's open documents are never closed.

## 4. Stores and API isolation

`AssemblyRunStore` (subclass of the weldment `RunStore` with its own `run_type`, id prefix `a-` and root `<data>/assemblies/`): a revision is never rewritten once terminal; a correction (`POST /corrections`, JSON-path patches with a rationale and a base revision) creates the next revision, a stale base is a 409; artifacts are registered with sha256 and size and nothing unregistered is served; events are replayable SSE. A mock run's model is only served with `?preview=1` and a `X-Stl-Final: false` header.

## 5. Weldments (`profiles.py`, `paths.py`, `trim.py`)

- **Profile registry**: standard x shape x size with a verified reference cross-section for the buildable sizes; sizes SolidWorks bundles but this build has no section for (pipe, ...) are *listed and unbuildable*; the nearest size is never substituted. Roll / orientation and units are explicit.
- **Path analysis**: joints are *derived* from the layout (`end_end`, `t`, `cross`, `abut`), plus findings: zero length, duplicate segment, crossing, gap (a near miss within 25 tolerances of 0.05 mm), disconnected groups, free ends.
- **Trim plan**: for a butt / T / cope joint the first member is trimmed back to the other's surface (support distance / sin(angle)); miter ends cut at the bisector and are *longer* on the outside edge (overall vs finished length). An end with no stated treatment is never trimmed. Formulas are cross-checked against **independent reference solids** (CadQuery).
- **Independent cut list**: grouped by profile / material / lengths / end treatments, centerline, finished and overall length separated; mass only with an explicit density; the native cut list is compared to it.
- **Build at finished extents** (`effective_ir`): SolidWorks merges overlapping structural members, so members are built abutting; the IR remains the centerline record.
- **Native corners** (`native_corners.py`, v15.2): when every member of a connected group has a `miter` joint, the group's layout lines go into ONE sketch on the Top plane and ONE structural-member group with `ApplyCornerTreatment = True`, `CornerTreatmentType = 1` (end miter) before `InsertStructuralWeldment5`. Bodies are matched back to members by box centre vs line midpoint; the expected length of a mitered member is the plan's *overall* length, its volume is section area x centerline; the interference check uses trimmed reference solids. Live: `miter_frame` gives 4 bodies, ANGLE1/ANGLE2 = 45 deg, lengths 26 / 18 in.
- **Limits**: planar (z = 0) layouts, one profile per miter group, no material in the corner path; anything else (cope, extend, other layouts) falls back to the square build and `TRIM-native-miter` fails honestly. `InsertWeldmentTrimFeature2` is not used.

## 5b. Optional run outputs (v15.2)

- **Recording** (`options.record` or `SOLIDFLOW_ASM_RECORD=1`): `pipeline/obs_recorder.ObsRecorder` records the one SolidWorks window around the build, one mark per mate; registered as artifacts `recording`, `recording_poster`, `recording_manifest`.
- **Drawing** (`options.export_drawing`): `drawing_export.py` creates an ANSI B drawing of the saved assembly (isometric view scaled to fit + BOM table, `InsertBomTable4`), saves `.SLDDRW`, reopens it, reads back the view count and BOM rows (a subassembly is listed under its own document name), exports a PDF. Checks `drawing.*` compare the rows with the independent BOM. Overview only, never a released drawing.
- **Solver partitions**: independent connected groups of non-grounded instances are solved separately and merged (same answer, near-linear scaling); see [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md).
- A stale same-named document left open by an earlier run's native folder is closed before the reopen check (SolidWorks cannot hold two documents of one name).

## 6. UI

Vanilla-JS modules under the existing `McA` namespace. Sidebar disclosure group **Assembly** (`Assembly Design`, `Weldments`), route `#/assembly?mode=design|weldments`; `#/weldments` redirects. Assembly Design: setup (components, instances, mates, library / fixture / plan JSON), workspace (live draft DOF analysis, 3D model, results), tracker, run chips (worker, run, cost), results tabs (component tree, mates and conflicts, interference, BOM, validation, artifacts, needs input, corrections, warnings, log). Run is disabled with a stated reason while blocking findings exist. The Weldments workspace is the previous page mounted in the second panel, with a profile picker and layout analysis added. Dark industrial theme / Champagne Gold (`css/assembly.css`).

## 7. Compatibility

Existing part and weldment run stores, the pipeline results page, scoring, runtime / cost and recording are untouched. `RunStore` gained class attributes and `new_manifest(run_type, stages)` so a second run type can reuse it; the weldment store's behaviour is unchanged (existing weldment tests pass). Subproject-01 (3D -> 2D drawings) is **not** a dependency; an optional hand-off is deferred (see FINAL_REPORT).
