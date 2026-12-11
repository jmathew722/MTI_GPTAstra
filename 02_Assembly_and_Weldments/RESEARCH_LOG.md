# Research log

Installed CAD: SOLIDWORKS 2025 SP5 (revision 33.5.0, Student Edition), type library 34.0, Windows 11. Method: every API behaviour below was **measured against the installed SolidWorks** (probe scripts, then the live fixtures in `docs/assembly/evidence/`); vendor help pages were used to find member names only. Individual vendor URLs were not recorded in this log during the run, so none is cited here; nothing in this table rests on an unverified source. No proprietary standard text was copied into the repository.

| Question | Source | Access status | Experiment | Result (observed) | Decision |
|---|---|---|---|---|---|
| Where does `AddComponent5` put a component? | Installed type library + live probe | Verified | Add at a given point, read `GetTotalTransform` | Bounding-box centre lands on the point, not the origin | Always write the exact transform afterwards with `Transform2` |
| Transform array layout | Live probe | Verified | Set/read a known rotation + translation | Row-major `ArrayData`, translation in metres | `transforms.pose_from_sw_array` / `to_sw_array` |
| `AddMate5` call shape | Live probe | Verified | Late-bound call vs typed `IAssemblyDoc` | Byref error arg raises `TypeError` late-bound; typed call returns `(mate, err)` | Typed calls only |
| Distance mate sign | Live probe | Verified | Compare native residual with solver | Sign can disagree with the solver | Read back, flip with `IMate2.Flipped`, retry once |
| Where do faces live? | Live probe | Verified | Compare `IFace2` geometry before / after `Transform2` | Faces are in the **part** frame; they do not follow the component transform | Match references in the component's local frame |
| Subassembly components | Live probe | Verified | `GetBody()` on a subassembly component | `None`; faces come from `GetChildren()` + `GetTotalTransform` | Recursive child walk; `child` hints for ambiguous references |
| Reported DOF | Live probe | Verified | `GetRemainingDOFs` on known-fixed / known-free parts | `[0]` is not a count; unreliable | Independent solver for DOF; native `GetConstrainedStatus` recorded alongside; raw value stored only |
| Single-file STL of an assembly | Live probe | Verified | Export with default options | One file per component | Toggle `swSTLComponentsIntoOneFile` / `DontTranslate` for the export and restore |
| Through cut from a boundary face | Live probe | Verified | `FeatureCut4` ThroughAllBoth | Returned `None` on one fixture | Fallback: reselect + ThroughAll flipped; always verify by volume |
| Weldment: members that overlap | Live run of the T-junction | Verified | Build both members at centerline extents | SolidWorks merges overlapping structural members; native length mismatched | Build at finished extents (`trim.effective_ir`), keep the IR as record |
| Mitered corner natively | Live, v15.2: `ApplyCornerTreatment = True`, `CornerTreatmentType = 1` on a connected group, then `InsertStructuralWeldment5` | **Verified** (planar) | `miter_frame` | 4 bodies, ANGLE1/ANGLE2 45 deg, overall lengths 26 / 18 in | `weldments/native_corners.py` |
| `InsertWeldmentTrimFeature2` | Not exercised | **Not verified** | none | unknown | Not used; cope / extend stay square |
| Assembly drawing | Live, v15.2: `NewDocument`, `CreateDrawViewFromModelView3`, `IView.InsertBomTable4`, `SaveAs3` PDF | **Verified** | `bolted_plate`, `nested_assembly` | BOM rows read from `ITableAnnotation` after reopen (4 rows 1/1/4/4) | `assembly/drawing_export.py` |
| OBS recording | Existing `ObsRecorder` around the build | **Verified** | `bolted_plate` | 1920x1020 mp4, 53 s | `worker_solidworks._start_recording` |
| Solver design | Own derivation, checked against live read-back | Verified | Fixtures with 0 / 1 DOF, redundant, conflicting mates | Min-norm Gauss-Newton, DOF from the Jacobian nullspace, redundant = adds no rank | Implemented in `solver.py` |
| Applicable standards | n/a | Not used | none | none | No standard is claimed; MTI Std 202.02.0003 stays confidential and out of the repo |
