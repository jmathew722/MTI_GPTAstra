"""Staged planning for large multi-body parts: tiles, triage, extraction merge, cohesion validator
(spec docs/superpowers/specs/2026-11-09-large-weldment-planning-design.md). No API calls."""
import pytest

from pipeline.ir.model import BuildPlan
from pipeline.staged.cohesion import validate
from pipeline.staged.plan import ZoneResult, skeleton_only
from pipeline.staged.triage import decide

DIMS = {"D001": 4.0, "D002": 3.0, "D003": 0.5, "D004": 1.0, "D005": 2.0, "D006": 0.25, "D007": 2.0,
        "D008": 1.5}


def skeleton(extra_member: bool = False):
    feats = [
        {"kind": "prism", "id": "F001", "on": "plane(front)", "member": "A",
         "profile": {"shape": "rect", "w": "D001", "h": "D002"}, "depth": "D003"},
        {"kind": "prism", "id": "F002", "on": "face(F001,+Z)", "member": "B",
         "profile": {"shape": "rect", "w": "D004", "h": "D005", "u": "D004", "v": "D006 * 2"}, "depth": "D007"},
    ]
    members = [{"id": "A", "qty": 1}, {"id": "B", "qty": 1}]
    if extra_member:
        feats.append({"kind": "prism", "id": "F003", "on": "face(F001,+Z)", "member": "C", "status": "unresolved",
                      "rationale": "where does C sit?", "profile": {"shape": "rect", "w": "D004", "h": "D004"},
                      "depth": "D004"})
        members.append({"id": "C", "qty": 1})
    return BuildPlan.model_validate({"part": "W", "frame": {"origin_kind": "corner", "units": "inch"},
                                     "weldment": True, "members": members, "features": feats})


def zone(k, feats):
    return ZoneResult(k, f"view {k}", BuildPlan.model_validate(
        {"part": "W", "frame": {"origin_kind": "corner", "units": "inch"}, "features": feats}))


def hole(fid, on="face(F002,+Z)", u="D008", v="D008"):
    return {"kind": "hole", "id": fid, "on": on, "u": u, "v": v, "spec": {"type": "thru", "d": "D006"}}


def test_cohesive_when_zones_fit():
    plan, rep = validate(skeleton(), [zone(1, [hole("F1001")])], DIMS)
    assert rep["verdict"] == "cohesive", rep
    assert [f.id for f in plan.features] == ["F001", "F002", "F1001"]


def test_duplicate_across_zones_kept_once_and_references_follow():
    z1 = zone(1, [hole("F1001")])
    z2 = zone(2, [hole("F2001"),
                  {"kind": "pattern", "id": "F2002", "seed": "F2001", "mode": "linear", "count": "2",
                   "pitch": "D006", "dir": "+Y"}])
    plan, rep = validate(skeleton(), [z1, z2], DIMS)
    assert "F2001" in rep["dropped"]
    pat = plan.feature("F2002")
    assert pat.seed == "F1001" and pat.status == "planned"   # follows the kept copy
    assert rep["verdict"] == "cohesive with gaps"


def test_failures_are_contained_not_cascaded():
    z1 = zone(1, [hole("F1001")])
    z2 = zone(2, [hole("F2001", on="face(F003,+Z)", u="D004", v="D004"),     # on the unresolved member C
                  {"kind": "pattern", "id": "F2002", "seed": "F1001", "mode": "linear", "count": "2",
                   "pitch": "D006", "dir": "+Y"}])                           # into another zone
    z3 = ZoneResult(3, "view 3", None, "schema")
    plan, rep = validate(skeleton(extra_member=True), [z1, z2, z3], DIMS)
    assert plan.feature("F2001").status == "unresolved" and "F003" in plan.feature("F2001").rationale
    assert plan.feature("F2002").status == "unresolved"
    assert plan.feature("F1001").status == "planned"                         # the rest still builds
    assert rep["coverage"]["zones_failed"] == 1 and rep["coverage"]["members_open"] == ["C"]
    assert rep["verdict"] == "cohesive with gaps"


