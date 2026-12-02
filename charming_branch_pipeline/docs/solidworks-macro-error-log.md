# SolidWorks Macro Error Log

A living log of every error hit while running pipeline-generated VBA macros in
SolidWorks, the root cause, the fix, and the **generator rule** adopted so the
same class of error never ships again. Add a new entry every time a macro
fails on a real machine.

How to use: when a macro errors, record it here FIRST, then fix
`pipeline/macro_generator.py` (never just the one generated file), add a
regression test in `tests/test_macro_generator.py`, and regenerate the package
with `python main.py --from-json <part>_extraction.json --output ./output`.

---

## E001 — "No default part template configured in SolidWorks"

- **Date:** 2026-06-12 · **Part:** 135-A · **Macro:** `00_setup.vba`
- **Symptom:** Macro stops immediately; no part is created.
- **Root cause:** `swApp.GetUserPreferenceStringValue(swDefaultTemplatePart)`
  returns "" on machines where Tools > Options > Default Templates was never
  set (fresh installs, school VDI images).
- **Fix:** `FindPartTemplate()` helper — search the configured Document
  Templates folders, then standard `C:\ProgramData\SOLIDWORKS\SOLIDWORKS
  20xx\templates` locations, for `Part.prtdot` (or any `.prtdot`).
- **Generator rule:** never trust a user preference to be set; always have a
  filesystem-discovery fallback.
- **Test:** `test_setup_discovers_template_when_default_unset`

## E002 — "Could not select Front Plane"

- **Date:** 2026-06-12 · **Part:** 135-A · **Macro:** `01_F001` (and all feature macros)
- **Symptom:** `SelectByID2("Front Plane", "PLANE", ...)` returns False.
- **Root cause:** Plane names are template- and language-dependent ("Front",
  "Plane1", localized names). Selecting by hard-coded name is brittle.
- **Fix:** `SelectRefPlane(name, index)` helper — tries name variants, then
  falls back to the index-th `RefPlane` in the feature tree (Front=1, Top=2,
  Right=3 in every standard template).
- **Generator rule:** never select reference geometry by a single hard-coded
  name; always provide a position-in-tree fallback.
- **Test:** `test_feature_macros_select_planes_robustly`

## E003 — Holes placed outside the material (caught in review, not at runtime)

- **Date:** 2026-06-12 · **Part:** 135-A · **Macro:** `01_F001` + `02_F002`
- **Symptom:** Plate sketched as a CENTERED rectangle at the origin
  (x: -1.5..+1.5) while hole positions from the drawing are edge-referenced
  (x = 0.5, 2.5) — one hole entirely outside the material.
- **Root cause:** Two coordinate frames mixed: drawings dimension feature
  positions from part edges; the generator modeled the base plate centered on
  the origin.
- **Fix:** DRAWING FRAME convention — base plate lower-left corner at the
  origin (`CreateCornerRectangle`), so edge-referenced positions are sketch
  coordinates directly. Unplaced holes center on the plate envelope, not the
  origin.
- **Generator rule:** one coordinate frame for everything: part corner at the
  origin, all positions edge-referenced, exactly like the drawing.
- **Test:** `test_base_plate_uses_drawing_frame_corner_rectangle`,
  `test_pattern_emits_qty_circles`

## E004 — Runtime error on `swModel.GetModelBoundingBox()`

