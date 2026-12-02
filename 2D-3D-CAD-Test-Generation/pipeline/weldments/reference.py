"""Independent reference geometry for a weldment IR (CadQuery).

Each placed member is the profile's cross-section (pipeline/ir/sections.py, tube section with
rounded corners) swept straight along its layout line, square-cut. This is generated from the same
IR as the native model, so it verifies the CAD compiler, NOT the extraction: extraction is checked
against drawing evidence separately (scoring.py). Capability flags say what it cannot build.

Units are the IR's (inch or mm); previews and the reference compound are in those units.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

from pipeline.ir import sections
from pipeline.weldments.schema import WeldmentIR

try:                                                    # CadQuery is optional on a CI box
    import cadquery as cq
except Exception:                                       # noqa: BLE001
    cq = None


def available() -> bool:
    return cq is not None


@dataclass
class RefMember:
    instance_id: str
    member_id: str
    solid: object = None
    volume: float = 0.0
    length: float = 0.0
    box: list[float] = field(default_factory=list)       # [x0,y0,z0,x1,y1,z1]
    error: str = ""


def _section(ir: WeldmentIR, member_id: str):
    m = ir.member(member_id)
    if m is None or m.profile is None:
        return None
    sec = sections.section(m.profile.standard, m.profile.shape, m.profile.size)
    return sections.in_units(sec, ir.units or "inch")


def build_member(ir: WeldmentIR, instance_id: str) -> RefMember:
    ins = ir.instance(instance_id)
    rm = RefMember(instance_id, ins.member_id if ins else "")
    if cq is None:
        rm.error = "CadQuery is not installed"
        return rm
    sec = _section(ir, rm.member_id) if ins else None
    if ins is None or ins.start is None or ins.end is None:
        rm.error = "no layout line"
        return rm
    if sec is None:
        rm.error = "no reference cross-section for this profile (unsupported shape or size)"
        return rm
    plane = ins.plane
    if plane is None:
        rm.error = "line is not parallel to a principal plane"
        return rm
    a, b = cq.Vector(*ins.start), cq.Vector(*ins.end)
    length = (b - a).Length
    d = (b - a) / length
    normal = cq.Vector(*{"front": (0, 0, 1), "top": (0, 1, 0), "right": (1, 0, 0)}[plane])
    across = normal.cross(d)
    w, h, t, ro, ri = sec.w, sec.h, sec.t, sec.ro, sec.ri

    def rounded(sw, sh, r):
        body = cq.Workplane("XY").rect(sw, sh).extrude(length)
        return (body.edges("|Z").fillet(r) if r > 0 else body).val()

    local = rounded(w, h, ro).cut(rounded(w - 2 * t, h - 2 * t, ri))
    tool = local.moved(cq.Location(cq.Plane(origin=a, xDir=across, normal=d)))
    if abs(ins.roll_deg) > 1e-9:
        tool = tool.rotate(a, b, ins.roll_deg)
    rm.solid, rm.volume, rm.length = tool, tool.Volume(), length
    bb = tool.BoundingBox()
    rm.box = [bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax]
    return rm


def build_all(ir: WeldmentIR) -> dict[str, RefMember]:
    return {i.instance_id: build_member(ir, i.instance_id) for i in ir.instances}


def overall_box(members: dict[str, RefMember]) -> list[float]:
    """Sorted overall extents of every built member."""
    boxes = [m.box for m in members.values() if m.box]
    if not boxes:
        return []
    lo = [min(b[i] for b in boxes) for i in range(3)]
    hi = [max(b[i + 3] for b in boxes) for i in range(3)]
    return sorted(hi[i] - lo[i] for i in range(3))


def tessellate(solid, tol: float = 0.01) -> np.ndarray:
    verts, tris = solid.tessellate(tol, 0.1)
    v = np.array([(p.x, p.y, p.z) for p in verts], dtype=np.float64)
    return v[np.array(tris, dtype=np.int64)] if len(tris) else np.zeros((0, 3, 3))


def pair_gap(a: RefMember, b: RefMember) -> Optional[float]:
    """Smallest distance between two member solids (0 = touching or overlapping)."""
    if a.solid is None or b.solid is None:
        return None
    try:
        return float(a.solid.distance(b.solid))
    except Exception:                                    # noqa: BLE001
        return None


def pair_overlap(a: RefMember, b: RefMember) -> Optional[float]:
    """Volume common to two member solids (an interference); None if it could not be computed."""
    if a.solid is None or b.solid is None:
        return None
    try:
        return float(a.solid.intersect(b.solid).Volume())
    except Exception:                                    # noqa: BLE001
        return None
