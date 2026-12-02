"""Structural-member builder: pure parts (layout and checks); SolidWorks is verified live."""
import pytest

from pipeline.weldment_members import MemberResult, frame_layout, member_checks


def _len(m):
    (_, (x1, y1), (x2, y2)) = m
    return ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5


def test_butt_jointed_frame_layout():
    lay = frame_layout(27, 21, 3, cross_bars=1)
    names = [m[0] for m in lay]
    assert names == ["Rail 1", "Rail 2", "End 1", "End 2", "Cross bar 1"]
    assert [round(_len(m), 6) for m in lay] == [27, 27, 15, 15, 15]   # rails outside to outside
    rail, end = lay[0], lay[2]
    assert rail[1][1] == pytest.approx(-9.0)            # rail centerline 1.5 in inside the outline
    assert end[1] == (pytest.approx(-12.0), pytest.approx(-7.5))   # fitted member ends at the rail's inner face


def test_member_checks_catch_a_wrong_area_or_length():
    ok = [MemberResult("A", 27, True, 27 * 2.589, 27.0), MemberResult("B", 15, True, 15 * 2.589, 15.0)]
    area, bad = member_checks(ok)
    assert area == pytest.approx(2.589) and bad == []
    wrong = ok + [MemberResult("C", 15, True, 15 * 2.7, 15.0), MemberResult("D", 15, True, 15 * 2.589, 18.0),
                  MemberResult("E", 15, False, note="refused")]
    _, bad = member_checks(wrong)
    assert [b.split(":")[0] for b in bad] == ["C", "D", "E"]


def test_insert_member_is_one_group_one_feature(monkeypatch):
    """The IR compiler and build_members share insert_member: one segment, one group, one
    InsertStructuralWeldment5 (simple cut) with the profile file and its size."""
    pytest.importorskip("pythoncom")
    import pipeline.solidworks_builder as sb
    from pipeline import weldment_members as wm

    class Group:
        Segments = None
        Angle = 0.0

    class Feat:
        Name = ""

    class FM:
        def __init__(self):
            self.calls = []

        def CreateStructuralMemberGroup(self):
            self.group = Group()
            return self.group

        def InsertStructuralWeldment5(self, path, connected, protrude, groups, config):
            self.calls.append((path, connected, protrude, config))
            return Feat()

    doc = type("Doc", (), {"FeatureManager": FM()})()
    monkeypatch.setattr(sb, "typed", lambda obj, iface: obj)
    square = wm.profile_path("ansi inch", "square tube")
    feat = wm.insert_member(doc, object(), square, "3 x 3 x 0.25", "F001 A")
    fm = doc.FeatureManager
    assert fm.calls == [(str(square), wm.SIMPLE_CUT, True, "3 x 3 x 0.25")]
    assert feat.Name == "F001 A" and fm.group.Angle == 0.0 and fm.group.Segments is not None
    wm.insert_member(doc, object(), wm.profile_path("ansi inch", "rectangular tube"), "6 x 4 x 0.25", angle=1.5)
    assert fm.group.Angle == 1.5


def test_end_cap_volume_matches_the_live_probe():
    from pipeline.weldment_members import end_cap_volume_in3
    # live 2026-11-29: 3 x 3 x 0.25 tube, cap 0.25 thick, 0.125 inset -> 1.8906 in3
    assert end_cap_volume_in3(3, 3, 0.25, 0.125) == pytest.approx(1.8906, abs=1e-4)
