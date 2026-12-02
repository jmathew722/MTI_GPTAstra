"""Hand-authored weldment IRs: fixtures for tests, the native smoke run and ``weldment_run.py --fixture``.

They are NOT extraction: every value is stated here with ``source="fixture"``, and the expected
numbers (piece count, overall box) are computed from the dimensions written in the fixture's own
metadata, never read back from the implementation under test.
"""
from __future__ import annotations

from pipeline.weldments.schema import (Expected, Instance, Joint, MemberDef, ProfileRef, Provenance, WeldSymbol,
                                       WeldmentIR)

FX = Provenance(source="fixture", raw_text="hand-authored fixture")


def frame_layout(length: float, width: float, tube: float, cross_bars: int = 1) -> list[tuple]:
    """Butt-jointed rectangular frame, inches, centered on the origin: rails full length outside to
    outside, end members and cross bars between the rails' inner faces (the layout MTI's welded
    frames use). Returns (name, (x1, y1), (x2, y2))."""
    L, W, h = length / 2, width / 2, tube / 2
    inner = W - tube
    out = [("Rail 1", (-L, -W + h), (L, -W + h)), ("Rail 2", (-L, W - h), (L, W - h)),
           ("End 1", (-L + h, -inner), (-L + h, inner)), ("End 2", (L - h, -inner), (L - h, inner))]
    for i in range(cross_bars):
        x = -L + (i + 1) * length / (cross_bars + 1)
        out.append((f"Cross bar {i + 1}", (x, -inner), (x, inner)))
    return out


def frame_ir(length: float = 27.0, width: float = 21.0, tube: str = "3 x 3 x 0.25", cross_bars: int = 1,
             welds: bool = True) -> WeldmentIR:
    """27 x 21 in frame of 3 x 3 x 0.25 square tube (ANSI inch), one cross bar. Expected, from the
    dimensions above: 5 pieces; overall box 3 x 21 x 27 in (the tube's depth, the frame's 21 x 27)."""
    t = float(tube.split("x")[0])                 # the section's width across the layout line
    depth = float(tube.split("x")[1])             # its height, along the layout plane's normal
    names = frame_layout(length, width, t, cross_bars)
    shape = "square tube" if t == depth else "rectangular tube"
    prof = ProfileRef(standard="ansi inch", shape=shape, size=tube)
    members = [MemberDef(id="RAIL", profile=prof, material="A500 steel", qty=2, evidence=FX),
               MemberDef(id="END", profile=prof, material="A500 steel", qty=2, evidence=FX),
               MemberDef(id="BAR", profile=prof, material="A500 steel", qty=cross_bars, evidence=FX)]
    inst = []
    for name, (x1, y1), (x2, y2) in names:
        mid = "RAIL" if name.startswith("Rail") else ("END" if name.startswith("End") else "BAR")
        inst.append(Instance(instance_id=name.replace(" ", "-"), member_id=mid, start=(x1, y1, 0.0), end=(x2, y2, 0.0), evidence=FX))
    joints = []
    for k, (rail, other) in enumerate([("Rail-1", "End-1"), ("Rail-1", "End-2"), ("Rail-2", "End-1"), ("Rail-2", "End-2")], 1):
        joints.append(Joint(id=f"J{k}", a=rail, b=other, type="butt", evidence=FX,
                            weld=WeldSymbol(raw="fillet weld, size not stated on the fixture", type="fillet", evidence=FX) if welds else None))
    return WeldmentIR(assembly_id=f"FRAME-{length:g}x{width:g}", units="inch", members=members, instances=inst, joints=joints,
                      expected=Expected(member_count=len(inst), overall_box=sorted([depth, width, length]), overall_tol=0.01,
                                        overall_evidence=FX))


def incomplete_ir() -> WeldmentIR:
    """A deliberately unbuildable fixture: no profile, no end point, no units. It can never pass."""
    return WeldmentIR(assembly_id="INCOMPLETE", units=None,
                      members=[MemberDef(id="A")],
                      instances=[Instance(instance_id="A-1", member_id="A", start=(0, 0, 0), end=None)])


def wrong_count_ir() -> WeldmentIR:
    """Buildable, but the drawing 'states' 9 pieces and the IR places 5: a critical extraction mismatch."""
    ir = frame_ir()
    ir.expected.member_count = 9
    return ir
