# DQ02 / DQ03 / DQ04 closure: lane planning, ring-search repair, full section coverage, boss / bolt-circle / corner-round dimensions

Status: design 2026-12-10 (branch `Improvementsv13`), implemented in the same change. Follows `01_ISO_3D_to_2D_FINAL/01_ISO_3D_to_2D/DRAWING_QUALITY_CONTRACT.md`
and the V3 report `docs/solidflow-upgrades/iso-3d-to-2d/V3_FINAL_REPORT.md`.

## 1. Measured failure classes (6 live parts, 2026-12-10, `v3-evidence/after_dq_layout`)

| Gate | Class | Count (P0) | Root cause (traced to code) |
|---|---|---|---|
| DQ02 | line through text | 25 | `refrun.layout_loop` tries only 4 axis-aligned moves per distance step (`layout.propose_offsets`) over <= 56 mm and gives up when none is free; dense lanes have no free spot on those axes. It also stops after 2 stagnant rounds of at most 3. |
| DQ03 | text outside border / section label off sheet | 3 | The planner reserves a fixed 30 mm lane band on every side regardless of how many dimension tiers the part needs (122-D stacks 6 left-hand dimensions); `section_views` reserved no room for the view label. |
| DQ04 | blind depth / counterbore without a section | 8 | `sections.plan_sections` keeps only the single best row per (axis, entry) group and at most 3 sections, so holes on other rows get "no section view is generated". |
| DQ04 | "boss" not dimensioned | 8 | `residual_review` lists every convex cylinder as a boss. In 115C all four are the **corner rounds** (quarter cylinders, R0.250), already dimensioned by the supplemental radius; a real boss/shaft has no automatic diameter/length dimension. |
| DQ04 | bolt circle without an opposite pair | 2 | `_locate_circular` needs an opposite hole pair; odd counts (5 holes) have none, although the pattern centre (the outer circle) is visible. |
| DQ04 | cut edges not visible in the section | 2 | Section scaled down / dimension target edges not found; recorded `review_required`. |
| DQ04 | body extent of a non-prismatic outline, off-axis cylinders | 3 | Genuinely unsupported geometry (25207). Stays a review item; never faked. |

## 2. Design

### 2.1 Lane planning (DQ03, and the cause of most DQ02)
`planner.estimate_lanes(inventory)` -> `{left, bottom, top, right}` in metres: `LANE_BASE + tiers * LANE_TIER` per side, where the tier count is derived from the
same inventory the dimensioner uses (distinct hole rows / columns that need a location dimension + 1 overall + 1 for a pattern pitch), capped at `LANE_MAX`. The DQ layout
(`_layout_dq`) takes the per-side lanes (default = old 30 mm) so the orthographic group is placed with room for exactly the dimensions it will carry; the scale ladder then
steps down when the lanes do not fit (readability over scale).

### 2.2 Ring-search repair (DQ02)
`reverse/lane_solver.py` (pure, no SOLIDWORKS): `candidate_offsets(box, horizontal, step, radius)` returns every (dx, dy) on a grid within `radius`, ordered by a cost
that prefers staying in the annotation's own lane, then short moves, then the other axis. `find_position(...)` returns the first candidate for which
`layout.free_at` holds (no text, stroke, keep-out, other-view or border collision). `refrun.layout_loop` uses it in place of the 4-axis candidates, and in DQ mode runs up to
`DQ_ITERATIONS` (6) rounds with `stagnant` limit 3. Acceptance is unchanged and measured: a round is kept only when the measured score improves and the inventory is intact
(`restore_snapshot` otherwise). The detector and the gate share one definition (a drawn line through a text core).

### 2.3 Full section coverage (DQ04: depth, counterbore)
`sections.plan_sections(holes, max_sections=6)`: per (axis, entry) group, repeatedly take the row with the most **uncovered** holes until every hole that needs a section
is covered or the cap is reached; labels A-F. Placement keeps the existing alignment-aware slide (`section_views._slide_along_alignment`, label band reserved) and shrinks the
scale before giving up (`SECTION_NO_ROOM` stays an honest review item).

