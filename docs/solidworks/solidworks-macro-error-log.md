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

## E036 — Exported STL meshed a stale, pre-rebuild state (and `EditRebuild3()` crashed niladic-call style)

- **Symptom:** the UI's 3D viewer showed garbled/blocky models. Several unrelated parts
  (`116-C`, `157-C`, `135-A`, `SB11033`) exported `*_ir.STL` files with the exact same byte
  size and triangle count (296 triangles, 14,884 bytes) despite having different geometry —
  the exported mesh was not the finished part.
- **Root cause:** the STL export (`compile_solidworks.py`, added when 3D-viewer support was
  built) called `sw.doc.SaveAs3(stl_path, 0, 1)` directly after the feature loop, with no
  forced rebuild first and no check of `SaveAs3`'s return value. SolidWorks only regenerates
  the displayed tessellation on an explicit rebuild; without one, `SaveAs3` for a mesh format
  exports whatever tessellation is currently cached — in these builds, a tessellation from an
  early, low-feature-count state of the part (hence the same low, coincidentally-matching
  triangle count across unrelated parts). A silently-failed `SaveAs3` was also invisible: the
  success check only looked at file existence/size, so a stale `.stl` left over from a
  previous run of the same part (same output folder, reused across reruns) could masquerade
  as a fresh, successful export.
- **Second bug found while fixing the first:** the fix added `sw.doc.EditRebuild3()` before
  export. Late-bound COM (`win32com.client.Dispatch`, not `gencache.EnsureDispatch`) performs
  the call on attribute *access* for some niladic (zero-argument) SolidWorks methods — the
  same quirk `_g()` (`solidworks_builder.py`) already exists to work around for
  `GetTitle`/`GetFaces`/etc. Calling it with explicit parens, `sw.doc.EditRebuild3()`, triggers
  the method via attribute access (returning a `bool`) and then tries to *call* that `bool`:
  `TypeError: 'bool' object is not callable`.
- **Fix** (`compile_solidworks.py`, right before the STL export):
  1. `_close_open_sketch(sw.doc)` — never export mid-sketch-edit.
  2. `_g(sw.doc, "EditRebuild3")` (not `sw.doc.EditRebuild3()`) — force a full rebuild so the
     tessellation reflects the finished, fully-resolved, drawing-checked part.
  3. Delete any pre-existing file at the target `.stl`/`.png` path before calling `SaveAs3`, so
     a silent failure can never be mistaken for a fresh export of a rerun.
  4. Check `SaveAs3`'s own return value (`is False`) in addition to the file-existence check.
- **Verified:** full rebuild from saved plans ($0), `116-C` and `135-A` — both `sw_ok: true`;
  triangle counts are now part-specific and far higher (1278 and 616, vs. the previous
  coincidental 296) and file size matches `80 + 4 + 50*triangles` exactly (valid binary STL).
- **Generator rule:** any niladic COM method goes through `_g()`, never called directly with
  `()`. Any export written to a path that a rerun of the same part can reuse must delete the
  old file first — never let file-existence alone signal success.
- **Tests:** 1018 passed. This is live-only behaviour (it needs SolidWorks); the full rebuild
  above is the regression check.

## E037 — Hole Wizard creation is unavailable through the API in this session; the plain-cut fallback hid it

- **Seen:** 2026-11-18, SOLIDWORKS 2025 SP5 (33.5.0), window title "SOLIDWORKS Student Edition - Academic Use Only",
  a session that already had other releases installed beside it (2026 as well).
- **Symptoms (three independent signs, all on the same session):**
  1. `FeatureManager.HoleWizard5(...)` returns `None` for the repo's own known-good Hole Wizard taps (`A040911E` F005/F006): the
     build log says `HoleWizard5 refused Blind + drill point; plain cut` and the part still verifies (`sw_ok: true`) because the
     plain cut has the same volume. Without reading the convention notes this looks like success.
  2. `FeatureManager.CreateDefinition(swFmHoleWzd=25)` works, but `IWizardHoleFeatureData2.InitializeHole(...)` **blocks** (no
     return after 60 s; killed by a watchdog). SolidWorks stayed responsive afterwards and no dialog was left open.
  3. `ISldWorks.GetHoleStandardsData(g)` returns an object for 8 of the 9 families (Legacy returns `None`), but
     `GetHoleStandards`, `GetFastenerTypes`, ... return `False` with empty arrays for every standard, with a part open and after a
     build, through early- and late-bound calls.
