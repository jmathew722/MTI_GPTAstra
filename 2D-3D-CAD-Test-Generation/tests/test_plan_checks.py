"""Plan self-checks (spec docs/superpowers/specs/2026-11-23-plan-self-checks-design.md). No API."""
import json
from pathlib import Path

import pytest

from pipeline.ir import plan_checks as pc
from pipeline.ir.model import BuildPlan
from pipeline.schema import DrawingData

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests" / "golden" / "ir"


def drawing(dims: dict, types: dict | None = None, units="inch", **rel) -> DrawingData:
    """DrawingData with one dimension per entry; types: {id: type or (type, applies_to, extra...)}."""
    out = []
    for i, v in dims.items():
        t = (types or {}).get(i, "linear")
        t, applies, extra = (t, "", {}) if isinstance(t, str) else (t[0], t[1], t[2] if len(t) > 2 else {})
        out.append({"id": i, "type": t, "value": v, "unit": units, "applies_to": applies, "view": "front", **extra})
    return DrawingData.model_validate({"units": units, "dimensions": out, "relationships": rel, "confidence": 0.9})


def plan(features, origin="axis_end", units="inch") -> BuildPlan:
    return BuildPlan.model_validate({"part": "T", "frame": {"origin_kind": origin, "units": units},
                                     "features": features})


def shaft(outer):
    return {"kind": "revolve", "id": "F001", "outer": [{"z": z, "r": r} for z, r in outer]}


STEPPED = [("0", "D001 / 2"), ("D003", "D001 / 2"), ("D003", "D002 / 2"), ("D004", "D002 / 2")]


def codes(findings, severity="warning"):
    return sorted((f.code, f.feature) for f in findings if f.severity == severity)


# --------------------------------------------------------------------------- unused dims
def test_unused_dimension_is_reported_with_its_value_type_and_view():
    dims = {"D001": 2.0, "D002": 1.0, "D003": 0.5, "D004": 3.0, "D005": 1.75}
    m = drawing(dims, {"D001": "diameter", "D002": "diameter", "D005": "diameter"})
    f = pc.check_unused(plan([shaft(STEPPED)]), dims, m)
    assert [x.feature for x in f] == ["D005"]
    assert f[0].message == "D005 Ø1.75 (diameter, front view) is not used by any feature"


def test_unused_exclusions_reference_derived_tolerance_and_notes():
    dims = {"D001": 2.0, "D002": 1.0, "D003": 0.5, "D004": 3.0,
            "D005": 7.7, "D006": 8.8, "D007": 0.002, "D008": 9.9, "D009": 6.6, "D010": 0.03}
    m = drawing(dims, {"D001": "diameter", "D002": "diameter",
                       "D005": ("linear", "", {"is_reference": True}),
                       "D007": ("linear", "shoulder_perpendicularity", {"gdt_symbol": "perpendicularity"}),
                       "D008": ("linear", "", {"view": "title block"}),
                       "D009": ("depth", "minimum_hardened_case_depth"),
                       "D010": ("linear", "", {"resolution_required": True})},
                derived_dimension_ids=["D006"])
    assert pc.check_unused(plan([shaft(STEPPED)]), dims, m) == []


def test_unused_value_realized_another_way_is_explained():
    """A chain total (station spacing), a radius as a diameter, a value within printed precision."""
    dims = {"D001": 2.0, "D002": 1.0015, "D003": 0.5, "D004": 3.0,
            "D005": 2.5, "D006": 1.0, "D007": 0.25}
    m = drawing(dims, {"D001": "diameter", "D002": "diameter", "D007": "radial"})
    assert pc.check_unused(plan([shaft(STEPPED)]), dims, m) == []


def test_unused_hole_values_from_callouts_and_patterns_are_explained():
    """Screw size consumed by a hole spec; Cartesian TYP coordinates of a circular pattern."""
    dims = {"D001": 6.0, "D002": 1.0, "D003": 1.938, "D004": 0.25, "D005": 1.678, "D006": 0.969, "D007": 0.281}
    m = drawing(dims, {"D001": "diameter", "D004": ("linear", "nominal_socket_head_cap_screw_size"),
                       "D007": "diameter"})
    m.hole_callouts.append(_callout(0.281))
    feats = [shaft([("0", "D001 / 2"), ("D002", "D001 / 2")]),
             {"kind": "hole", "id": "F002", "on": "face(F001,+Z)", "u": "0", "v": "-D003",
              "spec": {"type": "thru", "d": "0.281"}, "justification": "SHCS chart"},
             {"kind": "pattern", "id": "F003", "seed": "F002", "mode": "circular", "count": "3"}]
    assert pc.check_unused(plan(feats), dims, m) == []


