"""Closure of the DQ02 / DQ03 / DQ04 failure classes (spec docs/superpowers/specs/2026-12-10-dq-lane-solver-and-coverage-design.md). Pure geometry, no SolidWorks."""
from __future__ import annotations

import json
import math
from pathlib import Path

from reverse import dimension, lane_solver, layout, planner, qa, sections


# ------------------------------------------------------------------ 2.3 full section coverage
def _h(i, cx, cy, cb=False, thru=False, axis="y", entry="-"):
    return {"id": i, "axis": axis, "entry_side": entry, "through": thru, "center_axes": ["x", "z"], "center_m": [cx, cy], "counterbore": {"diameter_m": 0.02} if cb else None,
            "diameter_m": 0.01, "depth_m": 0.02}


def test_every_blind_or_counterbored_hole_gets_a_section_row():
    hs = [_h(f"H{k}", 0.01 * k, 0.03 * (k % 4), cb=True) for k in range(1, 9)]          # 4 rows of 2
    p = sections.plan_sections(hs)
    assert sections.uncovered(hs, p) == []
    assert len(p) == 4 and [s["label"] for s in p] == list("ABCD")


def test_section_plan_is_deterministic_and_capped():
    hs = [_h(f"H{k}", 0.01, 0.01 * k, cb=True) for k in range(1, 12)]                    # 11 rows of one hole
    a, b = sections.plan_sections(hs), sections.plan_sections(list(reversed(hs)))
    assert [s["covers"] for s in a] == [s["covers"] for s in b]
    assert len(a) == sections.MAX_SECTIONS_DQ
    assert len(sections.uncovered(hs, a)) == 11 - sections.MAX_SECTIONS_DQ               # beyond the cap they stay review items, never dropped silently


# ------------------------------------------------------------------ 2.1 lane planning
def test_lane_estimate_grows_with_the_dimensions_the_part_needs():
    plain = planner.estimate_lanes({"holes": []})
    assert plain["left"] == plain["bottom"] == planner.DQ_LANE
    holes = [{"axis": "y", "center_m": [0.01 * i, 0.012 * j]} for i in range(5) for j in range(5)]
    busy = planner.estimate_lanes({"holes": holes})
    assert busy["left"] > plain["left"] and busy["bottom"] > plain["bottom"] and busy["right"] >= 0.05
    huge = planner.estimate_lanes({"holes": [{"axis": "y", "center_m": [0.01 * i, 0.01 * i]} for i in range(60)]})
    assert huge["left"] <= planner.LANE_MAX and huge["bottom"] <= planner.LANE_MAX


def test_dq_layout_keeps_the_estimated_lanes_inside_the_border():
    holes = [{"axis": "y", "center_m": [0.01 * i, 0.012 * j]} for i in range(4) for j in range(6)]
    lanes = planner.estimate_lanes({"holes": holes})
    pl = planner.plan_views((0.30, 0.18, 0.02), "us_third_angle_inch_c", lanes=lanes)
    u = pl["regions_m"]["usable"]
    xs = [pl["rects_m"][k][0] for k in ("front", "top", "right")]
    ys = [pl["rects_m"][k][1] for k in ("front", "top", "right")]
    assert min(xs) >= u[0] + lanes["left"] - 1e-9 and min(ys) >= u[1] + lanes["bottom"] - 1e-9
    assert pl["lanes_m"] == lanes and "iso" in pl["rects_m"]


# ------------------------------------------------------------------ 2.2 ring search
def test_ring_candidates_are_complete_ordered_and_deterministic():
    c = lane_solver.candidate_offsets(True)
    assert c == lane_solver.candidate_offsets(True)
    assert (0.0, 0.0) not in c
    costs = [math.hypot(dx, dy) * (lane_solver.AXIS_BIAS if (dx == 0 or dy == 0) else 1.0) for dx, dy in c]
    assert all(b >= a - 1e-9 for a, b in zip(costs, costs[1:]))
    assert max(math.hypot(dx, dy) for dx, dy in c) <= lane_solver.RADIUS_M + 1e-9
    assert (0.0, lane_solver.STEP_M) in c[:6]                                              # the cheapest moves are one grid step away
    assert lane_solver.candidate_offsets(True)[0][0] == 0.0 and lane_solver.candidate_offsets(False)[0][1] == 0.0     # perpendicular-to-text first


def test_ring_search_finds_a_position_that_is_actually_free():
    box = layout.TBox("t", "1.505", 0.100, 0.100, 0.112, 0.105, 1)
    strokes = [(0.0, 0.1025, 0.3, 0.1025)]                                                 # a long line straight through the text
    free = lambda dx, dy: layout.free_at(box, dx, dy, [], strokes, None, (0.0, 0.0, 0.3, 0.3), None, 0.0005)    # noqa: E731
    assert not free(0.0, 0.0)
    pos = lane_solver.find_position(lane_solver.candidate_offsets(True), free)
    assert pos is not None and free(*pos) and math.hypot(*pos) <= 0.01                    # a short, collision-free move
    assert lane_solver.find_position([(0.0, 0.0)], free) is None


