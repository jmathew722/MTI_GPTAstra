# Assembly workspace and weldments migration

SolidFlow implementation package. Start with CLAUDE.md, then paste EXECUTE_PROMPT.md into Claude Code from the repository root. Keep this folder under a planning directory, not over an existing root CLAUDE.md.

## Execution order
1. 01_RESEARCH.md — Research
2. 02_DOMAIN_MODEL.md — Domain Model
3. 03_ASSEMBLY_PIPELINE.md — Assembly Pipeline
4. 04_WELDMENT_PIPELINE.md — Weldment Pipeline
5. 05_UI_AND_MIGRATION.md — Ui And Migration
6. 06_VALIDATION.md — Validation

Use SHARED_CONTRACT.md throughout; update EXECUTION_LEDGER.md and RESEARCH_LOG.md. Run RELEASE_GATE.md before enabling feature flags. Each phase is independently resumable. The recommended order is corrected ISO 3D→2D drawing generation, Assembly, then Creative. Assembly and Creative reuse the existing 2D→3D PartIR/compiler independently; optional downstream drawing export uses Subproject 01 only after validation. Research can proceed in parallel; coordinate shared contracts.
