# Ui And Migration

## Scope and implementation requirements

Replace standalone Weldments navigation with Assembly tab and accessible mode dropdown: Assembly Design, Weldments. Preserve legacy route via redirect and mode query parameter; migrate saved route preferences without changing historical run mode. Assembly setup: add components/folder, configuration, quantities, grounding, mates, optional drawing, runtime estimate. Workspace: component tree, interactive preview, mate table, DOF badge/status, interference results, BOM and corrections. Weldments setup: profile catalog, path/segment editor, orientation, corner/trim options, cut list preview. Shared run bar, results, artifacts and corrections. Make mode switch preserve independent drafts and confirm if switching during active editing would discard inputs; do not cancel active runs on navigation. Render missing profile and mate conflict clearly. Add read-only historical run views, accessible dropdown and keyboard navigation; test mobile/narrow layout and direct links.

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