def test_solver_flag_and_iteration_budget(monkeypatch):
    assert lane_solver.iter_budget(None, 3) == lane_solver.DQ_ITERATIONS and lane_solver.iter_budget(2, 3) == 2
    monkeypatch.setenv("SOLIDFLOW_DQ_SOLVER", "0")
    assert lane_solver.solver_on() is False and lane_solver.iter_budget(None, 3) == 3


# ------------------------------------------------------------------ 2.4 bosses, rounds, bolt circles
def test_corner_round_is_not_a_boss_but_a_shaft_is():
    r = 0.00635
    quarter = {"axis": "y", "radius_m": r, "box_m": [0.0, 0.0, 0.0, r, 0.02, r], "face": 1}
    full = {"axis": "y", "radius_m": r, "box_m": [-r, 0.0, -r, r, 0.02, r], "face": 2}
    assert dimension.boss_kind(quarter) == "round" and dimension.boss_kind(full) == "boss"


def test_round_items_are_covered_only_by_a_matching_radius_dimension():
    led = {"items": [{"id": "L1", "characteristic": "ROUND:5", "value": 0.00635, "status": "review_required", "reason": "x"},
                     {"id": "L2", "characteristic": "ROUND:6", "value": 0.0100, "status": "review_required", "reason": "x"},
                     {"id": "L3", "characteristic": "H001:diameter", "value": 0.01, "status": "covered"}],
           "coverage": {}}
    assert dimension.link_rounds(led, None) == 0
    assert dimension.link_rounds(led, {"added": True, "value_matches_arc": False, "arc_radius_m": 0.00635}) == 0
    n = dimension.link_rounds(led, {"added": True, "value_matches_arc": True, "arc_radius_m": 0.00635, "annotation_id": "D009", "view": "front"})
    st = {i["id"]: i["status"] for i in led["items"]}
    assert n == 1 and st["L1"] == "covered" and st["L2"] == "review_required"              # a different radius is never claimed
    assert led["coverage"]["covered"] == 2 and led["coverage"]["applicable"] == 3


def test_coverage_summary_helper_matches_the_ledger_class():
    led = qa.Ledger()
    led.add(qa.LedgerItem(id="a", characteristic="X:1", category="size", source="geometry_derived", status="covered"))
    led.add(qa.LedgerItem(id="b", characteristic="X:2", category="size", source="geometry_derived", status="review_required"))
    js = led.to_json()
    assert qa.coverage_from_items(js["items"])["percent"] == js["coverage"]["percent"] == 50.0


def test_dq04_accepts_a_bolt_circle_radius_as_the_location_and_ignores_intent_items(tmp_path):
    from reverse import drawing_quality as dq
    d = tmp_path / "p" / "active"
    d.mkdir(parents=True)
    items = [{"id": "1", "characteristic": "H005:diameter", "feature_id": "H005", "status": "covered"},
             {"id": "2", "characteristic": "H005:pitch_circle_diameter", "feature_id": "H005", "status": "covered"},
             {"id": "3", "characteristic": "INTENT:tolerances", "feature_id": "", "status": "review_required", "reason": "never invented"}]
    (d / "dimension_coverage.json").write_text(json.dumps({"items": items, "duplicates": []}), encoding="utf-8")
    (d / "inventory.json").write_text(json.dumps({"holes": [{"id": "H005"}]}), encoding="utf-8")
    res = dq.dq04(dq.Evidence(d))
    assert res["passed"], res
    assert res["evidence"]["review_items_not_invented"] == ["INTENT:tolerances"]


def test_engine_wires_the_closure():
    root = Path(__file__).resolve().parents[1] / "reverse"
    assert "dimension.link_rounds" in (root / "engine.py").read_text(encoding="utf-8")
    ref = (root / "refrun.py").read_text(encoding="utf-8")
    assert "lane_solver.candidate_offsets" in ref and "planner.estimate_lanes(inv)" in ref
    dm = (root / "dimension.py").read_text(encoding="utf-8")
    assert "_boss_dims" in dm and "_bolt_circle_radius" in dm


# ------------------------------------------------------------------ callout evidence (blind depth / counterbore)
def _callout_pdf(tmp_path, words):
    import fitz
    MM = 25.4 / 72.0
    doc = fitz.open()
    page = doc.new_page(width=558.8 / MM, height=431.8 / MM)
    for text, x, y in words:
        page.insert_text((x / MM, (431.8 - y) / MM), text, fontsize=10, fontname="helv")
    out = tmp_path / "drawing.pdf"
    doc.save(str(out))
    doc.close()
    return out


