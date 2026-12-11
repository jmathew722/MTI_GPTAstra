"""Assembly fixtures (no CAD needed to define them; the SolidWorks worker builds the primitives natively).

Every fixture is an AssemblyIR plus the answers an independent analysis must reproduce (``expect``). The component geometry is built from PRIMITIVES whose local frame is
exact by construction (``pipeline.assembly.parts``): a box is centred in x/y and spans z in [0, depth]; a cylinder is centred on the z axis and spans z in [0, length];
through holes run along z. Reference geometry below is stated in that frame, with native signatures so SolidWorks can find the same entity.

Fixtures (spec 06): concentric pin, offset bracket, bolted plate with repeated hardware, nested assembly, movable hinge, conflicting mates, missing configuration,
interference, intended contact.
"""
from __future__ import annotations

import math
from typing import Callable

from pipeline.assembly.schema import (AssemblyIR, ComponentDef, ContactAllowance, DofAllowance, Evidence, Instance, Mate, MateRef, PoseIR, RefGeom, load_ir)


def _plane(rid: str, point, normal, native=None, note="") -> RefGeom:
    return RefGeom(id=rid, kind="plane", point=point, direction=normal, native=native or {"kind": "planar_face", "normal": list(normal), "point": list(point)}, note=note)


def _axis(rid: str, point, direction, radius: float, length: float, note="") -> RefGeom:
    return RefGeom(id=rid, kind="axis", point=point, direction=direction, note=note,
                   native={"kind": "cyl_face", "axis_point": list(point), "axis_dir": list(direction), "radius_mm": radius, "length_mm": length})


def _std(rid: str, name: str, normal) -> RefGeom:
    return RefGeom(id=rid, kind="plane", point=(0, 0, 0), direction=normal, native={"kind": "std_plane", "name": name})


def box_component(cid: str, w: float, h: float, d: float, *, holes: list[tuple[float, float, float]] = (), name: str = "", config: str = "Default",
                  configs: list[str] | None = None, material: str = "") -> ComponentDef:
    """A w x h x d box centred in x/y, z in [0, d], with through holes (x, y, diameter) along z. References: bottom (z=0, -z), top (z=d, +z), hole axes."""
    refs = [_std("front", "Front Plane", (0, 0, 1)), _std("right", "Right Plane", (1, 0, 0)), _std("topx", "Top Plane", (0, 1, 0)),
            _plane("bottom", (0, 0, 0), (0, 0, -1)), _plane("top", (0, 0, d), (0, 0, 1)),
            _plane("side_px", (w / 2, 0, d / 2), (1, 0, 0)), _plane("side_nx", (-w / 2, 0, d / 2), (-1, 0, 0)),
            _plane("side_py", (0, h / 2, d / 2), (0, 1, 0)), _plane("side_ny", (0, -h / 2, d / 2), (0, -1, 0))]
    for k, (x, y, dia) in enumerate(holes, 1):
        refs.append(_axis(f"hole{k}", (x, y, 0), (0, 0, 1), dia / 2, d, note=f"through hole {k}, dia {dia:g}"))
    return ComponentDef(id=cid, name=name or cid, source_kind="generated", config=config, configs=configs or [config], material=material,
                        generate={"primitive": "box", "w": w, "h": h, "d": d, "holes": [list(x) for x in holes]},
                        fixture_solid={"kind": "box", "size": [w, h, d], "holes": [list(x) for x in holes]}, references=refs)


