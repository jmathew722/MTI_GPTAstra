# Domain Model

## Scope and implementation requirements

Define AssemblyIR: id, revision, root frame, component definitions (source artifact/hash, config, units, material), instances (unique instance ID, transform, fixed flag), nested assemblies, reference geometry, mates, BOM policy and provenance. MateIR: type, endpoints, frame/reference IDs, alignment, offset/angle, limits, priority and evidence. Support fixed, coincident, concentric, parallel, perpendicular, distance, angle first; defer advanced/gear/flexible mates unless verified. Validate missing components, cyclic nesting, invalid transforms, duplicate IDs and disconnected constraints. Normalize transforms and ensure proper rotations. Analyze degrees of freedom with constraint Jacobian or supported CAD solver; detect redundant/conflicting mates; allow intended motion with explicit DOF policy. Do not force-fix all components to hide solver defects. WeldmentIR: profile registry ID, path segments, groups, orientation, offsets, corner treatment, trim order, material and cut list metadata; optional weld annotation separate from actual weld bead modeling. Explicitly represent profile availability and units.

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
