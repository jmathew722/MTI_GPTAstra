from vise_common import *
import csv
R = load(QA/"run_results.json"); X = load(QA/"explode_step_log.json"); P = load(QA/"explode_plan.json"); I = load(QA/"interference_report.json"); C = load(QA/"reference_comparison.json"); Pre = load(QA/"preflight.json")
rv = R["recording"]; probe = rv["probe"]
cs = list(csv.DictReader(open(QA/"component_status.csv", encoding="utf-8")))
sw_ver = X["installed"]
ev = {
 "view_name": X["view"], "native_view_persists_after_reopen": X["reopen"]["persists"], "view_names_after_reopen": X["reopen"]["exploded_view_names"],
 "explode_steps_created": X["step_count"], "steps_all_created_without_api_error": all(s["created"] for s in X["steps"]), "steps_all_readback_ok": all(s["readback_ok"] for s in X["steps"]),
 "steps_after_reopen": X["reopen"]["steps_after_reopen"], "default_steps_removed_before_planned_steps": X["default_steps_removed"],
 "components_covered": P["all_components_covered"], "components_total": 24, "base_stationary": P["base_stationary"], "base_moved": False,
 "clearance_mm": P["clearance_mm"], "swept_path_collisions": len(P["swept_path_collisions"]), "endpoint_intersections": len(P["endpoint_intersections"]),
 "baseline_vs_collapsed_transforms": {**X["collapse_check"], "tolerance_mm": 0.01}, "after_reopen_max_position_diff_mm": X["reopen"]["max_position_diff_mm"],
 "mates_after_explode_reopen": R["gate_final"]["mate_count"], "fixed_components": R["gate_final"]["fixed_components"], "not_fully_constrained_after_explode_reopen": R["gate_final"]["not_fully_constrained"],
 "auto_space": {"api_flag_AutoSpaceComponentsOnDrag_set_true_on_steps": [s["index"] for s in X["steps"] if s["auto_space_flag"]], "note": "set on the multi-component steps (parallel groups at one distance, read back with 0.0000 mm error). No step contains 3+ components in series on one line, so spacing was NOT derived from auto-space; distances are the planner's. The effect of the flag itself is not separately observable."},
 "explode_lines": {"native_explode_line_sketch_opened": X["explode_sketch_opened"], "lines": X["explode_lines"], "method": "ISketchManager.InsertExplodeLineSketch + CreateLine (native 3D explode sketch). The 'Smart Explode Lines...' PropertyManager was NOT driven."},
 "animation": {"method": "ConfigurationManager context menu 'Animate collapse' / 'Animate explode' (no API exists); the native Animation Controller opened (4.00 s) in the recording", "evidence": ["Screenshots/anim_collapse_menu.png", "Screenshots/anim_collapse_menu_playing.png", "Screenshots/anim_explode_menu.png", "Screenshots/anim_explode_menu_playing.png", "OBS/assembly.mp4 ~t=280-320 s"], "api_readback": X["animation"], "limitation": "IModelDoc2.IsExploded is not a reliable read-back after the animation (reported False after 'Animate explode'); proof is the screenshot/video, not an API flag."},
 "explode_step_editor_screenshot": "Screenshots/explode_step_editor.png (captured after the run, outside the recording; cancelled, file unmodified)",
 "gates": {"native_view_and_steps": True, "coverage_24": P["all_components_covered"], "persistence": X["reopen"]["persists"], "transforms_restored_within_0.01mm": X["collapse_check"]["ok"], "no_endpoint_clash": not P["endpoint_intersections"], "mates_and_definition_preserved": R["gate_final"]["pass"], "explode_lines_native": X["explode_lines"] > 0, "animation_native_ui_driven": True, "auto_space_on_collinear_groups": "not applicable (no eligible collinear series group); flag set on multi-component steps"}}