def _callout(d):
    from pipeline.schema import HoleCallout
    return HoleCallout.model_validate({"id": "H001", "type": "thru", "diameter": d})


def test_unused_angle_realized_as_a_trig_factor_is_explained():
    dims = {"D001": 2.0, "D002": 1.0, "D003": 0.5, "D004": 3.0, "D005": 30.0}
    m = drawing(dims, {"D001": "diameter", "D002": "diameter", "D005": "angular"})
    outer = [("0", "D001 / 2"), ("D003", "D001 / 2"), ("D003 + (D001 - D002) / 2 * 1.7320508075688772", "D002 / 2"),
             ("D004", "D002 / 2")]
    assert pc.check_unused(plan([shaft(outer)]), dims, m) == []
    assert [f.feature for f in pc.check_unused(plan([shaft(STEPPED)]), dims, m)] == ["D005"]


# --------------------------------------------------------------------------- turned profile
def test_turned_diameter_unmatched_names_the_closest_station():
    """The shoulder was turned to the bore's value: the printed Ø1.25 matches no station."""
    dims = {"D001": 2.0, "D002": 1.0, "D003": 0.5, "D004": 3.0, "D005": 1.25}
    m = drawing(dims, {"D001": "diameter", "D002": "diameter", "D005": "diameter"})
    f = pc.run_checks(plan([shaft(STEPPED)]), dims, m)
    assert codes(f) == [("turned_diameter", "D005")]      # not also reported as unused
    assert "closest turned diameter is Ø1" in f[0].message


def test_swapped_diameter_and_length_are_reported():
    dims = {"D001": 2.0, "D002": 1.0, "D003": 0.5, "D004": 3.0}
    m = drawing(dims, {"D001": "diameter", "D002": "diameter"})
    swapped = [("0", "D001 / 2"), ("D002", "D001 / 2"), ("D002", "D003 / 2"), ("D004", "D003 / 2")]
    f = pc.check_turned(plan([shaft(swapped)]), dims, m)
    assert ("turned_swap", "D002") in codes(f) and ("turned_swap", "D003") in codes(f)


def test_chamfer_station_between_two_diameters_is_not_a_swap():
    dims = {"D001": 2.0, "D002": 1.0, "D003": 0.5, "D004": 3.0}
    m = drawing(dims, {"D001": "diameter", "D002": "diameter"})
    outer = [("0", "D001 / 2"), ("D003", "D001 / 2"), ("D003 + (D001 - D002) / 2", "D002 / 2"), ("D004", "D002 / 2")]
    assert pc.check_turned(plan([shaft(outer)]), dims, m) == []


def test_axial_length_that_is_no_station_spacing_is_reported():
    dims = {"D001": 2.0, "D002": 1.0, "D003": 0.5, "D004": 3.0, "D005": 0.7}
    m = drawing(dims, {"D001": "diameter", "D002": "diameter"})
    outer = [("0", "D001 / 2"), ("D003", "D001 / 2"), ("D003", "D002 / 2"), ("D004 + D003 - D005", "D002 / 2"),
             ("D004 + D003 - D005", "D001 / 2"), ("D004", "D001 / 2")]
    # D005 (0.7) only shifts a shoulder by D003 - D005: it is no spacing and no position from an end
    f = pc.check_turned(plan([shaft(outer)]), dims, m)
    assert codes(f) == [("turned_axial", "D005")]


def test_prismatic_part_skips_the_turned_checks():
    dims = {"D001": 2.0, "D002": 1.0, "D003": 0.5}
    m = drawing(dims, {"D003": "diameter"})
    p = plan([{"kind": "prism", "id": "F001", "profile": {"shape": "rect", "w": "D001", "h": "D002"}, "depth": "D002"}],
             origin="corner")
    assert pc.check_turned(p, dims, m) == []


# --------------------------------------------------------------------------- overall size / containment
def fmap(bbox, base=None, starts=None):
    return {"bbox": bbox, "base": {"fid": "F001", "bbox": base or bbox}, "starts": starts or {}}


