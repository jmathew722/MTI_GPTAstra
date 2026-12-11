# Precision vise - final report
Run: 2026-12-10 21:58:43, 364.4 s, one continuous process, one continuous OBS recording. Blockers: none.

## Verdict
| Gate | Result | Evidence |
|---|---|---|
| Geometry (24 STEP -> native SLDPRT, 1 solid, volume vs STEP < 1e-4) | PASS | QA/inventory.json |
| Mates (50 mates, none suppressed/in error; after build, after reopen, after explode+reopen) | PASS | QA/mate_features_reopened.json, run_results.json |
| Full definition (23 non-base components GetConstrainedStatus = 3 = swFullyConstrained; only the base fixed; no Fix/rigid groups) | PASS | QA/component_status.csv |
| Interference (SolidWorks detection x3 states = 0; exact B-rep 0 positive intersections, 47 contact pairs) | PASS | QA/interference_report.json |
| STEP export re-import (24 solids, volume matches) | PASS | QA/reference_comparison.json |
| Recording verification (OBS, SolidWorks window only, 1920x1032, 30 fps, 353.87 s, 10616 frames, black fraction 0.0, 0 dropped; frames viewed) | PASS | OBS/assembly.mp4, QA/video_frame_*.png |
| Native exploded view `Automatic_Service_Exploded`, 13 editable steps, persists after reopen | PASS | QA/explode_verification.json |
| Collapsed transforms equal pre-explode (max diff 0.0 mm, rotation diff 0.0) | PASS | explode_step_log.json |
| Native explode lines (native 3D explode sketch, 23 lines) | PASS (Smart Explode Lines PM not used) | exploded_isometric.png |
| Native Animate Collapse / Animate Explode | PASS, UI-driven (no API); IsExploded flag unreliable after it, proof = screenshots + video | Screenshots/anim_*.png |
| Auto-space on collinear groups | NOT APPLICABLE: no group of 3+ components in series; the API flag was set on the multi-component steps (no observable effect) | explode_verification.json |
| Holdout comparison with Reference/Vise.step (opened only after construction) | PASS: every component centroid within 0.0 mm of the Reference in the base-centroid datum (symmetric twins assigned by volume+position) | QA/reference_comparison.json |

Overall: all mandatory gates met. Limitations are listed below; nothing here is an engineering certification.

## Method (geometry, mates)
Plan derived only from the STEP geometry (`Scripts/s2_plan.py`; the Reference was not opened until after construction). Each insertion: separated pose, 6-step approach, mates with read-back verification, zoom-to-fit after every insertion, isometric after every two. Mates per part in QA/mate_plan.json and QA/mate_log.json. Concentric mates lock rotation; the base is the only fixed component.

## Explode steps (geometry-derived, QA/explode_plan.json)
Removal order comes from the mate dependency graph (a part is removed once nothing located by it remains), directions from the mate axis (concentric axis, else the seating-plane normal), travel = projected envelope + 10 mm clearance, layered inner-to-outer, then checked for swept-path collisions and endpoint intersections (0 / 0).

| # | Components | Axis (design) | mm | Native step | Read-back error mm |
|---|---|---|---|---|---|
| 1 | 04, 05 | X- | 178 | Chain1 | 0.0000 |
| 2 | 12 | X- | 216 | Explode Step1 | 0.0000 |
| 3 | 16 | Y- | 70 | Explode Step2 | 0.0000 |
| 4 | 15 | Y+ | 10 | Explode Step3 | 0.0000 |
| 5 | 17, 18, 19, 20 | Z+ | 28 | Chain2 | 0.0000 |
| 6 | 21, 22, 23, 24 | Z+ | 60 | Chain3 | 0.0000 |
| 7 | 14 | Y- | 60 | Explode Step4 | 0.0000 |
| 8 | 08, 09 | Z+ | 20 | Chain4 | 0.0000 |
| 9 | 13 | X+ | 34 | Explode Step5 | 0.0000 |
| 10 | 11 | X+ | 24 | Explode Step6 | 0.0000 |
| 11 | 10 | X- | 192 | Explode Step7 | 0.0000 |
| 12 | 06, 07 | Z+ | 10 | Chain5 | 0.0000 |
| 13 | 02, 03 | Z+ | 10 | Chain6 | 0.0000 |

## Per-component status (reopened final assembly)
| Component | Fixed | Status |
|---|---|---|
| 01_Base-1 | True | fully constrained |
| 02_End_support-1 | False | fully constrained |
| 03_End_support-1 | False | fully constrained |
| 04_Guide_rod-1 | False | fully constrained |
| 05_Guide_rod-1 | False | fully constrained |
| 06_Sliding_jaw-1 | False | fully constrained |
| 07_Sliding_jaw-1 | False | fully constrained |
| 08_Jaw_plate-1 | False | fully constrained |
| 09_Jaw_plate-1 | False | fully constrained |
| 10_Lead_screw_simplified-1 | False | fully constrained |
| 11_Thrust_collar-1 | False | fully constrained |
| 12_Thrust_collar-1 | False | fully constrained |
| 13_Handle_hub-1 | False | fully constrained |
| 14_Crossbar-1 | False | fully constrained |
| 15_Handle_knob-1 | False | fully constrained |
| 16_Handle_knob-1 | False | fully constrained |
| 17_Jaw_fastener-1 | False | fully constrained |
| 18_Jaw_fastener-1 | False | fully constrained |
| 19_Jaw_fastener-1 | False | fully constrained |
| 20_Jaw_fastener-1 | False | fully constrained |
| 21_Support_fastener-1 | False | fully constrained |
| 22_Support_fastener-1 | False | fully constrained |
| 23_Support_fastener-1 | False | fully constrained |
| 24_Support_fastener-1 | False | fully constrained |

## Limitations and honest notes
- Idealised benchmark: smooth threads, fastener anchoring and handle ends idealised; not manufacture-ready, not certified.
- Existing SolidFlow helper `pipeline.assembly.transforms` assumes a row-major rotation; SolidWorks stores `ArrayData[0:9]` by columns. Invisible for symmetric rotations; this run converts explicitly (existing code untouched).
- `CreateExplodedView` adds a default `Chain1` step; it was deleted (tool default, not a manual placement).
- Exploded-view name set via the native Rename command (no API). Animate collapse/explode via the native UI (no API).
- The Explode PropertyManager (step editor) was not shown during the recording because the steps were created by API; a screenshot was taken afterwards (Screenshots/explode_step_editor.png). The final video frames show the ConfigurationManager, with the feature tree/mate status captured in Screenshots/*_tree_status.png.
- Recording resolution is the SolidWorks window size (1920x1032), not 1920x1080: the capture is window-only.
- Auto-space: see table. Smart Explode Lines: not driven.
- Final saved deliverable is collapsed, with the exploded view present.

## Paths
Output/Precision_Vise.SLDASM, Precision_Vise.step, Native_Parts/ (24), OBS/ (assembly.mkv, assembly.mp4, manifest, poster), Recording/ (copies), Screenshots/, QA/, Scripts/ (`run_all.py` is the entry point), Logs/.
