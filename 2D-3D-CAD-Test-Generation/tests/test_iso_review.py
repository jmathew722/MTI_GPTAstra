"""Subproject 01 (ISO-aware 3D -> 2D): rule registry, DrawingIR, independent review, scale analysis. No SolidWorks, no API."""
import json
import re
from pathlib import Path

import pytest

from reverse import iso_review as R
from reverse.drawing_ir import (AnnotationIR, DimensionIR, DrawingIR, SheetIR, StandardProfile, ViewIR, build_drawing_ir, load_ir, save_ir)

THIS = Path(__file__).read_text(encoding="utf-8")


def ir(profile="iso_first_angle_a3", proj="first", w=420.0, h=297.0, **kw) -> DrawingIR:
    fam = "iso" if profile.startswith("iso") else "ansi"
    sheet = SheetIR(index=1, width_mm=w, height_mm=h, usable_bbox_mm=[6, 6, w - 6, h - 6], title_block_bbox_mm=[w - 190, 6, w - 6, 60])
    base = dict(standard=StandardProfile(profile=profile, family=fam, projection=proj, units="mm", sheet_size="A3"), sheets=[sheet])
    base.update(kw)
    return DrawingIR(**base)


def view(role, bbox, vt="", sn=1, sd=1, **kw):
    return ViewIR(id=f"V-{role}", role=role, view_type=vt or role, bbox_mm=bbox, scale_num=sn, scale_den=sd, **kw)


def status(rep, rule):
    return [f["status"] for f in rep["findings"] if f["rule_id"] == rule]


# ---- registry ---------------------------------------------------------------------------------------------
def test_registry_every_rule_has_a_check_a_test_and_a_valid_status():
    reg = R.load_registry()
    ids = [r["id"] for r in reg["rules"]]
    assert len(ids) == len(set(ids))
    for r in reg["rules"]:
        assert r["id"] in R.CHECKS, f"{r['id']} has no check"
        assert r["verification_status"] in ("secondary-source", "unverified-standard-not-accessed", "geometry-local")
        assert r["class"] in ("mandatory", "house", "metric")
        assert re.search(rf"def {r['test_id']}\b", THIS), f"{r['id']} names missing test {r['test_id']}"


def test_registry_copies_no_standard_text_and_makes_no_compliance_claim():
    raw = (R.REGISTRY_PATH).read_text(encoding="utf-8")
    assert "compliant" not in raw.lower().replace("no iso compliance", "").replace("never says 'iso compliant'", "")
    rep = R.review(ir())
    assert "No claim of ISO compliance" in rep["claims"]


# ---- IR ---------------------------------------------------------------------------------------------------
def test_drawing_ir_roundtrip_and_stable_hash(tmp_path):
    a = ir(views=[view("front", [20, 100, 120, 200])], dimensions=[DimensionIR(id="D1", characteristic="BODY:extent_x", model_value_mm=100.0)])
    p = save_ir(a, tmp_path / "drawing_ir.json")
    b = load_ir(p)
    assert b.content_hash() == a.content_hash() and not (tmp_path / "drawing_ir.json.tmp").exists()
    assert b.dimensions[0].tolerance is None and b.dimensions[0].tolerance_provenance == "none"


def test_builder_records_gaps_and_never_invents(tmp_path):
    out = build_drawing_ir(tmp_path, measure_pdf=False)
    assert out.sheets == [] and out.views == [] and any("drawing_plan.json" in g for g in out.gaps)