def test_zone_cannot_add_a_body_and_overlap_blocks():
    z1 = zone(1, [{"kind": "prism", "id": "F1001", "on": "plane(front)", "profile": {"shape": "rect", "w": "D004",
                                                                                     "h": "D004"}, "depth": "D004"}])
    plan, rep = validate(skeleton(), [z1], DIMS)
    assert "F1001" in rep["dropped"]
    bad = skeleton()
    bad.features[1].on = "plane(front)"          # B now overlaps A
    _, rep2 = validate(bad, [], DIMS)
    assert rep2["verdict"] == "incoherent" and any("overlap" in b for b in rep2["blocking"])


def test_floating_member_is_reported():
    sk = skeleton()
    sk.features[1].offset = "D007"               # B lifted off A: nothing holds it
    sk.features[1].on = "plane(front)"
    _, rep = validate(sk, [], DIMS)
    assert any(f["code"] == "member_floating" for f in rep["findings"])


def test_skeleton_only_drops_machining():
    p = skeleton()
    p.features.append(BuildPlan.model_validate({"part": "W", "frame": {"origin_kind": "corner", "units": "inch"},
                                                "features": [hole("F009")]}).features[0])
    kept, dropped = skeleton_only(p)
    assert [f.id for f in kept.features] == ["F001", "F002"] and dropped and "F009" in dropped[0]


@pytest.mark.parametrize("numbers,rows,sheet,avail,route", [
    (98, 4, None, 1, "single"),      # 2N2664: worked in one pass
    (60, 19, None, 1, "staged"),     # many parts-list rows
    (147, 2, None, 1, "staged"),     # SB18956 / A06496E: hit the output limit in one pass
    (60, 4, (2, 3), 1, "ask"),       # sheet 2 of 3, others missing
    (60, 4, (1, 1), 1, "single"),
])
def test_triage_routes(numbers, rows, sheet, avail, route):
    assert decide(numbers, rows, sheet, True, avail).route == route


def test_merge_renumbers_ids_and_rewrites_references():
    from pipeline.staged.extract import merge
    from pipeline.staged.tiles import Tile
    t1 = {"units": "inch", "confidence": 0.9, "dimensions": [{"id": "D001", "value": 2.0}],
          "features": [{"id": "F001", "related_dimensions": ["D001"]}]}
    t2 = {"units": "inch", "confidence": 0.7, "general_tolerance": ".XX +-.01",
          "dimensions": [{"id": "D001", "value": 3.0}], "features": [{"id": "F001", "related_dimensions": ["D001"]}]}
    out = merge([(Tile(1, (0, 0, 1, 1), "view"), t1), (Tile(2, (0, 0, 1, 1), "title block"), t2)])
    assert [d["id"] for d in out["dimensions"]] == ["D001", "D002"]
    assert out["features"][1]["id"] == "F002" and out["features"][1]["related_dimensions"] == ["D002"]
    assert out["confidence"] == 0.7 and out["general_tolerance"] == ".XX +-.01"
    assert out["dimensions"][1]["notes"].startswith("[tile 2: title block]")


def test_xy_cut_finds_separated_views():
    np = pytest.importorskip("numpy")
    from pipeline.staged.tiles import consolidate, xy_cut
    ink = np.zeros((200, 300), dtype=bool)
    ink[20:80, 20:120] = True          # view 1
    ink[20:80, 180:280] = True         # view 2
    ink[130:190, 20:120] = True        # view 3
    boxes = consolidate(xy_cut(ink, 10), 8)
    assert len(boxes) == 3
    assert consolidate(boxes, 2) and len(consolidate(boxes, 2)) == 2


class FakePlanner:
    """Answers the skeleton call with the skeleton (plus a stray hole to be dropped) and each zone
    call with that zone's machining; records the calls."""

    def __init__(self):
        self.calls = []

    def plan(self, drawing, images, dims, refs, instruction="", base=None):
        from pipeline.planner import PlanResult
        self.calls.append(("zone" if base is not None else "skeleton", [label for label, _ in images]))
        if base is None:
            p = skeleton()
            p.features.append(BuildPlan.model_validate(
                {"part": "W", "frame": {"origin_kind": "corner", "units": "inch"}, "features": [hole("F009")]}).features[0])
            return PlanResult(p, attempts=1)
        k = int(images[-1][0].split()[1].rstrip(":"))
        return PlanResult(zone(k, [hole(f"F{k}001", u="D008", v=f"D008 - {k - 1} * D006")]).plan, attempts=1)


