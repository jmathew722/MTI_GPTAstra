"""Weldment IR  ->  Feature IR ``BuildPlan`` (+ dimension table) for the existing compilers.

The SolidWorks compiler and the CadQuery reference already know a ``weldment`` plan made of
``structural`` features (pipeline/ir/model.py). This module is the only bridge: every coordinate
becomes a dimension id (``D001``..) so the plan keeps the repo rule "IR numbers are expressions over
dimension IDs" (0 stays the literal 0). Non-structural features (plates, holes) are not carried by
the weldment IR in this version; the extractor reports them as warnings.
"""
from __future__ import annotations

import re

from pipeline.ir.model import BuildPlan
from pipeline.weldments.schema import WeldmentIR

_PLAN_ID = re.compile(r"^[A-Za-z0-9]{1,4}$")


def ir_to_plan(ir: WeldmentIR) -> tuple[BuildPlan, dict[str, float], dict[str, str]]:
    """(plan, dims, member id map IR->plan). Raises ValueError if the IR is not buildable."""
    gate = ir.spec_gate()
    if gate:
        raise ValueError("specification gate not clear: " + "; ".join(u.field_path for u in gate))
    bad = ir.unsupported_profiles()
    if bad:
        raise ValueError("no reference cross-section / bundled profile for member(s): " + ", ".join(bad))
    dims: dict[str, float] = {}
    by_value: dict[float, str] = {}

    def expr(v: float) -> str:
        v = round(float(v), 9)
        if v == 0:
            return "0"
        if v not in by_value:
            by_value[v] = f"D{len(by_value) + 1:03d}"
            dims[by_value[v]] = v
        return by_value[v]

    idmap: dict[str, str] = {}
    for n, m in enumerate(ir.members, 1):
        idmap[m.id] = m.id if _PLAN_ID.match(m.id) and m.id not in idmap.values() else f"M{n:02d}"
    feats = []
    for n, ins in enumerate(ir.instances, 1):
        m = ir.member(ins.member_id)
        feats.append({
            "kind": "structural", "id": f"F{n:03d}", "rationale": f"{ins.instance_id} ({ins.member_id})",
            "member": idmap[ins.member_id], "material": m.material,
            "plane": ins.plane,
            "start": [expr(c) for c in ins.start], "end": [expr(c) for c in ins.end],
            "profile": {"standard": m.profile.standard, "shape": m.profile.shape, "size": m.profile.size},
        })
    counts: dict[str, int] = {}
    for ins in ir.instances:
        counts[ins.member_id] = counts.get(ins.member_id, 0) + 1
    plan = BuildPlan.model_validate({
        "part": re.sub(r"[^A-Za-z0-9_-]", "_", ir.assembly_id)[:60] or "WELDMENT",
        "frame": {"origin_kind": "corner", "units": ir.units},
        "weldment": True,
        "members": [{"id": idmap[m.id], "qty": counts.get(m.id, 1), "size": f"{m.profile.shape} {m.profile.size}",
                     "material": m.material} for m in ir.members if counts.get(m.id)],
        "features": feats,
    })
    return plan, dims, idmap
