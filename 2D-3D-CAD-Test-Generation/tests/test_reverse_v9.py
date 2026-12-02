"""v9 drawing-fidelity guards (spec 02): no placeholder notes, verbatim reference notes without a typed heading, honest status."""
from __future__ import annotations

import types

from reverse import compare, planner, refrun, replicate


class _DD:
    def __init__(self):
        self.notes = []

    def note(self, text, x, y):
        self.notes.append(text)
        return object()


def _runner(notes):
    reg = {"notes": (0.0, 0.0, 0.2, 0.2)}
    part = types.SimpleNamespace(part_id="P", reference={"warnings": []})
    return types.SimpleNamespace(
        ref_ex={"source": {"filename": "A001151E.PDF"}, "notes": notes}, plan={"regions_m": reg}, part=part, outlines={}, issues=[], ref_notes_box=None)


def test_reference_notes_block_has_only_the_source_text_no_heading():
    kind = sorted(compare.GENERAL_NOTE_KINDS)[0]
    notes = [{"id": "N1", "kind": kind, "text": "BREAK ALL SHARP EDGES .010 MAX"}, {"id": "N2", "kind": kind, "text": "MATERIAL: 1018 STEEL"}]
    r, dd = _runner(notes), _DD()
    carried = refrun.add_reference_notes(r, dd)
    assert carried == {"N1", "N2"}
    text = dd.notes[0]
    assert "BREAK ALL SHARP EDGES .010 MAX" in text and "MATERIAL: 1018 STEEL" in text
    for bad in ("REFERENCE NOTES", "SOURCE DRAWING", "FOR REVIEW", "A001151E"):
        assert bad not in text
    assert not replicate.placeholder_notes([{"id": "x", "text": text}])


def test_placeholder_wording_is_flagged_but_the_sources_own_text_is_not():
    recs = [{"id": "a", "text": "SEE SOURCE PDF"}, {"id": "b", "text": "REFER TO SOURCE DRAWING"}, {"id": "c", "text": "reference notes from the part"},
            {"id": "d", "text": "BREAK ALL SHARP EDGES"}]
    assert [p["id"] for p in replicate.placeholder_notes(recs)] == ["a", "b", "c"]
    assert [p["id"] for p in replicate.placeholder_notes(recs, ["NOTE 4: SEE SOURCE PDF"])] == ["b", "c"]


def test_placeholder_note_blocks_a_verified_status():
    th = replicate.thresholds(None)
    m = {"sheet_scale_exact": True, "view_scales": [], "unintended_clipping": 0, "critical_mismatches": 0, "notes_verbatim": {"mismatched": [], "symbols_unverified": []},
         "view_center_dev_mm": {"max": 0.0}, "annotation_anchor_dev_mm": {"max": 0.0}, "missing_views": [], "pages_missing": [], "unresolved_source_items": 0}
    assert replicate.decide_status(m, th)[0] == "verified"
    m["placeholder_notes"] = [{"id": "a", "phrase": "SEE SOURCE PDF"}]
    status, why = replicate.decide_status(m, th)
    assert status == "needs_review" and "placeholder" in why


# ------------------------------------------------------------------ replication: a source that puts the depth view BELOW the plan base (A001151E)

PW, PH = 1585.0, 1214.0
BLOCK_EXT = {"x": 0.0825, "y": 0.0381, "z": 0.0699}          # 3.25 x 1.5 x 2.75 in; base = *Top (x by z), depth y


def _norm(b):
    return [b[0] / PW, b[1] / PH, b[2] / PW, b[3] / PH]


def _view(i, t, b):
    n = _norm(b)
    return {"id": i, "type": t, "bbox_norm": n, "center_norm": [(n[0] + n[2]) / 2, (n[1] + n[3]) / 2], "confidence": 0.9}


BLOCK_REF = {"sheet": {"width_pt": PW, "height_pt": PH, "projection": "third angle", "units": "inch", "scale_text": "1 = 1"},
             "views": [_view("V1", "Front", [424.78, 228.23, 660.94, 428.54]), _view("V2", "Right", [776.65, 229.45, 887.6, 429.76]),
                       _view("V3", "Bottom", [426.37, 547.51, 660.94, 655.56])]}