def test_staged_plan_end_to_end_and_resume(tmp_path):
    from pipeline.staged.plan import staged_plan
    fp = FakePlanner()
    views = [(1, "view", "AAA"), (2, "view", "BBB")]
    r = staged_plan(fp, None, ("FULL SHEET", "XXX"), views, DIMS, frozenset(), tmp_path)
    assert [c[0] for c in fp.calls] == ["skeleton", "zone", "zone"]
    assert fp.calls[1][1] == ["FULL SHEET", "zone 1: view"]           # overview + its own tile
    assert r.report["verdict"] in ("cohesive", "cohesive with gaps") and not r.error
    assert [f.id for f in r.plan.features] == ["F001", "F002", "F1001", "F2001"]   # stray F009 dropped
    for name in ("skeleton.json", "zone_01.json", "zone_02.json", "cohesion_report.json"):
        assert (tmp_path / name).exists()
    fp2 = FakePlanner()                                                  # resume: nothing re-asked
    r2 = staged_plan(fp2, None, ("FULL SHEET", "XXX"), views, DIMS, frozenset(), tmp_path)
    assert fp2.calls == [] and [f.id for f in r2.plan.features] == [f.id for f in r.plan.features]


def test_triage_location_chart_goes_staged():
    from pipeline.staged.triage import decide
    assert decide(79, 2, None, False).route == "single"
    t = decide(79, 2, None, False, chart=True)
    assert t.route == "staged" and t.chart and "location chart" in t.reasons[0]


def test_hole_inside_another_zones_countersunk_hole_is_kept_once():
    """NIST MTC_PLATE: one zone planned the chart's rear cylinder of a countersunk mounting hole as
    a blind hole, another the full countersunk hole. The blind one lies inside it: dropped."""
    rear = {"kind": "hole", "id": "F1001", "on": "face(F001,-Z)", "u": "D006 * 2", "v": "D006 * 2",
            "spec": {"type": "blind", "d": "D006", "depth": "D003 / 2"}}
    elsewhere = {"kind": "hole", "id": "F1002", "on": "face(F001,-Z)", "u": "D008", "v": "D006 * 2",
                 "spec": {"type": "blind", "d": "D006", "depth": "D003 / 2"}}
    csk = {"kind": "hole", "id": "F2001", "on": "face(F001,+Z)", "u": "D006 * 2", "v": "D006 * 2",
           "spec": {"type": "csink", "d": "D006", "depth": "2 * D003", "csink_d": "D006 * 2", "csink_angle": "90"}}
    plan, rep = validate(skeleton(), [zone(1, [rear, elsewhere]), zone(2, [csk])], DIMS)
    ids = [f.id for f in plan.features]
    assert "F1001" not in ids and "F1001" in rep["dropped"]
    assert "F1002" in ids and "F2001" in ids                       # a hole elsewhere stays
    assert any(f["code"] == "contained_hole" and f["feature"] == "F1001" for f in rep["findings"])


def test_dense_table_tile_is_banded_between_lines_and_views_are_not():
    """NIST MTC_BOX: the location chart overflowed one extraction even as its own tile."""
    from pipeline.staged.tiles import Tile, split_dense
    table = Tile(1, (0.0, 0.0, 400.0, 300.0), "view")
    view = Tile(2, (500.0, 0.0, 900.0, 300.0), "view")
    rows = [{"text": " ".join(f"{i}.{j}" for j in range(30)), "rect": [0.0, 10.0 * i, 400.0, 10.0 * i + 8]}
            for i in range(30)]                                   # 30 lines x 30 numbers, all text
    dims = [{"text": f"{i}.5", "rect": [500.0 + 10 * i, 10.0, 508.0 + 10 * i, 18.0]} for i in range(40)]
    sparse = [{"text": "12.5 13.5 14.5", "rect": [500.0, 30.0 + 6 * i, 520.0, 34.0 + 6 * i]} for i in range(40)]
    out = split_dense([table, view], rows + dims + sparse, max_numbers=120)
    bands = [t for t in out if t.label.startswith("table band")]
    assert len(bands) == 8 and out[-1].rect == view.rect        # 4 lines (120 numbers) per band
    for t in bands:                                             # cuts fall between lines
        assert all(not (r["rect"][1] < t.rect[1] < r["rect"][3]) for r in rows)
    assert [t.index for t in out] == list(range(1, len(out) + 1))


