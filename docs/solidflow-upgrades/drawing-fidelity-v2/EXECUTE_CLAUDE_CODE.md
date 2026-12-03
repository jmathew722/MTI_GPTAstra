# Master Claude Code execution prompt

Copy the following prompt into Claude Code from the SolidFlow repository root after placing this package in a non-conflicting documentation folder.

---

You are the lead SolidFlow CAD automation engineer. IMPLEMENT the complete engineering drawing fidelity upgrade specified in the accompanying numbered Markdown files and CLAUDE.md, using the two supplied reference screenshots. This is an execution task, not a request for another plan.

First inspect the actual repository, existing CLAUDE.md, git status, 3D-to-2D entry points, PDF cross-reference resolver, SolidWorks COM/VBA adapters, drawing templates, annotations, scoring, UI, tests and artifact paths. Locate the original A001151E PDF and matching SLDPRT/configuration. Record baseline and actual integration points. Respect existing changes and conventions. Use existing modules when possible.

Then implement versioned drawing requirements and feature correspondence, native projected hidden geometry in the lower view, full dimension completeness (including small-hole horizontal pitch and edge offsets where required), exact source machining notes, correctly attached drilling/counterbore/thread/grinding leaders, verified external fillet radius, horizontal custom dimension text positions, and deterministic page layout with adequate spacing. Preserve source scale/projection in exact mode; optimized mode may choose a supported common scale. Never invent source values or create fake hidden edges. Confirm API signatures against installed SolidWorks version and existing code.

Integrate QA, bounded targeted corrections, scoring evidence, UI setup controls, real progress/time/cost, results and export actions into the existing pipeline. Preserve current SolidFlow design and all unrelated functionality. Implement tests and run them. Execute real Windows SolidWorks generation for A001151E and additional fixtures, export PDF/SLDDRW, reopen and validate, compare original vs generated output and capture actual screenshots. If native runtime or original inputs are unavailable, complete available implementation/tests and document precise blockers instead of simulating a successful run.

Do not ask for routine design decisions: use documented defaults, record decisions and surface genuine manufacturing ambiguity. Never silently overwrite source files or user edits. No invented measurement, no detached manufacturing note, no dummy annotation, no claiming test pass without logs. Continue through all phases in 09_TESTING_AND_DELIVERY.md. Finish with actual modified file paths, test commands/results, before/after QA evidence, output locations, unresolved issues and whether the real run is VERIFIED, NEEDS_REVIEW, FAILED or BLOCKED. Provide the command to launch the updated existing UI and exact reproduction steps. Do not merely describe what should be implemented: make the changes and verify them to the extent supported by the runtime.

---
