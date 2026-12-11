# Research

## Scope and implementation requirements

Audit current weldment branch and main branch; locate structural member IR, compiler handlers, CadQuery references, cut-list and scoring tests. Historical filenames are hints only: weldment_members.py, member_score.py, cq_runtime, cut_list.py, weldment_demo.py, mti_survey.py. Use git log, diff, merge-base and path history; do not blindly merge old branch across reorganized code. Produce transplant map and conflict analysis. Research SolidWorks assembly/component insertion, configuration selection, mates, interference detection, BOM, weldment structural members, profile libraries, trim/extend and cut-list APIs for installed version. Review applicable ISO 2553 weld symbols and ISO 4063 process designations only if in scope; verify edition and access. Separate welded multi-body part from assembly containing welded subassembly. Identify supported versus unsupported operations with live probes.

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