def cylinder_component(cid: str, dia: float, length: float, *, head_dia: float = 0.0, head_len: float = 0.0, name: str = "", config: str = "Default",
                       configs: list[str] | None = None, material: str = "") -> ComponentDef:
    """A cylinder on the z axis, z in [0, length]; an optional head (larger dia) occupies z in [-head_len, 0]. References: axis, tip (z=length, +z), seat (z=0, -z)."""
    # with a head the "seat" is the head's underside (z = 0, facing +z toward the shank); a headless pin's seat is its z = 0 end face (facing -z)
    refs = [_std("front", "Front Plane", (0, 0, 1)), _axis("axis", (0, 0, 0), (0, 0, 1), dia / 2, length), _plane("tip", (0, 0, length), (0, 0, 1)),
            _plane("seat", (0, 0, 0), (0, 0, 1) if head_len else (0, 0, -1))]
    solid = {"kind": "cylinder", "dia": dia, "length": length}
    if head_len:
        solid = {"kind": "headed_cylinder", "dia": dia, "length": length, "head_dia": head_dia, "head_len": head_len}
    return ComponentDef(id=cid, name=name or cid, source_kind="generated", config=config, configs=configs or [config], material=material,
                        generate={"primitive": "cylinder", "dia": dia, "length": length, "head_dia": head_dia, "head_len": head_len}, fixture_solid=solid, references=refs)


def _mate(mid, mtype, a, b=None, **kw) -> Mate:
    return Mate(id=mid, type=mtype, a=MateRef(instance=a[0], ref=a[1]), b=(MateRef(instance=b[0], ref=b[1]) if b else None), evidence=Evidence(source="fixture"), **kw)


def _inst(iid, comp, pos=(0, 0, 0), fixed=False, **kw) -> Instance:
    return Instance(id=iid, component=comp, pose=PoseIR(position=pos), fixed=fixed, **kw)


# ---------------------------------------------------------------------------------------------- fixtures
def concentric_pin() -> dict:
    block = box_component("BLOCK", 40, 40, 20, holes=[(0, 0, 10)], name="Block with a 10 mm hole")
    pin = cylinder_component("PIN", 10, 30, name="Pin dia 10 x 30")
    ir = AssemblyIR(assembly_id="PIN-IN-BLOCK", components=[block, pin],
                    instances=[_inst("block", "BLOCK", fixed=True), _inst("pin", "PIN", pos=(2.0, -1.5, -4.0))],
                    mates=[_mate("M1", "concentric", ("block", "hole1"), ("pin", "axis")),
                           _mate("M2", "coincident", ("block", "bottom"), ("pin", "seat"), align="aligned", offset_mm=-5.0)],
                    dof_policy=[DofAllowance(instance="pin", allowed_dof=1, note="a round pin may spin about its own axis")])
    return {"ir": ir.model_dump(mode="json"), "expect": {"fully_constrained": False, "dof_total": 1, "pin_dof": 1, "conflicts": [], "redundant": [],
                                                       "pin_pose": {"position": [0, 0, 5.0]}, "bom": {"BLOCK": 1, "PIN": 1}, "interference": [],
                                                       "note": "offset -5 along the block-bottom normal (-z) puts the pin seat at z = +5 (5 mm above the block bottom, inside the block)"}}


def offset_bracket() -> dict:
    base = box_component("BASE", 60, 40, 10, holes=[(-20, 0, 6), (20, 0, 6)], name="Base plate")
    brk = box_component("BRACKET", 40, 40, 10, holes=[(-10, 0, 6), (10, 0, 6)], name="Bracket")
    ir = AssemblyIR(assembly_id="OFFSET-BRACKET", components=[base, brk],
                    instances=[_inst("base", "BASE", fixed=True), _inst("brk", "BRACKET", pos=(5, 3, 14))],
                    mates=[_mate("M1", "coincident", ("base", "top"), ("brk", "bottom"), align="anti_aligned"),
                           _mate("M2", "coincident", ("base", "side_py"), ("brk", "side_py"), align="aligned"),
                           _mate("M3", "distance", ("base", "side_nx"), ("brk", "side_nx"), offset_mm=-10.0, align="aligned")])      # offset is measured along the first plane's outward normal: -10 = 10 mm INSIDE the base edge
    return {"ir": ir.model_dump(mode="json"), "expect": {"fully_constrained": True, "dof_total": 0, "conflicts": [], "redundant": [],
                                                       "brk_pose": {"position": [0.0, 0.0, 10.0]}, "bom": {"BASE": 1, "BRACKET": 1}, "interference": []}}