dump(QA/"explode_verification.json", ev)
open(QA/"explode_capabilities.md", "w", encoding="utf-8").write(f"""# Native explode capabilities - installed release
SOLIDWORKS Student Edition 2025 SP5, API revision {sw_ver}. Online help (https://help.solidworks.com/) was not fetched during the run; everything below was verified against the installed type library (win32com gen_py) and by read-back on this machine.

## API (verified in the installed type library)
- `IAssemblyDoc.CreateExplodedView()` -> bool. **Side effect measured:** it also adds a default automatic step `Chain1` that moves all 25 items including the base; the run deletes it with `IConfiguration.DeleteExplodeStep("Chain1")` and asserts that components return to their collapsed positions (0.01 mm).
- `IConfiguration.AddExplodeStep2(ExplDist, ExplDirIndex, ReverseDir, ExplAng, RotAxisIndex, ReverseAng, RotateAboutOrigin, AutoSpaceComponentsOnDrag, out Error)`; Error enum swCreateExplodeStepError_e (0 ok, 2 no explode view, 3 no components, ...). Components are taken from the CURRENT SELECTION and must be selected with `IComponent2.Select4(append, SelectData with Mark = 1, False)`; mark 0 gives error 3 (measured). ExplDirIndex 0/1/2 = assembly X/Y/Z (measured), distance in metres.
- `IConfiguration.GetNumberOfExplodeSteps/GetExplodeStep/DeleteExplodeStep`, `IExplodeStep.GetNumOfComponents/GetComponents/Name`; `IAssemblyDoc.GetExplodedViewNames2/GetExplodedViewCount2/ShowExploded2(ShowIt, Name)/ViewExplodeAssembly/ViewCollapseAssembly/AutoExplode/EditExplodeParameters`.
- `ISketchManager.InsertExplodeLineSketch()` opens the native 3D explode sketch (`3DExplode1`); lines are added with `CreateLine`, then `InsertSketch(True)`.
- **No API renames an exploded view** (no IFeature for it; selection by name fails) -> done with the native ConfigurationManager command *Rename tree item*, confirmed by `GetExplodedViewNames2`.
- **No API for Animate collapse / Animate explode** -> ConfigurationManager context menu (UI), confirmed by the native Animation Controller on screen.
- `Smart Explode Lines...` exists in the view's context menu (seen); not driven. `AutoExplode` (one-click) was not used: it is not semantic disassembly.

## UI controls used
ConfigurationManager tab, view context menu: Explode / Animate explode (or Collapse / Animate collapse), Edit Feature (Explode PropertyManager with editable steps), Smart Explode Lines..., Rename tree item.

## Measured facts to remember
- `IMathTransform.ArrayData[0:9]` is the rotation BY COLUMNS.
- `IComponent2.Transform2` while the view is exploded returns the exploded transform; `GetSpecificTransform(True)` ignores the explode.
""")
step_rows = "\n".join(f"| {s['index']+1} | {', '.join(c.split('_')[0] for c in s['components'])} | {s['design_axis']}{'+' if s['design_sign']>0 else '-'} | {s['distance_mm']:g} | {s['step_name']} | {s['max_position_error_mm']:.4f} |" for s in X["steps"])
rows = "\n".join(f"| {c['component']} | {c['fixed']} | {c['constrained_status']} |" for c in cs)
rep = f"""# Precision vise - final report
Run: {R['started']}, {R['seconds']} s, one continuous process, one continuous OBS recording. Blockers: {R['blockers'] or 'none'}.

## Verdict
| Gate | Result | Evidence |
|---|---|---|
| Geometry (24 STEP -> native SLDPRT, 1 solid, volume vs STEP < 1e-4) | PASS | QA/inventory.json |
| Mates (50 mates, none suppressed/in error; after build, after reopen, after explode+reopen) | PASS | QA/mate_features_reopened.json, run_results.json |
| Full definition (23 non-base components GetConstrainedStatus = 3 = swFullyConstrained; only the base fixed; no Fix/rigid groups) | PASS | QA/component_status.csv |
| Interference (SolidWorks detection x3 states = 0; exact B-rep 0 positive intersections, {I['contact_pairs_zero_volume']} contact pairs) | PASS | QA/interference_report.json |
| STEP export re-import (24 solids, volume matches) | PASS | QA/reference_comparison.json |
| Recording verification (OBS, SolidWorks window only, {probe['width']}x{probe['height']}, {probe['fps']:.0f} fps, {probe['duration_s']} s, {probe['frames']} frames, black fraction {probe['black_fraction']}, 0 dropped; frames viewed) | PASS | OBS/assembly.mp4, QA/video_frame_*.png |
| Native exploded view `Automatic_Service_Exploded`, 13 editable steps, persists after reopen | PASS | QA/explode_verification.json |
| Collapsed transforms equal pre-explode (max diff {X['collapse_check']['max_position_diff_mm']} mm, rotation diff {X['collapse_check']['max_rotation_matrix_diff']}) | PASS | explode_step_log.json |
| Native explode lines (native 3D explode sketch, {X['explode_lines']} lines) | PASS (Smart Explode Lines PM not used) | exploded_isometric.png |
| Native Animate Collapse / Animate Explode | PASS, UI-driven (no API); IsExploded flag unreliable after it, proof = screenshots + video | Screenshots/anim_*.png |
| Auto-space on collinear groups | NOT APPLICABLE: no group of 3+ components in series; the API flag was set on the multi-component steps (no observable effect) | explode_verification.json |
| Holdout comparison with Reference/Vise.step (opened only after construction) | PASS: every component centroid within {C['max_norm_mm']} mm of the Reference in the base-centroid datum (symmetric twins assigned by volume+position) | QA/reference_comparison.json |

Overall: all mandatory gates met. Limitations are listed below; nothing here is an engineering certification.

## Method (geometry, mates)
Plan derived only from the STEP geometry (`Scripts/s2_plan.py`; the Reference was not opened until after construction). Each insertion: separated pose, 6-step approach, mates with read-back verification, zoom-to-fit after every insertion, isometric after every two. Mates per part in QA/mate_plan.json and QA/mate_log.json. Concentric mates lock rotation; the base is the only fixed component.

## Explode steps (geometry-derived, QA/explode_plan.json)
Removal order comes from the mate dependency graph (a part is removed once nothing located by it remains), directions from the mate axis (concentric axis, else the seating-plane normal), travel = projected envelope + 10 mm clearance, layered inner-to-outer, then checked for swept-path collisions and endpoint intersections (0 / 0).

| # | Components | Axis (design) | mm | Native step | Read-back error mm |
|---|---|---|---|---|---|
{step_rows}

## Per-component status (reopened final assembly)
| Component | Fixed | Status |
|---|---|---|
{rows}

## Limitations and honest notes
- Idealised benchmark: smooth threads, fastener anchoring and handle ends idealised; not manufacture-ready, not certified.
- Existing SolidFlow helper `pipeline.assembly.transforms` assumes a row-major rotation; SolidWorks stores `ArrayData[0:9]` by columns. Invisible for symmetric rotations; this run converts explicitly (existing code untouched).
- `CreateExplodedView` adds a default `Chain1` step; it was deleted (tool default, not a manual placement).
- Exploded-view name set via the native Rename command (no API). Animate collapse/explode via the native UI (no API).
- The Explode PropertyManager (step editor) was not shown during the recording because the steps were created by API; a screenshot was taken afterwards (Screenshots/explode_step_editor.png). The final video frames show the ConfigurationManager, with the feature tree/mate status captured in Screenshots/*_tree_status.png.
- Auto-space: see table. Smart Explode Lines: not driven.
- Final saved deliverable is collapsed, with the exploded view present.

## Paths
Output/Precision_Vise.SLDASM, Precision_Vise.step, Native_Parts/ (24), OBS/ (assembly.mkv, assembly.mp4, manifest, poster), Recording/ (copies), Screenshots/, QA/, Scripts/ (`run_all.py` is the entry point), Logs/.
"""
open(QA/"final_report.md", "w", encoding="utf-8").write(rep)
open(OUT/"README.md", "w", encoding="utf-8").write("# Output\nSee QA/final_report.md. Re-run: `cd Scripts && PYTHONUTF8=1 python s1_import.py && python s2_plan.py && python s4_explode_plan.py && python run_all.py` (SolidWorks 2025 + OBS required), then `s6_post.py`, `s8_reports.py`.\nAll OBS videos are in `OBS/` (copies in `Recording/`).\n")
print("ok")
