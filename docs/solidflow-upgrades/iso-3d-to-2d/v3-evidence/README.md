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