- **Root cause: not confirmed.** Consistent with the Hole Wizard/Toolbox data layer not being set up or enabled for this install
  (the Toolbox browser parts exist under `C:\SOLIDWORKS Data\browser`, but no Hole Wizard database file was found there, and
  almost every add-in is disabled at startup). It was *not* tested by enabling Toolbox, because that changes the user's
  SolidWorks configuration. Earlier entries (E021/E022) verified Hole Wizard on another machine on 2026-10-11.
- **What the demo plate proved NOT to prove:** its holes (8 mm, 20 mm) match no clearance size, so they were never Hole Wizard
  features; a green build there says nothing about Hole Wizard. `A040911E` (3/8-16 taps) is the real control.
- **Latent risk found on the way:** `connect_to_solidworks` loaded the *2026* constants type library (34.0) for a 2025 (33.5)
  session. The hole enums are identical in both; other enums may not be.
- **Generator rule (open):** a Hole Wizard refusal must not be reported as success. Today `compile_solidworks` logs a convention
  note and builds a plain cut, which conflicts with the Stage 4 rule "no silent substitution". Not changed here (it belongs to
  Stage 4 task 4.7); the new capability registry and live matrix report the refusal as `HW_CREATE_NULL`.
- **Tools added:** `tools/read_sw_typelib.py` (reads enums/interfaces from the RUNNING install's type library, read-only),
  `tests/fixtures/sw_hole_enums_2025.json`, `tests/test_hole_capabilities.py` (pins the 9 families / 81 variants to it).
- **To unblock live verification:** enable the SOLIDWORKS Toolbox / Hole Wizard data for this install (or run on a machine where
  `HoleWizard5` returns a feature for the `A040911E` control), then run the live matrix.

- **Update 2026-11-18 (later):** the generator rule is now met. A refused Hole Wizard call is recorded in
  `report.hole_wizard_substitutions` (codes `HW_CREATE_NULL`, `HW_VOLUME_MISMATCH`, `HW_PLACEMENT_FAILED`, `HW_NO_START_FACE`), the feature
  note reads "PLAIN CUT, NOT Hole Wizard", a `hole_wizard_substituted` finding is raised, and `MTI_HOLE_WIZARD_STRICT=1` fails the feature.
  Tests: `test_ir_compile_solidworks.py` (3), `test_findings.py`. The live matrix (`tools/run_hole_wizard_matrix.py --live`) reproduced the
  blocker: the preflight variant hit `HW_DIALOG_BLOCKED` (no return after 60 s), so no variant was attempted live.

- **Update 2026-11-18 (Stage 4 preflight): root cause found, see E038.** The earlier note that "no Hole Wizard database file was found"
  was wrong: it looked in `C:\SOLIDWORKS Data\browser`, but the database is `C:\SOLIDWORKS Data\lang\english\swbrowser.sldedb`, and it is
  the wrong release (29.01 instead of 28.00).

## E038 — SOLIDWORKS 2025 is pointed at the 2026 Hole Wizard/Toolbox data (database 29.01, expected 28.00)

- **Seen:** 2026-11-18, read-only, from the running SOLIDWORKS 2025 SP5 session (`RevisionNumber` 33.5.0).
- **Evidence (all read without writing anything; no dialog was clicked and no setting changed):**
  * `GetUserPreferenceStringValue(52)` (`swHoleWizardToolBoxFolder`, value read from the installed `swconst.tlb`) points at the data root `C:\SOLIDWORKS Data`.
  * That root is **SOLIDWORKS 2026 SP3.2** (`ToolboxVersion.dat` FileVersion 34.3.2.0003; `ToolboxFiles.index` assembly 32.5.0.48);
    `swbrowser.sldedb` (SQLite, opened `mode=ro&immutable=1`) has `VERSION = 29.01`.
  * A second root, `C:\SOLIDWORKS Data (2)`, is **SOLIDWORKS 2025 SP5.0** (FileVersion 33.5.0.0053; index 33.5.0.53; database `VERSION = 28.00`).
    It is not the one SOLIDWORKS 2025 is configured to use.
  * 29.01 vs the 28.00 that 2025 expects is exactly the "database is not the expected version" mismatch.
- **Consequence:** `InitializeHole` blocking (E037 symptom 2), `HoleWizard5` returning `None` (symptom 1) and an unreadable catalog (symptom 3) are
  all consistent with SOLIDWORKS 2025 waiting behind that modal dialog. No dialog was open at the moment of the check, so the causal link is
  **inferred, not demonstrated**; it was not tested by repointing, because that changes SOLIDWORKS configuration.
- **Generator rule (done):** `pipeline/ir/solidworks/sw_preflight.py` is the environment gate. It checks revision 33.x, the configured database exists
  and its version equals what the 2025 install expects (28.x family when no exact expectation exists), the Toolbox index is the 33.x family, no
  modal window of the SolidWorks process is open (EnumWindows, never clicks), then the catalog. A mismatch is `HW_DATABASE_VERSION_MISMATCH`,
  not retryable, and runs **before** any call that could open the dialog. `compile_solidworks` runs it once per build and, on a definitive
  environment failure, does not call `HoleWizard5` at all: the hole becomes a loud plain cut (`hole_wizard_substitutions`, finding
  "Hole Wizard database 29.01 is incompatible with expected 28.00") or fails under `MTI_HOLE_WIZARD_STRICT=1`.
  Opt-out for debugging: `MTI_HOLE_WIZARD_PREFLIGHT=0`.
- **Tests:** `tests/test_sw_preflight.py` (12), `tests/test_ir_compile_solidworks.py` (3 new), `tests/test_hole_wizard_matrix_gate.py` (4).
  Live record: `docs/solidworks/hole-wizard/preflight-result.json` (versions only; no paths, no rows).
- **Owner action (the pipeline will not do it):** in SOLIDWORKS 2025, Tools > Options > System Options > Hole Wizard/Toolbox, select the 2025 data
  root, restart, then `python tools/sw_preflight.py` and `python tools/run_hole_wizard_matrix.py --live`. Do not upgrade, downgrade or edit either database.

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


## E039 — Hole Wizard live verification on SOLIDWORKS 2025 SP5 (data root repointed; what the API really does)

- **Date:** 2026-11-19. **Authorized by the user** ("yes change and then finish all of the remaining tasks"): `swHoleWizardToolBoxFolder`
  (`GetUserPreferenceStringValue(52)` / `SetUserPreferenceStringValue(52, ...)`) was changed from the 2026 data root `C:\SOLIDWORKS Data`
  to the 2025 data root `C:\SOLIDWORKS Data (2)` (the preference holds the ROOT; Get appends `\lang\english`). No database was edited,
  upgraded or downgraded. To undo: set the preference back to `C:\SOLIDWORKS Data`.
- **Result:** `python tools/sw_preflight.py` -> `ready` (revision 33.5.0, database 28.00 = expected, Toolbox index 33.5.0.53). `InitializeHole` no
  longer hangs and `HoleWizard5` works, which supports (does not prove) the E037/E038 inference that the 29.01-vs-28.00 mismatch was the blocker.
- **Everything below was measured live** by `tools/run_hole_wizard_matrix.py --live` (one child process per variant, watchdog) and the probes it
  was built from. `verified` needs ALL of: creation, definition readback, removed volume against an independent analytic/CadQuery reference,
  save + reopen, and the drawing Hole Callout round trip.
- **Catalog:** `IHoleStandardsData.GetHoleStandards(out Indexes, out Names)` and `GetFastenerTypes(standardName, out, out)` have by-ref VARIANT
  out parameters: pass `VARIANT(VT_BYREF | VT_VARIANT, None)` objects and read `.value`. `GetFastenerTypes` only works on the SAME data
  object after `GetHoleStandards` was called on it. Generals 5-8 (legacy/slots) return no data object.
- **Definition flow:** `InitializeHole` is a VOID method (returns None); a bad combination shows up as a null `CreateFeature`. `Type` is derived
  from general + end condition; assigning it raises. Main bore = `HoleDiameter` (blind) / `ThruHoleDiameter` (through); the bare
  `Diameter`/`Depth` read back 0. `HoleDepth`, `TapDrillDepth`, `Length` setters raise a COM exception yet take the value (the readback after
  creation is what verifies them).
- **Sizes:** metric tap sizes are `M6x1.0` (an integer pitch needs `.0`; `M6x1` is refused); a pipe tap is the nominal size only (`1/4`).
  Clearance/counterbore/countersink sizes are `M6`.
- **End conditions:** `HoleWizard5` refuses ThroughAll (1) for plain holes; Up To Next (11) is accepted and the type reads as the blind type.
  The definition flow with end 1 gives the true "thru" types. Slots need `HoleWizard5` (the definition flow turns them into round holes):
  general 8/6/7 with the ScrewClearances / SocketHeadCapScrew / FlatSocket fastener of the round family; counterbore slots map `Value1/Value2` to
  counterbore diameter/depth, countersink slots `Value1/Value2` to diameter/angle (rad); cosmetic taps need their options in `Value1`/`Value7` at
  creation (E022). Slot `Length` is the CENTER-TO-CENTER distance; a blind slot ends in a 118 degree point (cone + wedge).
- **Thread class:** a metric Hole Wizard thread has no class property (reads ""), yet the drawing callout prints `M6x1.0 - 6H`: the class is
  reported as `unrepresented`, not set and not compared on the feature, and verified on the callout.
- **Round trip (`pipeline/ir/solidworks/hole_callout_roundtrip.py`):** `NewDocument(template, 12, w, h)`, `CreateDrawViewFromModelView3(path, "*Top", ...)`,
  `IView.GetVisibleEntities2(None, 1)`, select the smallest circular edge, `IDrawingDoc.AddHoleCallout2`, `IDisplayDimension.GetText(1|3)`; text such as
  `<HOLE-SPOT><MOD-DIAM> 0.43 <HOLE-DEPTH> 0.26` / `<MOD-DIAM> 0.25 THRU ALL`, `M6x1.0 - 6H <HOLE-DEPTH> 0.39`, `1/4 NPT`, `0.25 X 0.79 THRU ALL`
  (slot width X overall length). Values are printed in the drawing's units at 2 decimals.
- **Verified live (13):** counterbore blind/thru, hole blind/thru, countersink blind/thru without head clearance, cosmetic taps blind/thru,
  counterbore slot blind/thru, plain slot blind, countersink slot blind/thru without head clearance.
- **Created and read back but NOT verified (2):** pipe taps blind/thru. A Hole Wizard pipe tap cuts a TAPERED bore and there is no independent
  reference geometry for it yet (recorded as `geometry: not_modelled`).
- **Not reachable with the calls tried (56, status `failed_verification`, exact mismatch in the matrix):**
  * near / middle / far countersink treatments on hole, counterbore, tap and pipe-tap families: `NearSideCounterSink` / `FarSideCounterSink` read
    back False after being set (create flow and `ModifyDefinition` flow), `Mid*` has no flag, and no `HoleWizard5` `Value` exposes them; the
    feature is created as the plain base type.
  * countersink variants WITH head clearance (24, 29, 30...): `InitializeHole` always yields the without-head-clearance type 43/44; `HeadClearance`
    and `HeadClearanceType` do not change it for any of the three fastener types.
  * plain taps and thread-through / remove-thread variants: `ThreadDepth` cannot be set in the definition flow; `CosmeticThreadType` set after init
    does not hold (E022), and the plain/thru type is replaced by the cosmetic default.
  * plain through slot (72): `HoleWizard5` returns no feature for ThroughAll with the clearance fastener.
  These are NOT recorded as a "confirmed SOLIDWORKS limitation": they are behaviours of the calls tried; another call sequence may reach them.
- **Advanced Hole (probe only):** `CreateAdvancedHoleElementData(2)` returns an element; `SelectionEntity` takes the face only by DISPATCH_PROPERTYPUTREF
  (`_oleobj_.Invoke(dispid, 0, 8, 0, face)`); `AdvancedHole2` then returns `swAdvancedHoleResults_FailedIncorrectHoleElementParameters` for the
  parameters tried (Standard, FastenerType, Size, EndCondition, BlindDepth, Orientation, Diameter), and `Diameter`/`EndCondition` read back unchanged.
  No Advanced Hole feature was created; it stays unsupported with this evidence.
- **Hazard found and fixed:** after `gencache.EnsureModule` for the 2025 type library, late-bound `app.RevisionNumber` / `GetProcessID` become METHODS
  (typed wrapper); the preflight now accepts both (`com_value`). The cache file I created was removed.
- **Tests:** `tests/test_hole_callout_roundtrip.py` (8), `tests/test_hole_adapter_placement_reference.py` (slot references equal the live volumes),
  `tests/test_hole_wizard_matrix_gate.py`, `tests/test_hole_intent_catalog.py`.

---

<!-- Ported 2026-12-02 from branch claude/charming-brahmagupta-p1yjaw (INDL-AILOT/mti-2d-3d) with the weldment work, original E-numbers kept (the branch's E037-E039 are different entries from this log's E037-E039 and were NOT ported; E040-E050 do not collide). Entries that mention pipeline/materials.py describe the branch's own material module, which was not ported (v8 has pipeline/materials/). -->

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

## E060 — 3D->2D: the side view was planned transposed, and a replication source with the elevation BELOW the plan lost two of its three views

- **Symptom (2026-12-02, A001151E, `115C_ir`, Match-reference replication):** `source view V1 (Front) / V2 (Right) / V3 (Bottom) was not reproduced`; the generated sheet had the plan view in the lower-left corner, the 3.25 x 1.5 elevation squeezed above it, no side view, and every source note floating at its source position with nothing under it. In Standard mode the same part's side view (SOLIDWORKS projects it 1.5 wide x 2.75 tall) overlapped the isometric: the planner had sized it 2.75 x 1.5.
- **Root cause (two):** (1) `planner` took each projected view's size from the *standard-named* view (`*Right` = z by y). A view unfolded from a `*Top` base to the right is the base's neighbour in projection (width = depth, height = the base's height), so for any base that is not `*Front` the rectangle was transposed. (2) `reflayout.apply_reference` (replication) charged a +2 cost when the "top" role was not ABOVE the base (third angle). The source here puts the 3.25 x 1.5 elevation BELOW the plan, which is where SOLIDWORKS unfolds the front elevation of a plan base, so the correct assignment (front=V1, top=V3, right=V2) lost to "front = none".
- **Fix:** `planner.role_dims` (base axes; above/below keeps the base width and shows the depth; beside keeps the base height and shows the depth) used by `_ortho_rects` and by the reference matcher. In replication the side of a projected view only matters when the two projected views have the same silhouette; position, not the label, decides orientation.
- **Result:** all three source views are reproduced (view centre deviation max 0.43 mm); unintended clipping and verbatim-note mismatches fall (see `outputs/solidflow_upgrade/after*/`).
- **Rule:** a projected view's size comes from its base, never from the name of the standard view on that side.
- **Tests:** `test_projected_view_dims_follow_the_base_not_the_standard_view_names`, `test_replication_reproduces_all_three_source_views_with_the_elevation_below_the_plan` (`tests/test_reverse_v9.py`).

## E061 — `IDrawingDoc.AutoDimension` is not a drawing-view auto dimension (probe, no code uses it)

- **Probe (2026-12-02, SOLIDWORKS 2025 SP5, `tools/probe_autodim.py`, a COPY of a generated drawing):** `IDrawingDoc.AutoDimension(swAutodimEntitiesAll, Baseline, Below, Baseline, Right)` with a view selected returns `swAutodimStatusSuccess (0)` and adds no dimension (15 display dimensions before and after, per view unchanged). The status codes (`NoActiveSketch`, `SketchIsEmpty`, `SketchIsOverDefined`, ...) and the parameters show it dimensions an active (drawing) sketch, not a model view.
- **Decision:** the drawing's "auto dimension" is the feature-aware dimensioner (geometry-derived, read-back verified) plus `InsertModelAnnotations3` when the part carries marked dimensions; "auto arrange" is `IModelDocExtension.AlignDimensions(swAlignDimensionType_AutoArrange)` (E-less, validated 2025-11). `AutoDimension` is not wired anywhere: it would report success while doing nothing.
- **Rule:** never treat `Success` from `AutoDimension` as dimensions created; count dimensions before and after.

## E062 — Reference notes were headed with a placeholder line typed onto the sheet

- **Symptom:** Match-reference runs without replication put `REFERENCE NOTES FROM SOURCE DRAWING (<file>); FOR REVIEW:` at the top of the notes block (spec 02: never substitute a placeholder or summary for the actual notes).
- **Fix:** the block holds only the source's note text, verbatim; provenance stays in `reference/resolution.json`, the extraction and the replication report. `replicate.placeholder_notes` scans every placed note (all sheets) for placeholder wording and fails the part as `needs_review` (a phrase the source itself prints is its own text and is not flagged).
- **Tests:** `test_reference_notes_block_has_only_the_source_text_no_heading`, `test_placeholder_wording_is_flagged_but_the_sources_own_text_is_not`, `test_placeholder_note_blocks_a_verified_status`.

## E063 — A scan label was set too large for its box and ran off the sheet ("MODEL No. 90 B")

- **Symptom:** the title block's `MODEL No. 90 B` note rendered past the right page edge (`clipped / off-sheet text`, R-clipping high). `note_height_pt` sized notes from the OCR box HEIGHT only; a scan's lettering box is taller than the sheet font is wide.
- **Fix:** also fit the longest line into the source box width (glyph ~0.55 x height; 3 pt floor). Text the SOURCE prints at its own page edge (e.g. CHARTPAK LEEDS, MASS. SPH 10732) is reported as `source_clipping` (inherited, medium) and still blocks `verified`, never silently passed or moved.
- **Tests:** `test_note_font_is_fitted_into_the_source_box_width_so_a_border_label_is_not_clipped`, `test_text_at_the_sources_own_page_edge_is_an_inherited_clip_not_a_defect`.

## E064 — Vertical linear dimensions read sideways; `SetBrokenLeader2(…, 4)` and the document text-style preference do nothing useful

- **Symptom (v9, A001151E):** every vertical dimension was printed rotated 90 degrees (spec 05 requires horizontal text). `Standards.apply_leader_style` treated linear dimensions as "not applicable".
- **Probe (2026-12-02, SOLIDWORKS 2025 SP5, `tools/probe_dimtext.py`, throw-away drawing on a copy):** `IDisplayDimension.GetBrokenLeader2` reads -1 on a new linear dimension (document default). After `OffsetText = True`, `SetBrokenLeader2(False, 1|2|3)` reads back 1|2|3. `SetBrokenLeader2(False, 4)` (swSolidLeaderHorizontalText) returns True but reads back -1, so it is not trusted. `IModelDocExtension.SetUserPreferenceInteger(372 swDetailingDimensionTextAndLeaderStyle, v)` returns False for every v.
- **Fix:** `engine._horizontalize_vertical_dims`: document toggle `swDetailingDimOffsetText` (239), then per vertical dimension the dimensioner created `OffsetText = True` + `SetBrokenLeader2(False, 2)` (broken leader, horizontal text), read back, and the EXPORTED PDF's text direction is checked (`fidelity_report.rotated_dimension_texts`): a read-back that did not turn the text still fails.
- **Rule:** a dimension API call is proven by the read-back AND by the exported PDF, never by its return value.
- **Tests:** `test_vertical_dimensions_that_still_read_sideways_in_the_pdf_fail_even_when_the_api_read_back`; live: A001151E, 6 vertical dimensions applied, 0 rotated in the PDF.

## E065 — Hidden lines: `SetDisplayMode3` values and what proves they exported

- **Probe:** `swDisplayMode_e` in the installed `swconst.tlb`: swWIREFRAME 0, **swHIDDEN_GREYED 1 (hidden lines shown, dashed)**, **swHIDDEN 2 (removed)**, swSHADED 3. The v9 code already used 2 for "removed"; 1 is "visible". `IView.SetDisplayMode3(UseParent=False, Mode, Faceted=False, Edges=False)` returns True and `GetDisplayMode2()` reads back the mode.
- **Fix:** `DrawingDoc.set_hidden_lines(role, visible)` per view (selective: `fidelity.hidden_policy` picks the views that must show a blind / counterbored / intersecting bore or a bore that opens on the far side of a face-on view); the exported PDF is parsed (`fidelity.dashed_strokes_in_rect`) so a mode that read back but exported no dashed strokes fails (`HIDDEN_GEOMETRY_NOT_RENDERED`). No sketch geometry is ever drawn to imitate hidden edges.
- **Tests:** `test_hidden_lines_only_where_a_nontrivial_hole_must_be_seen`, `test_a_blind_hole_opening_on_the_far_side_of_a_face_on_view_needs_hidden_lines_there`, `test_report_fails_hidden_geometry_that_read_back_but_exported_nothing`; live: A001151E lower view 38 dashed strokes in the PDF.

## E066 — Notes attached to features: select the edge, then `InsertNote`

- **API facts (type library `sldworks.tlb`, probed on 2025 SP5):** `IAnnotation.SetLeader3(LeaderStyle, LeaderSide, SmartArrowHeadStyle, Perpendicular, AllAround, Dashed)`, `SetAttachedEntities`, `GetAttachedEntityCount3`, `GetLeader`, `GetLeaderCount` exist. `IModelDoc2.InsertNote` called while a view edge is selected makes SOLIDWORKS attach a leader to it (the v8 code cleared the selection for exactly that reason).
- **Fix:** `DrawingDoc.add_note(..., anchor_ent=edge)` selects the edge (`IEntity.Select4`), inserts the note verbatim, and reads back `GetAttachedEntityCount3() > 0` and `GetLeader()`; `reverse/anchors.py` finds the edge (a hole's circle in a view that looks along its axis; for a surface note the silhouette edge of the view nearest the source note). `fidelity.match_notes` ties each note to holes by drill diameter, C'BORE / THRU / thread wording and the model's own construction, depth and quantity; conflicts are reported (`NOTE_MODEL_CONFLICT`), never corrected. A required note without an attached leader is `DETACHED_REQUIRED_LEADER` (P0).
- **Tests:** `test_each_machining_note_finds_its_own_holes_from_the_models_construction`, `test_a_note_that_disagrees_with_the_model_is_flagged_never_corrected`; live: all four machining notes of A001151E attached (1 entity + leader each).

## E067 — Angled reference plane: `InsertRefPlane` returns a plane that is NOT tilted unless the selection marks are right (2026-12-09)

- **Symptom.** `FeatureManager.InsertRefPlane(Coincident, 0, <angle>, rad, 0, 0)` on a sketch line + a base plane returned a feature in
  most selection/constraint combinations, but the plane was identical to the base plane (its transform unchanged). Distance (8) as the
  second constraint made it an offset instead. A first live attempt "succeeded" and was wrong.
- **Root cause.** The angle constraint is `16`. It is missing from the `swRefPlaneReferenceConstraints_e` listing of this install
  (Parallel 1, Perpendicular 2, Coincident 4, Distance 8, Tangent 32, ...) but accepted. It only takes effect when the hinge line is
  selected with **mark 0** and the plane it is angled from with **mark 1** (line first), constraints `(Coincident, 0, Angle, radians)`.
  Any other order or mark pair gives an untilted plane. Verified on SolidWorks 2025 SP5 by reading `IRefPlane.Transform`.
- **Direction.** The rotation is right-handed about the hinge line's direction (start -> end): a line along +Y rotating the Right plane by
  +40 deg leans its normal toward -Z. The compiler draws the hinge along `n0 x tilt`, so the normal leans toward `tilt`.
- **Fix / rule.** `_SW.datum` (compile_solidworks.py): sketch the hinge on a plane parallel to the base through the datum origin, select
  line (mark 0) + base plane (mark 1), `InsertRefPlane(4, 0, 16, rad, 0, 0)`, then READ BACK the plane (`IRefPlane.Transform` rows u, v, n,
  origin): its normal must equal the plan's up to sign and the plan's origin must lie on it, otherwise undo and fail the feature. A
  sketch on the plane maps points with `ModelToSketchTransform`, never an assumed orientation.
- **Tests.** `tests/test_ir_datum.py` (model + CadQuery reference); the live SolidWorks build of `tests/golden/ir/datum_branch.json` and of
  the user's inclined-branch drawing: `docs/test-reports/2026-12-09-reference-planes.md`.
