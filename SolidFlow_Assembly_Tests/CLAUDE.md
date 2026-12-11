# SolidFlow Parts → Assembly master instructions

Read every numbered file in Architecture before implementing. The user wants two blind benchmarks: Level 3 (exploded drawing + BOM), Level 4 (dimensioned assembled drawing + BOM), each 4–35 occurrences and ideally ≤25. Native fully defined SolidWorks assembly, editable exploded view and OBS capture are mandatory for both benchmark runs. User has their own sources if available; use supplied datasets first after provenance validation, or packaged original synthetic fallbacks only with explicit disclosure. Do not claim fallback is third-party.

## Execution order
1. Inspect existing SolidFlow repository and runtime, create isolated branch/worktree, record baseline tests. If not present, implement standalone reusable module and clearly mark UI integration blocked.
2. Validate source sets and licenses; copy only Input_Parts, Assembly_Drawing, BOM to separate job workspaces; exclude Evaluator_Only. Run Scripts/preflight.py.
3. Implement shared stages and contracts, mock tests, actual COM and OBS integration. Verify installed API signatures and model availability locally.
4. Run Level 3 live first; freeze artifacts and compare with evaluator in separate scoring process. Record ambiguities. Then run Level 4 without tuning benchmark-specific code; log any general fixes and rerun both if changed.
5. Integrate UI and regression test all tabs. Record both executions and validate all artifacts; no fabricated passes.
6. Return exact output paths, status, scores, runtime, costs, blockers, and commit ID if applicable.

## Non-negotiable
No hard-coded mate distances or placements from reference CAD. No fixing non-base components, suppressing mates, falsifying OBS, or treating geometry-only reference as native assembly. Explicitly ask for approval on consequential ambiguity or report REVIEW_REQUIRED. Do not read Evaluator_Only during planning or execution. Use separate process/account context for evaluator where practical. Never log API/OBS credentials. Preserve current pipelines.

- [Architecture/01_SYSTEM_ARCHITECTURE.md](Architecture/01_SYSTEM_ARCHITECTURE.md)
- [Architecture/02_INPUT_VALIDATION.md](Architecture/02_INPUT_VALIDATION.md)
- [Architecture/03_DRAWING_EXTRACTION.md](Architecture/03_DRAWING_EXTRACTION.md)
- [Architecture/04_GEOMETRY_EXTRACTION.md](Architecture/04_GEOMETRY_EXTRACTION.md)
- [Architecture/05_COMPONENT_RECOGNITION.md](Architecture/05_COMPONENT_RECOGNITION.md)
- [Architecture/06_BOM_MAPPING.md](Architecture/06_BOM_MAPPING.md)
- [Architecture/07_MATE_DISCOVERY.md](Architecture/07_MATE_DISCOVERY.md)
- [Architecture/08_CONSTRAINT_SOLVER.md](Architecture/08_CONSTRAINT_SOLVER.md)
- [Architecture/09_SOLIDWORKS_EXECUTION.md](Architecture/09_SOLIDWORKS_EXECUTION.md)
- [Architecture/10_FULL_DEFINITION.md](Architecture/10_FULL_DEFINITION.md)
- [Architecture/11_AUTOMATIC_CORRECTIONS.md](Architecture/11_AUTOMATIC_CORRECTIONS.md)
- [Architecture/12_EXPLODED_VIEW.md](Architecture/12_EXPLODED_VIEW.md)
- [Architecture/13_OBS_RECORDING.md](Architecture/13_OBS_RECORDING.md)
- [Architecture/14_UI_INTEGRATION.md](Architecture/14_UI_INTEGRATION.md)
- [Architecture/15_STL_VIEWER.md](Architecture/15_STL_VIEWER.md)
- [Architecture/16_EXPORT_SYSTEM.md](Architecture/16_EXPORT_SYSTEM.md)
- [Architecture/17_SCORING_AND_TESTING.md](Architecture/17_SCORING_AND_TESTING.md)
- [Architecture/18_DATASET_ACQUISITION.md](Architecture/18_DATASET_ACQUISITION.md)
- [Architecture/19_JOB_CONTRACT.md](Architecture/19_JOB_CONTRACT.md)