def test_overall_length_shorter_than_the_drawing_is_reported():
    dims = {"D001": 2.0, "D002": 1.0, "D003": 0.5, "D004": 3.0, "D005": 3.5}
    m = drawing(dims, {"D001": "diameter", "D002": "diameter", "D005": ("linear", "overall_length")})
    p = plan([shaft(STEPPED)])
    f = pc.check_overall(p, dims, m, fmap([-1, -1, 0, 1, 1, 3.0]))
    assert codes(f) == [("overall_size", "D005")]
    assert pc.check_overall(p, {**dims, "D005": 3.0}, m, fmap([-1, -1, 0, 1, 1, 3.0])) == []


def test_body_larger_than_every_dimension_is_reported():
    dims = {"D001": 2.0, "D002": 1.0}
    m = drawing(dims)
    p = plan([{"kind": "prism", "id": "F001", "profile": {"shape": "rect", "w": "2 * D001", "h": "D002"},
               "depth": "D002"}], origin="corner")
    assert codes(pc.check_overall(p, dims, m, fmap([0, 0, 0, 5.0, 1, 1]))) == [("overall_size", "D001")]
    # a chain of two printed dims is fine (2.0 + 1.0)
    assert pc.check_overall(p, dims, m, fmap([0, 0, 0, 3.0, 1, 1])) == []


def _tie_rod():
    """A turned tie rod shaped like dev part SB11780 (synthetic values): collar, neck, body, neck,
    collar; a flat keyway cut whose floor sits outside the neck radius."""
    dims = {"D001": 2.5, "D002": 40.0, "D003": 38.0, "D004": 1.0, "D005": 1.0, "D006": 1.75,
            "D007": 0.5, "D008": 2.2}
    m = drawing(dims, {"D001": "diameter", "D006": "diameter"})
    outer = [("0", "D001 / 2"), ("D004", "D001 / 2"), ("D004", "D006 / 2"), ("D004 + D005", "D006 / 2"),
             ("D004 + D005", "D001 / 2"), ("D004 + D003 - D005", "D001 / 2"), ("D004 + D003 - D005", "D006 / 2"),
             ("D004 + D003", "D006 / 2"), ("D004 + D003", "D001 / 2"), ("D002", "D001 / 2")]
    return dims, m, outer


def _keyway(offset, depth):
    return {"kind": "prism", "id": "F002", "op": "cut", "on": "plane(front)", "offset": offset,
            "profile": {"shape": "rect", "w": "D001", "h": "D007", "u": "D008 - D001 / 2", "v": "-D007 / 2"},
            "depth": depth}


def test_overlong_flat_across_the_necks_is_a_containment_warning():
    dims, m, outer = _tie_rod()
    p = plan([shaft(outer), _keyway("-D004", "D002 + 2 * D004")])
    f = pc.check_overall(p, dims, m, fmap([-1.25, -1.25, 0, 1.25, 1.25, 40.0], starts={
        "F002": {"axis": "Z", "coord": -1.0, "dir": 1, "thru": False}}))
    assert codes(f) == [("containment", "F002")]
    assert "separate pieces" in f[0].message


def test_flat_between_the_shoulders_is_fine():
    dims, m, outer = _tie_rod()
    p = plan([shaft(outer), _keyway("D004 + D005", "D003 - 2 * D005")])
    assert pc.check_overall(p, dims, m, fmap([-1.25, -1.25, 0, 1.25, 1.25, 40.0], starts={
        "F002": {"axis": "Z", "coord": 2.0, "dir": 1, "thru": False}})) == []


def test_full_length_cut_on_a_plain_bar_is_info_only():
    """The planner is told to overshoot cuts that break through: legitimate, recorded only."""
    dims = {"D001": 2.5, "D002": 40.0, "D007": 0.5, "D008": 2.2, "D004": 1.0}
    m = drawing(dims, {"D001": "diameter"})
    p = plan([shaft([("0", "D001 / 2"), ("D002", "D001 / 2")]), _keyway("-D004", "D002 + 2 * D004")])
    f = pc.check_overall(p, dims, m, fmap([-1.25, -1.25, 0, 1.25, 1.25, 40.0], starts={
        "F002": {"axis": "Z", "coord": -1.0, "dir": 1, "thru": False}}))
    assert codes(f) == [] and codes(f, "info") == [("containment", "F002")]


SB11780_RUN = ROOT / "output" / "sw2024_check" / "combined" / "SB11780"