def test_through_cut_from_a_bounded_depth_row_becomes_a_question():
    """NIST MTC_BOX: the 3 mm foot relief (chart DEPTH 70.00 TO 73.00) was planned THRU 73 mm."""
    relief = {"kind": "prism", "id": "F1001", "on": "plane(front)", "op": "cut", "depth": "thru",
              "profile": {"shape": "rect", "w": "D006", "h": "D006", "u": "D006", "v": "D006"},
              "source_callouts": ["P5 STEP: REMOVE ALL MATERIAL OUTSIDE THESE 4 OUTLINES, DEPTH 0.40 TO 0.50 ONLY"]}
    full = {"kind": "prism", "id": "F1002", "on": "plane(front)", "op": "cut", "depth": "thru",
            "profile": {"shape": "rect", "w": "D006", "h": "D006", "u": "D008", "v": "D006"},
            "source_callouts": ["P1 POCKET: REMOVE INSIDE THIS OUTLINE, DEPTH 0.00 TO 0.50 ONLY"]}
    plan, rep = validate(skeleton(), [zone(1, [relief, full])], DIMS)
    assert plan.feature("F1001").status == "unresolved" and "0.4 to 0.5" in plan.feature("F1001").rationale
    assert plan.feature("F1002").status == "planned"            # its range is the full depth
    assert any(f["code"] == "depth_range" and f["feature"] == "F1001" for f in rep["findings"])


def test_table_bands_are_planned_as_one_zone():
    from pipeline.staged.tiles import Tile, planning_tiles
    tiles = [Tile(1, (0.0, 0.0, 100.0, 40.0), "table band 1 of 3"), Tile(2, (0.0, 40.0, 100.0, 80.0), "table band 2 of 3"),
             Tile(3, (0.0, 80.0, 100.0, 120.0), "table band 3 of 3"), Tile(4, (200.0, 0.0, 300.0, 90.0), "view")]
    out = planning_tiles(tiles)
    assert [(t.index, t.label, t.rect) for t in out] == [(1, "table", (0.0, 0.0, 100.0, 120.0)),
                                                          (4, "view", (200.0, 0.0, 300.0, 90.0))]


def test_text_layer_finds_a_chart_ocr_cannot_read(tmp_path):
    """E-size generated drawings: OCR missed the chart's small text; the PDF's own text layer has
    it, with line positions in points."""
    import pymupdf
    from pipeline.ocr_locate import text_layer_boxes
    pdf = tmp_path / "t.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=3168, height=2448)
    page.insert_text((2000, 100), "FEATURE LOCATION CHART (MM).", fontsize=6)
    page.insert_text((2000, 110), "H1 3.3 X 5.5 Y 5.5 DEPTH 0.0-7.0", fontsize=6)
    doc.save(pdf)
    boxes = text_layer_boxes(pdf)
    assert [b["text"] for b in boxes] == ["FEATURE LOCATION CHART (MM).", "H1 3.3 X 5.5 Y 5.5 DEPTH 0.0-7.0"]
    assert boxes[0]["rect"][1] < boxes[1]["rect"][1] and 1990 < boxes[0]["rect"][0] < 2010


