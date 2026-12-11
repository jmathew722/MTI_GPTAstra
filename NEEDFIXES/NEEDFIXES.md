# NEEDFIXES: open items after the V3 drawing-quality work

Written 2026-12-10 on branch `Improvementsv13` (last commit `8668948`). Everything here is still open. Evidence for each item is in
`docs/solidflow-upgrades/iso-3d-to-2d/v3-evidence/after_closure_2026-12-10_final/` (per part: `drawing.pdf`, `sheet.png`, `drawing_quality.json`,
`drawing_quality_overlay.png`, `layout_report.json`, `dimension_coverage.json`). Background: `docs/solidflow-upgrades/iso-3d-to-2d/V3_FINAL_REPORT.md`,
`01_ISO_3D_to_2D_FINAL/01_ISO_3D_to_2D/EXECUTION_LEDGER.md`, and the design spec `docs/superpowers/specs/2026-12-10-dq-lane-solver-and-coverage-design.md`.

Status of the 6 live test parts (ANSI C, third angle, SOLIDWORKS 2025 SP5):

| Part | Status | Open gates |
|---|---|---|
| 115C_ir | PRODUCTION_READY | none |
| 157-C_ir | PRODUCTION_READY | none |
| 117-C_ir | BLOCKED | DQ02 (2 P0) |
| 122-D_ir | BLOCKED | DQ02 (about 18 P0), DQ03 (2 P0) |
| 4071-C_ir | BLOCKED | DQ02 (5 P0), DQ04 (H010 depth + counterbore) |
| 25207_ir | BLOCKED | DQ02, DQ04 (many; non-prismatic body) |

Priority: P1 = blocks production on common parts, P2 = blocks specific parts, P3 = hygiene / follow-up.

---

## P1-1 Dimension lane order (root cause of most remaining DQ02 failures)

- **Symptom:** "a line crosses the text X" on dimension texts such as `4.000`, `2.281`, `1.250` (4071-C, 122-D, 25207, 117-C).
- **Cause:** `reverse/dimension.py` allocates dimension-line offsets in creation order via `ViewCtx.lane(side)`. `overall()` runs first, so the overall dimension takes the
  innermost lane and the extension lines of the inner (smaller) dimensions then cross its text.
- **Fix to build:** a post-creation lane re-assignment pass before the repair loop: per view and side, sort the dimensions by span (small nearest, overall outermost) and set each
  dimension's text/line offset to lane k (`LANE_FIRST + k * LANE_STEP`). Needs `ViewCtx` (or the dimension record) to carry which view/side each dimension sits on
  (`_record` currently does not store the view; `_check` knows it).
- **Why the loop cannot fix it:** `refrun._layout_loop` only moves text positions; moving the text of an inner dimension does not move the other dimension's line.
- **Done when:** 4071-C and 117-C reach DQ02 pass without the repair loop making more than a few moves; add a pure-function test for the lane ordering.

## P1-2 Repair-loop prediction ignores the moved dimension's own line

- **Symptom:** the loop plateaus (122-D at about 16 collisions, 25207 at about 13); rounds keep "not improving".
- **Cause:** when a dimension text moves, SOLIDWORKS also moves that dimension's line. `refrun._layout_loop` predicts free positions against strokes of the sheet but cannot
  predict where the moved dimension's own line will fall.
- **Fix to consider:** after P1-1, evaluate candidates by trial for the worst offenders (move one annotation, export, measure only that region), or model the own-line segment
  (spans between its extension lines, at the new offset) and test it against other texts.

## P2-1 122-D: dense plate (34 x 16 in at 1:4, 16+ callouts)

- **Symptom:** DQ02 about 18 lines through text; DQ03 `1/4-20 UNC` and `0.500` cross the right border.
- **Ideas:** larger lane estimate on the right/top for callout-heavy parts (`planner.estimate_lanes` gives a flat 0.050 m right lane); group repeated callouts into one
  multi-hole callout; a second sheet for dimensions is NOT allowed (DQ01 requires the isometric on sheet 1, but extra detail sheets are legal and not implemented).
