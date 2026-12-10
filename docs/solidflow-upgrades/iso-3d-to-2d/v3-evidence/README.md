# V3 drawing-quality evidence (2026-12-10)

Live SOLIDWORKS 2025 SP5 builds, ANSI C template, `us_third_angle_inch_c`, same 6 parts, same code except `SOLIDFLOW_DQ_LAYOUT` (before = 0). Gates evaluated on the reopened drawing + exported PDF. P0 = blocking defects.

| Arm | Part | Scale | Status | Gates (01..08) | P0 defects |
|---|---|---|---|---|---|
| before_old_layout | 115C_ir | 2:1 | BLOCKED | 01P 02F 03P 04F 05P 06P 07P 08P | 7 |
| before_old_layout | 117-C_ir | 2:1 | BLOCKED | 01P 02F 03P 04F 05P 06P 07P 08P | 8 |
| before_old_layout | 122-D_ir | 1:4 | BLOCKED | 01P 02F 03F 04F 05P 06P 07P 08P | 38 |
| before_old_layout | 157-C_ir | 1:1 | BLOCKED | 01P 02F 03F 04P 05P 06P 07P 08P | 2 |
| before_old_layout | 25207_ir | 1:2 | BLOCKED | 01P 02F 03P 04F 05P 06P 07P 08P | 17 |
| before_old_layout | 4071-C_ir | 1:1 | BLOCKED | 01P 02F 03F 04F 05P 06P 07P 08P | 14 |
| after_dq_layout | 115C_ir | 2:1 | BLOCKED | 01P 02F 03P 04F 05P 06P 07P 08P | 8 |
| after_dq_layout | 117-C_ir | 1:1 | BLOCKED | 01P 02F 03P 04F 05P 06P 07P 08P | 10 |
| after_dq_layout | 122-D_ir | 1:4 | BLOCKED | 01P 02F 03F 04F 05P 06P 07P 08P | 14 |
| after_dq_layout | 157-C_ir | 1:1 | PRODUCTION_READY | 01P 02P 03P 04P 05P 06P 07P 08P | 0 |
| after_dq_layout | 25207_ir | 1:2 | BLOCKED | 01P 02F 03F 04F 05P 06P 07P 08P | 14 |
| after_dq_layout | 4071-C_ir | 1:1 | BLOCKED | 01P 02F 03P 04F 05P 06P 07P 08P | 10 |

## Closure run (spec 2026-12-10-dq-lane-solver-and-coverage-design.md), final live arm `after_closure_2026-12-10_final`

Same 6 parts, SOLIDWORKS 2025 SP5 (visible instance, `SOLIDFLOW_SW_PID`), all closure changes on. Gates are the CURRENT ones (DQ01 now reads the isometric raster pixels).

| Arm | Part | Scale | Status | Gates (01..08) | P0 defects |
|---|---|---|---|---|---|
| after_closure_2026-12-10_final | 115C_ir | 2:1 | PRODUCTION_READY | 01P 02P 03P 04P 05P 06P 07P 08P | 0 |
| after_closure_2026-12-10_final | 117-C_ir | 1:1 | BLOCKED | 01P 02F 03P 04P 05P 06P 07P 08P | 2 |
| after_closure_2026-12-10_final | 122-D_ir | 1:4 | BLOCKED | 01P 02F 03F 04P 05P 06P 07P 08P | 20 |
| after_closure_2026-12-10_final | 157-C_ir | 1:1 | PRODUCTION_READY | 01P 02P 03P 04P 05P 06P 07P 08P | 0 |
| after_closure_2026-12-10_final | 25207_ir | 1:2 | BLOCKED | 01P 02F 03P 04F 05P 06P 07P 08P | 30 |
| after_closure_2026-12-10_final | 4071-C_ir | 1:1 | BLOCKED | 01P 02F 03P 04F 05P 06P 07P 08P | 7 |

Gate pass counts over the 6 parts: first V3 pass (`after_dq_layout`, old DQ01) DQ01 6, DQ02 1, DQ03 4, DQ04 1, all-8 1; closure run: see the table above.
Note: the earlier arms' stored reports predate the raster-integrity check (they passed corrupt isometrics produced by a hidden SOLIDWORKS instance); do not compare their DQ01 column with this one.
