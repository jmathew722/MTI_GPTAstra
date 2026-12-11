"""Native corner treatments for weldments (miter), built as SolidWorks designers do: connected layout lines form ONE Structural Member group and the group's
corner treatment is applied (``IStructuralMemberGroup.ApplyCornerTreatment`` / ``CornerTreatmentType``). Verified live 2026-12-10 on SolidWorks 2025 SP5: a 24 x 16 in
centerline rectangle of 2 x 2 x 0.25 square tube gives four bodies whose native cut list reads ANGLE1 / ANGLE2 = 45 deg and LENGTH 26 / 18 in (the OVERALL lengths).

Everything else stays in the existing compiler path. This module is used only when the plan asks for mitered joints and every member is planar on one plane (z = 0 here).
Nothing is claimed that is not read back: the result reports, per member, the measured long extent, the volume and the matched body, from the saved document.
"""
from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

IN = 0.0254
CORNER_MITER = 1                    # swCornerTreatmentType_e: swCornerTreatmentEndMiter (measured: gives 45 deg ANGLE1 / ANGLE2)


class CornerUnsupported(Exception):
    """The layout is outside what this path builds (the caller falls back to the square build and reports it)."""


def miter_groups(ir) -> list[list[str]]:
    """Instances connected by a miter joint (union-find); every other instance is its own group of one."""
    parent = {i.instance_id: i.instance_id for i in ir.instances}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for j in ir.joints:
        if (j.type or "").lower() == "miter" and j.a in parent and j.b in parent:
            parent[find(j.a)] = find(j.b)
    out: dict[str, list[str]] = {}
    for iid in parent:
        out.setdefault(find(iid), []).append(iid)
    return list(out.values())


def wants_native_corners(ir, plans: Optional[dict]) -> bool:
    return bool(plans) and any(e.treatment == "miter" for p in plans.values() for e in p.ends)


def build(app, template: str, ir, plans: dict, native_dir: Path, part_name: str, progress=None) -> dict:
    """Build the weldment with corner-treated groups, save it, and return {path, members: {iid: {...}}, groups, notes}. Raises CornerUnsupported / RuntimeError."""
    import pythoncom
    from win32com.client import VARIANT

    from pipeline import weldment_members as wm
    from pipeline.ir import sections
    from pipeline.solidworks_builder import _total_volume, create_new_part, select_ref_plane, typed

    k = IN if (ir.units or "inch") == "inch" else 0.001
    if any(abs(i.start[2]) > 1e-9 or abs(i.end[2]) > 1e-9 for i in ir.instances):
        raise CornerUnsupported("the native corner path builds layouts on the z = 0 plane only")
    by_member = {m.id: m for m in ir.members}
    keys = {}
    for i in ir.instances:
        m = by_member.get(i.member_id)
        if m is None or m.profile is None:
            raise CornerUnsupported(f"instance {i.instance_id} has no profile")
        keys[i.instance_id] = (sections.norm(m.profile.standard), sections.norm(m.profile.shape), sections.norm(m.profile.size))

    doc = create_new_part(app, template)
    sm = doc.SketchManager
    sm.AddToDB = True
    fm = typed(doc.FeatureManager, "IFeatureManager")
    if fm.InsertWeldmentFeature() is None:
        raise RuntimeError("InsertWeldmentFeature returned nothing")
    select_ref_plane(doc, "Top Plane")
    sm.InsertSketch(True)
    seg = {}
    for i in ir.instances:
        s = sm.CreateLine(i.start[0] * k, i.start[1] * k, 0, i.end[0] * k, i.end[1] * k, 0)
        if s is None:
            sm.InsertSketch(True)
            raise RuntimeError(f"CreateLine refused the layout line of {i.instance_id}")
        seg[i.instance_id] = s
    sm.InsertSketch(True)

    groups = miter_groups(ir)
    notes: list[str] = []
    by_key: dict[tuple, list[list[str]]] = {}
    for g in groups:
        ks = {keys[i] for i in g}
        if len(ks) != 1:
            raise CornerUnsupported("a mitered group mixes profiles: " + ", ".join(sorted(g)))
        by_key.setdefault(next(iter(ks)), []).append(g)
    for (std, shape, size), gs in by_key.items():
        path = wm.profile_path(std, shape)
        if not path.exists():
            raise RuntimeError(f"no profile file {path}")
        objs = []
        for ids in gs:
            sg = typed(fm.CreateStructuralMemberGroup(), "IStructuralMemberGroup")
            sg.Segments = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, [seg[i] for i in ids])
            if len(ids) > 1:
                sg.ApplyCornerTreatment = True
                sg.CornerTreatmentType = CORNER_MITER
                if not sg.ApplyCornerTreatment:
                    raise RuntimeError("ApplyCornerTreatment did not stick")
                notes.append(f"corner treatment: miter on {len(ids)} connected member(s): {', '.join(sorted(ids))}")
            objs.append(sg)
        before = _total_volume(doc)
        feat = fm.InsertStructuralWeldment5(str(path), wm.SIMPLE_CUT, True, VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, objs), size)
        if feat is None:
            raise RuntimeError(f"InsertStructuralWeldment5 returned nothing for {shape} {size}")
        if _total_volume(doc) - before <= 0:
            raise RuntimeError(f"the {shape} {size} members added no material")
    try:
        doc.EditRebuild3()
    except Exception:      # noqa: BLE001
        pass

    # ---- per-member read-back: each body matched to the instance whose layout line passes through its box (centre of the box vs the line's midpoint)
    bodies = list(doc.GetBodies2(0, False) or ())
    if len(bodies) != len(ir.instances):
        raise RuntimeError(f"{len(bodies)} bodies for {len(ir.instances)} members")
    kk = 1.0 / k
    members: dict[str, dict] = {}
    used: set[int] = set()
    for i in ir.instances:
        mid = [(i.start[n] + i.end[n]) / 2 for n in range(3)]
        best = None
        for bi, b in enumerate(bodies):
            if bi in used:
                continue
            bx = typed(b, "IBody2").GetBodyBox()
            c = [(bx[n] + bx[n + 3]) / 2 * kk for n in range(3)]
            d = math.dist(c, mid)
            if best is None or d < best[0]:
                best = (d, bi, bx)
        used.add(best[1])
        bx = best[2]
        ext = max(bx[n + 3] - bx[n] for n in range(3)) * kk
        vol = None
        try:
            vol = float(typed(bodies[best[1]], "IBody2").GetMassProperties(1.0)[3]) * kk ** 3
        except Exception:      # noqa: BLE001
            pass
        p = plans.get(i.instance_id)
        members[i.instance_id] = {"built": True, "extent": ext, "volume": vol, "expected_length": p.overall_length if p is not None else i.length,
                                  "match_distance": round(best[0], 6), "corner_native": True,
                                  "note": "Structural Member in a miter-treated group" if len(next(g for g in groups if i.instance_id in g)) > 1 else "Structural Member"}
        if progress:
            progress(i.instance_id, "built", members[i.instance_id]["note"])
    out = Path(native_dir) / f"{part_name}_ir.SLDPRT"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    code = doc.SaveAs3(str(out), 0, 1)
    title = str(typed(doc, "IModelDoc2").GetTitle())
    try:
        app.CloseDoc(title)
    except Exception:      # noqa: BLE001
        pass
    if code not in (0, True) or not out.is_file() or out.stat().st_size == 0:
        raise RuntimeError(f"SaveAs3 failed ({code})")
    return {"path": out, "members": members, "groups": groups, "notes": notes}
