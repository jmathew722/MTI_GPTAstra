# Flanged Shaft Support: native SolidWorks assembly, executed run

Result: **all acceptance criteria below PASS.** Built from the eight standalone STEP solids in `Input_Parts` (not from the reference assembly) with real concentric / coincident / distance mates, recorded with OBS, and verified by reopening the saved files.

Run: SolidWorks 33.5.0 (Student Edition), build phase 63.2 s (recording 60.3 s). Script: `run_assembly.py` (new; no existing SolidFlow source was modified).

## Acceptance criteria

| Criterion | Result | Evidence |
|---|---|---|
| Phase 0: SolidWorks, OBS and inputs located; inputs hashed; Run_Log.json | **PASS** | SolidWorks 33.5.0; OBS portable 'SolidFlow' profile; 8 input hashes unchanged after the run: PASS |
| Phase 1: each STEP imported to a native SLDPRT, saved, reopened, one valid solid, volume = manifest | **PASS** | 8/8 parts: 1 solid body each, relative volume error < 1e-4 (all identical to 3 decimals) |
| Phase 1: Geometry_Inventory.json (faces, cylinders, planes, boxes, persistent references) | **PASS** | Output/QA/Geometry_Inventory.json |
| Phase 1: mate graph + sequence written BEFORE insertion, from geometry only | **PASS** | Output/QA/Mate_Plan.json (ranked candidates and fallbacks recorded); Reference/ read only afterwards |
| Phase 2: OBS recording confirmed BEFORE the first insertion, SolidWorks window only | **PASS** | GetRecordStatus outputActive=True; window: SolidWorks main window only (WGC window capture) |
| Phase 3: native assembly, housing fixed, all others floating with real mates | **PASS** | 14 mates: 7 concentric, 6 coincident, 1 distance (shaft), read from the reopened file; no transform-only placement |
| Phase 3: step-by-step demonstration (separated insert, approach, mates, zoom-to-fit, isometric, hold) | **PASS** | 8 step screenshots + events log; recording marks |
| Phase 4: saved SLDASM reopens with 8 resolved components from Output/Parts | **PASS** | reopened from disk, all components fully resolved |
| Phase 4: no dangling / suppressed / error mates | **PASS** | all 14 mates error code 0, none suppressed |
| Phase 4: axial error <= 0.02 mm | **PASS** | max 0.00e+00 mm |
| Phase 4: coaxial offset <= 0.02 mm | **PASS** | max 9.09e-14 mm |
| Phase 4: axis angle <= 0.05 deg | **PASS** | max 0.00e+00 deg |
| Phase 4: all 28 pairwise interferences (exact B-rep, threshold 0.001 mm3) | **PASS** | max intersection 0.0 mm3; SolidWorks' own interference detection: 0 |
| Phase 4: solved positions equal Reference/verification.json (compared after the plan) | **PASS** | all 8 within 0.02 mm; none flipped |
| Phase 4: shaft rotation remains possible; remaining DOF reported | **PASS** | 7 floating components each keep exactly one rotation about the shaft axis (native status: under-defined); housing fully fixed |
| Phase 4: assembled STEP exported and re-imported | **PASS** | Output/Assembly/Flanged_Shaft_Support.step (8 solids) |
| Phase 4: final isometric, mate tree and step screenshots | **PASS** | Output/Screenshots (final_isometric.png, mate_tree.png with Mates expanded, step_00..07) |
| Phase 4: recording stopped, video inspected (duration, video stream, first / middle / last frame) | **PASS** | 1920x1032, 1809 frames at 30 fps = 60.3 s; frames in Output/QA/video_frame_*.png; original MKV retained |

## What was inferred, and how

- Parts: housing (largest volume) fixed at the origin; the others were placed by (1) concentric bore / boss pairs with clearance <= 0.5 mm found from the cylinder faces, (2) opposite-facing annular planar faces that overlap radially and engage axially, filtered by an exact B-rep interference test of the STEP solids.
- Resulting plan equals the reference z positions for all 8 parts (`Plan_vs_Reference.json`).
## Assumptions and fallbacks (explicit)

- **Lower / Upper tie-breaks.** The bushings, washers and collars are interchangeable geometrically (several seats are equally valid); the `Lower` / `Upper` in the file names, i.e. the intent stated in CLAUDE.md, chose between them. Recorded as `fallbacks_used` in `Mate_Plan.json`.
- **Shaft axial position.** No face seat exists for the shaft (free-sliding fit); it was centred on the housing mid-plane (symmetry), giving a 15 mm distance mate, which equals the nominal intent. This is an assumption, not a derived constraint.
- Concentric mates leave the intended free rotation; nothing is declared fully constrained.
## Deviations and limits

- OBS: the SolidFlow recorder uses its own dedicated OBS portable profile / scene ('SolidFlow') and a locally generated websocket password (gitignored `config/obs/obs_local.json`); `OBS_PASSWORD` was not used. Capture is the SolidWorks window at native size (1920x1032, 30 fps), not a forced 1920x1080 canvas. The raw MKV is retained next to the MP4.
- The exploded view (optional) was not produced.
- The Phase-1 volume check reads only the volumes from `verification.json`; the poses were read after the plan was written.
- The stages ran in pieces (audit/import/plan, then build+verify, a re-run of verify after fixing the matrix helper in my own verification code, then the tree screenshot); the build itself ran once. The verify bug (a CadQuery matrix helper) was in the checking code, not in the CAD result.
- The runner handles Z-axis parts with the origin on the axis (all eight here); other layouts would need a general placement search.
- The collars are simplified demonstration rings, not locking hardware.

## Files

- `Parts/*.SLDPRT` native parts; `Assembly/Flanged_Shaft_Support.SLDASM` and `.step`; `Recording/` (MP4, original MKV, manifest, poster); `Screenshots/`; `QA/` (Run_Log, Geometry_Inventory, Mate_Plan, Plan_vs_Reference, Build_Results, QA_Report, Recording_Verification, events, video frames, run logs).