### 2.4 Bosses, bolt circles, corner rounds (DQ04)
* **Classify** every convex cylinder by its face box: a full cylinder spans 2r on both perpendicular axes (boss / shaft); a quarter or half cylinder is a **round**.
  Rounds are ledger items `ROUND:<face>` satisfied by the exterior radius dimension when its read-back value equals the face radius (engine links them after the fillet
  dimension exists); otherwise `review_required`.
* **Boss / shaft**: in a view where the boss axis lies in the plane, two straight silhouette edges at +/-r and two end edges give a native diameter dimension and an
  axial-length dimension, each read back against the inventory (`_section_line_pair` is reused with the boss' axial range). Failure = `review_required` with the reason.
* **Odd bolt circle**: no opposite pair -> dimension the pattern centre (the visible outer circle) to one hole circle: a radius of pcd/2, read back against pcd/2 and labelled
  "bolt circle radius"; if no outer circle is visible it stays a review item.
* Tolerances, finish, thread specification, datums and GD&T remain review items and are **not** counted as dimension defects (they are never invented).

### 2.5 Verification (each change has a measured exit criterion)
Unit tests for every pure function (lane estimate, ring search, section planning, round classification); gate tests unchanged; live: rebuild the 6 parts in SOLIDWORKS 2025 and
compare gates, P0 count and the PDF; the report lists what still fails. Rollback flags: `SOLIDFLOW_DQ_SOLVER=0` (old repair candidates and iterations),
`SOLIDFLOW_DQ_LAYOUT=0`, `SOLIDFLOW_DQ_GATES=0`.

## 3. Non-goals / stays a review item
Non-principal-axis cylinders, non-prismatic outlines (25207), GD&T, tolerances. No placeholder dimension, no invented value.

## 4. Findings during implementation (live SOLIDWORKS 2025 SP5, 2026-12-10) and the design changes they forced

1. **Shaded isometric raster integrity (DQ01).** Calibrated on live exports: a healthy shaded view is an image + soft mask with 0 % black among visible pixels and 27-47 % mask
   coverage; corrupt exports are solid black (0.84-1.0 black) or empty (mask 0.0-0.03). The first DQ01 only counted image presence and **passed corrupt isometrics**
   (two "production ready" parts had a black isometric). `drawing_quality.raster_health` now reads the pixels; DQ01 fails with `ISO_RASTER_INVALID`.
2. **Hidden SOLIDWORKS instance.** The black rasters were environmental: the connector had attached to a HIDDEN instance (`Visible=False`), which cannot rasterise shaded
   views; the identical old code path reproduced it, and the same code on the visible instance produced valid rasters (0.0 black, 0.24-0.47 coverage on all 6 parts).
   The connector now makes a hidden attached instance visible and supports `SOLIDFLOW_SW_PID` (registered as `SolidWorks_PID_<pid>` in the running object table) to choose an
   instance explicitly. A hung automation instance is never killed by this code.
3. **Loop exports stay raster-free.** The repair loop exports the sheet many times only to measure text and strokes. `refrun.layout_loop` switches the isometric to hidden-lines
   (no raster) for those measurements and restores Shaded With Edges afterwards; the final PDF goes through `engine._export_final_pdf`, which checks the raster and retries (<= 3).
4. **Real view axes.** `planner.VIEWS` names the axes of a standard view, but the view projected beside a *Top base is the *Right view TURNED. Section cut lines were drawn
   along the wrong direction (two sections got one coincident cut line, their letters overlapped 100 %). `ViewCtx.real_axes()` reads the axes from the view's own
   model-to-view transform; sections, overall dimensions and boss dimensions use it.
5. **Section placement.** Beside-parent spots use the estimated lane width + 30 mm; the unaligned free-space fallback (`IView.RemoveAlignment`, documented) keeps a 30 mm
   clear band between views (an earlier 60 mm band could not place any section on a busy sheet); the label band is reserved; the last resort slides along the alignment.
6. **Repair loop memory.** The measurement oracle rejects a round that does not improve; those offsets enter a tabu list so the next round tries different positions
   (previously the identical move was proposed again and the loop stagnated).
7. **Callout evidence for blind depth.** A Hole Wizard callout prints its depth; the exported PDF text is the evidence (diameter token + depth token side by side, both equal to
   the MODEL's numbers). A plain cut hole prints no depth and stays open.