- **Date:** 2026-06-12 · **Part:** 135-A · **Macro:** `01_F001` (VerifySolidBody), `ZZ_final_verify`
- **Symptom:** VBA runtime error 438 (object doesn't support this method)
  right after the extrude succeeded.
- **Root cause:** `GetModelBoundingBox` does not exist on `IModelDoc2` — it
  was an invented API. The Python COM path had the same bug, silently masked
  by try/except.
- **Fix:** read the box from the solid body itself: `IBody2::GetBodyBox`
  (documented, stable). Fixed in `VerifySolidBody`, `ZZ_final_verify`, and
  `pipeline/model_validator.py`.
- **Generator rule:** every API call in generated VBA must be verified against
  documentation or a recorded macro — "sounds right" methods are banned. A
  regression test fails the build if `GetModelBoundingBox` reappears.
- **Test:** `test_no_nonexistent_bounding_box_api`

## E005 — "Feature creation returned Nothing - check the sketch" (FeatureCut4)

- **Date:** 2026-06-12 · **Part:** 135-A · **Macro:** `02_F002`
- **Symptom:** `FeatureCut4` returns `Nothing`; both hole circles sketched fine.
- **Root causes (any of):**
  1. Through-All cut aimed away from the material — body extruded to the other
     side of the sketch plane, so the cut traverses empty space and SolidWorks
     refuses the feature.
  2. Relying on the *implicit* selection of the just-closed sketch for the
     feature call instead of selecting it explicitly.
  3. Mixed old/new macro state: part built with the old centered-plate `01`
     plus the new corner-frame `02` puts a circle fully outside the material
     (see E003). Always rebuild from `00` with one consistent macro set.
- **Fix:**
  - Capture the sketch name before closing; explicitly
    `SelectByID2(sketchName, "SKETCH", ...)` before every feature call.
  - Thru cuts use `swEndCondThroughAllBoth` (reaches material on either side).
  - If a cut still returns Nothing, reselect the sketch and retry once with
    the direction flipped.
- **Generator rule:** cuts must be direction-proof and selection-explicit;
  never depend on which side of the sketch plane the body happens to be.
- **Test:** `test_cuts_are_direction_proof`

## E006 — "Could not select the profile sketch" (01 and 02)

- **Date:** 2026-06-12 · **Part:** 135-A · **Macro:** `01_F001`, `02_F002`
- **Symptom:** After closing the sketch, `SelectByID2(sketchName, "SKETCH", ...)`
  returns False — the E005 fix's name-based reselection was itself unreliable
  (`ISketch` name lookup is not a dependable way to re-find a closed sketch).
- **Root cause:** Fighting the API instead of following it. SolidWorks' own
  macro recorder NEVER closes and reselects a sketch — it calls the feature
  method while the sketch is still ACTIVE, and the feature call consumes it.
- **Fix:** Adopt the recorded-macro pattern: draw, `ClearSelection2`, call
  `FeatureExtrusion3`/`FeatureCut4` directly on the active sketch. No closing
  `InsertSketch`, no name lookup anywhere. The cut-retry fallback re-finds the
  sketch by feature-tree type (`GetTypeName2 = "ProfileFeature"`), by object,
  never by name.
- **Generator rule:** generated VBA mirrors what the macro recorder emits —
  when a workaround needs a name lookup, that's the wrong workaround.
- **Test:** `test_features_consume_active_sketch`, `test_cuts_are_direction_proof`

## E007 — F003 pattern demanded manual work it didn't need

- **Date:** 2026-06-12 · **Part:** 135-A · **Macro:** `03_F003`
- **Symptom:** MsgBox "apply manually if not already covered" — but `02_F002`
  had already cut both instances, so there was never anything to do.
- **Root cause:** The generator emitted the manual-pattern skeleton without
  checking whether the parent hole feature's cut already produced every
  instance (qty circles in one sketch).
- **Fix:** `_pattern_covered_by()` — when the pattern's parent feature has a
  hole callout with qty >= pattern quantity, emit a verified no-op macro that
  logs PASS and requires no clicks. Manual skeleton only remains for patterns
  that genuinely aren't covered.
- **Generator rule:** never ask the user to do something the build plan can
  prove is already done.
- **Test:** `test_pattern_covered_by_hole_cut_is_a_noop_pass`

## E008 — Pipeline crash printing the verification report (Windows console)

- **Date:** 2026-06-12 · **Part:** 117-C · **Stage:** Phase 1 (not a macro error)
- **Symptom:** `UnicodeEncodeError: 'charmap' codec can't encode '→'` —
  the extraction succeeded (and was paid for) but the run died printing "→"
  to a cp1252 console, before macros were generated.
- **Fix/workaround:** run with `PYTHONUTF8=1`. The extraction was lost because
  `debug_extraction.json` is only written with `--debug` (and is overwritten
  by every run).
- **Rule:** always run the pipeline with `PYTHONUTF8=1` and `--debug` on
  Windows; copy `debug_extraction.json` to a per-part name immediately after
  each run. TODO (code): save the extraction into the output folder even when
  BLOCKED, and force UTF-8 in main.py.

## E009 — Verification BLOCKED on all three remaining drawings

- **Date:** 2026-06-12 · **Parts:** 115-C, 116-C, 117-C · **Stage:** Phase 1 gate
- **Symptoms & resolutions (by human review of the actual PDFs):**
  1. *Incomplete symmetric chains* (115-C, 117-C): extractor wrote
     `total = offset + span`, omitting the second (symmetric) edge offset.
     Fixed: `offset + span + offset` (e.g. .625 + 3.190 + .625 = 4.44).
  2. *Bogus "chains"* (116-C): single-component containment relations
     (`2.38 contains 1.88`) emitted as dimension chains. Removed.
  3. *2×2 grids misread as linear patterns* (116-C, 117-C): "4 holes, spacing
     1.88" — actually a rectangular 2×2 pattern; a linear row of 4 would span
     past the plate. Removed the equal-spacing note.
  4. *Illegible text resolved from the drawing* (117-C): D024 "C7/4N or 7/16"
     is the handwritten "¼ RM. PF." callout → 0.25; D031 → 7/16 (0.4375).
  5. *Wrong part number* (117-C): extractor took MODEL NO. box ("90 B")
     instead of the part number ("117-C").
- **Rule:** BLOCKED is workable — patch the saved extraction JSON against the
  real drawing and regenerate with `--from-json` (no API cost). Always verify
  hole-pattern notes against the envelope and chains against symmetry.

## E010 — Base plate unscriptable: verbose `applies_to` labels

- **Date:** 2026-06-12 · **Parts:** 116-C, 117-C · **Stage:** macro generation
- **Symptom:** `01_F001: profile needs a diameter or length+width; got
  ['overall_height', 'overall_width', 'part_thickness']` — the generator
  matches `applies_to` exactly ("length"/"width"/"thickness"); the extractor
  emitted free-text labels. 116-C's F001 was also wired to the hole-pattern
  dim (2.38) instead of the plate envelope (3.25 × 2.75 × 1.5).
- **Fix:** normalized `applies_to` on the envelope dims and rewired F001's
  `related_dimensions`/`depth_dimension_id` in the extraction JSONs.
- **Rule:** envelope dims must carry canonical `applies_to` values. TODO
  (code): tighten the extraction prompt/schema to enforce canonical labels,
  or add fuzzy key normalization in `_dims_map` (careful: "cbore_depth"
  contains "depth").

---

## v3 hardening — resolved code TODOs & new institutional guards (2026-06-16)

These close the open code TODOs from E008/E010 and turn the per-error "generator
rules" into automated guards that run on **every** package, not just on test
fixtures.

- **E008 resolved (code):** `main.py` now forces UTF-8 on stdout/stderr
  (`_force_utf8_console`) and **always** persists the extraction into
  `output/<part>/<part>_extraction.json` — READY or BLOCKED — via
  `_save_extraction`. A paid extraction can no longer be lost to a console crash,
  and any BLOCKED part is re-runnable with `--from-json` at no API cost.
- **E010 resolved (code):** `pipeline/schema.canonicalize_applies_to()` maps the
  verbose, view-qualified `applies_to` labels the extractor really emits
  (e.g. `"width (top view, overall horizontal)"`, `"thru hole diameter (4 places)"`)
  to canonical tokens, most-specific-first so `"counterbore depth"` resolves to
  `cbore_depth`, not `depth`. `is_envelope_label()` accepts only OVERALL envelope
  dims and rejects feature-local decoys like `"width (front view, small feature)"`,
  so hole-centering and feasibility checks use the true envelope. Wired into
  `_dims_map`, `_envelope`, the final-verify envelope, and the validator's
  pattern-feasibility check. Test: `tests/test_reliability_hardening.py`.
- **Static self-validation (Phase 7 / Phase 10):** `pipeline/macro_audit.py`
  scans every generated `.vba` for banned/nonexistent APIs (E004
  `GetModelBoundingBox`, E006 by-name sketch reselection) and structural defects
  (unbalanced `Sub`/`End Sub` and `Function`/`End Function`, missing
  `Option Explicit`, feature macros with no `LogResult` trail). `generate_macro_package`
  **raises** on any error-severity finding, and writes `<part>_audit_report.json`
  (also embedded in the build plan under `"audit"`). A known failure mode can no
  longer ship even if a future generator change reintroduces it.
- **Position reconstruction (safe subset):** `_hole_positions` now lays out a
  multi-instance hole callout as a centered row when a spacing can be GROUNDED in
  extracted data — the callout's `pattern_spacing` or a structured
  `equal_spacing` relationship keyed by feature_ref. With no such evidence it
  falls back to the single flagged `POSITION ASSUMED` instance exactly as before;
  positions are never invented from free-text descriptions. Verified byte-identical
  on 116-C/117-C/135-A (none carry structured spacing for the affected holes).
  The broader multi-hole placement for those parts needs the extractor to emit
  structured per-instance positions (now implemented — see below).
- **Explicit per-instance positions:** `HoleCallout.instance_positions` carries the
  `[x, y]` center of every instance (edge-referenced, drawing frame). When present,
  `_hole_positions` emits exactly those circles — the most reliable placement,
  bypassing all spacing/centering heuristics — and the extraction prompt now asks
  for it on every qty>1 callout. The validator advises (non-fatal) when the count
  disagrees with `qty` or a position falls outside the envelope. Existing
  extractions (empty list) are byte-identical; this lifts the 117-C-style
  "14 holes collapse to stacked points" failure once a drawing is re-extracted.
- **CI** *(correction 2026-09-28: this workflow file is **not** in the repository.
  It wasn't part of the uploaded code, so there is currently no CI. Re-add it
  before relying on this guard.)*: `.github/workflows/tests.yml` runs the full pytest suite on every push and
  PR (Ubuntu, Python 3.11; pywin32 is Windows-guarded so the non-SolidWorks half
  runs cleanly), so a regression can never merge silently.
- **Batch mode (scale):** `--batch <dir>` (`pipeline/batch.py`) runs the full
  pipeline over every drawing / `*_extraction.json` in a folder and writes
  `batch_summary.csv` (part, status, readiness sub-scores, macro counts, blocking
  reason) for triage at thousands-of-drawings scale. One bad input never sinks the
  batch.
- **Golden snapshot tests:** `tests/test_golden_macros.py` snapshots the full text
  of every generated file for a frozen fixture (generation is deterministic — no
  baked-in timestamps/paths). Any unintended change to macro output fails the test;
  `UPDATE_GOLDEN=1` accepts an intended change for PR review.
- **Drawing completeness score (Phase 4):** the verification report now prints
  geometry/dimension/consistency/feature sub-scores and an overall *macro
  readiness* percentage (`compute_readiness`). Advisory by default; set
  `MACRO_READINESS_THRESHOLD` (e.g. `0.95`) to hard-gate low-readiness drawings.

## E011 — COM connect fails on SolidWorks 2025: constants type library pinned to 2024

- **Date:** 2026-10-04 · **Part:** SB11033 (smoke test) · **Stage:** COM build, `connect_to_solidworks`
- **Symptom:** `SolidWorksError: ... 'Library not registered.'` before any part is created.
- **Root cause:** `_SW_CONST_TYPELIB` hard-coded major version 20. The constants
  typelib registers one version per release, keyed in **hex** (SolidWorks 2025 =
  `21.0` = 33 decimal), so the 2024 value does not exist on a 2025 install.
- **Fix:** `_ensure_constants_typelib` tries majors (34, 33, 32, 20) newest first.
- **Rule:** never pin a SolidWorks type-library version; probe for it.
- **Result:** after the fix SB11033 builds on SW 2025 (33.5) identically to the
  2026-06-18 run: F001/F002/F003 built, F005/F006 chamfer and F007 fillet skipped (known, §3.2).
- **Test:** none (needs a live SolidWorks); verified by the smoke build above.

## E012 — COM fillets/chamfers never built: no edges selected, wrong fillet arg types

- **Date:** 2026-10-04 · **Parts:** every COM run since 2026-06-18 · **Stage:** COM build
- **Symptom:** `FeatureFillet3 returned None` / `InsertFeatureChamfer returned None` on
  every part. All fillets and chamfers were "skipped".
- **Root cause:** (1) the builders called `ClearSelection2` and then the feature API
  with nothing selected; (2) `FeatureFillet3`'s 7 array arguments were passed as null
  dispatches, which is a COM *Type mismatch*. They must be EMPTY Variants (`VT_EMPTY`).
  The 14-argument form (Options, R1, Dist2, Rho, Ftyp, OverflowType, ConicRhoType + 7
  arrays) matches the macro recorder.
- **Fix:** `_infer_edges` selects edges from `parent_feature`: edges where the parent
  meets earlier features, else the parent's own rims. They are selected with
  `Edge.Select4(True, SelectData)`. Every inference is flagged `EDGES INFERRED`, because
  the schema has no edge ids. Late binding exposes zero-argument members (`GetFaces`,
  `GetEdges`, `CreateSelectData`, ...) as properties OR methods, and a returned
  dispatch object is also "callable": use `_g()`.
- **Rule:** never call a selection-based feature API without verifying a selection.
  Array args for COM feature calls are `VARIANT(VT_EMPTY)`, never `None`/null dispatch.
- **Result:** SB11033 F005/F006/F007 and DEMO-PLATE-001 C1 now build on SW 2025.
- **Tests:** live only (needs SolidWorks); edge rule documented in `_infer_edges`.

## E013 — Boss "built" but added no material (embedded in the base)

- **Date:** 2026-10-04 · **Part:** SB11842 F002 · **Stage:** COM build
- **Symptom:** F002 reported complete, then its chamfer F004 failed with "no candidate
  edges". The boss was extruded into the flange from the same sketch plane and added
  zero volume, so it had no faces.
- **Fix:** `build_extrude_boss` compares total volume before and after. If nothing was
  added, it runs `EditUndo2(1)`, reselects the sketch by tree walk, and extrudes reversed.
  The result is flagged `DIRECTION ASSUMED`. A boss whose depth is in a dimension chain
  with earlier bosses now starts where they end (`_start_offset`, `swStartOffset`). This
  fixed SB11033's boss, which overlapped its flange (length 1.781 vs 1.971 overall).
- **Rule:** a feature that returns an object is not proof it changed the part. Check
  the volume.

## E014 — Verification BLOCKED a correct 2x2 hole grid as a 240 mm row

- **Date:** 2026-10-04 · **Part:** DEMO-PLATE-001 (GPT-6 Astra extraction) · **Stage:** gate
- **Symptom:** `Pattern infeasible: H001 spans 240 mm (4 x 80 spacing)` on a 100 x 60
  plate. The extraction had the exact four `instance_positions`.
- **Root cause:** `_check_pattern_envelopes` assumed every pattern is ONE straight row
  (`(qty-1) x spacing`).
- **Fix:** when a callout has instance positions, check their real x/y extents instead.
- **Tests:** `test_validator.py::test_grid_with_instance_positions_is_feasible_even_with_row_style_spacing`,
  `::test_instance_positions_outside_envelope_still_blocked`.

## E015 — Base plate dropped: labeled width/height instead of length/width

- **Date:** 2026-10-04 · **Part:** DEMO-PLATE-001 (Astra) · **Stage:** `run_models.resolve_unknowns`
- **Symptom:** "First feature F002 is 'hole'". The resolver removed F001 as an
  "ambiguous profile" because its dims were `overall_width` 100 / `overall_height` 60.
- **Fix:** `solidworks_builder.planar_extents` maps length/width, width/height or
  length/height pairs to sketch (x, y) by canonical label, with height always vertical.
  The resolver and builder share it. Same family as E010.
- **Tests:** `test_placement.py::test_planar_extents_maps_both_label_styles_to_100_by_60`,
  `::test_resolver_keeps_width_height_labeled_base`.

## E016 — One failed feature made the next one fail too (sketch left open)

- **Date:** 2026-10-04 · **Part:** SB11780 (Astra extraction) · **Stage:** COM build
- **Symptom:** F002 failed (no profile), then F003 failed with "Failed to enter
  sketch mode", even though F003 was fine.
- **Root cause:** F002's builder raised after `InsertSketch(True)` had opened a sketch.
  F003's `InsertSketch(True)` then *toggled that sketch closed*, so `ActiveSketch` was
  `None`.
- **Fix:** `build_model` calls `_close_open_sketch` in its failure handler, before the
  skip-or-abort decision.
- **Rule:** every failure path must leave SolidWorks out of sketch mode.

## E017 — Round parts built off-axis; a bore cut outside the part

- **Date:** 2026-10-04 · **Parts:** A040911E, SB11780 (June JSON); SB11842, A040921E
  (Astra JSON) · **Stage:** COM build
- **Symptom:** A040911E "built 5/5", but the bbox was 165 × 150.7 mm for a Ø6.498 disc:
  the Ø4.5 bore broke through the rim. SB11842's bore "found no material".
- **Root cause:** two frames. An unplaced circle was centered on the length/width
  "envelope" (A040911E's mislabeled 2.75 → (0, 1.375")). A placed feature sat at the
  origin. Astra also wrote one callout in both frames: `x/y_position` (0, 0) but
  `instance_positions` [[2.5, 2.5]].
- **Fix:** a circular base defines the part center (`round_base`/`part_center`).
  Features in a `concentric_group` with a placed feature take its center.
  Instance positions outside the part are re-framed when the shifted points all fit
  (`FRAME CORRECTED`). Otherwise the gate BLOCKS.
- **Tests:** `tests/test_root_cause_fixes.py` (F1, F6).

## E018 — IR SolidWorks compiler: new APIs verified; two traps found

- **Date:** 2026-10-04 · **Parts:** IR golden plans (SB11033, A040911E) · **Stage:**
  `pipeline/ir/compile_solidworks.py`
- **Verified live (hard rule 1):** `FeatureRevolve2` on the active sketch with a
  centerline (exact volume). FeatureExtrusion3/FeatureCut4 start offsets
  (`T0=3`, `StartOffset`, `FlipStartOffset`). `Edge.GetClosestPointOn` +
  `Entity.Select4` for edges. Template plane mapping measured by `probe_plane_map`:
  on this SW 2025 template Front = model YZ (+X normal), Top = XY, Right = XZ.
- **Trap 1: select-by-coordinate is a view ray pick.** `SelectByID2("", "EDGE", x,y,z)`
  shoots a ray along the current view. On A040911E the point on the z = 0 bore edge
  selected the z = 1.5 edge behind it, so the chamfer volume mismatched. On SB11033 the
  boss-end point picked an edge at z = .659 and the chamfer failed. **Fix:** nearest body
  edge by true 3D distance (`GetClosestPointOn`), then `Select4`.
- **Trap 2: Through All – Both from a base plane that misses the body returns None.**
  SB11033's holes sat at r = .781 on the Front plane (the pilot end, empty there).
  **Fix:** cut *Through All* from the resolved start face (`starts` in the feature map),
  into the material, with the direction retried.
- **Also:** a counterbored hole is verified only after BOTH cuts (the reference volume
  includes the counterbore).
- **Result:** all 5 golden plans build in SolidWorks with every feature's volume matching
  the CadQuery reference (`python ir_build.py tests/golden/ir/*.json --solidworks`).
- **Rule:** select topology by geometry (nearest entity), never by a view-dependent pick.
  Verify every feature against the reference volume, and undo and retry flipped on a mismatch.

## E019 — Cuts ending exactly on a surface: fine in CadQuery, rejected by SolidWorks

- **Date:** 2026-10-04 · **Parts:** A040921E slot, SB11780 keyway (GPT-6 Astra plans) · **Stage:**
  IR SolidWorks compiler, per-feature volume check
- **Symptom:** "no direction matched the reference volume" on one cut per part. The CadQuery
  reference built both cuts fine.
- **Root cause:** the planned cut profile ended EXACTLY on the outer surface: slot height `D001/2`
  touching the OD, and keyway depth reaching the OD tangent with its length ending on both end
  faces. OpenCascade tolerates zero-thickness coincident/tangent boundaries; SolidWorks rejects them.
- **Fix:** planner rule "CUTS MUST OVERSHOOT": a cut meant to break through a surface extends past
  it using a larger existing dimension (or depth `thru`). Only the overshoot leaves the part, so the
  geometry is unchanged. Re-planned, both parts build and verify.
- **Rule:** a through-cut never ends on the surface it breaks. (Candidate deterministic Gate-1
  lint: flag cut extents that coincide with the base envelope.)

**Also noted (not a failure):** on the SW 2025 default part template, a sketch on "Front
Plane" maps to model Y-Z (extrusion along X). Geometry relative to the sketch is
correct. Scorers must project along each hole's axis rather than assume model XY.

## E020 — Sketch inference snapped a hole onto the origin (MTI centered origin)

- **Date:** 2026-10-11 · **Part:** 115-C, F006 (37/64 blind cross-drill from the right end) ·
  **Stage:** IR SolidWorks compiler, per-feature volume check, first run with MTI's centered origin
- **Symptom:** "no direction matched the reference volume". SolidWorks removed 0.016 in³ less than
  the reference. The same plan built fine in the old drawing frame.
- **Root cause:** with the origin at the block center, the hole center was 0.005" (0.127 mm) from
  the origin in its sketch. SolidWorks' sketch inference snapped the circle center onto the origin,
  which moved the hole and changed how it intersects the face drillings. In the old corner frame no
  hole was ever that close to the origin, so this never showed.
- **Fix:** `SketchManager.AddToDB = True` for the whole IR build. Entities go straight to the
  database with no snapping or inference. It is set back to False before the part is saved.
- **Rule:** programmatic sketches never rely on inference. Every builder sets `AddToDB = True` while
  drawing. (The v1 COM builder and the VBA generator don't set it yet; it is low risk there because
  of the corner origin, and on the watch-list below.)
- **Test:** `test_ir_compile_solidworks.py::test_sketches_bypass_inference_snapping`.

## E021 — Hole Wizard: verified recipe, and "Up To Next" is 11, not 2

- **Date:** 2026-10-11 · **Stage:** IR SolidWorks compiler, MTI Phase 2 (Hole Wizard). The
  signatures and enum values below were read from the installed `sldworks.tlb` / `swconst.tlb`
  (SW 2025 SP5) and each step was verified live on scratch parts (rule 1).
- **Finding 1, end condition.** `swEndCondUpToNext` = **11**; 2 is `swEndCondThroughNext`.
  `HoleWizard5` refuses 2. Phase 1 used 2 for extrude cuts: it removed the same material on
  every part, so nothing was mis-built, but the stored condition was "Through Next". Now 11
  everywhere (`END_UP_TO_NEXT`).
- **Finding 2, the `HoleWizard5` call.** It has 27 arguments: (GenericHoleType, StandardIndex,
  FastenerTypeIndex, SSize, EndType, Diameter, Depth, Length, Value1..12, ThreadClass, RevDir,
  FeatureScope, AutoSelect, AssemblyFeatureScope, AutoSelectComponents, PropagateFeatureToParts).
  - Type: Hole = 2, CounterBore = 0.
  - Standard: AnsiInch = 0, AnsiMetric = 1.
  - Fastener: inch ScrewClearances 22, SocketCapScrew 9; metric ScrewClearances 40,
    SocketHeadCapScrew 33.
  - Counterbore: `Value1` = counterbore Ø, `Value2` = depth. The `Diameter` passed is honoured
    and stored. Unused values = -1.
- **Finding 3, placement.** Select the start face with a point, then call `HoleWizard5`; the
  hole lands at the pick point. We pick with `Extension.SelectByRay` from 1 mm outside the
  face, not `SelectByID2` (a view ray, E018).
  - **More holes in the same feature:** edit the sub-sketch with the fewest points (the
    placement sketch), set the first point and add the others.
  - With `AddToDB = True` the added points are silently ignored, so it must be **False**
    while editing. With it off, inference snapped a point .005" off an axis onto it (117-C,
    as in E020), so every point gets `ISketchPoint.SetCoords` after creation and is read back.
- **Finding 4, typed COM.** Late binding cannot reach `IWizardHoleFeatureData2`, `ISketch`
  or `IMathPoint` members ("Member not found"). Use the early-bound wrapper
  (`solidworks_builder.typed`). Double arrays must be `VT_ARRAY|VT_R8`
  (`com_doubles`): a mixed int/float list made `CreatePoint` return wrong coordinates.
- **Finding 5, tapped holes (not adopted yet).** With default values, a tapped Hole Wizard
  cuts the thread **major** diameter (Ø.375 for 3/8-16) and ignores `Diameter`. Tapped holes
  stay plain cuts until the cosmetic-thread options are mapped.
- **Rule:** Hole Wizard is used only for clearance and counterbore bolt holes that match MTI
  Std 202.02.0003. Each one is volume-verified; on a mismatch (e.g. a truly blind hole) the
  feature is deleted with `DeleteSelection2(swDelete_Absorbed)` and the hole is cut plain.
- **Tests:** `test_mti_standards.py` (`hole_wizard_choice`, `mergeable_holes`,
  `END_UP_TO_NEXT`).

## E022 — Tapped Hole Wizard holes, drill points, and hole layouts on construction geometry

- **Date:** 2026-10-12 · **Stage:** IR SolidWorks compiler, MTI Phase 2 (continued). All values
  below were read back from SolidWorks (`IWizardHoleFeatureData2`) and checked by volume on
  scratch parts before use.
- **Tapped holes.** `swWzdTap` (4), fastener `TappedHole` (inch 27, metric 43).
  - **`Value7` = cosmetic thread type** (`swWzdHoleCosmeticThreadTypes_e`; 1 = with callout).
    With it set, the cut is exactly the tap drill. With the default (-1), SolidWorks cuts the
    thread **major** diameter down to the thread depth (that is what E021 saw).
  - **`Value1` = thread depth** (m). `Value8` (thread end condition) set to 1 or 2 without a
    depth produced a nonsense cut: never used.
  - Setting `TapType` / `CosmeticThreadType` afterwards through `ModifyDefinition` does **not**
    change the cut: the options must go in at creation.
  - The `Diameter` passed is honoured (`TapDrillDiameter` reads back the drawing's value).
  - **Metric sizes must be "M8x1.25".** A bare "M8" is refused, so a pitch-less callout gets
    the ISO 261 coarse pitch.
  - **Pipe taps (NPT/NPTF)** stay plain cuts for now.
- **Blind Hole Wizard holes.** Depth is measured to the shoulder, plus a **118° drill point**.
  - The point volume, π·r²·(r/tan 59°)/3 per hole, matched SolidWorks to 5 decimals.
  - The compiler credits it exactly in every later volume check (`extra_removed`) and in the
    final volume, and says so in the note.
  - A hole planned with a depth tries Up To Next first and Blind second, so through holes stay
    Up To Next.
- **Taps have a cosmetic-thread sub-feature.** It is not a sketch (`GetSpecificFeature2` →
  None), so the placement-sketch search keeps only `ProfileFeature` sub-features.
- **Construction geometry under hole layouts** (MTI: patterned holes sit on sketch geometry).
  - A construction circle, line or rectangle in the Hole Wizard placement sketch creates **no**
    holes (counted by volume). Points get `sgCOINCIDENT` relations (`SketchAddConstraints`).
  - **Trap 1:** relating a point to an edge it isn't on gives "invalid solution"
    (`GetConstrainedStatus` = 6). Relate only to the geometry the point lies on, and reject
    over-constrained, no-solution or invalid sketches (4/5/6).
  - **Trap 2:** with `AddToDB` off (needed for the points, E021), a bolt circle whose center
    was 7 µm from the origin snapped onto it, and the relations pulled the holes along. The
    construction geometry is drawn with `AddToDB` **on** (Hole Wizard doesn't track it).
  - **Read-back:** the construction geometry adds its own points (circle center, line ends),
    so the check is "every wanted point present", plus the volume.
- **Rule:** a seed hole and its pattern build as ONE Hole Wizard feature (bolt circle → circle,
  linear → line, grid → rectangle). Identical holes planned one by one get a circle if
  concyclic, or a line if collinear.
- **Tests:** `test_mti_standards.py` (`parse_thread`, tap choice, thread depth, drill point);
  `test_ir_compile_solidworks.py` (`layout_shapes`, `on_shape`, drill-point credit).

## E023 — Fully Define Sketch: what works, and why base-plane sketches stayed under-defined

- **Date:** 2026-10-12 · **Stage:** IR SolidWorks compiler, MTI Phase 2 (fully defined sketches).
- **Call.** `ISketchManager.FullyDefineSketch` has 10 arguments: entities, use relations,
  relation mask, use dimensions, then horizontal scheme and datum, vertical scheme and datum,
  then placements. It must go through the **typed** interface: late binding gives a type
  mismatch. Baseline scheme = regular dimensions (MTI: not ordinate).
- **Finding 1, it can report success without finishing.** It returns 0 (success) even when
  the sketch stays **under-defined**, so always read `ISketch.GetConstrainedStatus` (3 = fully
  defined).
- **Finding 2, base-plane sketches.** On a **face** sketch it fully defines from model-edge
  datums or from the origin. On a **base-plane** sketch it adds sizes (diameters, widths) but
  no locations: no datum, the origin's own sketch point, and model edges in a parallel plane
  all left it under-defined.
  - **What works:** a sketch point at (0, 0), tied to the part origin by an explicit
    coincident relation (`Point1@<origin>`, type `EXTSKETCHPOINT`, the macro-recorder form;
    the origin's name is taken from the tree by type), used as both datums.
- **Finding 3, snapping again.** A point created *with* inference at (0, 0) snapped onto an
  origin-centered circle's center instead of the origin, and floated with it. The anchor is
  created with `AddToDB` on and related explicitly.
- **Finding 4, Fully Define's relations do not snap.** With horizontal, vertical and
  coincident allowed, circles 0.005", 0.001" and 0.0005" off the origin stayed exactly where
  they were. Unlike sketch inference, these relations are safe. Midpoint is added for
  symmetric bases. Equal, tangent, parallel and the rest are not used.
- **Rule:** model-edge datums first, then the origin anchor if still under-defined. **Never
  an anchor in a Hole Wizard placement sketch:** Hole Wizard drills at every free sketch point.
  The status of every sketch goes into the build report. It is advisory; the volume checks
  still decide.

## E024 — 86 open parts: SolidWorks stopped creating new documents

- **Date:** 2026-10-12 · **Stage:** `ir_build.py` golden run after a day of batch runs.
- **Symptom:** `NewDocument returned None — failed to create part document` on the first golden
  part. Earlier the same day, `rm` also found output `.SLDPRT` files "busy".
- **Root cause:** `compile_solidworks` saved each part and left it open. Two days of batch runs
  left **86** parts open in one SolidWorks session, all from this pipeline (checked by path
  before closing anything).
- **Fix:** `compile_solidworks(..., keep_open=False)` closes the part after saving it and
  exporting its picture. `demo.py` passes `keep_open=True` so the audience sees the part.
- **Rule:** batch builds never leave documents open. Before closing documents in a session,
  list them and close only the ones under this repo's `output/`.

## E025 — Opening MTI's existing models: crashes, "not found", and wrong interface

- **Date:** 2026-10-26 · **Stage:** `mti_groundtruth.py`, which exports MTI's SLDPRTs (the
  answer key) to STEP.
- **Symptoms, in order:**
  1. Late-bound `OpenDoc6` → "Type mismatch" (its errors/warnings are by-ref outputs).
  2. Typed `OpenDoc6`, plain `OpenDoc`, read-only or not, hidden or visible → **SolidWorks
     crashed** ("RPC server unavailable"), every time, on the first open after the script had
     **launched** SolidWorks.
  3. In a SolidWorks session that was already up (started by the batch run), the same typed
     `OpenDoc6` opened the file with errors = 0.
  4. Then error **2** (`swFileNotFoundError`) for a **relative** path, and **65536**
     (`swFileWithSameTitleAlreadyOpen`) for a file still open from a test.
  5. Then "no attribute GetBodies2": the typed call returns a typed `IModelDoc2`, and body
     calls live on `IPartDoc`.
- **Not the cause:** file damage or version. Headers match our own SLDPRTs, and
  `ISldWorks.VersionHistory` shows them last saved in SolidWorks 2025 (4C1229: 2015).
- **Fix / rule:**
  - Open existing models only in a SolidWorks session that is fully up. The crash was
    consistent with add-ins still loading. If the script launches SolidWorks, run something
    harmless first (the batch did).
  - Use the typed `OpenDoc6`, an **absolute** path, and `GetOpenDocumentByName` on 65536.
  - Re-wrap the returned document late-bound (`win32com.client.dynamic.Dispatch`).

## E026 — SaveAs3 failed silently (benchmark dataset; entry reserved)

Number taken by smcanuff's benchmark work on `main` (`bench/sw_tasks.py`): `SaveAs3` returns an
error code (0 = success) and must never be tested for truthiness. The full entry was kept local;
add it here.

## E027 — A makepy cache broke COM byref calls (benchmark dataset; entry reserved)

Number taken by smcanuff's benchmark work on `main` (`bench/sw_tasks.py`,
`tests/test_bench_sw_tasks.py`): a makepy cache for sldworks.tlb made SolidWorks objects typed,
and byref arguments to LoadFile4/OpenDoc6 failed ("int() argument must be ... not 'VARIANT'").
The full entry was kept local; add it here.

## E028 — Slots and circular patterns of prisms were not compiled for SolidWorks

- **Date:** 2026-10-26 · **Parts:** A00155E (4 slots), SB14306 (radial slots and pockets in 4×
  and 24× circular patterns) · **Stage:** IR SolidWorks compiler.
- **Symptom:** "profile slot not compiled for SolidWorks yet" and "only hole patterns and
  linear/grid prism patterns are compiled". The CadQuery reference built them correctly (A00155E
  IoU 0.984 against MTI's model), so the gap was only in SolidWorks.
- **Fix:**
  - **Slots:** `ISketchManager.CreateSketchSlot(swSketchSlotCreationType_line = 0,
    swSketchSlotLengthType_CenterCenter = 0, width, end1, end2, 0, 0, 0, 1, False)`. The arc
    centers are ±length/2 along the slot angle, the same as CadQuery's
    `slot2D(length + width, width, angle)`. Signatures and enums were read from
    `sldworks.tlb`/`swconst.tlb`.
  - **Circular patterns of prisms:** one native `FeatureCircularPattern5` about a reference axis
    along the part axis. The axis is made once with `InsertAxis2` from the two base planes that
    contain it (`select_ref_plane(..., append=True)`). Selection is the axis at mark 1 and the
    seed feature at mark 4. Both directions are tried, and the result is checked against the
    reference volume. This is how MTI's own SB14306 model does it (`CirPattern`).
  - The compiler now keeps the SolidWorks feature built for each IR feature (`feat_obj`), so
    patterns can select their seed.
- **Live ($0, rebuilt from the saved plans):**
  - **A00155E** builds and verifies (4 slots).
  - **SB14306** builds and verifies: 4 slots and **9 native circular patterns** (4×, 4×, 24× ×7),
    every one volume-matched.
  - SB14306 still skips 6 features in the reference itself: 4 holes hit a `KeyError: 'depth'`
    in `cq_runtime`, 1 edge query matched no edges, and 2 are open MTI questions. Those are next.
- **Tests:** `test_circular_prism_pattern_*` in `test_ir_compile_solidworks.py`.

## E029 — CadQuery reference: through-tapped holes, trimmed cylinders, seam edges (SB14306, 4C1229)

- **Symptoms:**
  1. SB14306 F010/F012/F014/F016 (".750-10 TAP THRU", ".375-16 TAP THRU") were skipped:
     `TypeError: None * float` (seen in the report as `KeyError: 'depth'`).
  2. 4C1229's reference failed at `finish`: `'Geom_RectangularTrimmedSurface' object has no
     attribute 'Cylinder'`, so no `reference.step` and no SolidWorks build.
  3. Once (2) was fixed, 4C1229 F004 (groove-root fillet) failed in SolidWorks: "no edge within
     0.01 mm of [0.72, 0.0, 0.6535]".
- **Root causes** (all in `pipeline/ir/cq_runtime.py`, the reference, not the SW compiler):
  1. Only a counterbore with no depth was treated as through. A tapped or blind hole with
     `depth: null` (the planner's way of writing THRU) multiplied `None`.
  2. `measure_holes` read radii with `face._geomAdaptor().Cylinder()`. After the slot cuts the
     bore's surface is a trimmed surface, which has no `Cylinder()`.
  3. `edge_between(wall(F001,0.72), wall(F001))`: `wall(F001)` also matches the 0.72 cylinder
     itself, so its **seam line** counted as an edge "between" the face and itself. SolidWorks
     has no edge there. Separately, `wall()` tested curved faces by `Center()`, which for a
     revolved face lies on the axis, so cones never matched.
- **Fixes:**
  - any hole with `depth: null` is through (reference and `compile_solidworks._SW.hole`;
    Hole Wizard already used Up To Next);
  - `_cylinder(face)` via `BRepAdaptor_Surface`;
  - edge queries need two distinct faces; `wall()` tests a point on the surface
    (`positionAt(0.5, 0.5)`).
- **Generator rule:** never use `_geomAdaptor()` for analytic surface data; never let an edge
  query pair a face with itself.
- **Live ($0, from saved plans):** 4C1229 builds and verifies (IoU 0.938 vs MTI); SB14306 builds
  and verifies with all 8 tapped holes (Hole Wizard, cosmetic threads).
- **Tests:** `test_tapped_hole_with_null_depth_cuts_through`,
  `test_holes_are_measured_after_slots_trim_the_bore`,
  `test_edge_query_never_selects_a_cylinder_seam` (`test_ir_compile_cadquery.py`).

## E030 — GetBodyBox is not tight: a correct part failed the final bounding-box check (SB14306)

- **Symptom:** after the nose fillet (F003) was fixed, SB14306 built every feature with
  matching volumes (743.7666 vs 743.7645 in³), yet `sw_ok` was false.
- **Root cause:** the final check compares the SolidWorks body box with the reference within
  1e-4. `IBody2.GetBodyBox` is not tight on curved faces: with the .12 R fillet on the largest
  rim it read **10.7281"** (and −4.0068 on a flat side) where the part is exactly **10.7218"**.
  Before the fillet the rim was a plain cylinder edge and the box happened to be exact.
- **Fix:** `compile_solidworks.body_box(body)`: six calls to `IBody2.GetExtremePoint(X, Y, Z,
  out x, out y, out z)` along ±X/±Y/±Z. The signature was checked in `sldworks.tlb`, and the call
  was tried live on the saved SB14306 part: exact to 1e-6", matching the reference. It is used for
  the origin-centered check and the final bbox check. If the call fails, it falls back to
  `GetBodyBox`. (The byref outputs come back as a tuple through the typed wrapper; see E027 for
  the makepy trap.)
- **Generator rule:** never compare a `GetBodyBox` against an exact box with a tight tolerance;
  use extreme points.
- **Also in this round (reference runtime, no SolidWorks change):**
  - `wall(F, r)` now matches a **cone** whose rim circle has radius r. A taper is dimensioned at
    its end, so SB14306's F003 (".12 R" at the tapered nose) had "matched no edges". An exact
    cylinder still wins over a cone rim.
  - `score.surface_deviation`: the sampled surface distance in mm, now reported by
    `mti_score.py` next to IoU.
- **Tests:** `test_body_box_uses_extreme_points`, `test_body_box_falls_back_to_get_body_box`
  (`test_ir_compile_solidworks.py`); `test_wall_radius_matches_a_cone_at_its_rim`,
  `test_surface_deviation_reads_a_thin_wall_offset_in_mm` (`test_ir_compile_cadquery.py`).

## E031 — A correct multi-body part failed the bounding-box check (SB12059)

- **Symptom:** SB12059 built every feature with matching volumes but reported not verified.
- **Root cause:** the part is four pieces by design ("COLLET PAD": four .060 sawcuts clean
  through), so `GetBodies2` returns 4 bodies. The final check boxed only `bodies[0]`, one
  quarter of the part. The volume check already summed every body.
- **Fix:** `compile_solidworks.parts_box(bodies)`, the box around every body (extreme points per
  body, E030).
- **Also:** `pipeline/ir/defaults.py` never marks a hole planned unless it starts on a `face(...)`
  or `plane(...)`. D5 had promoted SB12059's radial tap on `wall(...)`, which the reference can't
  start a hole from.
- **Generator rule:** final checks cover every body; a defaults rule never produces a feature the
  IR can't build.
- **Tests:** `test_parts_box_spans_every_body` (`test_ir_compile_solidworks.py`),
  `test_never_defaults_a_hole_the_ir_cannot_start` (`test_ir_defaults.py`).

## E032 — Radial holes: "Member not found" on a sketch line, and a reference plane that can't be selected

- **Symptom:** the first live build of radial holes failed with
  `com_error -2147352573 'Member not found'`. Every radial hole was skipped.
- **Root causes:**
  - `SketchManager.CreateLine` returns the **ISketchSegment** view of the line. `GetEndPoint2` is
    a member of **ISketchLine**, and late binding can't reach it.
  - `FeatureManager.InsertRefPlane` returns an **IRefPlane**, which has no `Select2`.
- **Fixes:**
  - `typed(seg, "ISketchLine").GetEndPoint2()`, `typed(seg, "ISketchSegment").Select4(...)` and
    `typed(point, "ISketchPoint")`;
  - the new plane is taken as the last feature (`FeatureByPositionReverse(0)` → `IFeature`,
    type-checked `RefPlane`) and selected from there.
- **Also:** the compiler's failure note now names our own function and line that raised
  (`(at radial_hole:797)`). A COM error doesn't say which call failed, and the deepest traceback
  frame is inside pywin32.
- **Verified live:**
  - `tests/golden/ir/radial_demo.json` (four taps at 45° as one native circular pattern, plus a
    through cross-hole) builds and verifies.
  - A chiral test part (stepped tube, tap at 30°, cross-hole at 0°) matches the reference at
    **IoU 1.000 under proper rotations only**; the best mirrored alignment is 0.996. So radial
    holes keep the right handedness.
- **Generator rule:** cast to the interface that owns the member (`typed`) before calling it.
  Select new reference geometry through its `IFeature`.
- **Tests:**
  - `test_radial_*` in `test_ir_compile_cadquery.py`;
  - `test_radial_holes_are_recognised_and_never_grouped` and
    `test_radial_pattern_routes_to_the_native_circular_pattern` in
    `test_ir_compile_solidworks.py`;
  - `test_radial_tap_with_thread_depth_only_is_defaulted` in `test_ir_defaults.py`.

## E033 — The CadQuery reference over-cut a radial hole (exact boolean), so a correct SolidWorks cut "mismatched"

- **Symptom:** the 2N2664 re-plan's radial cross-hole F017 (240°, Ø.5003 to the axis) failed in
  SolidWorks: "no direction matched the reference volume". SolidWorks removed 0.282 in³; the
  reference said 0.551. F018 and F022 cascaded; F019's chamfer failed in the reference
  ("ChFi3d_Builder: only 2 faces").
- **Investigation:**
  - A live probe of the SolidWorks hole showed the right axis (240° from +X in the IR frame), the
    right station, and an extent from the OD to the bore.
  - Point-sampling the reference's material inside the hole gave **0.288 in³**.
  - Radial slices summed to 0.315.
  - The reference's exact `solid.cut(tool)` (and `intersect`) gave 0.551, for any tool length.
  - Fuzzy booleans: tolerances up to 1e-3 mm still gave 0.551; **0.01 mm gave 0.282**, matching
    SolidWorks. So it was an OpenCascade exact-boolean failure on a hole that grazes existing
    geometry.
- **Fix:** `cq_runtime` cuts with a fuzzy tolerance `BOOL_FUZZY_MM = 0.01` (10 µm, far below any
  drawing tolerance). Override with `MTI_BOOL_FUZZY_MM` (`0` = exact) for A/B checks.
- **A/B over every saved reference** (all audit parts, all golden variants, ~90 builds): identical
  per-feature volumes everywhere except the 2N2664 re-plan, which is now right. F017 builds and
  F019 builds.
- **Generator rule:** when SolidWorks and the reference disagree, check the reference independently
  (point sampling) before blaming SolidWorks. Booleans in the reference use the fuzzy tolerance.
- **Result:** the 2N2664 re-plan builds and verifies with the radial cross-hole; IoU **0.9957** vs
  MTI (the earlier plan scored 0.9926).

## E034 — Scores that changed run to run: CadQuery's parallel booleans are not deterministic

- **Symptom:** the same part scored very differently from run to run.
  - 2N2664 with D8 scored IoU **0.00075** in one run and 0.994 in the next.
  - A valid part, near-identical to MTI's, read **0.32**.
  - `intersect` returned a null shape for a pose that had worked seconds earlier.
  - Discrepancy pieces added up to 192% of a 0.002% gap (SB12006).
- **Root cause:** CadQuery runs OpenCascade booleans with `SetRunParallel(True)`, and parallel
  booleans on these solids (many small edge treatments, fuzzy tolerance) were **not deterministic**.
  The exact (non-fuzzy) mode also failed where E033 showed it fails.
- **Fix:** `score.boolean(kind, a, b, fuzzy)` calls `BRepAlgoAPI_Common/Cut/Fuse` directly with
  `SetRunParallel(False)`, `SetNonDestructive(True)` and `SetFuzzyValue(0.01 mm)`.
  - It is used by `iou`, `clocked` and the discrepancy pieces.
  - Three repeated runs over all 48 poses of 2N2664: identical results, no failures.
  - `clocked` takes the strict IoU as a baseline and tries 27 pattern angles (15° steps plus 72°
    steps), because serial booleans are slower.
- **Generator rule:** scoring and analysis booleans are serial and fuzzy. A score that moves between
  identical runs is a tooling bug, not a result.
- **Tests:** the existing scorer tests, plus `test_clocked_iou_forgives_rotation_about_the_axis_only`.

## E035 — Hole Wizard placement sketches were left under-defined; now fully defined without adding a hole

- **Symptom:** 18 of 171 sketches in the audit parts were under-defined, and **all 18 were Hole
  Wizard placement sketches**.
  - The SB single taps at the centre of a turned end face.
  - Hole groups on plates and bolt circles (A00122E, A00144E, A00173E, SB11488, SB12054, 2N2664).
  - MTI's practice is that every sketch is fully defined.
- **Why they were excluded (E023):** Hole Wizard drills at every free sketch point, so the origin
  anchor point used for plane sketches would become a hole.
- **Findings (live, SolidWorks 2025 SP5):**
  1. Fully Define Sketch with the part origin as datum leaves a placement sketch under-defined. A
     **coincident between an existing hole point and `Point1@<origin>`** (EXTSKETCHPOINT) defines
     it, with the point count and volume unchanged (SB12006).
  2. **Fully Define Sketch never dimensions Hole Wizard's own placement point.** Every hole we
     added got a distance dimension; that one kept only its coincidents, and stayed free along
     its layout line (A00144E) or bolt circle (A00173E). A coincident to that point also did not
     apply, and neither did a merge.
  3. A layout line's endpoints were not tied to the end holes (only "point on line"), so the
     line's length floated.
  4. A zero offset can't be a dimension: a hole level with the origin returns `None` from
     `AddVerticalDimension2` (A00173E).
- **Fix** (`compile_solidworks`):
  - **`hw_datum`:** relates a hole point or layout centre at the origin to the origin. Otherwise
    it adds a **construction** line from the origin to an added hole (not Hole Wizard's own point);
    Hole Wizard ignores construction geometry and its end points (E022).
  - **`define_sketch(datum=)`:** Fully Define Sketch from that point.
  - **`dimension_free_points`:** horizontal and vertical dimensions from the datum to any point
    still free, or `sgVERTICALPOINTS2D` / `sgHORIZONTALPOINTS2D` for a zero offset. A dimension
    that over-defines is undone. `swInputDimValOnCreate` (10) is off while adding them, then
    restored.
  - **`layout_geometry`:** a hole at a layout line's end is related to that endpoint, point to
    point.
- **Verified:** all 37 audit builds rebuilt from saved plans ($0). **Every part verifies, and 145
  of 145 sketches are fully defined**, every Hole Wizard placement sketch included. No hole moved:
  the volume checks are unchanged.
- **Generator rule:** never leave a placement sketch under-defined, and never add a free point to
  one. Tie an existing point (or a construction line's end) to the origin, then dimension.
- **Tests:** 1018 passed. This is live-only behaviour (it needs SolidWorks); the full rebuild is
  the regression check.

## E036 — DWG → PDF gave a blank sheet: the import lands off the page and the crop clipped it away

- **Symptom:** every DWG drawing converted to a PDF showing only the local sheet template (the
  "Project 1 Drawings" title block) and no MTI geometry. Found on A05008E (2026-11-06); the
  October PDFs of all 24 DWG parts were blank too. None had reached a paid step.
- **Cause:** `LoadFile4` places the DWG at its model-space coordinates, far off the sheet
  (A05008E: x 5800–6950 pt, y −6130…−5400 pt on a 792 × 612 pt page), even though
  `SetPosition(centred)` reports success. `crop_to_content` then clipped its crop box to the page
  (`& page.rect`), and also skipped the DWG's own border as a "page-sized frame".
- **Only symptom in a run:** image prep's "Image appears nearly blank" warning. Not usable as a
  gate: a correctly framed line drawing also triggers it (A05008E, mean 249.3).
- **Fix** (`bench/sw_tasks.crop_to_content`): if any content lies outside the page, frame only
  that content by moving the **media box** (a crop box can't extend past it); what's on the page
  is the sheet template. Page-sized frames are skipped only when they are on the page. Content
  on the page keeps the old crop-box path. Spec
  `docs/superpowers/specs/2026-11-06-dwg-offpage-crop-design.md`.
- **Verified:** all 24 DWG parts reconverted ($0): 24/24 show MTI's drawing, 23 with no template.
  **SB18956** (a 3-sheet weldment) gives 2 pages: page 2 (the paper-space sheet) is complete;
  page 1 (model space, 1:8) overlaps the original sheet, so its left edge is clipped and the
  template shows. Check it by hand before using it.
- **Generator rule:** look at every converted DWG PDF before a paid step.
- **Tests:** `test_crop_offpage_drawing_frames_dwg_not_template`.

## E037 — DWG → PDF squashed a large metric drawing: coordinates past the PDF limit were clamped

- **Symptom:** `A150175.dwg` (British Federal, metric, A1 sheet, added 2026-11-06) converted to a
  PDF whose drawing was cut off on the left and distorted. 62 of 63 drawing items had a
  coordinate of exactly **32768**.
- **Root cause:** imported at 1:1 on the 4.5 m sheet, a large metric DWG lands tens of thousands
  of points from the origin. The PDF writer clamps every coordinate at ±32767 (the PDF
  implementation limit), so the geometry past it collapses onto that line. The E036 media-box
  frame then frames the clamped geometry faithfully.
- **Fix** (`bench/sw_tasks.dwg_to_pdf`):
  - after each export, `coords_clamped()` checks for a drawing at the limit;
  - if one is found, it re-imports at sheet scale **1:10, then 1:100**
    (`IMPORT_SCALES`; `SetSheetScale(1, n)`, the call `_configure_import` already used);
  - it raises if the drawing is still too big at 1:100.
  - Only the drawing's size on the page changes; its proportions don't.
- **Also found:** a hand-run script that called `crop_to_content` a second time on an
  already-framed PDF framed the template instead (A05004E). `dwg_to_pdf` crops once; never crop
  its output again.
- **Verified:** all 4 new DWGs and the 23 audit DWG parts reconverted ($0) and checked by eye.
  Only A150175 needed 1:10.
- **Generator rule:** a converted DWG must have no coordinate at the PDF limit. Look at every
  converted PDF before a paid step (E036).
- **Tests:** `test_dwg_reimported_smaller_when_pdf_coordinates_clamp`,
  `test_dwg_too_big_at_every_scale_raises`.

## E038 — Large converted DWG sheets could not be rendered: "Overly large image"

- **Symptom:** in the 2026-11-09 held-out batch, A05029E and A05041E stopped in image prep
  ("Could not convert PDF to image … PyMuPDF failed: code=5: Overly large image"). No API call
  was made ($0).
- **Root cause:**
  - A converted DWG's page is the drawing's own size: model space at 1:1 gives sheets of
    86 × 66 in (A05029E, A04039E), and SB18956 is larger still.
  - Image prep renders every PDF at 300 dpi before scaling down to 2576 px. At 300 dpi these
    pages are about 26,000 px wide, and PyMuPDF refuses that.
- **Fix** (`utils/image_prep.render_zoom`): the first render's long edge is capped at
  `MAX_RENDER_PX` (8000; also under Pillow's 89 Mpx "decompression bomb" warning). The image is
  reduced to 2576 px straight after, so the cap loses nothing.
- **Verified:** A05029E, A06496E and SB18956 render (2.5–3 s each).
- **Generator rule:** never render a PDF page at a fixed DPI without a pixel cap.
- **Tests:** `test_render_zoom_caps_large_pages`, `test_large_pdf_page_renders`.

## E039 — The first attempt of every prism cut went the wrong way; a symmetric cut kept it

- **Symptom:** SB18966 (weldment), F039: a Ø.339 pilot hole meant for the tube's upper wall,
  cut from the tube's centre plane. Both walls are 1.25 thick, so either direction removes the
  same volume.
  - SolidWorks kept the first attempt, through the **lower** wall.
  - The pattern copy F040 then went on down into upright D, 0.374 in³ too much. That passed the
    total-volume check, whose tolerance is 0.1 % of a 710 in³ part.
- **Root cause:**
  - `FeatureCut4` runs opposite to the sketch normal where `FeatureExtrusion3` runs along it, and
    `prism()` used the same `reverse` for both.
  - So every cut's first attempt went the wrong way, and the volume retry flipped it. Invisible
    on asymmetric cuts (just an extra attempt); wrong geometry when both directions remove the
    same volume.
  - Probe DIR-PROBE (block 3 high, cut from z = 2, depth 2): the first attempt removed 2 units
    instead of 1.
- **Fix** (`compile_solidworks._SW.prism`): a cut's `reverse` is inverted. Probes after the fix:
  first attempt correct for a cut from an offset base plane, from a +Z face and from a −Z face,
  and for an add on a face.
- **Weldment checks added** (a total volume can't tell direction when members stay separate):
  - after every feature, each body's volume (to 0.1 % or 0.01 in³);
  - the overall box, against the reference's `weldment.after`.
- **Generator rule:** a direction must be right on the first attempt. The flip-retry is a
  fallback, never the mechanism; log any feature that needed it.
- **Tests:** `test_cut_before_a_member_does_not_reach_it`; live probes `DIR-PROBE`,
  `DIR-PROBE2`.

## E040 — Countersunk holes were built as plain holes

- **Superseded 2026-11-16 (merge of main into feat/openai-extractor-sw2025):** main's
  countersink work (252ab12) is kept: Hole Wizard countersink first, else one drill cut plus a
  revolved cone per hole (`csink_cut`, `csink_cone`). The rim-chamfer path below was removed:
  MTI puts fillets and chamfers last (practice C4), and later cuts would follow a chamfer.
  The reference cone and `_contained_holes` remain.

- **Symptom:** NIST MTC_PLATE (public demo, 2026-11-12): the drawing's "4X ⌀4.5 THRU ALL,
  ⌀9.4 X 90°" was extracted and planned as `csink` holes, but SolidWorks and the reference both
  built plain holes. Visible on the demo render.
- **Root causes:**
  - `cq_runtime.hole` had no countersink: a `csink` with a depth raised "not supported", one
    without was cut as a plain hole.
  - `compile_solidworks.holes` drilled only the ⌀4.5; `hole_wizard_choice` returns None for
    `csink`, and the plain-cut path had no cone.
  - Two zones planned the same hole (the chart's rear cylinder as a blind hole, the callout as a
    countersunk thru hole). The blind one was built as a Hole Wizard blind hole whose 118° drill
    point was credited in the volume check; the through drill then removed that point, so the
    check was 28.7 mm³ off.
- **Fix:**
  - Reference: the cone `makeCone(csink_d/2, d/2, (csink_d − d)/2 / tan(angle/2))` at the start
    face, fused with the drill.
  - SolidWorks: `_SW.countersink`: after the drill, a chamfer (`InsertFeatureChamfer`, angle-
    distance) on each hole's rim edge, picked by nearest point and counted (E012), volume-checked;
    the other angle is tried for a non-90° countersink.
  - A drafted cut-extrude (`FeatureCut4` Dchk1/Ddir1/Dang1, names read from sldworks.tlb) was
    tried first and removed 80 % of the cone inward, far too much outward: the draft starts at
    the sketch plane, not at the offset start face. Not used.
  - Cohesion: `_contained_holes`: a plain hole whose cut (clipped to the part box) lies inside a
    coaxial hole from another zone is dropped (kept once).
- **Generator rule:** a countersink is a drill plus a rim chamfer until a Hole Wizard countersink
  (HoleWizard5 type and fastener enums) is verified live. Never a drafted cut from an offset
  sketch plane.
- **Tests:** `test_countersink_cuts_the_cone[None|10.0]`,
  `test_hole_inside_another_zones_countersunk_hole_is_kept_once`; live: MTC_PLATE F2008
  ("drill + countersink 9.4 x 90 deg (chamfer on 4 rim edges)"), IoU 0.953 → 0.963.

## E041 — Tapered features failed, then every later feature failed with them

- **Symptom:** NIST MTC_BOX run 10 (2026-11-16, first run with chart TAPERED rows): the flange
  flare F1002 ("taper 21.8, outside of the profile", sketched 3 mm below the top) removed 4 144
  mm³ against the reference's 7 925 in one direction, 909 in the other, and failed. Every
  feature after it then failed its volume check too (the part total no longer matched), so the
  box ended `sw_ok: false` with 13 of 26 features missing.
- **Root causes:**
  - `CreateCenterRectangle` snaps its corners onto body edges nearby **even with
    `AddToDB = True`**. The flange's rectangle, 1.19 mm inside the outline, came back ON the
    outline (±50.8 × ±76.2 read back for ±49.61 × ±75.01 sent). Reproduced in a bare part on the
    Top plane and on reference planes; `CreateCornerRectangle` with the same corners stayed exact.
    The compiler used the center rectangle for every symmetric rectangle under the MTI convention.
  - The whole-part tolerance (0.1 % of the part) is larger than a small feature. The rim
    chamfer F1003 (968 mm³ on a 1.0e6 mm³ part) passed while removing 9 mm³, drafted the wrong
    way.
- **Fix:**
  - `center_rectangle()`: the center rectangle only for the base body (an empty part, nothing to
    snap to); every other rectangle is a corner rectangle.
  - Tapered prisms also check their own volume change against the reference's
    (`ref_delta`, `delta_ok`, 5 %; SolidWorks and OCC differ where a short edge vanishes along the
    draft: 95.6 % on the rim chamfer). The note records the share.
  - Every feature is held to its own error: `check` compares from where the part actually stands
    (`drift`, updated by `track_drift` after each feature, built or not), so a failed feature no
    longer fails every feature after it. The tolerance is 0.1 % of the part before or after the
    feature, whichever is larger (MTC_COVER's cavity takes 314k to 91k mm³ and was 97 mm³ off,
    about 0.01 mm on its walls), and the final whole-part check uses the part at its largest.
- **Generator rule:** never `CreateCenterRectangle` on a part that already has a body. A feature
  much smaller than the part is checked on its own volume, not only the total.
- **Tests:** `test_center_rectangle_only_for_the_base_body`,
  `test_taper_own_volume_must_match_not_just_the_part_total`,
  `test_reference_delta_follows_build_order`,
  `test_volume_tolerance_scales_with_the_part_before_a_hollowing_cut`,
  `test_a_failed_feature_does_not_fail_the_ones_after_it`; live: BOXTAPER probe (MTC_BOX
  F001–F1003) F1002 100.0 %, F1003 95.6 %; MTC_BOX and MTC_COVER rebuilt from their saved plans
  ($0), both `sw_ok` true.

## E042 — Scores read 0 or a fraction of the truth: OpenCascade booleans fail quietly

- **Symptom:** NIST MTC_BOX (2026-11-16): `mti_score` gave IoU 0 for a build that fills most of
  NIST's box. Later the demo page's "machining in place" read 0.4 % for a box that is 94 % right,
  and 20 % then 97 % for the same run-9 box on two calls.
- **Root cause:** the fuzzy `common` returned an empty solid (no exception), which
  `inter_volume` accepted as a possible answer. `match_stats` ran three more booleans on the
  removed material (stock − part); the fuzzy intersect kept 3 060 of 752 156 mm³, and the exact
  one also failed on another call.
- **Fix:**
  - `score.inter_volume`: a zero is suspect when the two bounding boxes overlap by more than
    half the smaller volume; the next mode is tried, and 0 is returned only if no mode finds an
    overlap.
  - `public_demo_page/build.match_stats`: material both remove = stock − V_nist − V_ours +
    V(NIST ∩ ours), from the one checked `inter_volume`. No booleans on the removed material.
- **Rule:** a score comes from as few booleans as possible, each checked against what is
  physically possible; an empty result with overlapping boxes is a failure, not an answer.
- **Tests:** `tests/test_ir_score.py` (suspect zero); live: run-9 box 97.2 % and run-10 box
  93.9 %, identical on repeated calls.

## E043 — Drawing views stacked on top of each other: IView.Position from a Python tuple

- **Symptom:** NIST demo drawings on the E sheet (2026-11-16): setting each view's position left
  the views where SolidWorks first placed them.
- **Root cause:** `IView.Position` takes a VT_R8 array; a Python tuple was marshalled as
  something else and ignored without an error. Position is the view outline's centre.
- **Fix:** `public_demo.layout_views` sets `Position = com_doubles(x, y)`, computed from each
  view's outline.
- **Rule:** every double array to COM goes through `com_doubles()` (as for Hole Wizard).
- **Tests:** live (regenerated MTC_PLATE, MTC_BOX, MTC_COVER drawings); no offline test (COM
  marshalling).

## E044 — The MTI survey read no materials, no cut-list properties and no member standard

- **Symptom:** first live run of `mti_survey.py` (2026-11-24, 61 MTI models): every part
  reported no material; `GetMaterialPropertyName2` failed on all of them, `GetNames` on every cut
  list, and `Standard` / `Type` on every structural member. Each model was also surveyed twice.
- **Root causes:**
  - `GetMaterialPropertyName2(config, out database)` is an `IPartDoc` member; called late-bound
    on the model document it fails. The same out-parameter pattern applies to
    `IBody2.GetMaterialPropertyName`.
  - `ICustomPropertyManager.GetNames` / `Get6` fail late-bound; typed they work.
  - `IStructuralMemberFeatureData` has **no** `Standard` or `Type` member (sldworks.tlb): those
    two reads were invented. The standard and type are folders of `WeldmentProfilePath`
    (`<library>\<standard>\<type>\<size>.sldlfp`).
  - On Windows, `glob("*.SLDPRT")` and `glob("*.sldprt")` return the same files.
- **Fix:** `typed(doc, "IPartDoc").GetMaterialPropertyName2(config)` → `(name, database)`;
  `typed(body, "IBody2").GetMaterialPropertyName(config)` (empty = the body uses the part's
  material); `typed(feat.CustomPropertyManager, "ICustomPropertyManager")`; `Get6(name, False)`
  → `(ret, raw, resolved, was_resolved, link)`; member standard / type / size from the profile
  path, plus `CornerTreatmentType` and `TransferMaterial` (both in the type library). One
  de-duplicated model list.
- **Verified live:** SB18956-001 (material, database, 2 members' profile paths and corner
  treatment, cut-list `MATERIAL`) and A001151E (material, database), then the full survey.
- **Feature type names** checked against MTI's live trees: `WeldmentFeature`, `WeldMemberFeat`,
  `CutListFolder`, `WeldBeadFeat` as expected; an end cap is **`EndCap`** (not `EndCapFeat`);
  `CosmeticWeldCutList` added. Trim/extend, gusset, weldment table: not in any MTI model yet.
- **Rule:** a property not in `sldworks.tlb` is never read; out-parameter calls go through
  `typed()` on the interface that owns them.
- **Tests:** `test_summarize_counts_member_profiles_and_corner_treatments`; live: the survey.

## E045 — Reading the cut list recursed without end

- **Symptom:** the new weldment demo step (2026-11-29, SB18966 replay) printed "cut list not
  read: maximum recursion depth exceeded" after a verified build.
- **Root cause:** the reader walked a feature's sub-features with `GetNextFeature`. On a
  sub-feature that call continues at the top level, so every top-level feature was visited
  again from inside its own sub-tree.
- **Fix:** `pipeline/cut_list.py`: top level with `IFeature.GetNextFeature`, inside a feature
  with `GetFirstSubFeature` / `GetNextSubFeature` (both in sldworks.tlb). Cut-list folders sit one
  level down, under the Solid Bodies folder. `IBodyFolder.UpdateCutList` refreshes the list first,
  and `GetBodyCount` gives the bodies per item.
- **Verified live:** SB18966_ir: update True; 3 items, 1 body each, QUANTITY and MATERIAL read.
- **Rule:** sub-features are walked with `GetNextSubFeature`, never `GetNextFeature`.
- **Tests:** live only (COM traversal).

## E046 — Structural members: late binding, unconnected lines, and a miter that never applies

- **Symptom:** first live structural-member probe (2026-11-29, synthetic 24 x 18 in frame of
  3 x 3 x 0.25 square tube): `InsertWeldmentFeature` failed with "Member not found"; with that
  fixed, a 4-line rectangle group with miter corner treatment built square-cut members (each 24 in
  member exactly 24 in long, cut-list ANGLE1/2 = 0).
- **Root causes:**
  - The weldment calls are not reachable late-bound: they need the typed `IFeatureManager`.
  - Lines drawn one by one with `AddToDB` on share no sketch points, so they are not connected;
    `CreateCornerRectangle` gives four connected lines.
  - The corner treatment set on `IStructuralMemberGroup` (`ApplyCornerTreatment`,
    `CornerTreatmentType` = 2, `swCornerTreatmentTrim_MiterTrim`) reads back on the group but the
    inserted feature reports none. Set on `IStructuralMemberFeatureData` and applied with
    `ModifyDefinition` (+ `ForceRebuild3`) it reads back True / 2, yet the geometry does not change.
    Not resolved.
- **Why it does not block:** MTI's own SB18956 has every cut-list ANGLE at 0: its members are
  square-cut and butt-jointed, one Structural Member feature per member. The builder
  (`pipeline/weldment_members.py`) does the same: one member per layout line, rails outside to
  outside, the other members fitted between their inner faces.
- **Rule:** weldment calls through `typed(doc.FeatureManager, "IFeatureManager")`; one
  Structural Member feature per member, joints from the layout; never rely on group corner
  treatment until a recorded macro shows the working call sequence.
- **Verified live:** 5 members, each volume / length = 2.5890 in2 and extent = layout length;
  frame 27 x 21 x 3 in; cut list 2 x 27 in, 3 x 15 in (TOTAL LENGTH 99).
- **Tests:** `test_butt_jointed_frame_layout`, `test_member_checks_catch_a_wrong_area_or_length`;
  live: `weldment_demo.py`.

## E047 — Materials: per-body assignment reports success and does nothing; mass read

- **Symptom:** first live material assignment (2026-11-29). On a weldment (synthetic two-size tube
  frame), `IBody2.SetMaterialProperty(config, "SolidWorks Materials", name)` returned 1
  (`swBodyMaterialApplicationError_NoError`) for every body, yet the mass did not change, every
  cut-list item still read "Material <not specified>", and `IBody2.GetMaterialPropertyName` read
  back empty (as it did on every body of MTI's own models in the survey). On a read-only document it
  returns 2 (ReadOnly) / 5 (InvalidConfigName). Separately, `IModelDocExtension.GetMassProperties2`
  gave no usable mass through pywin32.
- **What works (verified live):** `typed(doc, "IPartDoc").SetMaterialPropertyName2(config,
  "SolidWorks Materials", name)`: reads back (database "SOLIDWORKS Materials"), the mass follows the
  density (MTC_PLATE 0.0348 kg at the 1000 kg/m3 default → 0.0940 kg as 6061-T6), and on a weldment
  every cut-list item's MATERIAL becomes the part material (frame: 7.36 → 57.77 kg as ASTM A36).
  Mass: `IModelDocExtension.CreateMassProperty()` → `IMassProperty.Mass`.
- **Fix:** `pipeline/materials.py` assigns the part material only; members whose MAT'L differs are
  reported (`material_per_member`), never a failed build; with no title-block material, the one
  material the mapped members share is the part's. MTI's weldments each use one material (survey),
  so this covers their practice.
- **Rule:** never rely on `IBody2.SetMaterialProperty`'s return code; check mass or the cut list.
- **Tests:** `test_weldment_member_materials_never_call_the_body_api`,
  `test_members_sharing_one_material_give_the_part_material`,
  `test_one_shared_member_material_survives_an_unmapped_member`,
  `test_nothing_assigned_is_never_reported_as_assigned`; live: `python -m pipeline.materials assign`.

## E048 — A fillet passed its check, then a later cut removed its edges ("Edge for fillet/chamfer does not exist")

- **Symptom:** recording the SB18461 and SB18966 weldment demos (2026-11-30), SolidWorks' What's
  Wrong box showed "Fillet1: Edge for fillet/chamfer does not exist" (warning, code 13). The part
  still reported `sw_ok`.
- **Root cause:** the plan placed the fillet (SB18461 F040) right after the plates it rounds; later
  cuts (keyways F005–F007) ran through its edges. Each feature is volume-checked when built, so the
  fillet passed then; on rebuild SolidWorks could no longer find its edges, so the finished part
  has no fillet. The whole-part volume check is too coarse to see a small fillet.
- **Fix:**
  - `pipeline/ir/order.py` `edge_ops_last`: every edge operation, and anything depending on one,
    moves to the end of the build (MTI practice C4: fillets and chamfers last), before both
    compilers; recorded in the report ("build order: F040 moved after the cuts").
  - `compile_solidworks.check_rebuild`: after the last feature, `ForceRebuild3` and
    `IModelDocExtension.GetWhatsWrong` (→ ok, features, codes, is-warning; verified live): a feature
    in error or warning is marked failed, listed in `rebuild_issues`, and the part is not verified.
    Edge operations now record their SolidWorks feature so it can be named.
- **Result:** both parts rebuild with no What's Wrong entries. SB18461's fillet now fails openly in
  the reference ("matched no edges": its edge query names a face the later cuts changed) instead of
  vanishing silently; a selector that survives the cuts is still open.
- **Rule:** fillets and chamfers last; a part is verified only if SolidWorks' What's Wrong list is
  empty after the final rebuild.
- **Tests:** `test_fillet_moves_after_the_cuts`, `test_a_pattern_of_a_fillet_moves_with_it`,
  `test_already_last_is_unchanged`, `test_rebuild_warning_fails_the_feature_and_the_part`.

## Open watch-list (not yet seen at runtime)

- `SketchManager.AddToDB` is not set by the v1 COM builder or the VBA generator
  (E020). Low risk with their corner origin; add it when either path is touched.
- `FullyDefineSketch` argument shape varies by SW version — currently wrapped
  in `On Error Resume Next`; verify on SW2024.
- VBA `NN_fillets_chamfers.vba` is still interactive (user pre-selects edges); the
  COM path now infers edges (E012). Port `_infer_edges` to the VBA generator.
- Edge inference picks every matching edge. "C1 both sides" works, but a chamfer
  meant for ONE side of a flange (SB11033 F006) gets all 4 rim edges. It needs edge
  ids in the IR (Feature IR v2).
- `swUnitSystem` change after `NewDocument` — confirm it applies to the
  document and not just detailing options.
- Counterbore second cut is blind from the same sketch plane — depth direction
  follows the retry logic, but verify the cbore lands on the correct face.

## E049 — A through counterbore on a weldment cut nothing (CadQuery reference, "Null TopoDS_Shape")

- **Symptom:** SB18461's six "DRILL & C'BORE .12 DEEP FOR .750 SOC. HD. SCR." holes (F009–F012)
  were skipped in the reference with `ValueError: Null TopoDS_Shape object` (2026-11-30, and again
  after a paid re-plan on 2026-12-01). The plan was right: plate A lies on the XY plane and the
  counterbores start on its +Z face. Isolated, the cut removed nothing.
- **Root cause:** on a weldment, a through hole from a face starts `THRU_LEAD_MM` (0.01 mm) outside
  the face so it reaches into the material only (2026-11-09). The counterbore cylinder still started
  exactly on the face. Fused, the tool had two end caps 0.01 mm apart, equal to the fuzzy boolean
  tolerance `BOOL_FUZZY_MM`, and the fuzzy cut collapsed to a null shape. Single-body parts were
  not affected (their through tool runs both ways and has no cap near the face).
- **Fix:** `cq_runtime.hole` starts the counterbore at the drill's own start (`lead`), extended by
  the same lead, so the tool has one cap.
- **Result:** SB18461's saved 2026-11-30 plan + D5 builds every feature in the reference: 40
  planned, 0 open, 0 skipped (was 13 open, 5 skipped).
- **Rule:** cutting tools that are fused into one must share their start; never leave two caps
  closer than a few times the fuzzy tolerance.
- **Test:** `test_through_counterbore_on_a_weldment_cuts`.

## E050 — Weldment IoU aligned the wrong way round (diagnostic scorer, not the part)

- **Symptom:** after SB18966's three ½-13 / ¼-20 taps were built (D5, 2026-12-01), its whole-part IoU
  vs MTI dropped from 0.964 to 0.658 and every member read 76–229 mm out of place, with member
  sizes still exact and total volume closer to MTI's than before.
- **Root cause:** `pipeline.ir.score.iou` fuses our bodies with `one_solid`; SB18966's members don't
  all touch, so the fused shape has 2 solids. For the correct alignment the serial fuzzy common of
  that shape kept only one solid's overlap (5.5 M of 14.5 M mm³). That is a *possible* volume, so
  `inter_volume`'s range check accepted it, and a mirrored alignment won.
- **Fix:** `inter_volume` intersects each solid of a multi-solid shape on its own and sums them.
- **Result:** SB18966 0.9653 (members ≤ 1.7 mm). `bench.score` (the official score) doesn't use
  this function; `mti_score`, `member_score`, `demo --iou` and the public demo page do.
- **Rule:** a boolean result that is possible is not necessarily right: never intersect a
  multi-solid shape in one call.
- **Test:** `test_iou_of_disjoint_members_counts_every_solid`.
