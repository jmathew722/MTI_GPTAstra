"""Independent interference check on reference solids (CadQuery / OpenCASCADE), no SOLIDWORKS.

Each component may carry a ``fixture_solid`` description (a box with through holes, a cylinder, a headed cylinder, a tube). The solids are placed with the SOLVED poses and
intersected pairwise (bounding boxes first). The native SolidWorks interference manager is the other, independent measurement; the worker compares the two.

Intended contact and press fits are DOCUMENTED exceptions (``AssemblyIR.contact_policy``): a stated contact may only touch (overlap volume ~ 0); a stated press fit may
overlap up to ``max_overlap_mm3``. Anything else with overlap volume above ``MIN_VOLUME_MM3`` is an interference.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, asdict
from typing import Optional

import numpy as np

from pipeline.assembly import transforms as T
from pipeline.assembly.schema import AssemblyIR, ComponentDef

MIN_VOLUME_MM3 = 1e-3
TOUCH_TOL_MM = 1e-4


@dataclass
class PairResult:
    a: str
    b: str
    volume_mm3: float
    status: str            # clear | interference | contact_ok | press_fit_ok | press_fit_exceeded | contact_overlaps
    note: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def available() -> tuple[bool, str]:
    try:
        import cadquery  # noqa: F401
        return True, "cadquery"
    except Exception as e:      # noqa: BLE001
        return False, f"cadquery unavailable ({type(e).__name__})"


def solid_of(c: ComponentDef):
    """CadQuery shape of a component's reference solid in its LOCAL frame, or None when the component has none."""
    import cadquery as cq
    s = c.fixture_solid
    if not s:
        return None
    kind = s.get("kind")
    if kind == "box":
        w, h, d = s["size"]
        wp = cq.Workplane("XY").box(w, h, d, centered=(True, True, False))
        for x, y, dia in s.get("holes", []) or []:
            wp = wp.cut(cq.Workplane("XY").center(x, y).circle(dia / 2).extrude(d + 2).translate((0, 0, -1)))
        return wp.val()
    if kind == "cylinder":
        return cq.Workplane("XY").circle(s["dia"] / 2).extrude(s["length"]).val()
    if kind == "headed_cylinder":
        shank = cq.Workplane("XY").circle(s["dia"] / 2).extrude(s["length"])
        head = cq.Workplane("XY").circle(s["head_dia"] / 2).extrude(s["head_len"]).translate((0, 0, -s["head_len"]))
        return shank.union(head).val()
    if kind == "tube":
        return cq.Workplane("XY").circle(s["od"] / 2).circle(s["id"] / 2).extrude(s["length"]).val()
    raise ValueError(f"unknown fixture solid kind {kind!r}")


def _placed(shape, pose: T.Pose):
    import math
    import cadquery as cq
    rv = T.log_rotvec(pose.R)
    ang = float(np.linalg.norm(rv))
    axis = (rv / ang) if ang > 1e-12 else np.array([0.0, 0.0, 1.0])
    loc = cq.Location(cq.Vector(*[float(x) for x in pose.position]), cq.Vector(*[float(x) for x in axis]), math.degrees(ang))
    return shape.moved(loc)


def check(ir: AssemblyIR, poses: Optional[dict[str, T.Pose]] = None) -> list[PairResult]:
    """Pairwise results for every instance pair whose bounding boxes touch or overlap (others are clear and not listed)."""
    ok, why = available()
    if not ok:
        raise RuntimeError(why)
    comps = {c.id: c for c in ir.components}
    solids: dict[str, object] = {}
    for inst in ir.instances:
        c = comps.get(inst.component)
        if c is None:
            continue
        base = solid_of(c)
        if base is None:
            continue
        pose = (poses or {}).get(inst.id) or T.Pose(inst.pose.position, inst.pose.rotation)
        solids[inst.id] = _placed(base, pose)
    allow = {}
    for a in ir.contact_policy:
        allow[frozenset((a.a, a.b))] = a
    out: list[PairResult] = []
    for ia, ib in itertools.combinations(sorted(solids), 2):
        sa, sb = solids[ia], solids[ib]
        ba, bb = sa.BoundingBox(), sb.BoundingBox()
        if (ba.xmax < bb.xmin - TOUCH_TOL_MM or bb.xmax < ba.xmin - TOUCH_TOL_MM or ba.ymax < bb.ymin - TOUCH_TOL_MM or bb.ymax < ba.ymin - TOUCH_TOL_MM
                or ba.zmax < bb.zmin - TOUCH_TOL_MM or bb.zmax < ba.zmin - TOUCH_TOL_MM):
            continue
        try:
            vol = float(sa.intersect(sb).Volume())
        except Exception:      # noqa: BLE001 - a degenerate boolean (pure face contact) is zero overlap
            vol = 0.0
        pol = allow.get(frozenset((ia, ib)))
        if vol > MIN_VOLUME_MM3:
            if pol is not None and pol.kind == "press_fit":
                if vol <= pol.max_overlap_mm3 + 1e-9:
                    out.append(PairResult(ia, ib, vol, "press_fit_ok", f"documented: {pol.reason}"))
                else:
                    out.append(PairResult(ia, ib, vol, "press_fit_exceeded", f"overlap {vol:.3f} mm3 exceeds the documented {pol.max_overlap_mm3:g} mm3"))
            elif pol is not None:
                out.append(PairResult(ia, ib, vol, "contact_overlaps", "a documented CONTACT must not overlap"))
            else:
                out.append(PairResult(ia, ib, vol, "interference", "unintended overlap"))
        else:
            out.append(PairResult(ia, ib, 0.0, "contact_ok" if pol is not None else "contact", "touching only" + (f" (documented: {pol.reason})" if pol else "")))
    return out


def unintended(results: list[PairResult]) -> list[PairResult]:
    return [r for r in results if r.status in ("interference", "press_fit_exceeded", "contact_overlaps")]
