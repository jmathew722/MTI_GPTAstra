# SolidFlow drawing fidelity upgrade

## Objective
Upgrade the existing 3D-to-2D pipeline and its source-PDF cross-reference workflow. Deliver native, editable SolidWorks drawings and PDF exports with manufacturing-complete annotations, selective hidden geometry, horizontal text and optimized sheet layout. Do not rebuild the application or regress 2D-to-3D, batch execution, scoring, exports, or existing UI.

## Execution order
1. Read `CLAUDE.md` and all numbered files in order.
2. Run `EXECUTE_CLAUDE_CODE.md` from the actual repository root.
3. Inspect the existing repo and record actual integration points before editing. Proposed module names are conceptual, not asserted existing paths.
4. Use the supplied screenshots as visual regression evidence; locate original A001151E PDF and matching part in repository or configured input directories.
5. Implement, test, run the real SolidWorks pipeline, inspect exported PDF and native drawing, then record results.

## Package map
- 01: comparison and acceptance requirements
- 02: architecture and contracts
- 03: reference extraction and CAD matching
- 04: views and hidden lines
- 05: dimensions and machining annotations
- 06: sheet layout optimization
- 07: quality scoring and correction
- 08: UI and pipeline integration
- 09: testing and delivery
- CLAUDE.md: project execution rules
- EXECUTE_CLAUDE_CODE.md: copyable master execution prompt

The package is an implementation specification, not executed code. Screenshots do not establish exact tolerances, radius, thread specifications or source scale. Original PDF, matching CAD model, actual repository and Windows SolidWorks runtime are required for end-to-end verification.
