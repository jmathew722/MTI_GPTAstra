# Assembly Pipeline

## Scope and implementation requirements

Accept existing SLDPRT/SLDASM artifacts, approved STEP imports where supported, and part references from prior SolidFlow runs. Optional assembly drawing interpretation: parse item balloons, BOM, exploded views, assembly dimensions and mating cues; require review for unspecified constraints. Secure file resolution with allowlisted roots and archive traversal prevention; copy dependencies into run workspace while retaining mapping. Build graph topologically; insert component instances, select configuration, apply grounded transforms, then mates in deterministic order. Verify each solver result, track remaining DOF and suppressions. Resolve ambiguous face/axis matches via review. Support subassembly reuse and repeated components without duplicating source part files. Detect interference with intended-contact/press-fit exceptions documented separately; verify mass and placement where known. Export SLDASM and dependency bundle, BOM CSV/JSON, assembly preview and report. Never claim assembly is fully constrained unless measured. Optional exploded view and assembly drawing are later phase after core reliability.

## Phase execution checklist
- [ ] Inspect relevant current code, tests and fixtures; document actual paths.
- [ ] Record research evidence and design decisions, alternatives and tradeoffs.
- [ ] Specify contracts, failure modes, migration and acceptance tests before implementation.
- [ ] Implement the smallest complete vertical slice, then expand supported cases.
- [ ] Add unit, integration and negative tests for this phase; run applicable regressions.
- [ ] Record commands, exit codes, artifact paths, actual metrics and unresolved blockers in ledger.
- [ ] Review diff for compatibility, security, accessibility and silent failures.

## Phase handoff
Provide actual module paths, changed schemas, test evidence, known limitations, and remaining work. Advance only when the relevant gate is met or explicitly marked blocked; do not treat blocked integration as passed.

## Optional drawing integration
Use validated 3D→2D drawing adapter for supported outputs; do not make native CAD generation depend on drawing availability. Preserve model lineage and inferred-dimension provenance; unsupported assembly drawing or unapproved concept stays draft/blocked. Add integration and non-regression tests.
