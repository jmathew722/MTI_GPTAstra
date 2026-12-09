"""Reference planes (IR kind "datum", 2026-12-09): the way to build an inclined or oblique feature.

The model, the checks, the CadQuery reference on the golden DATUM-BRANCH-001 plan, and the emitted
script. The native SolidWorks build is verified live (tests below are skipped without SolidWorks);
the live result is recorded in docs/test-reports/2026-12-09-reference-planes.md.
"""
import copy
import json
import math
from pathlib import Path

import pytest

from pipeline.ir.model import BuildPlan, Datum, datum_frame

GOLDEN = Path(__file__).parent / "golden" / "ir"


def load(name="datum_branch"):
    g = json.loads((GOLDEN / f"{name}.json").read_text(encoding="utf-8"))
    return g["plan"], {k: float(v) for k, v in g["dims"].items()}


def plan_with(mutate):
    raw, dims = load()
    raw = copy.deepcopy(raw)
    mutate(raw)
    return BuildPlan.model_validate(raw), dims


def errors(plan, dims):
    return {f.code for f in plan.check(dims) if f.severity == "error"}


# --- the frame ---------------------------------------------------------------- #
def test_frame_right_plane_leaned_toward_z():
    o, u, v, n = datum_frame("plane(right)", "+Z", 40.0, (7.5, 3.0, 3.17))
    assert o == (7.5, 3.0, 3.17)
    assert n == pytest.approx((math.cos(math.radians(40)), 0.0, math.sin(math.radians(40))))
    assert v == pytest.approx((-math.sin(math.radians(40)), 0.0, math.cos(math.radians(40))))
    assert u == pytest.approx((0.0, 1.0, 0.0))


@pytest.mark.parametrize("base,tilt", [("plane(front)", "+X"), ("plane(front)", "-Y"), ("plane(top)", "+Z"),
                                       ("plane(top)", "-X"), ("plane(right)", "+Y"), ("plane(right)", "-Z")])
def test_frame_is_right_handed_orthonormal(base, tilt):
    _, u, v, n = datum_frame(base, tilt, 33.0, (0, 0, 0))
    dot = lambda a, b: sum(x * y for x, y in zip(a, b))   # noqa: E731
    assert dot(u, u) == pytest.approx(1) and dot(v, v) == pytest.approx(1) and dot(n, n) == pytest.approx(1)
    assert dot(u, v) == pytest.approx(0, abs=1e-12) and dot(u, n) == pytest.approx(0, abs=1e-12)
    cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    assert cross == pytest.approx(n)      # u x v = n


def test_frame_rejects_a_tilt_along_the_base_normal():
    with pytest.raises(ValueError, match="perpendicular"):
        datum_frame("plane(right)", "+X", 40.0, (0, 0, 0))


# --- plan checks ---------------------------------------------------------------- #
def test_golden_plan_is_clean():
    raw, dims = load()
    plan = BuildPlan.model_validate(raw)
    assert not [f for f in plan.check(dims) if f.severity == "error"]
    assert isinstance(plan.feature("F005"), Datum)


def test_angle_must_be_between_zero_and_ninety():
    plan, dims = plan_with(lambda r: next(f for f in r["features"] if f["id"] == "F005").update(angle="D011 * 20"))
    assert "datum_angle" in errors(plan, dims)


def test_tilt_along_the_base_normal_is_an_error():
    plan, dims = plan_with(lambda r: next(f for f in r["features"] if f["id"] == "F005").update(tilt="+X"))
    assert "datum_frame" in errors(plan, dims)


def test_offset_on_a_datum_is_an_error():
    plan, dims = plan_with(lambda r: next(f for f in r["features"] if f["id"] == "F006").update(offset="D003"))
    assert "datum_offset" in errors(plan, dims)


def test_thru_on_a_datum_is_an_error():
    plan, dims = plan_with(lambda r: next(f for f in r["features"] if f["id"] == "F008").update(depth="thru"))
    assert "datum_thru" in errors(plan, dims)


def test_a_feature_on_a_missing_datum_is_an_error():
    def drop(r):
        r["features"] = [f for f in r["features"] if f["id"] != "F005"]
    plan, dims = plan_with(drop)
    assert errors(plan, dims) & {"dangling_ref", "datum_missing"}


def test_a_hole_cannot_start_on_a_datum():
    def mutate(r):
        next(f for f in r["features"] if f["id"] == "F009").update(on="datum(F005)")
    plan, dims = plan_with(mutate)
    assert "datum_start" in errors(plan, dims)


def test_angle_negative_is_an_error():
    plan, dims = plan_with(lambda r: next(f for f in r["features"] if f["id"] == "F005").update(angle="0 - D015"))
    assert "datum_angle" in errors(plan, dims)


# --- the CadQuery reference ------------------------------------------------------ #
cq = pytest.importorskip("cadquery")


def test_reference_builds_the_inclined_branch():
    from pipeline.ir.compile_cadquery import build
    raw, dims = load()
    r = build(BuildPlan.model_validate(raw), dims)
    fm = r.feature_map
    assert fm["skipped"] == {}
    assert fm["datums"]["F005"]["angle"] == 40
    va = fm["volume_after"]
    assert va["F006"] > va["F004"]                  # the branch adds material
    assert va["F007"] < va["F006"]                  # the vertical trim removes some of it
    assert va["F008"] < va["F007"]                  # the bore removes material along the datum normal
    # trimmed at 2.710 from the column axis (x = 7.5 + 2.71); the plate ends at 10
    assert fm["bbox"][3] == pytest.approx(7.5 + 2.71, abs=1e-4)
    # the branch top: 2.42 above the plate + 2.71 tan(40) rise + radius / cos(40) at the trim plane
    top = 0.75 + 2.42 + 2.71 * math.tan(math.radians(40)) + (1.49 / 2) / math.cos(math.radians(40))
    assert fm["bbox"][5] == pytest.approx(top, abs=2e-3)


def test_branch_bore_axis_is_inclined_not_vertical_or_horizontal():
    """Point-sample the reference (drawing units): air along the 40 deg bore axis, wall beside it, and
    the bore is not horizontal (a horizontal bore would be open at the same x, 2 inches out)."""
    from pipeline.ir.compile_cadquery import build
    raw, dims = load()
    m = build(BuildPlan.model_validate(raw), dims).model
    c, s = math.cos(math.radians(40)), math.sin(math.radians(40))
    p0 = (7.5, 3.0, 0.75 + 2.42)                     # where the branch axis meets the column axis
    at = lambda t, off: (p0[0] + t * c - off * s, 3.0, p0[2] + t * s + off * c)   # noqa: E731
    assert not m.contains(*at(2.0, 0.0))             # on the axis, inside the bore: air
    assert m.contains(*at(2.0, 0.62))                # .62 off-axis: in the wall (bore r .50 < .62 < tube r .745)
    assert m.contains(*at(2.0, -0.62))
    assert not m.contains(*at(1.5, 0.3))             # still inside the bore


def test_script_names_the_datum_and_is_deterministic():
    from pipeline.ir.compile_cadquery import emit_script
    raw, dims = load()
    plan = BuildPlan.model_validate(raw)
    a, b = emit_script(plan, dims), emit_script(plan, dims)
    assert a == b
    assert "m.datum('F005', base='plane(right)', tilt='+Z', angle=40, through=(7.5, 3, 3.17))" in a
    assert "on='datum(F005)'" in a