def test_zone_gets_only_its_own_tiles_items_and_ids_replay_the_merge():
    from pipeline.schema import DrawingData
    from pipeline.staged.extract import id_tiles, merge
    from pipeline.staged.plan import zone_drawing
    from pipeline.staged.tiles import Tile

    def tile_data(n):
        return {"part_name": "T", "units": "mm", "views": [], "confidence": 0.9, "warnings": [f"w{n}"],
                "dimensions": [{"id": "D001", "type": "linear", "value": float(n), "unit": "mm", "applies_to": "x"}],
                "hole_callouts": [{"id": "H001", "type": "thru", "diameter": float(n)}],
                "features": [{"id": "F001", "type": "hole", "description": f"hole {n}"}]}
    read = [(Tile(1, (0, 0, 1, 1), "table band 1 of 2"), tile_data(1)), (Tile(2, (0, 1, 1, 2), "view"), tile_data(2)),
            (Tile(3, (2, 0, 3, 1), "view"), tile_data(3))]
    merged = merge(read)
    it = id_tiles(read)
    assert {d["id"]: it[d["id"]] for d in merged["dimensions"]} == {"D001": 1, "D002": 2, "D003": 3}
    m = DrawingData.model_validate(merged)
    z = zone_drawing(m, {2}, skeleton(), it)
    assert [d.value for d in z.dimensions if d.id not in {"D001", "D003"}] == [2.0]
    assert [h.id for h in z.hole_callouts] == ["H002"] and [f.id for f in z.features] == ["F002"]
    assert [w for w in z.warnings if w.startswith("[tile")] == ["[tile 2: view] w2"]


def test_planner_puts_shared_content_before_the_zone():
    """Prompt caching needs the shared part first: full sheet, then the SHCS table and example;
    the zone image and its DrawingData come last."""
    from types import SimpleNamespace
    from pipeline.planner import Planner, TOOL_NAME
    from pipeline.schema import DrawingData
    seen = {}

    class P(Planner):
        provider = "openai"

        def _complete(self, system, messages):
            seen["content"] = messages[0]["content"]
            return SimpleNamespace(content=[], stop_reason="refusal", stop_details=None)
    m = DrawingData.model_validate({"part_name": "T", "units": "mm", "views": [], "dimensions": [], "confidence": 1.0})
    P(model="x").plan(m, [("full sheet", "AAAA"), ("zone 2: view", "BBBB")], {}, instruction="ZONE 2")
    kinds = [(c["type"], c.get("text", "")[:12]) for c in seen["content"]]
    images = [i for i, c in enumerate(seen["content"]) if c["type"] == "image"]
    texts = [c.get("text", "") for c in seen["content"]]
    shared = next(i for i, t in enumerate(texts) if "EXAMPLE" in t)
    zone_data = next(i for i, t in enumerate(texts) if "DrawingData" in t)
    assert images[0] < shared < images[1] < zone_data, kinds
    assert "ZONE 2" in texts[zone_data] and TOOL_NAME in texts[zone_data]


def _cut(fid, profile):
    return {"kind": "prism", "id": fid, "on": "face(F001,+Z)", "op": "cut", "depth": "D006",
            "profile": profile, "source_callouts": ["0.25 0.50 0.75 1.00 1.25 0.30 0.60"]}


def test_path_cuts_merge_and_different_polygons_are_not_duplicates():
    """A path profile holds lists (it crashed the duplicate check); two different polygon cuts on
    one face at one depth were treated as one because their points were left out."""
    path = {"shape": "path", "start": ["0.25", "0.25"], "segments": [
        {"kind": "line", "to": ["1.25", "0.25"]},
        {"kind": "arc", "to": ["1.25", "0.75"], "center": ["1.25", "0.50"]},
        {"kind": "line", "to": ["0.25", "0.75"]},
        {"kind": "arc", "to": ["0.25", "0.25"], "center": ["0.25", "0.50"]}]}
    tri_a = {"shape": "polygon", "points": [["0.25", "0.25"], ["1.00", "0.25"], ["0.25", "1.00"]]}
    tri_b = {"shape": "polygon", "points": [["0.30", "0.30"], ["0.60", "0.30"], ["0.30", "0.60"]]}
    z1 = zone(1, [_cut("F1001", path), _cut("F1002", tri_a)])
    z2 = zone(2, [_cut("F2001", path), _cut("F2002", tri_b)])
    plan, rep = validate(skeleton(), [z1, z2], DIMS, build_reference=False)
    assert "F2001" in rep["dropped"]                            # the same path seen twice: kept once
    assert "F2002" not in rep["dropped"] and plan.feature("F2002") is not None