def bolted_plate() -> dict:
    plate = box_component("PLATE", 100, 60, 8, holes=[(-30, -15, 8.5), (30, -15, 8.5), (-30, 15, 8.5), (30, 15, 8.5)], name="Plate 4 x dia 8.5")
    cover = box_component("COVER", 100, 60, 6, holes=[(-30, -15, 8.5), (30, -15, 8.5), (-30, 15, 8.5), (30, 15, 8.5)], name="Cover")
    bolt = cylinder_component("BOLT_M8", 8, 22, head_dia=13, head_len=5, name="Bolt M8 x 22", configs=["Default"])
    washer = box_component("WASHER_8", 16, 16, 1.6, holes=[(0, 0, 8.5)], name="Washer 8 (square stand-in)")
    insts = [_inst("plate", "PLATE", fixed=True), _inst("cover", "COVER", pos=(0.5, -0.5, 9))]
    mates = [_mate("C1", "coincident", ("plate", "top"), ("cover", "bottom"), align="anti_aligned"),
             _mate("C2", "concentric", ("plate", "hole1"), ("cover", "hole1")), _mate("C3", "concentric", ("plate", "hole2"), ("cover", "hole2"))]
    for k in range(1, 5):                                  # repeated hardware: four bolts and four washers, no source duplicated
        insts += [Instance(id=f"bolt{k}", component="BOLT_M8", pose=PoseIR(position=(0, 0, 20 + k), rotation=((1, 0, 0), (0, -1, 0), (0, 0, -1)))),   # shank pointing down (-z)
                  _inst(f"washer{k}", "WASHER_8", pos=(0, 0, 16 + k))]
        mates += [_mate(f"B{k}a", "concentric", ("plate", f"hole{k}"), (f"bolt{k}", "axis")),
                  _mate(f"B{k}b", "concentric", ("plate", f"hole{k}"), (f"washer{k}", "hole1")),
                  _mate(f"B{k}c", "coincident", ("washer%d" % k, "top"), (f"bolt{k}", "seat"), align="anti_aligned"),
                  _mate(f"B{k}d", "coincident", ("cover", "top"), (f"washer{k}", "bottom"), align="anti_aligned")]
    ir = AssemblyIR(assembly_id="BOLTED-PLATE", components=[plate, cover, bolt, washer], instances=insts, mates=mates,
                    dof_policy=[DofAllowance(instance=f"bolt{k}", allowed_dof=1, note="a bolt spins about its axis") for k in range(1, 5)]
                    + [DofAllowance(instance=f"washer{k}", allowed_dof=1, note="a washer spins about its axis") for k in range(1, 5)])
    return {"ir": ir.model_dump(mode="json"), "expect": {"bom": {"PLATE": 1, "COVER": 1, "BOLT_M8": 4, "WASHER_8": 4}, "conflicts": [], "interference": None,
                                                       "note": "bolts spin about their axes; the cover is placed by two concentric hole mates and the face mate"}}


def nested_assembly() -> dict:
    sub_block = box_component("BLOCK", 40, 40, 20, holes=[(0, 0, 10)], name="Block")
    sub_pin = cylinder_component("PIN", 10, 30, name="Pin")
    sub = AssemblyIR(assembly_id="PIN-UNIT", components=[sub_block, sub_pin], instances=[_inst("block", "BLOCK", fixed=True), _inst("pin", "PIN", pos=(1, 1, 1))],
                     mates=[_mate("S1", "concentric", ("block", "hole1"), ("pin", "axis")), _mate("S2", "coincident", ("block", "bottom"), ("pin", "seat"), align="aligned")])
    base = box_component("BASE", 120, 60, 10, holes=[(-30, 0, 10), (30, 0, 10)], name="Base")
    unit = ComponentDef(id="UNIT", name="Pin unit (subassembly)", source_kind="assembly", subassembly="PIN-UNIT", references=[
        _std("front", "Front Plane", (0, 0, 1)),
        _plane("bottom", (0, 0, 0), (0, 0, -1), native={"kind": "planar_face", "normal": [0, 0, -1], "point": [0, 0, 0], "child": "block"}, note="the block's bottom face"),
        _axis("pin_axis", (0, 0, 0), (0, 0, 1), 5.0, 30.0)])
    unit.references[2].native["child"] = "pin"          # the block's hole and the pin share this axis: the pin's own cylinder is meant
    ir = AssemblyIR(assembly_id="TWO-UNITS", components=[base, unit], subassemblies={"PIN-UNIT": sub},
                    instances=[_inst("base", "BASE", fixed=True), _inst("unitA", "UNIT", pos=(-30, 0, 12)), _inst("unitB", "UNIT", pos=(30, 0, 12))],
                    mates=[_mate("N1", "coincident", ("base", "top"), ("unitA", "bottom"), align="anti_aligned"), _mate("N2", "coincident", ("base", "top"), ("unitB", "bottom"), align="anti_aligned"),
                           _mate("N3", "concentric", ("base", "hole1"), ("unitA", "pin_axis")), _mate("N4", "concentric", ("base", "hole2"), ("unitB", "pin_axis"))],
                    dof_policy=[DofAllowance(instance="unitA", allowed_dof=1, note="the unit spins about its pin"), DofAllowance(instance="unitB", allowed_dof=1, note="the unit spins about its pin")])
    return {"ir": ir.model_dump(mode="json"), "expect": {"bom_expand": {"BASE": 1, "BLOCK": 2, "PIN": 2}, "bom_rolled": {"BASE": 1, "UNIT": 2}, "cycle": False}}