- **Check:** after P1-1, re-run before changing the layout again.

## P2-2 4071-C: counterbore on H010 without a section or callout evidence

- **Symptom:** `HOLE_DEPTH_MISSING H010:depth`, `DIM_MISSING H010:counterbore` (DQ04). Earlier arms also showed `SECTION_NO_ROOM` for B, C, F.
- **Candidates:** (a) a section still does not fit; the free-space search tries scales 1.0 to 0.25 only; (b) the plain-cut counterbore prints no depth token so
  `reverse/callout_depth.py` rightly refuses it; (c) planning by rows only: holes sharing a column could share one cut (`sections.plan_sections` only cuts rows, so two holes
  with equal u but different v need two sections where one column cut would do). Implement (c) first: choose rows or columns, whichever needs fewer sections.

## P2-3 117-C: section letter overlaps the "2X" callout

- **Symptom:** `TEXT_OVERLAP '2X' overlaps 'C' (55%)` plus a line through `2X`.
- **Cause:** a cut-line letter is placed at a fixed spot by SOLIDWORKS; the callout text is the movable one but the loop's search keeps landing near the letter's own leader.
  Treat section letters and arrows as fixed obstacles in `_layout_loop` (currently only exempted from stroke checks in `layout.detect`).

## P2-4 25207: non-prismatic body and off-axis cylinders

- **Symptom:** `body:extent_x/y` "no view shows this extent as straight edges or a circle", bosses with no in-plane view, `BODY:fillets_chamfers`, off-axis cylinders,
  H005/H006/H007 counterbore edges "not visible in the section", section cut-line letters coincide in two pairs.
- **Status:** unsupported geometry by design (kept as review items, never faked). Needs: a silhouette-based extent dimension (bounding box of the outline), a torus radius
  dimension, an auxiliary/oblique view for off-axis cylinders, and debugging why the cut edges are not found (`dimension._section_hole` / `_section_line_pair`).
- **Also:** section letters coincide (rows keyed by `center_m[1]` can land on one sheet position when holes share a sheet coordinate); dedupe sections whose cut lines coincide.

## P2-5 "Cut edges not visible in the section" (DQ04)

- Seen on 4071-C (H001/H002 counterbore, earlier arms), 25207 (H005 to H008), 117-C (H011 blind depth).
- Probable causes: the drill-point cone has no flat floor line (depth is to the cone start, not a straight edge); the section is shown at a reduced scale so edges are not
  read at the expected tolerance (`3e-5` in `_section_line_pair`); the cut row misses the hole axis. Needs a live probe of `ctx.edges` inside the section view.

## P3-1 Hung SOLIDWORKS automation instance (environment)

- PID 13700 is hung (COM calls time out). A process kill from the agent was denied. Until you close it by hand, anything that uses the default
  `GetActiveObject("SldWorks.Application")` stalls, including `tests/test_advanced_hole_and_series.py::test_the_hole_series_claim_is_rechecked_against_the_installed_type_library`
  (reported BLOCKED, not passed) and a single `pytest tests` process.
- Workaround in use: `SOLIDFLOW_SW_PID=19528` (the visible instance). After closing 13700, re-run that one test and the full suite in one process.

## P3-2 Hidden-instance hygiene (follow-up to the raster finding)

- A hidden SOLIDWORKS instance exports black or empty isometric rasters. The connector now makes a hidden attached instance visible, but nothing warns when two instances run.
  Consider logging the instance list and refusing to attach to a hung instance (timeout on `RevisionNumber`).
- `engine._export_final_pdf` retries 3 times; if the raster stays invalid the run reports `ISO_RASTER_INVALID` but does not try another instance.

## P3-3 Things not exercised in the live tests

- Reference-mode runs (reference PDF, replication) with the new gates; the DQ layout is deliberately not used there. No lineage/auto-discovery of reference PDFs was added.
- No holdout split (the six parts were also used while tuning thresholds). Keep a held-out set before claiming generality.
- No multi-sheet or ISO (A3, first-angle) template live build.
- DQ05 passed everywhere only because standard mode creates no machining notes; with a reference PDF it is untested here.
- The UI Drawing Quality card has `node --check` and a wiring test only: no browser screenshot or Playwright run.
- Per-file test runs were used because of P3-1; run the full suite once in a single process.

