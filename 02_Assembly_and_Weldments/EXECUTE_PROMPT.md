# Master prompt — paste into Claude Code

Execute `Development_Plans/02_Assembly_and_Weldments`. Read every Markdown file and audit the current repository and existing weldment branches. Research installed SolidWorks assembly/weldment APIs. Create an expandable Assembly tab with Assembly Design and Weldments workspaces. Implement component imports, positioning, mates, degrees-of-freedom analysis, subassemblies, interference checks, BOMs, native SLDASM export, structural profiles, trim/extend and cut lists. Migrate existing weldment functionality selectively without overwriting newer code. Reuse existing part compiler and shared job contracts; integrate the corrected Subproject 01 drawing export only where supported and validated, without making assembly generation depend on it. Preserve both existing 2D→3D and 3D→2D flows. Run all phases, live CAD tests where available, regression tests, screenshots and release gates. Record actual evidence, blockers and rollback; implement real functionality, not placeholders.

Follow root repository instructions; record HEAD, actual module mapping, research log and execution ledger; use bounded costs, feature flags and non-destructive changes. Do not automatically push. Mark inaccessible research or live CAD checks BLOCKED, not passed.

## Resume prompt
Read ledger and git diff. Verify the last completed phase from logs and current tests, then continue the earliest incomplete non-blocked task. Do not repeat completed expensive model/CAD runs unless inputs or code changed. Preserve all prior evidence.

## Independent audit prompt
Act as a reviewer who did not author the changes. Review actual diff against all package requirements. Reproduce regression tests, inspect UI and CAD artifacts where available, challenge assumptions and report severity-ranked defects with file/line references and evidence. Fix critical defects in small patches and rerun affected checks. Record blocked checks as blocked, not successful.