def movable_hinge() -> dict:
    leaf_a = box_component("LEAF_A", 50, 30, 3, holes=[(0, 0, 6)], name="Hinge leaf A")
    leaf_b = box_component("LEAF_B", 50, 30, 3, holes=[(0, 0, 6)], name="Hinge leaf B")
    pin = cylinder_component("HPIN", 6, 12, name="Hinge pin")
    ir = AssemblyIR(assembly_id="HINGE", components=[leaf_a, leaf_b, pin],
                    instances=[_inst("a", "LEAF_A", fixed=True), _inst("b", "LEAF_B", pos=(0, 0, 4)), _inst("pin", "HPIN", pos=(0, 0, -3))],
                    mates=[_mate("H1", "concentric", ("a", "hole1"), ("b", "hole1")), _mate("H2", "coincident", ("a", "top"), ("b", "bottom"), align="anti_aligned"),
                           _mate("H3", "concentric", ("a", "hole1"), ("pin", "axis")), _mate("H4", "coincident", ("a", "bottom"), ("pin", "seat"), align="aligned", offset_mm=3.0)],
                    dof_policy=[DofAllowance(instance="b", allowed_dof=1, note="the hinge leaf turns about the pin (intended)"),
                                DofAllowance(instance="pin", allowed_dof=1, note="the pin spins")])
    return {"ir": ir.model_dump(mode="json"), "expect": {"fully_constrained": False, "b_dof": 1, "b_status": "intended_motion", "conflicts": [], "dof_total": 2}}


def conflicting_mates() -> dict:
    a = box_component("A", 40, 40, 10, name="A")
    b = box_component("B", 40, 40, 10, name="B")
    ir = AssemblyIR(assembly_id="CONFLICT", components=[a, b], instances=[_inst("a", "A", fixed=True), _inst("b", "B", pos=(0, 0, 12))],
                    mates=[_mate("K1", "distance", ("a", "top"), ("b", "bottom"), offset_mm=0.0, align="anti_aligned", priority=0),
                           _mate("K2", "distance", ("a", "top"), ("b", "bottom"), offset_mm=5.0, align="anti_aligned", priority=1)])
    return {"ir": ir.model_dump(mode="json"), "expect": {"conflicts": ["K2"], "converged_without_conflicting": True}}


def redundant_mates() -> dict:
    a = box_component("A", 40, 40, 10, name="A")
    b = box_component("B", 40, 40, 10, name="B")
    ir = AssemblyIR(assembly_id="REDUNDANT", components=[a, b], instances=[_inst("a", "A", fixed=True), _inst("b", "B", pos=(0, 0, 11))],
                    mates=[_mate("R1", "coincident", ("a", "top"), ("b", "bottom"), align="anti_aligned"),
                           _mate("R2", "coincident", ("a", "top"), ("b", "bottom"), align="anti_aligned")])
    return {"ir": ir.model_dump(mode="json"), "expect": {"redundant": ["R2"], "conflicts": []}}


