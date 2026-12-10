# Master prompt — paste into Claude Code

Execute `Development_Plans/01_ISO_3D_to_2D` as the lead SolidFlow CAD drawing automation engineer. Read every Markdown file, audit the existing 3D→2D workflow and establish baseline drawings and tests. Research verified ISO drawing requirements and installed SolidWorks drawing APIs. Implement model inspection, DrawingIR, projection and view planning, hidden lines, native dimension coverage, leaders, exact machining notes, section/detail views, shaded isometric, professional sheet layout and collision avoidance. Support template selection, optional reference PDF auto-discovery by verified lineage, reference fidelity comparison and independent ISO rule checks. Preserve 2D→3D and all existing working features. Integrate the UI, correction review and SLDDRW/PDF export. Run each phase, compare baseline and holdouts, reopen native drawings, inspect PDFs, capture screenshots and document metrics, blockers and rollback. Do not invent manufacturing tolerances or claim ISO compliance without verified evidence. Complete actual implementation and all applicable release gates, not merely planning.

Follow root repository instructions; record HEAD, actual module mapping, research log and execution ledger; use bounded costs, feature flags and non-destructive changes. Do not automatically push. Mark inaccessible research or live CAD checks BLOCKED, not passed.

## Resume prompt
Read ledger and git diff. Verify the last completed phase from logs and current tests, then continue the earliest incomplete non-blocked task. Do not repeat completed expensive model/CAD runs unless inputs or code changed. Preserve all prior evidence.

## Independent audit prompt
Act as a reviewer who did not author the changes. Review actual diff against all package requirements. Reproduce regression tests, inspect UI and CAD artifacts where available, challenge assumptions and report severity-ranked defects with file/line references and evidence. Fix critical defects in small patches and rerun affected checks. Record blocked checks as blocked, not successful.