def test_projected_view_dims_follow_the_base_not_the_standard_view_names():
    views = {"front": "*Top", "top": "*Back", "right": "*Right"}
    assert planner.role_dims(views, "front", BLOCK_EXT) == (0.0825, 0.0699)
    assert planner.role_dims(views, "top", BLOCK_EXT) == (0.0825, 0.0381)          # same width as the base, shows the depth
    assert planner.role_dims(views, "right", BLOCK_EXT) == (0.0381, 0.0699)        # same height as the base, shows the depth (NOT the *Right 2.75 x 1.5)


def test_replication_reproduces_all_three_source_views_with_the_elevation_below_the_plan():
    from reverse import reflayout
    plan = planner.plan_views((0.0825, 0.0381, 0.0699), "us_third_angle_inch_c", hole_axes={"y": 2}, scale_override=(1, 1))
    assert plan["views"]["front"] == "*Top"
    rec = reflayout.apply_reference(plan, BLOCK_REF, BLOCK_EXT, replicate=True)
    got = {r: v.get("reference_view") for r, v in rec["views"].items() if v.get("reference_view")}
    assert got == {"front": "V1", "top": "V3", "right": "V2"}, rec["views"]
    assert not any(v.get("status") == "omitted_not_in_source" for k, v in rec["views"].items() if k != "iso")


def test_note_font_is_fitted_into_the_source_box_width_so_a_border_label_is_not_clipped():
    from reverse import srcmap
    fr = srcmap.SheetFrame.physical(1585, 1214)
    tall_label = [1380.0, 1180.0, 1450.0, 1215.0]                       # a short scan label whose box is tall but narrow: "MODEL No. 90 B"
    h = replicate.note_height_pt(tall_label, "MODEL No. 90 B", fr)
    chars = len("MODEL No. 90 B")
    assert h * 0.55 * chars <= (tall_label[2] - tall_label[0]) * 1.01 + 1e-6 or h == 3.0       # the printed width stays inside the box (or the 3 pt floor)
    wide = replicate.note_height_pt([0, 0, 600, 30], "ABC", fr)
    assert wide > h                                                      # a wide box still takes the height-derived size


def test_revision_comes_from_the_printed_title_block_never_the_filename():
    spec = {"pages": [{"title_block": {"revision": {"value": {"REV": {"text": "B", "status": "present"}}, "status": "present"}}}]}
    assert refrun.revision_of(spec) == {"status": "present", "value": "REV B"}
    none = {"pages": [{"title_block": {"revision": {"value": None, "status": "missing"}}}]}
    assert refrun.revision_of(none, {"notes": []}) == {"status": "missing", "value": None}
    note = {"notes": [{"kind": "revision", "text": "REV  C  12/01/78", "uncertain": True}]}
    assert refrun.revision_of(none, note) == {"status": "unreadable", "value": "REV C 12/01/78"}


def test_text_at_the_sources_own_page_edge_is_an_inherited_clip_not_a_defect():
    ex = {"sheet": {"width_pt": 1000, "height_pt": 800},
          "notes": [{"text": "CHARTPAK LEEDS, MASS.", "bbox_pt": [900, 795, 980, 799]}, {"text": "BREAK EDGES", "bbox_pt": [100, 100, 200, 120]}],
          "annotations": []}
    assert replicate.source_edge_texts(ex) == {"CHARTPAK LEEDS, MASS."}
    th = replicate.thresholds(None)
    m = {"sheet_scale_exact": True, "view_scales": [], "unintended_clipping": 0, "critical_mismatches": 0, "notes_verbatim": {"mismatched": [], "symbols_unverified": []},
         "view_center_dev_mm": {"max": 0.0}, "annotation_anchor_dev_mm": {"max": 0.0}, "missing_views": [], "pages_missing": [], "unresolved_source_items": 0, "source_clipped_items": 1}
    status, why = replicate.decide_status(m, th)
    assert status == "needs_review" and "source's own page edge" in why           # reported, never silently called verified


def test_low_confidence_text_blocks_verified_and_is_never_silently_corrected():
    th = replicate.thresholds(None)
    m = {"sheet_scale_exact": True, "view_scales": [], "unintended_clipping": 0, "critical_mismatches": 0, "notes_verbatim": {"mismatched": [], "symbols_unverified": []},
         "view_center_dev_mm": {"max": 0.0}, "annotation_anchor_dev_mm": {"max": 0.0}, "missing_views": [], "pages_missing": [], "unresolved_source_items": 0, "uncertain_text_items": 2}
    status, why = replicate.decide_status(m, th)
    assert status == "needs_review" and "low confidence" in why