@pytest.mark.skipif(not (SB11780_RUN / "plan.json").exists(), reason="saved SB11780 run not on this machine")
def test_saved_sb11780_plan_flags_its_overlong_keyway():
    from run_models import resolve_unknowns
    raw = json.loads((SB11780_RUN / "SB11780_extraction.json").read_text(encoding="utf-8"))
    resolve_unknowns(raw, "SB11780")
    saved = json.loads((SB11780_RUN / "plan.json").read_text(encoding="utf-8"))
    fm = json.loads((SB11780_RUN / "feature_map.json").read_text(encoding="utf-8"))
    f = pc.run_checks(BuildPlan.model_validate(saved["plan"]), saved["dims"], DrawingData.model_validate(raw), fm)
    assert codes(f) == [("containment", "F002")]


# --------------------------------------------------------------------------- golden plans
# dimension types of the golden plans, read from each plan's _checked_against note
GOLDEN_TYPES = {
    "A040911E": {"D001": "diameter", "D002": "diameter", "D007": "depth",
                 "D008": ("linear", "socket_head_cap_screw_size"), "D010": "depth"},
    "A040921E": {"D001": "diameter", "D002": "diameter", "D005": "depth"},
    "SB11033": {"D001": ("linear", "overall_length", {"is_reference": True}), "D005": "diameter",
                "D006": "diameter", "D007": "diameter", "D008": ("diameter", "bolt_circle", {"is_reference": True}),
                "D009": "diameter", "D011": "radial", "D012": "radial"},
    "SB11780": {"D001": ("diameter", "stock", {"is_reference": True}), "D006": "diameter",
                "D009": "radial", "D010": "radial"},
    "radial_demo": {"D001": "diameter", "D003": "diameter", "D007": "angular"},
}


@pytest.mark.parametrize("name", sorted(p.stem for p in GOLDEN.glob("*.json")))
def test_golden_plans_raise_no_warnings(name):
    pytest.importorskip("cadquery")
    from pipeline.ir.compile_cadquery import build
    g = json.loads((GOLDEN / f"{name}.json").read_text(encoding="utf-8"))
    p = BuildPlan.model_validate(g["plan"])
    m = drawing(g["dims"], GOLDEN_TYPES.get(name), units=p.frame.units)
    fm = build(p, g["dims"], strict=False).feature_map
    f = pc.run_checks(p, g["dims"], m, fm)
    assert codes(f) == [], [x.message for x in f]


# --------------------------------------------------------------------------- retry wiring
class FakeReplan:
    def __init__(self, result):
        self.calls, self.result = [], result

    def __call__(self, history):
        self.calls.append(history)
        return self.result


def _built(p, dims, tmp_path, name="first"):
    from pipeline.ir_pipeline import gate_and_build
    return gate_and_build(p, dims, {}, frozenset(), tmp_path)


def test_retry_feeds_findings_back_once_and_adopts_the_fixed_plan(tmp_path):
    pytest.importorskip("cadquery")
    from pipeline.ir_pipeline import save_plan, self_check
    from pipeline.planner import PlanResult
    dims, m, outer = _tie_rod()
    bad = plan([shaft(outer), _keyway("-D004", "D002 + 2 * D004")])
    good = plan([shaft(outer), _keyway("D004 + D005", "D003 - 2 * D005")])
    save_plan(tmp_path, dims, frozenset(), bad)
    b = _built(bad, dims, tmp_path)
    fake = FakeReplan(PlanResult(good, attempts=1))
    b2, rep, extra = self_check(bad, b, m, dims, {}, frozenset(), tmp_path, fake)
    assert len(fake.calls) == 1 and extra == 1
    assert "[containment] F002" in fake.calls[0][0] and "Your previous plan" in fake.calls[0][0]
    assert rep["retried"] and rep["outcome"].startswith("adopted") and rep["after"] == []
    assert [f["code"] for f in rep["first"]] == ["containment"]
    assert b2.plan.feature("F002").offset == "D004 + D005"
    assert (tmp_path / "plan_attempt1.json").exists()
    assert json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))["plan"]["features"][1]["offset"] == "D004 + D005"


def test_a_failed_retry_keeps_the_first_plan(tmp_path):
    pytest.importorskip("cadquery")
    from pipeline.ir_pipeline import save_plan, self_check
    from pipeline.planner import PlanResult
    dims, m, outer = _tie_rod()
    bad = plan([shaft(outer), _keyway("-D004", "D002 + 2 * D004")])
    save_plan(tmp_path, dims, frozenset(), bad)
    b = _built(bad, dims, tmp_path)
    for result in (PlanResult(None, attempts=1, error="no tool call"), PlanResult(bad, attempts=1, error="gate1")):
        fake = FakeReplan(result)
        b2, rep, extra = self_check(bad, b, m, dims, {}, frozenset(), tmp_path, fake)
        assert b2 is b and len(fake.calls) == 1 and rep["outcome"].startswith("kept the first plan")
    assert not (tmp_path / "plan_attempt1.json").exists()


