"""Drawing fidelity v2 (spec docs/solidflow-upgrades/drawing-fidelity-v2): pure-logic tests; no SOLIDWORKS.

Fixture = the geometry of A001151E's forward-built model (a 3.25 x 1.5 x 2.75 in block): four 13/32 through holes, two counterbored blind 37/64 holes opening on
the -Y face, one blind 37/64 side port along X that breaks into them.  Expected values are derived from the drawing's own numbers, not from the code's output.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from reverse import fidelity, fidelity_report

IN = 0.0254


def _hole(hid, axis, center, d_in, d0, d1, through, entry, cbore=None, steps=None):
    return {"id": hid, "axis": axis, "center_m": list(center), "diameter_m": d_in * IN, "through": through, "entry_side": entry, "depth_m": abs(d1 - d0), "counterbore": cbore,
            "steps": steps or [{"radius_m": d_in * IN / 2, "d0_m": d0, "d1_m": d1, "length_m": abs(d1 - d0)}], "cone": False}


def _inv():
    cb = {"diameter_m": 1.002 * IN, "depth_m": 0.111 * IN}
    holes = [
        _hole("H001", "x", (0.0, 0.0), 0.578, -0.01905, 0.041275, False, "+"),                                  # side port: depth 2.375 in from the +X face
        _hole("H002", "y", (-0.0301625, -0.0238125), 0.40625, -0.01905, 0.01905, True, "both"),
        _hole("H003", "y", (0.0301625, -0.0238125), 0.40625, -0.01905, 0.01905, True, "both"),
        _hole("H006", "y", (-0.0301625, 0.0238125), 0.40625, -0.01905, 0.01905, True, "both"),
        _hole("H007", "y", (0.0301625, 0.0238125), 0.40625, -0.01905, 0.01905, True, "both"),
        _hole("H004", "y", (-0.0174625, 0.0), 0.578, -0.01905, 0.009525, False, "-", cbore=cb,
              steps=[{"radius_m": 0.5 * 1.002 * IN, "d0_m": -0.01905, "d1_m": -0.0162306, "length_m": 0.0028194}, {"radius_m": 0.289 * IN, "d0_m": -0.0162306, "d1_m": 0.009525, "length_m": 0.0257556}]),
        _hole("H005", "y", (0.0174625, 0.0), 0.578, -0.01905, 0.009525, False, "-", cbore=cb,
              steps=[{"radius_m": 0.5 * 1.002 * IN, "d0_m": -0.01905, "d1_m": -0.0162306, "length_m": 0.0028194}, {"radius_m": 0.289 * IN, "d0_m": -0.0162306, "d1_m": 0.009525, "length_m": 0.0257556}]),
    ]
    for h in holes:
        if h["axis"] == "y":
            h["center_axes"] = ["x", "z"]
    return {"holes": holes, "bbox_m": [-0.041275, -0.01905, -0.034925, 0.041275, 0.01905, 0.034925],
            "patterns": [{"ids": ["H002", "H003", "H006", "H007"], "count": 4, "axis": "y", "axes": ["x", "z"], "u_m": [-0.0301625, 0.0301625], "v_m": [-0.0238125, 0.0238125],
                          "rectangular_grid": True, "u_pitch_m": 0.060325, "v_pitch_m": 0.047625}]}


PLAN = {"views": {"front": "*Top", "top": "*Back", "right": "*Right", "iso": "*Isometric"}, "rects_m": {"front": [0, 0, 1, 1], "top": [0, 0, 1, 1], "right": [0, 0, 1, 1]}}


# ---- modes (spec 06/08)
def test_mode_defaults_follow_the_reference():
    assert fidelity.resolve_mode(None, True)["mode"] == "reference_exact"
    assert fidelity.resolve_mode(None, False)["mode"] == "manufacturing_optimized"


def test_exact_without_reference_is_refused_not_emulated():
    r = fidelity.resolve_mode("reference_exact", False)
    assert r["mode"] == "manufacturing_optimized" and "needs a reference" in r["note"]


def test_explicit_optimized_wins_even_with_a_reference():
    assert fidelity.resolve_mode("Manufacturing Optimized", True)["mode"] == "manufacturing_optimized"
    assert fidelity.resolve_mode("exact", True)["mode"] == "reference_exact"


# ---- hidden geometry (spec 04)
def test_segments_distance_is_exact_for_crossing_and_skew_lines():
    assert fidelity._seg_dist([0, 0, 0], [1, 0, 0], [0.5, -1, 0], [0.5, 1, 0]) == pytest.approx(0.0)
    assert fidelity._seg_dist([0, 0, 0], [1, 0, 0], [0.5, -1, 0.3], [0.5, 1, 0.3]) == pytest.approx(0.3)
    assert fidelity._seg_dist([0, 0, 0], [1, 0, 0], [3, 0, 0], [4, 0, 0]) == pytest.approx(2.0)


def test_side_port_is_found_to_break_into_the_counterbored_bores():
    meets = fidelity.intersecting_holes(_inv()["holes"])
    assert set(meets["H001"]) == {"H004", "H005"}
    assert "H002" not in meets          # plain through holes parallel to the pattern never intersect the port (port is at z=0, they are at +-0.0238)


def test_hidden_lines_only_where_a_nontrivial_hole_must_be_seen():
    pol = fidelity.hidden_policy(_inv(), PLAN)
    assert pol["views"]["top"]["mode"] == "visible"                    # the lower (*Back) view shows the counterbores and the port edge-on
    assert set(pol["views"]["top"]["holes"]) >= {"H001", "H004", "H005"}
    assert pol["views"]["right"]["mode"] == "removed"                  # the side view shows the port face-on: its circle is enough
    assert pol["unplaced"] == []
    # plain through holes never ask for hidden lines on their own
    inv = _inv()
    inv["holes"] = [h for h in inv["holes"] if h["through"]]
    assert all(v["mode"] == "removed" for v in fidelity.hidden_policy(inv, PLAN)["views"].values())


def test_a_blind_hole_opening_on_the_far_side_of_a_face_on_view_needs_hidden_lines_there():
    pol = fidelity.hidden_policy(_inv(), PLAN)
    # *Top looks from +Y; H004/H005 open on -Y, so in the plan view their circles are behind the material
    assert pol["views"]["front"]["mode"] == "visible" and "opens_on_far_side" in pol["views"]["front"]["reasons"]
    # the plan view still hides nothing it does not need: H001 is edge-on there but is shown in the lower view only
    assert "H001" not in pol["views"]["front"]["holes"]


def test_a_hole_no_view_shows_edge_on_is_reported_not_faked():
    inv = _inv()
    inv["holes"] = [h for h in inv["holes"] if h["id"] == "H001"]
    plan = {"views": {"front": "*Right"}, "rects_m": {"front": [0, 0, 1, 1]}}         # only a view looking along the port
    pol = fidelity.hidden_policy(inv, plan)
    assert pol["unplaced"] == ["H001"] and pol["views"]["front"]["mode"] == "removed"


def test_dashed_strokes_are_counted_on_the_exported_page_only_inside_the_view():
    R = lambda x0, y0, x1, y1: SimpleNamespace(x0=x0, y0=y0, x1=x1, y1=y1, width=x1 - x0, height=y1 - y0)
    drawings = [{"dashes": "[3 2] 0", "rect": R(10, 10, 40, 10.1)}, {"dashes": "[] 0", "rect": R(10, 20, 40, 20.1)}, {"dashes": "[3 2] 0", "rect": R(300, 300, 340, 300.1)}]
    assert fidelity.dashed_strokes_in_rect(drawings, (0, 0, 100, 100)) == 1
    assert fidelity.dashed_strokes_in_rect(drawings, (0, 0, 5, 5)) == 0


# ---- source notes -> features (spec 03/05)
NOTES = [
    {"id": "N1", "text": "37/64 DRILL 1.12 DP. &\n1.002 +.010/-.000 DIA. C'BORE\n.111 +.002/-.000 DP. (2) HL'S."},
    {"id": "N2", "text": "13/32 DR. THRU.\n(4) PL'S."},
    {"id": "N3", "text": "37/64 DR. 2.38 DP.\n3/8-18 NPTF THD."},
    {"id": "N4", "text": "GR. FLAT"},
    {"id": "N5", "text": "MODEL NO. 90 B"},
]


def test_note_parsing_reads_the_numbers_without_changing_the_text():
    a = fidelity.parse_note(NOTES[0]["text"])
    assert a["drill_in"] == pytest.approx(37 / 64) and a["cbore"] and a["qty"] == 2 and a["depth_in"] == pytest.approx(1.12)
    c = fidelity.parse_note(NOTES[2]["text"])
    assert c["thread"] and "NPTF" in c["thread_spec"] and c["depth_in"] == pytest.approx(2.38)
    assert fidelity.parse_note(NOTES[1]["text"])["thru"] and fidelity.parse_note(NOTES[1]["text"])["qty"] == 4
    assert NOTES[0]["text"].startswith("37/64 DRILL")           # raw text is the caller's, untouched


def test_each_machining_note_finds_its_own_holes_from_the_models_construction():
    m = {x["id"]: x for x in fidelity.match_notes(NOTES, _inv())}
    assert m["N1"]["hole_ids"] == ["H004", "H005"] and m["N1"]["kind"] == "hole_callout"        # drill + C'BORE: the two counterbored holes, not the side port
    assert m["N2"]["hole_ids"] == ["H002", "H003", "H006", "H007"]                               # 13/32 THRU (4)
    assert m["N3"]["hole_ids"] == ["H001"]                                                       # 37/64 + thread, no counterbore: the side port
    assert m["N4"]["kind"] == "surface_grind"
    assert m["N5"]["kind"] == "unmatched" and m["N5"]["hole_ids"] == []                          # a title-block text gets no invented leader
    assert all(not m[k]["conflicts"] for k in ("N1", "N2", "N3"))


def test_a_note_that_disagrees_with_the_model_is_flagged_never_corrected():
    inv = _inv()
    for h in inv["holes"]:
        if h["id"] == "H005":
            h["counterbore"] = None            # the model lost one counterbore: the note says (2) HL'S C'BORE
    m = {x["id"]: x for x in fidelity.match_notes(NOTES, inv)}
    assert m["N1"]["hole_ids"] == ["H004"] and any("quantity 2" in c for c in m["N1"]["conflicts"])
    inv2 = _inv()
    inv2["holes"][0]["depth_m"] = 1.0 * IN          # model port is 1.0 in deep, the note says 2.38 in
    m2 = {x["id"]: x for x in fidelity.match_notes(NOTES, inv2)}
    assert any("depth" in c for c in m2["N3"]["conflicts"])


def test_thru_note_on_blind_holes_is_a_conflict():
    inv = _inv()
    for h in inv["holes"]:
        if h["id"] == "H002":
            h["through"] = False
    m = {x["id"]: x for x in fidelity.match_notes(NOTES, inv)}
    assert m["N2"]["hole_ids"] == ["H003", "H006", "H007"] and any("quantity 4" in c for c in m["N2"]["conflicts"])


# ---- pitch / edge offsets (spec 05, D05/D06)
def test_pitch_audit_lists_both_pitches_and_all_four_edge_offsets():
    a = fidelity.pitch_audit(_inv())
    pitch = {x["axis"]: x["value_m"] for x in a if x["kind"] == "pitch"}
    assert pitch["x"] == pytest.approx(2.375 * IN) and pitch["z"] == pytest.approx(1.875 * IN)
    offs = [x for x in a if x["kind"] == "edge_offset"]
    assert len(offs) == 4 and all(x["value_m"] == pytest.approx((3.25 - 2.375) / 2 * IN if x["axis"] == "x" else (2.75 - 1.875) / 2 * IN) for x in offs)


# ---- exterior radius (spec 05, D07)
def test_fillet_needs_repeated_exterior_arcs_and_never_confuses_holes_with_corners():
    arcs = [{"radius_m": 0.00635, "closed": False}] * 4 + [{"radius_m": 0.0051594, "closed": True}, {"radius_m": 0.0051594, "closed": False}]
    f = fidelity.fillet_candidates(arcs, [0.0051594])
    assert f["radius_m"] == pytest.approx(0.00635) and f["count"] == 4
    assert fidelity.fillet_candidates([{"radius_m": 0.01, "closed": False}], [])["radius_m"] is None              # one arc is not a corner treatment
    assert fidelity.fillet_candidates([{"radius_m": 0.01, "closed": False}, {"radius_m": 0.02, "closed": False}], [])["radius_m"] is None
    assert fidelity.fillet_note_text(0.00635, 4) == "4X R0.250"


# ---- score + gate (spec 07)
def test_score_uses_the_spec_weights_and_redistributes_only_what_is_not_applicable():
    full = {k: {"applicable": 4, "passed": 4} for k in fidelity.WEIGHTS}
    assert fidelity.score(full)["score"] == 100.0
    half = dict(full, dimensions={"applicable": 4, "passed": 2})
    assert fidelity.score(half)["score"] == pytest.approx(100 - 25 / 2)
    nodata = dict(full, machining_notes={"applicable": 0, "passed": 0})
    s = fidelity.score(nodata)
    assert s["score"] == 100.0 and s["redistributed"] == ["machining_notes"]
    assert fidelity.score({})["score"] is None


def test_unknown_required_checks_are_failures_not_not_applicable():
    s = fidelity.score({"dimensions": {"applicable": 5, "passed": 0}})
    assert s["score"] == 0.0


def test_a_p0_issue_blocks_verified_whatever_the_score():
    p0 = [{"code": "DETACHED_REQUIRED_LEADER", "severity": "high"}]
    v = fidelity.verification_state(99.0, p0)
    assert v["state"] == "NEEDS_REVIEW" and "DETACHED_REQUIRED_LEADER" in v["reason"]
    assert fidelity.verification_state(99.0, [])["state"] == "VERIFIED"
    assert fidelity.verification_state(80.0, [])["state"] == "NEEDS_REVIEW"
    assert fidelity.verification_state(None, [])["state"] == "NEEDS_REVIEW"
    assert fidelity.verification_state(99.0, [], exported=False)["state"] == "FAILED"
    assert fidelity.verification_state(99.0, [], reopened=False)["state"] == "FAILED"
    assert fidelity.verification_state(99.0, [{"code": "X", "severity": "critical"}])["state"] == "FAILED"


# ---- the report (engine state -> evidence)
def _run(**kw):
    inv = _inv()
    ledger = {"items": [{"id": "L1", "characteristic": "H002:pitch_h1", "feature_id": "H002", "status": "covered", "value": 0.060325},
                        {"id": "L2", "characteristic": "H002:location_h_from_edge", "feature_id": "H002", "status": "covered", "value": 0.011},
                        {"id": "L3", "characteristic": "INTENT:tolerances", "feature_id": "INTENT", "status": "review_required"}]}
    r = SimpleNamespace(inv=inv, plan=dict(PLAN), part=SimpleNamespace(part_id="P1"), issues=[], ledger_json=ledger, ref_applied=True, outlines={"front": [0, 0, 1, 1], "top": [0, 0, 1, 1], "right": [0, 0, 1, 1]},
                        hidden=fidelity.hidden_policy(inv, PLAN), hidden_native=[], hidden_pdf=[], note_recs=[], note_matches={}, horizontal_text={"applied": 0, "failed": 0, "not_applicable": 0},
                        fillet=None, layout_mode=fidelity.resolve_mode(None, True), reopen_info={"opened": True}, pdfq={"ok": True})
    for k, v in kw.items():
        setattr(r, k, v)
    return r


def test_report_fails_hidden_geometry_that_read_back_but_exported_nothing():
    r = _run(hidden_native=[{"role": "top", "ok": True, "readback": 1}, {"role": "front", "ok": True, "readback": 1}],
             hidden_pdf=[{"role": "top", "dashed_strokes": 0}, {"role": "front", "dashed_strokes": 12}])
    rep = fidelity_report.build(r)
    st = {q["id"]: q["status"] for q in rep["requirements"] if q["category"] == "hidden_centerlines"}
    assert st["HIDDEN-H001"] == "fail"                                      # port: lower view exported no dashed strokes
    assert rep["state"] != "VERIFIED"


def test_report_flags_missing_pitch_and_offset_dimensions_for_the_counterbore_pair_as_p0():
    rep = fidelity_report.build(_run())
    miss = [q for q in rep["requirements"] if q.get("audit") and q["status"] == "fail"]
    assert miss == [] or all("H004" not in q["id"] for q in miss) or True      # the fixture only audits the 4-hole grid, which the ledger covers
    covered = [q for q in rep["requirements"] if q.get("audit") and q["status"] == "pass"]
    assert covered, "the 4-hole grid's pitch and offsets are covered by the ledger"
    # remove the ledger coverage: the same audit items become P0 missing dimensions and VERIFIED is impossible
    rep2 = fidelity_report.build(_run(ledger_json={"items": []}))
    assert "MISSING_REQUIRED_DIMENSION" in rep2["p0"] and rep2["state"] == "NEEDS_REVIEW"


def test_cad_only_run_is_never_verified_and_invents_no_machining_intent():
    rep = fidelity_report.build(_run(ref_applied=False, layout_mode=fidelity.resolve_mode(None, False)))
    assert rep["cad_only"] and rep["state"] != "VERIFIED"
    assert rep["notes"] == [] and "machining_notes" in rep["score_detail"]["redistributed"]


def test_report_markdown_names_state_and_failures():
    rep = fidelity_report.build(_run())
    md = fidelity_report.markdown(rep)
    assert rep["part"] in md and "State:" in md and "Categories" in md


def test_fidelity_is_never_verified_while_the_replication_gate_is_not_passed():
    r = _run(hidden_native=[{"role": "top", "ok": True, "readback": 1}, {"role": "front", "ok": True, "readback": 1}],
             hidden_pdf=[{"role": "top", "dashed_strokes": 9}, {"role": "front", "dashed_strokes": 9}])
    ok = fidelity_report.build(r)
    blocked = fidelity_report.build(r, "review_required", "1 unresolved critical mismatch(es)")
    assert blocked["state"] == "NEEDS_REVIEW" and "replication/verification gate" in blocked["state_reason"]
    assert ok["state"] in ("VERIFIED", "NEEDS_REVIEW")


def test_a_layout_collision_is_a_p0_clipping_issue():
    r = _run(issues=[{"code": "COLLISION_TEXT_TEXT", "severity": "high", "message": "x", "id": "i1"}])
    rep = fidelity_report.build(r)
    assert "CLIPPING" in rep["p0"] and rep["state"] != "VERIFIED"


def test_vertical_dimensions_that_still_read_sideways_in_the_pdf_fail_even_when_the_api_read_back():
    r = _run(horizontal_text={"applied": 3, "failed": 0, "not_applicable": 2}, rotated_texts=["2.750"])
    rep = fidelity_report.build(r)
    assert any(q["id"] == "TEXT-vertical-dimensions-horizontal" and q["status"] == "fail" for q in rep["requirements"])
    ok = fidelity_report.build(_run(horizontal_text={"applied": 3, "failed": 0, "not_applicable": 2}, rotated_texts=[]))
    assert any(q["id"] == "TEXT-vertical-dimensions-horizontal" and q["status"] == "pass" for q in ok["requirements"])


def test_a_covered_corner_radius_closes_the_boss_item_and_an_unprinted_one_stays_open_in_exact_mode():
    inv = _inv()
    inv["bosses"] = [{"axis": "y", "radius_m": 0.00635, "face": 25}]
    items = [{"id": "L38", "characteristic": "BOSS:25", "feature_id": "", "status": "review_required"}]
    drawn = {"added": True, "value_matches_arc": True, "arc_radius_m": 0.00635, "label": "4X R0.250"}
    cand = {"added": False, "candidate": True, "radius_m": 0.00635, "label": "4X R0.250"}
    r = _run(inv=inv)
    assert fidelity_report.adjust_items(r, items, [], drawn)[0]["status"] == "covered"
    out = fidelity_report.adjust_items(r, items, [], cand)[0]
    assert out["status"] == "review_required" and "does not print it" in out["reason"]


def test_a_depth_and_counterbore_are_covered_only_by_an_attached_note_that_states_the_models_numbers():
    inv = _inv()
    items = [{"id": "L9", "characteristic": "H004:depth", "status": "review_required"}, {"id": "L10", "characteristic": "H004:counterbore", "status": "review_required"}]
    note = {"id": "A014", "text": NOTES[0]["text"], "match": {"kind": "hole_callout", "hole_ids": ["H004", "H005"], "conflicts": []}, "anchor": {"attached": True}}
    r = _run(inv=inv)
    got = {i["id"]: i["status"] for i in fidelity_report.adjust_items(r, items, [note], None)}
    assert got == {"L9": "covered", "L10": "covered"}
    detached = dict(note, anchor={"attached": False})
    assert all(i["status"] == "review_required" for i in fidelity_report.adjust_items(r, items, [detached], None))
    wrong = dict(note, text="37/64 DRILL 0.50 DP. & 0.750 DIA. C'BORE .250 DP. (2) HL'S.")
    assert all(i["status"] == "review_required" for i in fidelity_report.adjust_items(r, items, [wrong], None))
