# Validation

## Scope and implementation requirements

Fixtures: two-part concentric pin, offset bracket, bolted plate with repeated hardware, nested assembly, movable hinge, conflicting mates, missing config, interference, intended contact; weldment straight tube, 45° miter frame, T-junction, multi-group frame, missing profile and mixed units. Test transform round-trip, BOM quantity aggregation, config resolution, cycle detection, mate conflict/DOF, profile orientation, trim sequence, cut lengths and restart/recovery. Live compare against reference assembly/weldment and independent dimensional checks. Proposed gates: 100% dependency resolution and expected BOM quantities on supported fixtures, 100% seeded mate conflicts flagged, no unintended collisions on accepted fixtures, cut length within agreed drawing-specific tolerance, no loss of existing weldment fixture results. Report real denominators and unsupported cases. Test route migration, legacy runs, file bundles opened on clean workspace, cancellation, partial outputs and rollback. Do not release if weldment regression or incorrect mate solver status remains.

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
