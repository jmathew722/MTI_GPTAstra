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


# ------------------------------------------------------------------------------------------------ v15 fixtures (spec 06: trim, corners, groups, units)
def _tube_members(size: str = "3 x 3 x 0.25", material: str = "A500 steel", ids=("M",)) -> list[MemberDef]:
    w, h = (float(x) for x in size.replace(" ", "").split("x")[:2])
    shape = "square tube" if w == h else "rectangular tube"
    prof = ProfileRef(standard="ansi inch", shape=shape, size=size)
    return [MemberDef(id=i, profile=prof, material=material, evidence=FX) for i in ids]


def straight_tube_ir(length: float = 24.0, size: str = "3 x 3 x 0.25") -> WeldmentIR:
    """One tube, 24 in long along x (square ends, no joints)."""
    return WeldmentIR(assembly_id="STRAIGHT-TUBE", units="inch", members=_tube_members(size, ids=("TUBE",)),
                      instances=[Instance(instance_id="Tube-1", member_id="TUBE", start=(0.0, 0.0, 0.0), end=(length, 0.0, 0.0), evidence=FX)],
                      expected=Expected(member_count=1, overall_box=sorted([float(size.split("x")[0]), float(size.split("x")[1]), length]), overall_tol=0.01, overall_evidence=FX))


def miter_frame_ir(length: float = 24.0, width: float = 16.0, size: str = "2 x 2 x 0.25") -> WeldmentIR:
    """A rectangle of four members on the CENTERLINE path with 45-degree miters at every corner (expected: each end is cut 45 degrees from square)."""
    L, W = length / 2, width / 2
    pts = [(-L, -W), (L, -W), (L, W), (-L, W)]
    names = ["Bottom", "Right", "Top", "Left"]
    inst = [Instance(instance_id=names[k], member_id="SIDE", start=(*pts[k], 0.0), end=(*pts[(k + 1) % 4], 0.0), evidence=FX) for k in range(4)]
    joints = [Joint(id=f"J{k + 1}", a=names[k], b=names[(k + 1) % 4], type="miter", evidence=FX) for k in range(4)]
    return WeldmentIR(assembly_id="MITER-FRAME", units="inch", members=_tube_members(size, ids=("SIDE",)), instances=inst, joints=joints,
                      expected=Expected(member_count=4, overall_box=sorted([float(size.split("x")[1]), width + float(size.split("x")[0]), length + float(size.split("x")[0])]), overall_tol=0.05, overall_evidence=FX))


def t_junction_ir(through: float = 36.0, stem: float = 12.0, size: str = "3 x 3 x 0.25") -> WeldmentIR:
    """A through member along x and a stem rising from its middle (a T): the stem is trimmed to the through member's surface (butt)."""
    t = float(size.split("x")[0])
    return WeldmentIR(assembly_id="T-JUNCTION", units="inch", members=_tube_members(size, ids=("THRU", "STEM")),
                      instances=[Instance(instance_id="Through", member_id="THRU", start=(0.0, 0.0, 0.0), end=(through, 0.0, 0.0), evidence=FX),
                                 Instance(instance_id="Stem", member_id="STEM", start=(through / 2, 0.0, 0.0), end=(through / 2, stem, 0.0), evidence=FX)],
                      joints=[Joint(id="J1", a="Stem", b="Through", type="butt", evidence=FX)],
                      expected=Expected(member_count=2, overall_box=sorted([t, through, stem + t / 2]), overall_tol=0.05, overall_evidence=FX))


def multi_group_ir() -> WeldmentIR:
    """Two separate welded groups in one plan (a 4-member frame and a 3-member U bracket 40 in away): the layout reports two groups, not one frame."""
    base = frame_ir(length=24, width=18, cross_bars=1, welds=False)
    bracket = [Instance(instance_id="U-Left", member_id="BAR", start=(60.0, 0.0, 0.0), end=(60.0, 12.0, 0.0), evidence=FX),
               Instance(instance_id="U-Base", member_id="BAR", start=(60.0, 0.0, 0.0), end=(72.0, 0.0, 0.0), evidence=FX),
               Instance(instance_id="U-Right", member_id="BAR", start=(72.0, 0.0, 0.0), end=(72.0, 12.0, 0.0), evidence=FX)]
    ir = base.model_copy(deep=True)
    ir.assembly_id = "MULTI-GROUP"
    ir.members = [m.model_copy(update={"qty": None}) for m in ir.members]
    ir.instances = ir.instances + bracket
    ir.joints = ir.joints + [Joint(id="U1", a="U-Left", b="U-Base", type="butt", evidence=FX), Joint(id="U2", a="U-Right", b="U-Base", type="butt", evidence=FX)]
    ir.expected = Expected(member_count=len(ir.instances), overall_box=None, overall_evidence=FX)
    return ir


def missing_profile_ir() -> WeldmentIR:
    """A member with no profile: the specification gate pauses the run (nothing is guessed)."""
    return WeldmentIR(assembly_id="MISSING-PROFILE", units="inch", members=[MemberDef(id="A", material="A500 steel", evidence=FX)],
                      instances=[Instance(instance_id="A-1", member_id="A", start=(0.0, 0.0, 0.0), end=(10.0, 0.0, 0.0), evidence=FX)])


def mixed_units_ir() -> WeldmentIR:
    """The T-junction written in MILLIMETRES with an ANSI INCH profile (the section is converted at the boundary): its trims must equal the inch T's in mm."""
    inch = t_junction_ir()
    k = 25.4
    ir = inch.model_copy(deep=True)
    ir.assembly_id = "T-JUNCTION-MM"
    ir.units = "mm"
    ir.instances = [i.model_copy(update={"start": tuple(c * k for c in i.start), "end": tuple(c * k for c in i.end)}) for i in inch.instances]
    ir.expected = Expected(member_count=2, overall_box=None, overall_evidence=FX)
    return ir


V15 = {"straight_tube": straight_tube_ir, "miter_frame": miter_frame_ir, "t_junction": t_junction_ir, "multi_group": multi_group_ir, "missing_profile": missing_profile_ir,
       "mixed_units": mixed_units_ir}