def _gate1(plan):
    """Gate 1 as ir_pipeline computes it: any error other than 'unresolved' rejects the part."""
    return [(x.code, x.feature) for x in plan.check(DIMS) if x.severity == "error" and x.code != "unresolved"]


def _edge(fid, a, b, status="planned"):
    return {"kind": "edge_op", "id": fid, "operation": "chamfer", "size": "D006", "status": status,
            "edges": [f"edge_between({a},{b})"]}


def test_edge_refs_to_a_dropped_duplicate_follow_the_kept_copy():
    """Shape of A04039E (2026-11-24): a zone's chamfer named a hole that was dropped as a
    duplicate of another zone's hole, and an already unresolved fillet named another dropped
    duplicate. Only on/axis followed the kept copy, so both edge ops kept dangling refs and
    Gate 1 rejected the whole part."""
    z1 = zone(1, [hole("F1001")])
    z2 = zone(2, [hole("F2001", u="D004"), hole("F2002"),                 # F2002 repeats F1001
                  _edge("F2003", "face(F2002,+Z)", "wall(F2001)")])
    z3 = zone(3, [hole("F3001", u="D004"),                                # repeats F2001
                  _edge("F3002", "face(F3001,+Z)", "wall(F3001)", status="unresolved")])
    plan, rep = validate(skeleton(), [z1, z2, z3], DIMS, build_reference=False)
    assert {"F2002", "F3001"} <= set(rep["dropped"])
    assert plan.feature("F2003").edges == ["edge_between(face(F1001,+Z),wall(F2001))"]
    assert plan.feature("F2003").status == "planned"
    assert plan.feature("F3002").edges == ["edge_between(face(F2001,+Z),wall(F2001))"]
    assert {r["feature"] for r in rep["rebound"]} == {"F2003", "F3002"}
    assert _gate1(plan) == [] and rep["verdict"] != "incoherent"


def test_ref_to_a_missing_or_later_feature_is_contained_not_rejected():
    """A ref to an id no zone produced, or to a feature later in the plan, makes the referring
    feature unresolved (and what depends on it), recorded in the report; Gate 1 still passes."""
    z1 = zone(1, [hole("F1001"),
                  _edge("F1002", "face(F1099,+Z)", "wall(F1001)"),           # F1099: never produced
                  _edge("F1003", "face(F1004,+Z)", "wall(F1004)"),           # F1004 comes later
                  hole("F1004", u="D004"),
                  {"kind": "pattern", "id": "F1005", "seed": "F1099", "mode": "linear", "count": "2",
                   "pitch": "D006", "dir": "+Y"},
                  _edge("F1006", "face(F1005,+Z)", "wall(F1005)")])          # depends on F1005
    z2 = zone(2, [_edge("F2001", "face(F2099,+Z)", "wall(F2099)", status="unresolved")])
    plan, rep = validate(skeleton(), [z1, z2], DIMS, build_reference=False)
    for fid in ("F1002", "F1003", "F1005", "F1006"):
        assert plan.feature(fid).status == "unresolved", fid
        assert fid in rep["contained"]
    assert "F1099" in plan.feature("F1002").rationale and "later" in plan.feature("F1003").rationale
    assert plan.feature("F1001").status == plan.feature("F1004").status == "planned"
    assert any(f["code"] == "dangling_ref_contained" and f["feature"] == "F2001" for f in rep["findings"])
    assert _gate1(plan) == [] and rep["verdict"] == "cohesive with gaps"


def test_dangling_ref_rejects_only_a_feature_that_is_built():
    p = skeleton()
    extra = BuildPlan.model_validate({"part": "W", "frame": {"origin_kind": "corner", "units": "inch"},
                                      "features": [hole("F1001", on="face(F1099,+Z)")]}).features[0]
    p = p.model_copy(update={"features": p.features + [extra]})
    assert ("dangling_ref", "F1001") in _gate1(p)
    p.features[-1] = extra.model_copy(update={"status": "unresolved"})
    assert _gate1(p) == []
    assert any(x.code == "dangling_ref" and x.severity == "warning" for x in p.check(DIMS))