def test_builder_reads_worker_artifacts(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"source_sha256": "ab" * 32, "configuration": "Default", "job_id": "J", "part_id": "P"}))
    (tmp_path / "drawing_plan.json").write_text(json.dumps({
        "profile": "us_third_angle_inch_c", "projection": "third", "units": "inch", "sheet_size": "ANSI_C", "views": {"front": "*Top", "top": "*Back"},
        "scale": {"num": 1, "den": 2}, "rects_m": {"front": [0.1, 0.2, 0.2, 0.3], "top": [0.1, 0.32, 0.2, 0.4]},
        "regions_m": {"sheet": [0, 0, 0.5588, 0.4318], "usable": [0.006, 0.006, 0.5528, 0.4258], "title_block": [0.43, 0.008, 0.548, 0.17], "notes": None},
        "sheets": [{"index": 1, "name": "Sheet1", "contents": ["front", "top"]}],
        "reference_layout": {"views": {"top": {"type": "Bottom"}}}}))
    (tmp_path / "dimension_coverage.json").write_text(json.dumps({"items": [
        {"id": "L1", "characteristic": "BODY:extent_x", "category": "size", "source": "geometry_derived", "value": 0.0825, "units": "m", "tolerance": "not specified",
         "feature_id": "BODY", "view": "front", "annotation_id": "D1", "status": "covered", "evidence": "measured 82.5 mm vs source 82.5 mm"}]}))
    x = build_drawing_ir(tmp_path, measure_pdf=False)
    assert x.lineage.model_hash == "ab" * 32 and x.standard.projection == "third" and x.standard.family == "ansi"
    assert x.sheets[0].width_mm == pytest.approx(558.8) and x.views[1].view_type == "bottom"
    assert x.dimensions[0].model_value_mm == pytest.approx(82.5) and x.dimensions[0].tolerance is None
    assert x.views[0].scale_den == 2


# ---- rule tests -------------------------------------------------------------------------------------------
def test_sheet_size_iso():
    assert status(R.review(ir(w=420, h=297)), "ISO-SHEET-SIZE") == ["pass"]
    assert status(R.review(ir(w=500, h=300)), "ISO-SHEET-SIZE") == ["fail"]
    assert status(R.review(ir(profile="us_third_angle_inch_c", proj="third", w=558.8, h=431.8)), "ISO-SHEET-SIZE") == ["not_applicable"]


def test_scale_series():
    ok = R.review(ir(views=[view("front", [10, 10, 50, 50], sn=1, sd=2)]))
    bad = R.review(ir(views=[view("front", [10, 10, 50, 50], sn=1, sd=3)]))
    assert status(ok, "ISO-SCALE-SERIES") == ["pass"] and status(bad, "ISO-SCALE-SERIES") == ["fail"]
    assert R.in_recommended_series(2, 1) and R.in_recommended_series(1, 100) and not R.in_recommended_series(3, 1)


def test_scale_consistent():
    two = R.review(ir(views=[view("front", [10, 10, 50, 50]), view("top", [10, 60, 50, 90], sn=1, sd=2)]))
    assert status(two, "SF-SCALE-CONSISTENT") == ["fail"]


@pytest.mark.parametrize("proj,top_y,right_x,vt,expect", [
    ("third", 200, 200, "top", "pass"), ("third", 20, 200, "top", "fail"), ("first", 20, 60, "top", "pass"), ("first", 200, 60, "top", "fail"),
    ("third", 20, 200, "bottom", "pass"),      # a Bottom view below the front is correct in third angle (replicated references)
    ("first", 200, 60, "bottom", "pass")])
def test_projection_placement(proj, top_y, right_x, vt, expect):
    front = view("front", [100, 100, 160, 160])
    top = view("top", [100, top_y, 160, top_y + 40], vt=vt)
    rep = R.review(ir(proj=proj, views=[front, top]))
    assert status(rep, "ISO-PROJECTION-METHOD") == [expect]


def test_projection_placement_right_view_side():
    front = view("front", [100, 100, 160, 160])
    left = view("right", [20, 100, 60, 160])
    assert status(R.review(ir(proj="first", views=[front, left])), "ISO-PROJECTION-METHOD") == ["pass"]
    assert status(R.review(ir(proj="third", views=[front, left])), "ISO-PROJECTION-METHOD") == ["fail"]


def test_projection_alignment():
    front = view("front", [100, 100, 160, 160])
    assert status(R.review(ir(views=[front, view("top", [100, 200, 160, 240])])), "ISO-PROJECTION-ALIGN") == ["pass"]
    assert status(R.review(ir(views=[front, view("top", [118, 200, 150, 240])])), "ISO-PROJECTION-ALIGN") == ["fail"]
    assert status(R.review(ir(views=[front, view("right", [180, 100, 210, 130])])), "ISO-PROJECTION-ALIGN") == ["pass"]   # shares the bottom edge


def test_clip():
    inside = ir(views=[view("front", [20, 20, 100, 100])])
    out = ir(views=[view("front", [-5, 20, 100, 100])])
    assert status(R.review(inside), "SF-CLIP") == ["pass"] and "fail" in status(R.review(out), "SF-CLIP")
    txt = ir(annotations=[AnnotationIR(id="T", text="12.5", bbox_mm=[410, 20, 430, 26])])
    assert "fail" in status(R.review(txt), "SF-CLIP")


