# Weldments: architecture decisions

1. **Separate run type, shared infrastructure.** Weldment runs live in `<store>/weldments/<run-id>/rev-NNN/`, with their own manifest,
   state, events and routes (`/api/weldments/*`). They share only generic services: the extractor/planner, token tracker + budget guard,
   the SolidWorks COM helpers and the CadQuery runtime. The part-run history and `FINAL_OUTPUTs/<part>` are never read or written.
   Flag `MCAGENT_WELDMENTS=0` removes every weldment route.
2. **The Weldment IR is canonical; the Feature IR is a compile target.** `pipeline/weldments/schema.py` carries members, instances,
   joints, weld symbols, unknowns and provenance; `to_plan.py` turns it into a `structural` `BuildPlan` for the existing SolidWorks compiler
   and CadQuery reference. One bridge, no parallel compiler.
3. **Native mode.** v1 builds a native multibody **SLDPRT** (Weldment feature + one Structural Member per layout line, MTI's style: square-cut
   ends, butt joints from the layout). `native_mode: "assembly"` is accepted and recorded but not generated: an SLDASM of separately
   fabricated components needs a component/mate builder that does not exist yet. It reports a warning rather than pretending.
4. **Success needs gates, not a return code.** `scoring.build_checks` produces evidence checks; `final_state` maps them to
   `completed` / `completed_with_warnings` / `failed`. Critical failures (extraction count, member length, native reopen, body count,
   STL identity, cut-list quantity, overall box when the drawing states one) stop publication. An unknown is never a pass; a critical unknown
   makes the total provisional (`score` null).
5. **The final STL is exported from the REOPENED saved document.** The worker saves, closes, reopens the SLDPRT from disk, interrogates it
   (bodies, volume, box, rebuild issues, cut list), exports the STL from that document, hashes the native file before and after, parses the
   STL independently and infers its unit against the native box (STL is unitless). An artifact is `final` only when its recorded
   `native_sha256` equals the saved file's hash.
6. **Mock worker is honest.** It writes preview meshes labelled mock, no SLDPRT, native checks stay `unknown`, the total is always provisional,
   `model.stl` returns 404 with a reason (`?preview=1` serves the unverified preview, header `X-Stl-Final: false`).
7. **Corrections are patches creating revisions.** Optimistic concurrency (409 on a stale base), `old` must match, result schema-validated
   before anything is written, old revision byte-identical. Weld-only patches reuse the geometry by hash and re-run verify/publish; any
   geometry patch rebuilds fully. Checks are recomputed, so a correction cannot turn a failing check into a pass.
8. **Nothing invented.** Missing profile, endpoints, units -> `needs_input` (the run pauses, builds nothing). Weld size missing -> the
   joint check is `unknown`, no size is assumed. Contact is reported as contact, never as a weld. A weld the drawing requires modeled
   (cosmetic/bead) fails honestly: this build records welds but does not model them (and cosmetic welds would not be in the STL).
9. **SolidWorks is serialized** by an in-process lock plus a lease file (pid + time, stale after 30 min); a second run queues
   (`worker.queue`). A run never launches SolidWorks itself and never closes a document it did not open.
10. **Branch divergences kept out:** GPT-6.2 pin, branch `materials.py`, bench/demo changes, staged route in `run_part` (see MIGRATION_MATRIX.md).
11. **Profiles.** Only sections with a reference cross-section in `pipeline/ir/sections.py` (square 2/3/4 in, rectangular 3x2/4x2/4x3, 0.25 wall,
    ANSI inch) can be built and verified. Anything else pauses for input. Angle, channel, I-beam, pipe and custom sections need their cross-sections
    measured in SolidWorks first (that table's own rule).