def test_no_retry_without_warnings_and_none_when_disabled(tmp_path, monkeypatch):
    pytest.importorskip("cadquery")
    from pipeline.ir_pipeline import self_check
    dims, m, outer = _tie_rod()
    good = plan([shaft(outer), _keyway("D004 + D005", "D003 - 2 * D005")])
    bad = plan([shaft(outer), _keyway("-D004", "D002 + 2 * D004")])
    fake = FakeReplan(None)
    _, rep, extra = self_check(good, _built(good, dims, tmp_path), m, dims, {}, frozenset(), tmp_path, fake)
    assert fake.calls == [] and extra == 0 and not rep["retried"]
    monkeypatch.setenv("PLAN_SELF_CHECKS", "0")
    _, rep, extra = self_check(bad, _built(bad, dims, tmp_path), m, dims, {}, frozenset(), tmp_path, fake)
    assert fake.calls == [] and rep == {"enabled": False}


def test_reused_plan_records_findings_without_replanning(tmp_path):
    pytest.importorskip("cadquery")
    from pipeline.ir_pipeline import self_check
    dims, m, outer = _tie_rod()
    bad = plan([shaft(outer), _keyway("-D004", "D002 + 2 * D004")])
    _, rep, extra = self_check(bad, _built(bad, dims, tmp_path), m, dims, {}, frozenset(), tmp_path, None)
    assert extra == 0 and not rep["retried"] and rep["first"] and rep["outcome"].startswith("recorded only")


def test_planner_retry_has_no_repair_turns():
    """max_repairs=0: a retry plan with structural errors costs one completion, not three."""
    from types import SimpleNamespace

    from pipeline.planner import TOOL_NAME, Planner

    class P(Planner):
        provider = "openai"

        def __init__(self):
            self.model, self.settings, self.calls = "m", {}, 0

        def _complete(self, system, messages):
            self.calls += 1
            bad = {"part": "T", "frame": {"origin_kind": "corner", "units": "inch"},
                   "features": [{"kind": "prism", "id": "F001", "profile": {"shape": "rect", "w": "D999", "h": "1"},
                                 "depth": "1"}]}
            return SimpleNamespace(content=[SimpleNamespace(type="tool_use", name=TOOL_NAME, input=bad, id="t")],
                                   stop_reason="tool_use")

    p = P()
    r = p.plan(drawing({"D001": 1.0}), [("FULL SHEET", "x")], {"D001": 1.0}, max_repairs=0)
    assert p.calls == 1 and r.error == "gate1"


def test_run_part_replans_once_and_reports_plan_checks(tmp_path, monkeypatch):
    """End to end with a fake planner: the flawed first plan goes back once, the fixed one is built."""
    pytest.importorskip("cadquery")
    pytest.importorskip("yaml")
    from types import SimpleNamespace

    import pipeline.planner as planner
    from pipeline.ir_pipeline import dev_parts, plan_check_lines, run_part
    dims, m, outer = _tie_rod()
    bad = plan([shaft(outer), _keyway("-D004", "D002 + 2 * D004")])
    good = plan([shaft(outer), _keyway("D004 + D005", "D003 - 2 * D005")])
    replies = [bad, good, good]
    seen = []

    def fake(self, system, messages):
        seen.append(messages[-1]["content"][-1]["text"])
        p = replies[len(seen) - 1]
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", name=planner.TOOL_NAME,
                                                        input=p.model_dump(mode="json"), id="t")],
                               stop_reason="tool_use")
    monkeypatch.setattr(planner.OpenAIPlanner, "_complete", fake)
    spec = next(s for s in dev_parts() if s.part == "SB11780")
    saved = tmp_path / "saved"
    saved.mkdir()
    (saved / "SB11780_extraction.json").write_text(m.model_dump_json(), encoding="utf-8")
    r = run_part(spec, tmp_path / "run", [saved])
    assert len(seen) == 2 and "[containment] F002" in seen[1]
    assert r.gate1 == "OK" and r.plan_attempts == 2 and r.error == ""
    assert r.plan_checks["retried"] and r.plan_checks["outcome"].startswith("adopted")
    rep = json.loads((tmp_path / "run" / "SB11780" / "ir_report.json").read_text(encoding="utf-8"))
    assert rep["plan_checks"]["first"][0]["code"] == "containment"
    assert any("PLAN CHECK [containment]" in x for x in plan_check_lines(r))