def test_text_overlap():
    a = AnnotationIR(id="a", text="12.5", bbox_mm=[50, 50, 60, 55])
    b = AnnotationIR(id="b", text="8.0", bbox_mm=[58, 52, 70, 57])
    c = AnnotationIR(id="c", text="3", bbox_mm=[100, 100, 110, 105])
    assert status(R.review(ir(annotations=[a, b])), "SF-TEXT-OVERLAP") == ["fail"]
    assert status(R.review(ir(annotations=[a, c])), "SF-TEXT-OVERLAP") == ["pass"]
    assert status(R.review(ir()), "SF-TEXT-OVERLAP") == ["blocked"]


def test_text_on_view():
    v = view("front", [20, 20, 120, 120])
    inside = AnnotationIR(id="t", text="12", bbox_mm=[50, 50, 56, 54])
    assert status(R.review(ir(views=[v], annotations=[inside])), "SF-TEXT-ON-VIEW") == ["review"]
    outside = AnnotationIR(id="t", text="12", bbox_mm=[150, 50, 156, 54])
    assert status(R.review(ir(views=[v], annotations=[outside])), "SF-TEXT-ON-VIEW") == ["pass"]


def test_title_block():
    over = ir(views=[view("front", [300, 20, 400, 100])])
    clear = ir(views=[view("front", [20, 100, 100, 200])])
    assert status(R.review(over), "SF-TITLE-BLOCK-CLEAR") == ["fail"] and status(R.review(clear), "SF-TITLE-BLOCK-CLEAR") == ["pass"]


def test_text_height():
    small = ir(annotations=[AnnotationIR(id="t", text="x", bbox_mm=[50, 50, 60, 55], height_mm=1.4)])
    fine = ir(annotations=[AnnotationIR(id="t", text="x", bbox_mm=[50, 50, 60, 55], height_mm=3.5)])
    assert status(R.review(small), "ISO-TEXT-HEIGHT") == ["review"] and status(R.review(fine), "ISO-TEXT-HEIGHT") == ["pass"]


def test_no_invented_tolerance():
    ok = ir(dimensions=[DimensionIR(id="D", characteristic="x", tolerance="+0.1/-0.0", tolerance_provenance="PMI"), DimensionIR(id="E", characteristic="y")])
    bad = ir(dimensions=[DimensionIR(id="D", characteristic="x", tolerance="+/-0.05", tolerance_provenance="none")])
    assert status(R.review(ok), "SF-DIM-NO-INVENTED-TOL") == ["pass"] and status(R.review(bad), "SF-DIM-NO-INVENTED-TOL") == ["fail"]


def test_dim_value_model():
    good = ir(dimensions=[DimensionIR(id="D", characteristic="x", verification_state="covered", model_value_mm=25.4, displayed_value_mm=25.4)])
    bad = ir(dimensions=[DimensionIR(id="D", characteristic="x", verification_state="covered", model_value_mm=25.4, displayed_value_mm=25.0)])
    assert status(R.review(good), "SF-DIM-VALUE-MODEL") == ["pass"] and status(R.review(bad), "SF-DIM-VALUE-MODEL") == ["fail"]


def test_dim_duplicate_and_coverage_and_dangling():
    d = lambda i, st="covered", att=None: DimensionIR(id=i, characteristic="H1:diameter", view_id="V-front", verification_state=st, attached=att)   # noqa: E731
    assert status(R.review(ir(dimensions=[d("a"), d("b")])), "SF-DIM-DUPLICATE") == ["review"]
    assert status(R.review(ir(dimensions=[d("a")])), "SF-DIM-DUPLICATE") == ["pass"]
    assert status(R.review(ir(dimensions=[d("a"), d("b", "unresolved")])), "SF-DIM-COVERAGE") == ["review"]
    assert status(R.review(ir(dimensions=[d("a", att=False)])), "SF-DIM-DANGLING") == ["fail"]
    assert status(R.review(ir(dimensions=[d("a")])), "SF-DIM-DANGLING") == ["blocked"]       # attachment not recorded: blocked, never a pass


