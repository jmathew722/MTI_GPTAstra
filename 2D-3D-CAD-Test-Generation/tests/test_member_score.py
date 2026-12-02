"""Per-member weldment scoring (pipeline/ir/member_score.py) on synthetic multi-body boxes.
No MTI data, no SolidWorks."""
import json

import pytest

cq = pytest.importorskip("cadquery")

from pipeline.ir.member_score import format_table, match_members, score_members, score_part_dir  # noqa: E402


def box(x, y, z, at=(0, 0, 0)):
    return cq.Solid.makeBox(x, y, z, cq.Vector(*at))


def weldment():
    """A base plate, two identical uprights at its ends, and a gusset block."""
    return [box(100, 60, 10), box(10, 60, 80, (0, 0, 10)), box(10, 60, 80, (90, 0, 10)),
            box(20, 20, 20, (40, 20, 10))]


def by_status(res):
    out = {}
    for r in res["rows"]:
        out.setdefault(r["status"], []).append(r)
    return out


def test_identical_bodies_all_match_with_zero_error():
    res = match_members(weldment(), weldment())
    assert (res["matched"], res["missing"], res["extra"]) == (4, 0, 0)
    for r in res["rows"]:
        assert r["size_error"] == 0 and r["volume_ratio"] == 1 and r["position_error_mm"] == 0
        assert r["ours"][-1] == r["mti"][-1]          # identical uprights are told apart by position


def test_missing_extra_and_size_error_are_reported():
    ours = weldment()[:3] + [box(5, 5, 200, (0, 70, 0))]          # gusset missing, a rod MTI doesn't have
    ours[0] = box(105, 60, 10)                                     # base plate 5% long
    res = match_members(ours, weldment(), labels=["A", "B1", "B2", "X"])
    s = by_status(res)
    assert [r["mti"] for r in s["missing"]] == ["mti#4"]
    assert [r["ours"] for r in s["extra"]] == ["X"]
    a = next(r for r in s["matched"] if r["ours"] == "A")
    assert a["size_error"] == pytest.approx(0.05, abs=1e-3) and a["volume_ratio"] == pytest.approx(1.05, abs=1e-3)
    assert a["position_error_mm"] == pytest.approx(2.5, abs=0.01)


def test_misplaced_member_keeps_its_match_and_reports_the_offset():
    ours = weldment()
    ours[3] = box(20, 20, 20, (40, 20, 40))                        # gusset 30 mm too high
    res = match_members(ours, weldment())
    g = next(r for r in res["rows"] if r["mti"] == "mti#4")
    assert g["status"] == "matched" and g["position_error_mm"] == pytest.approx(30, abs=0.01)


def test_whole_part_alignment_is_applied_to_every_body():
    """Our part built in another frame (rotated a quarter turn and moved): after the whole-part
    alignment each body lands on its counterpart."""
    moved = [s.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), 90).translate(cq.Vector(500, -40, 7))
             for s in weldment()]
    res = score_members(cq.Compound.makeCompound(moved), cq.Compound.makeCompound(weldment()))
    assert res["iou"] == pytest.approx(1.0, abs=1e-3)
    assert (res["matched"], res["missing"], res["extra"]) == (4, 0, 0)
    assert max(r["position_error_mm"] for r in res["rows"]) < 0.05
    assert "matched" in format_table({"part": "W", **res})


def test_part_dir_reads_reference_step_and_never_writes(tmp_path):
    ours, theirs = weldment(), weldment()[:2]
    cq.exporters.export(cq.Workplane().add(cq.Compound.makeCompound(ours)), str(tmp_path / "reference.step"))
    cq.exporters.export(cq.Workplane().add(cq.Compound.makeCompound(theirs)), str(tmp_path / "ground_truth.step"))
    before = sorted(p.name for p in tmp_path.iterdir())
    res = score_part_dir(tmp_path)
    assert res["ours_from"] == "reference.step" and res["bodies_mti"] == 2
    assert sorted(p.name for p in tmp_path.iterdir()) == before
    json.dumps(res)                                                # serialisable for the demo


def test_missing_ground_truth_is_an_error_row(tmp_path):
    assert "error" in score_part_dir(tmp_path)
