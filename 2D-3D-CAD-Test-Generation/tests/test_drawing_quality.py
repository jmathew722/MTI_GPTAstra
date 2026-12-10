"""Drawing-quality hard gates DQ01-DQ08: a known-good synthetic sheet passes every gate, and each deliberately injected defect is REJECTED by the right gate.

The synthetic stage directory mimics what the worker writes (drawing_plan.json, reopen_check.json, dimension_coverage.json, inventory.json,
annotation_inventory.json, drawing.pdf). No SolidWorks, no API cost. A gate with no evidence must FAIL (unmeasured), never pass.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

fitz = pytest.importorskip("fitz")

from reverse import drawing_quality as dq   # noqa: E402

MM = 25.4 / 72.0
SHEET_W, SHEET_H = 558.8, 431.8      # ANSI C landscape, mm


def _pt(mm):
    return mm / MM


GOOD = {
    "plan": {"profile": "us_third_angle_inch_c", "projection": "third", "scale": {"num": 2, "den": 1},
             "regions_m": {"sheet": [0, 0, 0.5588, 0.4318], "usable": [0.0127, 0.00635, 0.5461, 0.4254], "title_block": [0.3811, 0.00635, 0.5461, 0.047], "notes": [0.28, 0.00635, 0.3811, 0.047]},
             "rects_m": {"front": [0.12, 0.08, 0.30, 0.23], "top": [0.12, 0.27, 0.30, 0.35], "right": [0.34, 0.08, 0.43, 0.23], "iso": [0.42, 0.30, 0.54, 0.41]}},
    "reopen": {"opened": True, "views": [
        {"name": "Drawing View1", "role": "front", "outline_m": [0.12, 0.08, 0.30, 0.23], "display_mode": 1, "edges_in_shaded": False, "orientation": "*Top", "sheet": 1},
        {"name": "Drawing View2", "role": "top", "outline_m": [0.12, 0.27, 0.30, 0.35], "display_mode": 1, "edges_in_shaded": False, "sheet": 1},
        {"name": "Drawing View3", "role": "right", "outline_m": [0.34, 0.08, 0.43, 0.23], "display_mode": 1, "edges_in_shaded": False, "sheet": 1},
        {"name": "Drawing View4", "role": "iso", "outline_m": [0.42, 0.30, 0.54, 0.41], "display_mode": 3, "edges_in_shaded": True, "orientation": "*Isometric", "sheet": 1}]},
    "coverage": {"items": [
        {"id": "L1", "characteristic": "H001:diameter", "feature_id": "H001", "status": "covered"},
        {"id": "L2", "characteristic": "H001:location_h_from_edge", "feature_id": "H001", "status": "covered"},
        {"id": "L3", "characteristic": "H001:location_v_from_edge", "feature_id": "H001", "status": "covered"},
        {"id": "L4", "characteristic": "H001:depth", "feature_id": "H001", "status": "covered"},
        {"id": "L5", "characteristic": "body:extent_x", "feature_id": "BODY", "status": "covered"}], "duplicates": []},
    "inventory": {"holes": [{"id": "H001"}]},
    "annotations": {"dimensions": [{"id": "front/D1", "dangling": False, "attached_entities": 2}],
                    "notes": [{"id": "n1", "text": "37/64 DRILL 1.12 DP", "leader_count": 1, "machining": True}]},
    "texts": [("Ø0.406 THRU", 60, 150), ("3.250", 150, 60), ("1.500", 40, 120), ("2.750", 60, 300), ("0.938", 200, 250), ("37/64 DRILL 1.12 DP", 300, 250)],
    "iso_fill": True,
}


def _raster(kind) -> "fitz.Pixmap":
    """A shaded-view stand-in: RGBA image, light grey where the part is (an ellipse: ~45 % mask coverage). 'black' = a corrupt all-black export, 'blank' = fully transparent."""
    w = h = 120
    data = bytearray()
    for y in range(h):
        for x in range(w):
            inside = ((x - w / 2) / (w * 0.34)) ** 2 + ((y - h / 2) / (h * 0.34)) ** 2 <= 1.0
            if kind == "black":
                data += bytes((0, 0, 0, 255))
            elif kind == "blank":
                data += bytes((255, 255, 255, 0))
            else:
                data += bytes((200, 202, 214, 255)) if inside else bytes((255, 255, 255, 0))
    return fitz.Pixmap(fitz.csRGB, w, h, bytes(data), True)


def _build(tmp_path: Path, spec: dict) -> Path:
    d = tmp_path / "part" / "active"
    d.mkdir(parents=True)
    (d / "drawing_plan.json").write_text(json.dumps(spec["plan"]), encoding="utf-8")
    if spec.get("reopen") is not None:
        (d / "reopen_check.json").write_text(json.dumps(spec["reopen"]), encoding="utf-8")
    (d / "dimension_coverage.json").write_text(json.dumps(spec["coverage"]), encoding="utf-8")
    (d / "inventory.json").write_text(json.dumps(spec["inventory"]), encoding="utf-8")
    if spec.get("annotations") is not None:
        (d / "annotation_inventory.json").write_text(json.dumps(spec["annotations"]), encoding="utf-8")
    doc = fitz.open()
    page = doc.new_page(width=_pt(SHEET_W), height=_pt(SHEET_H))
    for text, x, y in spec["texts"]:                      # x, y in sheet mm, y up (text baseline)
        page.insert_text((_pt(x), _pt(SHEET_H - y)), text, fontsize=10, fontname="helv")
    if spec.get("iso_fill"):
        b = spec["reopen"]["views"][-1]["outline_m"] if spec.get("reopen") else spec["plan"]["rects_m"]["iso"]
        rect = fitz.Rect(_pt(b[0] * 1000), _pt(SHEET_H - b[3] * 1000), _pt(b[2] * 1000), _pt(SHEET_H - b[1] * 1000))
        page.insert_image(rect, pixmap=_raster(spec["iso_fill"]))
    for ex in spec.get("lines", []):
        page.draw_line((_pt(ex[0]), _pt(SHEET_H - ex[1])), (_pt(ex[2]), _pt(SHEET_H - ex[3])), color=(0, 0, 0), width=0.5)
    doc.save(str(d / "drawing.pdf"))
    doc.close()
    return d


def _spec(**mut) -> dict:
    s = copy.deepcopy(GOOD)
    for k, v in mut.items():
        s[k] = v
    return s


def _gate(rep: dict, name: str) -> dict:
    return next(g for g in rep["gates"] if g["gate"] == name)


def _codes(rep: dict, name: str) -> set:
    return {d["code"] for d in _gate(rep, name)["defects"]}


def test_known_good_sheet_passes_every_gate(tmp_path):
    rep = dq.evaluate(_build(tmp_path, _spec()))
    assert rep["production_ready"] is True, [(g["gate"], g["summary"], g["defects"][:2]) for g in rep["gates"] if not g["passed"]]
    assert rep["status"] == "PRODUCTION_READY" and rep["failed_gates"] == []


def test_dq01_missing_isometric_is_rejected(tmp_path):
    s = _spec()
    s["reopen"]["views"] = [v for v in s["reopen"]["views"] if v["role"] != "iso"]
    s["iso_fill"] = False
    rep = dq.evaluate(_build(tmp_path, s))
    assert "ISO_MISSING" in _codes(rep, "DQ01") and not rep["production_ready"]


def test_dq01_isometric_not_top_right_is_rejected(tmp_path):
    s = _spec()
    s["reopen"]["views"][-1]["outline_m"] = [0.15, 0.10, 0.27, 0.20]          # lower-left quadrant
    rep = dq.evaluate(_build(tmp_path, s))
    assert "ISO_NOT_TOP_RIGHT" in _codes(rep, "DQ01")


@pytest.mark.parametrize("mode,edges", [(3, False), (1, True), (0, False)])
def test_dq01_wrong_display_style_is_rejected(tmp_path, mode, edges):
    s = _spec()
    s["reopen"]["views"][-1].update(display_mode=mode, edges_in_shaded=edges)   # shaded WITHOUT edges, hidden lines, wireframe
    rep = dq.evaluate(_build(tmp_path, s))
    assert "ISO_STYLE_WRONG" in _codes(rep, "DQ01")


def test_dq01_wrong_orientation_is_rejected(tmp_path):
    s = _spec()
    s["reopen"]["views"][-1]["orientation"] = "*Front"
    assert "ISO_ORIENTATION_WRONG" in _codes(dq.evaluate(_build(tmp_path, s)), "DQ01")


def test_dq01_pdf_without_shading_is_rejected(tmp_path):
    s = _spec(iso_fill=False)                                                   # native read-back says shaded, the exported PDF has no fill
    assert "ISO_PDF_NOT_SHADED" in _codes(dq.evaluate(_build(tmp_path, s)), "DQ01")


def test_dq01_isometric_on_title_block_is_rejected(tmp_path):
    s = _spec()
    s["reopen"]["views"][-1]["outline_m"] = [0.40, 0.30, 0.54, 0.41]
    s["reopen"]["views"][-1]["outline_m"] = [0.40, 0.04, 0.54, 0.16]          # sits on the title block (also overlaps the right view)
    codes = _codes(dq.evaluate(_build(tmp_path, s)), "DQ01")
    assert "ISO_ON_TITLE_BLOCK" in codes


def test_dq02_overlapping_dimensions_are_rejected(tmp_path):
    s = _spec(texts=GOOD["texts"] + [("1.875", 150.5, 60.5)])                   # sits on top of "3.250"
    rep = dq.evaluate(_build(tmp_path, s))
    assert "TEXT_OVERLAP" in _codes(rep, "DQ02") and "DQ02" in rep["failed_gates"]


def test_dq02_line_through_text_is_rejected(tmp_path):
    s = _spec(lines=[(140, 61, 190, 61)])                                       # a dimension line struck through "3.250"
    assert "LINE_THROUGH_TEXT" in _codes(dq.evaluate(_build(tmp_path, s)), "DQ02")


def test_dq03_clipped_text_is_rejected(tmp_path):
    s = _spec(texts=GOOD["texts"] + [("0.500 CLIPPED NOTE", 545, 200)])        # runs past the right border
    rep = dq.evaluate(_build(tmp_path, s))
    assert _codes(rep, "DQ03") & {"TEXT_OUTSIDE_BORDER", "TEXT_OFF_SHEET"}


def test_dq03_title_block_collision_is_rejected(tmp_path):
    s = _spec(texts=GOOD["texts"] + [("SIDE NOTE", 372, 25)])                   # straddles the title block's left edge
    assert "TEXT_ON_TITLE_BLOCK" in _codes(dq.evaluate(_build(tmp_path, s)), "DQ03")


def test_dq03_view_on_title_block_is_rejected(tmp_path):
    s = _spec()
    s["reopen"]["views"][2]["outline_m"] = [0.36, 0.02, 0.45, 0.16]
    assert "VIEW_ON_TITLE_BLOCK" in _codes(dq.evaluate(_build(tmp_path, s)), "DQ03")


def test_dq04_missing_feature_dimension_is_rejected(tmp_path):
    s = _spec()
    s["coverage"]["items"][3].update(status="review_required", reason="blind-hole depth not dimensioned")
    rep = dq.evaluate(_build(tmp_path, s))
    assert "HOLE_DEPTH_MISSING" in _codes(rep, "DQ04")


def test_dq04_hole_without_xy_location_is_rejected(tmp_path):
    s = _spec()
    s["coverage"]["items"] = [i for i in s["coverage"]["items"] if "location" not in i["characteristic"]]
    assert "HOLE_LOCATION_UNPLANNED" in _codes(dq.evaluate(_build(tmp_path, s)), "DQ04")


def test_dq05_detached_leader_and_dangling_dimension_are_rejected(tmp_path):
    s = _spec()
    s["annotations"]["notes"][0]["leader_count"] = 0
    s["annotations"]["dimensions"][0]["dangling"] = True
    codes = _codes(dq.evaluate(_build(tmp_path, s)), "DQ05")
    assert {"NOTE_NO_LEADER", "DIM_DANGLING"} <= codes


def test_dq06_unresolved_symbol_is_rejected(tmp_path):
    s = _spec(texts=GOOD["texts"] + [("<MOD-DIAM>0.500", 250, 100)])
    assert "SYMBOL_UNRESOLVED" in _codes(dq.evaluate(_build(tmp_path, s)), "DQ06")


@pytest.mark.parametrize("literal", ["%%c0.500", "\\U+2205 0.500", "&#216;0.500"])
def test_dq06_other_literal_markup_is_rejected(tmp_path, literal):
    s = _spec(texts=GOOD["texts"] + [(literal, 250, 100)])
    assert "SYMBOL_UNRESOLVED" in _codes(dq.evaluate(_build(tmp_path, s)), "DQ06")


def test_dq06_diameters_without_any_symbol_are_rejected(tmp_path):
    s = _spec(texts=[t for t in GOOD["texts"] if "Ø" not in t[0]] + [("0.406 THRU", 60, 150)])
    assert "DIAMETER_SYMBOLS_ABSENT" in _codes(dq.evaluate(_build(tmp_path, s)), "DQ06")


def test_dq07_projected_view_on_wrong_side_is_rejected(tmp_path):
    s = _spec()
    s["reopen"]["views"][1]["outline_m"] = [0.12, 0.00, 0.30, 0.07]            # top view BELOW the front in third angle
    assert "PROJECTION_SIDE_WRONG" in _codes(dq.evaluate(_build(tmp_path, s)), "DQ07")


def test_dq07_misaligned_projection_is_rejected(tmp_path):
    s = _spec()
    s["reopen"]["views"][2]["outline_m"] = [0.34, 0.12, 0.43, 0.27]
    assert "PROJECTION_MISALIGNED" in _codes(dq.evaluate(_build(tmp_path, s)), "DQ07")


def test_dq07_required_note_must_be_verbatim(tmp_path):
    d = _build(tmp_path, _spec())
    (d / "fidelity.json").write_text(json.dumps({"notes": [{"id": "N1", "required": True, "source_text": "37/64 DRILL 1.12 DP."}]}), encoding="utf-8")
    rep = dq.evaluate(d)
    assert "NOTE_NOT_VERBATIM" in _codes(rep, "DQ07")          # the drawing says "DP" not "DP."


def test_dq08_clustered_views_are_rejected(tmp_path):
    s = _spec()
    for v, b in zip(s["reopen"]["views"], ([0.02, 0.05, 0.08, 0.10], [0.02, 0.11, 0.08, 0.15], [0.09, 0.05, 0.13, 0.10], [0.42, 0.30, 0.54, 0.41])):
        v["outline_m"] = b
    s["reopen"]["views"][-1]["outline_m"] = [0.14, 0.12, 0.20, 0.17]
    codes = _codes(dq.evaluate(_build(tmp_path, s)), "DQ08")
    assert codes & {"VIEWS_CLUSTERED", "ORTHO_IN_CORNER", "SHEET_UNDERUSED"}


def test_missing_evidence_fails_never_passes(tmp_path):
    s = _spec()
    s["reopen"] = None
    s["annotations"] = None
    s["iso_fill"] = False
    rep = dq.evaluate(_build(tmp_path, s))
    assert _gate(rep, "DQ01")["status"] == "unmeasured" and _gate(rep, "DQ05")["status"] == "unmeasured"
    assert rep["production_ready"] is False


def test_no_aggregate_score_can_override_a_failed_gate(tmp_path):
    s = _spec()
    s["reopen"]["views"][-1]["display_mode"] = 1
    rep = dq.evaluate(_build(tmp_path, s))
    assert sum(1 for g in rep["gates"] if g["passed"]) == 7                    # seven gates pass ...
    assert rep["production_ready"] is False and rep["status"] == "BLOCKED"       # ... and one failure still blocks production
    assert "score" not in rep


def test_write_quality_is_atomic_and_readable(tmp_path):
    d = _build(tmp_path, _spec())
    rep = dq.write_quality(d)
    assert json.loads((d / "drawing_quality.json").read_text(encoding="utf-8"))["status"] == rep["status"]
    assert not (d / "drawing_quality.json.tmp").exists()


def test_planner_always_reserves_a_top_right_isometric_on_sheet_1():
    from reverse import planner
    for bbox in ((0.08255, 0.0381, 0.06985), (0.30, 0.05, 0.02), (0.012, 0.012, 0.012), (0.15, 0.15, 0.15)):
        pl = planner.plan_views(bbox, "us_third_angle_inch_c")
        assert "iso" in pl["rects_m"] and pl["sheets"][0]["contents"].count("iso") == 1 and len(pl["sheets"]) == 1
        u = pl["regions_m"]["usable"]
        x0, y0, x1, y1 = pl["rects_m"]["iso"]
        assert (x0 + x1) / 2 > (u[0] + u[2]) / 2 and (y0 + y1) / 2 > (u[1] + u[3]) / 2
        assert u[2] - x1 < 0.02 and u[3] - y1 < 0.02              # anchored in the corner
        for k in ("front", "top", "right"):
            r = pl["rects_m"][k]
            assert not (r[0] < x1 and x0 < r[2] and r[1] < y1 and y0 < r[3]), f"{k} overlaps the isometric"


def test_planner_legacy_layout_restorable(monkeypatch):
    from reverse import planner
    monkeypatch.setenv("SOLIDFLOW_DQ_LAYOUT", "0")
    assert planner.dq_layout_on() is False


def test_overlay_boxes_located_defects(tmp_path):
    s = _spec(texts=GOOD["texts"] + [("1.875", 150.5, 60.5)])
    d = _build(tmp_path, s)
    rep = dq.write_quality(d)
    assert rep.get("overlay") == "drawing_quality_overlay.png" and (d / "drawing_quality_overlay.png").stat().st_size > 1000


def test_engine_service_and_ui_are_wired_to_the_gates():
    root = Path(__file__).resolve().parents[2]
    eng = (root / "2D-3D-CAD-Test-Generation" / "reverse" / "engine.py").read_text(encoding="utf-8")
    assert 'SOLIDFLOW_DQ_GATES' in eng and 'drawing_quality.write_quality' in eng and '"production"' in eng       # status can never stay "passed" while a gate fails
    assert 'verification["status"] = "needs_review"' in eng
    svc = (root / "2D-3D-CAD-Test-Generation" / "reverse" / "service.py").read_text(encoding="utf-8")
    assert 'pj["drawing_quality"]' in svc and "drawing_quality_json" in svc
    js = (root / "FINAL_UI" / "web" / "static" / "js" / "pages" / "reverse.js").read_text(encoding="utf-8")
    assert "function dqBlock" in js and "Production export blocked" in js and "dqBlock(wrap, p, j);" in js


def test_reopen_readback_records_what_the_gates_need():
    src = (Path(__file__).resolve().parents[1] / "reverse" / "engine.py").read_text(encoding="utf-8")
    for needle in ('vrec["outline_m"]', 'vrec["display_mode"]', 'vrec["edges_in_shaded"]', "GetOrientationName", "_annotation_inventory"):
        assert needle in src


def test_dq01_unconfirmed_orientation_is_not_a_pass(tmp_path):
    s = _spec()
    s["reopen"]["views"][-1]["orientation"] = None
    assert "ISO_ORIENTATION_UNREAD" in _codes(dq.evaluate(_build(tmp_path, s)), "DQ01")


def test_section_slides_along_its_alignment_and_keeps_its_label_on_the_sheet():
    from reverse import section_views as sv
    from reverse.planner import Rect
    usable = Rect(0.0127, 0.00635, 0.5461, 0.4254)
    front = Rect(0.12, 0.14, 0.30, 0.30)
    spot = sv._slide_along_alignment(0.21, 0.225, True, 0.10, 0.04, [front], [Rect(0.38, 0.0063, 0.5461, 0.047)], usable)
    assert spot is not None
    assert abs((spot.x0 + spot.x1) / 2 - 0.21) < 1e-9                         # stays on the parent's alignment line
    assert spot.y0 - sv.SECTION_LABEL_BAND >= usable.y0 - 1e-9                # the label printed below the view is on the sheet
    assert not spot.overlaps(front)
    boxed = [Rect(0.0, 0.0, 0.6, 0.4)]                                         # nothing free anywhere -> None, never an overlapping position
    assert sv._slide_along_alignment(0.21, 0.225, True, 0.10, 0.04, boxed, [], usable) is None


@pytest.mark.parametrize("kind", ["black", "blank"])
def test_dq01_corrupt_shaded_raster_in_the_pdf_is_rejected(tmp_path, kind):
    """Live finding: repeated exports left the isometric's image black (or empty) while its bounding box still looked 'shaded'. The gate must read the pixels."""
    rep = dq.evaluate(_build(tmp_path, _spec(iso_fill=kind)))
    assert "ISO_RASTER_INVALID" in _codes(rep, "DQ01") and not rep["production_ready"]


def test_raster_health_accepts_a_healthy_shaded_image(tmp_path):
    d = _build(tmp_path, _spec())
    h = dq.raster_health(d / "drawing.pdf")
    assert h and all(x["valid"] for x in h) and 0.3 < h[0]["mask_coverage"] < 0.6 and h[0]["dark_fraction"] == 0.0


def test_engine_exports_the_final_pdf_through_the_raster_check_and_loop_exports_stay_raster_free():
    root = Path(__file__).resolve().parents[1] / "reverse"
    eng = (root / "engine.py").read_text(encoding="utf-8")
    assert "def _export_final_pdf" in eng and "drawing_quality.raster_health" in eng and "self._export_final_pdf(dd)" in eng
    ref = (root / "refrun.py").read_text(encoding="utf-8")
    assert "def _iso_display" in ref and "_iso_display(r, dd, False)" in ref and "_iso_display(r, dd, True)" in ref
