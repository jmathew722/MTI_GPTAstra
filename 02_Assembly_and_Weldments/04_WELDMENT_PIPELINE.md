# Weldment Pipeline

## Scope and implementation requirements

Transplant existing weldment code with adapter contracts and regression tests, not obsolete folder structure. Support path sketches from inputs or explicit coordinates, section/profile catalog (size, standard, material, file hash, orientation), structural member group ordering, corner treatments and deterministic trim/extend. Validate path continuity, duplicate segments, zero lengths, self intersections and profile availability. Compute cut list from final solids using verified properties: profile, quantity, finished length, end angles, material, grouping and mass. Distinguish centerline from finished cut lengths; report trim convention. Add gussets/end caps only if supported by live API probe; optional weld beads/symbols must not imply strength certification. Compare final member solids and joints against independent reference or measured expected geometry. Store member scoring separate from assembly mate scoring. Integrate output as standalone welded SLDPRT or component inside assembly; preserve existing weldment run IDs and artifacts via compatibility adapter.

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