## P3-4 Gate and threshold hygiene

- DQ02 treats P1 items (`TEXT_ON_VIEW`, `TEXT_TOUCHING`, `TEXT_TOO_CLOSE`) as warnings; overlap area fraction `OVERLAP_P0_FRACTION = 0.35` and the raster thresholds
  (`RASTER_MAX_DARK`, `RASTER_MIN_COVER`, `RASTER_MAX_COVER`) were calibrated on six parts: recalibrate on more parts.
- The V3 package files (`DRAWING_QUALITY_CONTRACT.md`, `REFERENCE_DRAWING_REVIEW.md`, seven reference images) were never supplied; the gate list was derived from the prompt.
  If the originals exist, reconcile them against `01_ISO_3D_to_2D_FINAL/01_ISO_3D_to_2D/DRAWING_QUALITY_CONTRACT.md`.
- No ISO clause text was available; thresholds are house rules. Nothing may claim ISO compliance.

## P3-5 Repository housekeeping

- Local-only outputs from the live runs live in `outputs/dq_v3/` (A/B arms, logs, probes); only the final arm was copied into the docs evidence folder.
- Many tracked screenshots/JSON under `FINAL_UI/docs/verification`, `docs/test-reports`, `FINAL_OUTPUTs` are modified by earlier work and were intentionally not committed with this work.

---

## Suggested order

1. Close the hung instance (P3-1), run the full suite in one process.
2. P1-1 lane re-assignment, then re-run the 6 parts (`outputs/dq_v3/run_ab.sh`, set `MODE`, use `SOLIDFLOW_SW_PID`).
3. P2-2(c) column sections, P2-3 fixed letters, P2-5 probe of the section edges.
4. P1-2 and P2-1 only if 122-D still fails after 1 to 3.
5. P2-4 (25207) as a separate unsupported-geometry project.

---

# Subproject 02: Assembly and Weldments (2026-12-10)

Details: `docs/assembly/FINAL_REPORT.md`.

## A-1 Native weldment corners: remaining limits
- Done in v15.2: native miter for planar (z = 0) layouts, one profile per miter group (corner-treated structural-member group).
- Still open: cope / extend / trim-to-member natively (`InsertWeldmentTrimFeature2` not probed), non-planar layouts, mixed profiles in one miter group, material assignment in the corner path, end caps, gussets.

## A-2 Assembly drawings: remaining limits
- Done in v15.2: optional overview drawing (isometric + BOM, PDF) with read-back checks. Still open: dimensions, balloons, per-component part drawings (call `reverse.cli` per component), assembly drawing in the UI results view beyond the artifact rows.

## A-3 Native DOF
- `GetRemainingDOFs` is unreliable; DOF comes from the independent solver. Find a trustworthy native read (mate-level `GetConstrainedStatus` per component) before showing a native DOF number.

## A-4 Wider evidence
- Fixtures are generated primitives. Run real MTI assemblies (the audit folder holds only A09126, no drawing) and a held-out set before claiming generality.
- A single connected solver group above 10 instances is unmeasured (about O(mates^2)); independent groups scale linearly.
- Point references are unsupported natively; subassembly mates need `child` hints where two nested parts share a face or axis.

## A-5 Housekeeping
- Running the full Playwright suite rewrites tracked screenshots under `docs/test-reports/*evidence*`; restore them (`git checkout -- docs/test-reports`) before committing.
- The Assembly page reuses `wf-*` CSS classes; selectors in specs must be scoped to `#page-weldments` / `#page-assembly`. Consider distinct class names.
- Playwright `33-v6-workspace-collapsibles` tests 102 / 104 / 107 fail against the temp-data test server (material summary reads "No material specified"). Confirmed pre-existing: they fail identically on baseline commit 8668948 (materials data in the test data dir).