def _ledger(depth_in=0.313):
    return {"items": [
        {"id": "L1", "characteristic": "H004:diameter", "feature_id": "H004", "status": "covered", "annotation_id": "C001", "value": 0.0063},
        {"id": "L2", "characteristic": "H004:depth", "feature_id": "H004", "status": "review_required", "reason": "blind-hole depth", "value": depth_in * 0.0254}], "coverage": {}}


def test_callout_depth_evidence_needs_both_numbers_side_by_side(tmp_path):
    from reverse import callout_depth
    inv = {"holes": [{"id": "H004", "diameter_m": 0.25 * 0.0254, "depth_m": 0.313 * 0.0254, "through": False}]}
    ann = [{"id": "C001", "position": [0.200, 0.150, 0.0]}]                                     # anchor at (200, 150) mm
    ok = _callout_pdf(tmp_path, [("0.250", 205, 150), ("0.313", 218, 150)])
    led = _ledger()
    assert callout_depth.apply(led, inv, ann, ok, "inch") == 1
    assert led["items"][1]["status"] == "covered" and "0.313" in led["items"][1]["evidence"]
    assert led["coverage"]["covered"] == 2


def test_callout_depth_evidence_is_refused_on_a_coincidence_or_a_plain_hole(tmp_path):
    from reverse import callout_depth
    inv = {"holes": [{"id": "H004", "diameter_m": 0.25 * 0.0254, "depth_m": 0.313 * 0.0254, "through": False}]}
    ann = [{"id": "C001", "position": [0.200, 0.150, 0.0]}]
    only_dia = _callout_pdf(tmp_path / ".." if False else tmp_path, [("0.250", 205, 150)])          # a plain cut hole prints only its diameter
    led = _ledger()
    assert callout_depth.apply(led, inv, ann, only_dia, "inch") == 0 and led["items"][1]["status"] == "review_required"
    far = tmp_path / "far"
    far.mkdir()
    pdf = _callout_pdf(far, [("0.250", 205, 150), ("0.313", 300, 150)])                         # the depth number is elsewhere on the sheet (another dimension)
    led = _ledger()
    assert callout_depth.apply(led, inv, ann, pdf, "inch") == 0
    wrong = tmp_path / "wrong"
    wrong.mkdir()
    pdf = _callout_pdf(wrong, [("0.250", 205, 150), ("0.500", 218, 150)])                       # a different number is never accepted
    assert callout_depth.apply(_ledger(), inv, ann, pdf, "inch") == 0


# ------------------------------------------------------------------ live-run findings (spec section 4)
def test_real_axes_are_used_where_a_standard_view_table_would_be_wrong():
    root = Path(__file__).resolve().parents[1] / "reverse"
    dm = (root / "dimension.py").read_text(encoding="utf-8")
    sv = (root / "section_views.py").read_text(encoding="utf-8")
    assert "def real_axes" in dm and "ctx.real_axes()" in dm and "ctx.real_axes()" in sv
    assert "h_ax, v_ax, _ = VIEWS[swv]" not in sv                                          # the standard-view table is no longer trusted for a turned projected view


def test_repair_loop_predicts_against_every_stroke_and_remembers_rejected_moves():
    ref = (Path(__file__).resolve().parents[1] / "reverse" / "refrun.py").read_text(encoding="utf-8")
    assert "tiers = ([strict, strokes] if use_solver else [strokes])" in ref and "tabu.setdefault" in ref


def test_connector_can_pick_an_instance_and_never_leaves_a_hidden_one_hidden():
    src = (Path(__file__).resolve().parents[1] / "pipeline" / "solidworks_builder.py").read_text(encoding="utf-8")
    assert "SOLIDFLOW_SW_PID" in src and "SolidWorks_PID_" in src and "sw_app.Visible = True" in src
    assert 'raise SolidWorksError(f"SOLIDFLOW_SW_PID=' in src                               # an unknown pid is an error, never a silent fallback to another instance


def test_section_free_space_fallback_keeps_a_30mm_band_not_60():
    from reverse import planner
    sv = (Path(__file__).resolve().parents[1] / "reverse" / "section_views.py").read_text(encoding="utf-8")
    assert "LANES = 0.015" in sv and "IView.RemoveAlignment" in sv or "RemoveAlignment" in sv
    # a part of a typical size on a C sheet has room for a 40 x 40 mm section with that band beside the three views + isometric
    pl = planner.plan_views((0.08255, 0.0381, 0.06985), "us_third_angle_inch_c", lanes=planner.estimate_lanes({"holes": []}))
    placed = [planner.Rect(*v).grow(0.015) for v in pl["rects_m"].values()]
    keep = [planner.Rect(*pl["regions_m"]["title_block"]).grow(0.012)]
    assert planner.find_spot(0.04 + 0.03, 0.04 + 0.03 + 0.02, placed, keep, planner.Rect(*pl["regions_m"]["usable"]), 0.008) is not None