def missing_config() -> dict:
    a = box_component("A", 40, 40, 10, name="A", config="Default", configs=["Default", "Long"])
    ir = AssemblyIR(assembly_id="MISSING-CONFIG", components=[a], instances=[_inst("a", "A", fixed=True, config="Huge")])
    return {"ir": ir.model_dump(mode="json"), "expect": {"codes": ["MISSING_CONFIG"]}}


def interference() -> dict:
    a = box_component("A", 40, 40, 10, name="A")
    b = box_component("B", 40, 40, 10, name="B")
    ir = AssemblyIR(assembly_id="INTERFERENCE", components=[a, b], instances=[_inst("a", "A", fixed=True), _inst("b", "B", pos=(10, 0, 5), fixed=True)])
    return {"ir": ir.model_dump(mode="json"), "expect": {"interference": [["a", "b"]], "overlap_mm3": 30 * 40 * 5}}


def intended_contact() -> dict:
    a = box_component("A", 40, 40, 10, name="A")
    b = box_component("B", 40, 40, 10, name="B")
    ir = AssemblyIR(assembly_id="CONTACT", components=[a, b], instances=[_inst("a", "A", fixed=True), _inst("b", "B", pos=(0, 0, 10), fixed=True)],
                    contact_policy=[ContactAllowance(a="a", b="b", kind="contact", reason="b rests on a: face contact is intended")])
    return {"ir": ir.model_dump(mode="json"), "expect": {"interference": [], "contact": [["a", "b"]]}}


def press_fit() -> dict:
    block = box_component("BLOCK", 40, 40, 20, holes=[(0, 0, 10)], name="Block")
    pin = cylinder_component("PIN", 10.2, 30, name="Pin dia 10.2 in a dia 10 hole")
    ir = AssemblyIR(assembly_id="PRESS-FIT", components=[block, pin], instances=[_inst("block", "BLOCK", fixed=True), _inst("pin", "PIN", pos=(0, 0, -5), fixed=True)],
                    contact_policy=[ContactAllowance(a="block", b="pin", kind="press_fit", max_overlap_mm3=300.0, reason="0.2 mm interference fit, documented")])
    return {"ir": ir.model_dump(mode="json"), "expect": {"press_fit": [["block", "pin"]]}}


FIXTURES: dict[str, Callable[[], dict]] = {
    "concentric_pin": concentric_pin, "offset_bracket": offset_bracket, "bolted_plate": bolted_plate, "nested_assembly": nested_assembly,
    "movable_hinge": movable_hinge, "conflicting_mates": conflicting_mates, "redundant_mates": redundant_mates, "missing_config": missing_config,
    "interference": interference, "intended_contact": intended_contact, "press_fit": press_fit,
}

DESCRIPTIONS = {
    "concentric_pin": "Two parts: a block with a hole and a pin, concentric + flush (one intended spin).",
    "offset_bracket": "A bracket mated flat on a base plate with two offset edge mates (fully constrained).",
    "bolted_plate": "Plate + cover with four repeated bolts and washers (one source file, many instances).",
    "nested_assembly": "A pin-in-block subassembly used twice on a base (BOM expand / roll-up).",
    "movable_hinge": "Two hinge leaves on a pin: the leaf turns (intended 1 DOF).",
    "conflicting_mates": "Two distance mates that cannot both hold (the second is flagged).",
    "redundant_mates": "The same face mate applied twice (the second is redundant).",
    "missing_config": "An instance asks for a configuration the component does not offer.",
    "interference": "Two blocks overlapping by 30 x 40 x 5 mm.",
    "intended_contact": "Two blocks touching face to face with a documented contact allowance.",
    "press_fit": "A 10.2 mm pin in a 10 mm hole with a documented press-fit allowance.",
}


def get(name: str) -> dict:
    if name not in FIXTURES:
        raise KeyError(f"unknown fixture {name!r}; available: {sorted(FIXTURES)}")
    return FIXTURES[name]()


def get_ir(name: str) -> AssemblyIR:
    return load_ir(get(name)["ir"])
