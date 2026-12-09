# Reference planes (datum) for inclined and oblique features: design

Date: 2026-12-09. Branch `ImprovementsV12`. Status: implemented; live evidence in
`docs/test-reports/2026-12-09-reference-planes.md`.

## Problem

A drawing with an inclined branch (a 40 deg tube leaving a vertical column) could not be built. The
planner marked the three features that make the branch `unsupported`: "arbitrary oblique drilling",
"an oblique sketch plane or arbitrary-axis cylinder, neither expressible by the available plane and
axis references", and the trim "that depends on the unsupported inclined branch". Every IR start
reference was a base plane or an axis-aligned face, so nothing could be sketched square to a slanted
axis. A SolidWorks designer solves this in one move: insert a reference plane at an angle, sketch on it.

## Decision

Teach the pipeline the same move. A new IR feature, **`datum`**, is a reference plane (it adds no
material); a prism may start on it (`on: "datum(F###)"`). An unsupported-because-oblique feature is no
longer unsupported: the planner builds a datum square to the feature axis and sketches the feature on it.

### IR (`pipeline/ir/model.py`)

```json
{"kind": "datum", "id": "F005", "base": "plane(right)", "tilt": "+Z",
 "angle": "D015", "through": ["D008", "D007", "D003 + D016"]}
```

* `base`: `plane(front|top|right)`; its normal is n0 (+Z, +Y, +X).
* `tilt`: the signed global axis the normal leans toward (perpendicular to n0). **Signless by
  construction**: the drawing's printed angle goes in as printed (0 < angle <= 90), the lean direction
  is named, never a rotation sign. This removes the main failure mode of an LLM writing `-40`.
* Frame (`datum_frame`): `n = cos(a) n0 + sin(a) tilt`, `v = -sin(a) n0 + cos(a) tilt`, `u = v x n`
  (right-handed). `through` is a GLOBAL point on the plane and the origin of its local (u, v).
* A prism on a datum: `offset` 0, finite `depth` along +n, both `add` and `cut` go along +n; (u, v) are
  LOCAL to the datum. Circle, rect and polygon profiles are compiled in SolidWorks (slot, path, tube
  are not, and fail with a message). Never `thru`, never patterned. To start somewhere else along the
  axis, put another datum through the new point.
* Gate 1 findings (errors, so a bad datum is rejected before any build): `datum_frame` (tilt along
  the base normal), `datum_angle`, `datum_offset`, `datum_thru`, `datum_missing`, `datum_start` (only
  prisms start on a datum).
* Grounding: angle and `through` are expressions over D-IDs (the existing `sin/cos/tan` grammar);
  a length along the axis is e.g. `D017 / cos(D015) + D013`.

### CadQuery reference (`cq_runtime.py`, `compile_cadquery.py`)

`Model.datum` stores the frame; `_prism_on_datum` builds a `cq.Plane(origin, xDir=u, normal=n)`
workplane and reuses the shared profile drawing (`_draw_profile`, extracted from `prism` with no
behaviour change). The feature map gains `datums`. Scripts stay deterministic.

### SolidWorks (`compile_solidworks.py`)

`datum`: exactly the designer's move, no invented API.

1. Sketch a 10 mm hinge line through the plane's origin on a plane parallel to the base plane (an
   offset plane via the existing `sketch_at`), running along `n0 x tilt` so the right-hand rotation
   leans the normal toward `tilt`.
2. Select the hinge line (mark 0) and the base plane (mark 1), then
   `FeatureManager.InsertRefPlane(Coincident, 0, Angle, radians, 0, 0)`. **Angle = 16**: it is missing
   from the swconst enum in this install but accepted by the call (verified live on SolidWorks 2025
   SP5; selecting with other marks or constraints returns a plane that is silently NOT tilted, which is
   why the compiler reads the result back).
3. Read `IRefPlane.Transform` (rows u, v, n, then the origin) and check: its normal equals the plan's
   normal up to sign, and the plan's origin lies on the plane (1e-6 m). A wrong read-back undoes the
   plane and fails the feature honestly (rule 16 in spirit: never trust the return value).

`prism_on_datum`: open a sketch on the plane, map every plan point plan -> model -> sketch through
`ISketch.ModelToSketchTransform` (never an assumed axis orientation), extrude/cut for the depth, flip
if the plane's normal opposes the plan's, and keep the existing volume check against the CadQuery
reference (`with_retry`). Hinge sketches and datum sketches are construction aids: they are not part of
the "fully defined" practice count.

### Planner (`pipeline/planner.py`)

New `REFERENCE PLANES` section: when a feature is inclined/oblique, build a datum square to its axis
and sketch on it; how to choose base plane + tilt for a printed angle ("40 deg above horizontal toward
+X" -> base `plane(right)`, tilt `+Z`, angle 40; an angle from the other axis is 90 minus it);
`unsupported` is no longer allowed for it.

## Out of scope (recorded, not hidden)

Holes and Hole Wizard on a datum, patterns of datum features, slot/path/tube profiles on a datum,
datums chained off other datums or faces (only base planes), threads, and any change to the 3D -> 2D
(reverse) pipeline.

## Tests

`tests/test_ir_datum.py`: frame math (right-handed, orthonormal), every Gate 1 rule, CadQuery
reference on the golden `tests/golden/ir/datum_branch.json` (extents, volumes, point sampling that
proves the bore is inclined), deterministic script. Live: the golden plan and the user's drawing built
in SolidWorks with per-feature volume agreement (test report).