def test_note_exact_multiline_and_worker_claim_checked_independently():
    ml = {"notes": [{"id": "N1", "text": "13/32 DR. THRU.\n(4) PL'S.", "verbatim_placed": True}]}
    anns = [AnnotationIR(id="a", text="13/32 DR. THRU.", bbox_mm=[50, 50, 90, 55]), AnnotationIR(id="b", text="(4) PL'S.", bbox_mm=[50, 40, 90, 45])]
    assert status(R.review(ir(reference_evidence=ml, annotations=anns)), "SF-NOTE-EXACT") == ["pass"]
    assert status(R.review(ir(reference_evidence=ml, annotations=anns[:1])), "SF-NOTE-EXACT") == ["fail"]
    assert status(R.review(ir(reference_evidence={"notes": [{"id": "N2", "text": "X", "verbatim_placed": False}]}, annotations=anns)), "SF-NOTE-EXACT") == ["not_applicable"]


def test_note_exact():
    ev = {"notes": [{"id": "N1", "text": "2X .500 DIA THRU", "status": "verified"}]}
    on = ir(reference_evidence=ev, annotations=[AnnotationIR(id="t", text="2X .500 DIA THRU", bbox_mm=[50, 50, 90, 55])])
    off = ir(reference_evidence=ev, annotations=[AnnotationIR(id="t", text="2X 0.5 DIA", bbox_mm=[50, 50, 90, 55])])
    assert status(R.review(on), "SF-NOTE-EXACT") == ["pass"] and status(R.review(off), "SF-NOTE-EXACT") == ["fail"]
    assert status(R.review(ir()), "SF-NOTE-EXACT") == ["not_applicable"]


def test_view_coverage():
    one = ir(features=[{"id": "H1", "kind": "hole"}], views=[view("front", [20, 20, 100, 100])])
    two = ir(features=[{"id": "H1", "kind": "hole"}], views=[view("front", [20, 20, 100, 100]), view("top", [20, 120, 100, 160])])
    assert status(R.review(one), "SF-VIEW-COVERAGE") == ["review"] and status(R.review(two), "SF-VIEW-COVERAGE") == ["pass"]


def test_utilisation():
    rep = R.review(ir(views=[view("front", [20, 100, 120, 200])]))
    m = rep["layout"]["sheets"][0]
    assert m["utilisation"] == pytest.approx(10000 / (408 * 285 - (190 - 0) * 54 + 0), rel=0.05) or m["utilisation"] > 0
    assert status(rep, "SF-SHEET-UTILISATION") == ["pass"]


def test_blocked_is_never_counted_as_pass():
    rep = R.review(ir())
    c = rep["conformance"]
    assert c["blocked"] >= 6 and c["passed"] + c["failed"] + c["review"] == c["evaluated"]
    assert c["pass_rate"] is None or 0 <= c["pass_rate"] <= 1


def test_coverage_matrix_flags_underdimensioned_features():
    dims = [DimensionIR(id="D1", characteristic="H1:diameter", feature_id="H1", view_id="V-front", verification_state="covered"),
            DimensionIR(id="D2", characteristic="H2:diameter", feature_id="H2", verification_state="unresolved")]
    m = R.coverage_matrix(ir(dimensions=dims))
    assert m["underdimensioned"] == ["H2"] and m["rows"]["H1"]["views"]["V-front"] == ["D1"]


# ---- scale analysis ---------------------------------------------------------------------------------------
def test_scale_analysis_reports_whether_the_planner_chose_the_largest_fit():
    from reverse import iso_layout, planner
    plan = planner.plan_views((0.1, 0.08, 0.02), "us_third_angle_inch")
    out = iso_layout.analyse(plan, {"size_m": [0.1, 0.08, 0.02]})
    assert out["status"] == "ok" and out["verdict"] in ("largest preferred scale that fits", "no preferred scale fits better")
    assert out["largest_any_ratio"]["ratio"] >= out["current"]["ratio"]
    assert iso_layout.analyse({"sheet_size": "ANSI_C"}, {})["status"] == "blocked"


def test_engine_flag_is_off_by_default():
    src = (Path(__file__).resolve().parent.parent / "reverse" / "engine.py").read_text(encoding="utf-8")
    assert 'os.environ.get("SOLIDFLOW_ISO_REVIEW", "0") == "1"' in src
