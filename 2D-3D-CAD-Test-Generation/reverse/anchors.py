"""Native anchors for machining notes and the exterior radius (spec 05).  Needs a live SOLIDWORKS drawing; the decisions come from ``reverse.fidelity``.

* ``anchor_for``     the view edge a source note's leader must attach to (a hole's circle, or the silhouette edge nearest the source note for a surface note)
* ``add_fillet_dimension``  a native radius dimension on the exterior corner arcs of a face-on view (supplemental unless the source prints a radius)
"""
from __future__ import annotations

import logging
from typing import Optional

from reverse import dimension, fidelity

log = logging.getLogger(__name__)


def view_ctx(r, dd, role: str) -> Optional[dimension.ViewCtx]:
    cache = r.__dict__.setdefault("_anchor_ctx", {})
    if role not in cache:
        sw = (r.plan.get("views") or {}).get(role)
        try:
            cache[role] = dimension.ViewCtx(dd, role, sw) if role in dd.views else None
        except Exception as e:      # noqa: BLE001
            log.warning("view context %s failed: %s", role, e)
            cache[role] = None
    return cache[role]


def face_on_roles(r, hole: dict) -> list[str]:
    """Views that look along the hole's axis, i.e. show its circle (secondary views first so the base view's dimensions keep their lanes)."""
    roles = [k for k, sw in (r.plan.get("views") or {}).items() if k in (r.plan.get("rects_m") or {}) and fidelity.look_axis(sw) == hole.get("axis")]
    return sorted(roles, key=lambda k: (k != "front", k))


def anchor_for(r, dd, match: dict, note: dict, frame=None) -> Optional[dict]:
    """The attachment target for a matched note, or None (the note is then placed plain and reported as unanchored).  Returns
    {"ent": IEdge, "view": role, "feature_ids": [...], "basis": str}."""
    if match.get("kind") == "hole_callout" and match.get("hole_ids"):
        holes = {h["id"]: h for h in r.inv.get("holes", [])}
        h = holes.get(match["hole_ids"][0])
        if not h:
            return None
        want = "largest" if match["parsed"].get("cbore") else "smallest"
        for role in face_on_roles(r, h):
            ctx = view_ctx(r, dd, role)
            if ctx is None:
                continue
            e = ctx.circle_for(h, want)
            if e is not None:
                return {"ent": e["ent"], "view": role, "feature_ids": list(match["hole_ids"]), "basis": f"{want} circle of {h['id']} in the {role} view"}
        return None
    if match.get("kind") == "surface_grind" and frame is not None and note.get("bbox_pt"):
        bx = note["bbox_pt"]
        cx, cy = frame.to_sheet((bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2)
        best = None
        for role in (r.plan.get("rects_m") or {}):
            if role not in dd.views or role == "iso":
                continue
            ctx = view_ctx(r, dd, role)
            if ctx is None:
                continue
            x0, y0, x1, y1 = ctx.outline
            dxo = max(x0 - cx, 0, cx - x1)
            dyo = max(y0 - cy, 0, cy - y1)
            d = (dxo * dxo + dyo * dyo) ** 0.5
            if best is None or d < best[0]:
                best = (d, role, ctx)
        if best is None:
            return None
        _, role, ctx = best
        x0, y0, x1, y1 = ctx.outline
        side = ("right" if cx > x1 else "left") if (cx > x1 or cx < x0) else ("top" if cy > y1 else "bottom")
        e = ctx.silhouette(side)
        if e is None:
            return None
        return {"ent": e["ent"], "view": role, "feature_ids": [], "basis": f"{side} silhouette edge of the {role} view, nearest the source note"}
    return None


def add_fillet_dimension(dm, role: str, create: bool = True) -> Optional[dict]:
    """Native radius dimension on one exterior corner arc of ``role`` (a face-on view).  Returns the record or None when the view has no repeated exterior
    arc.  The measured value is read back and compared with the arc's radius; a mismatch is reported, never overridden."""
    ctx = dm.ctx.get(role) or dimension.ViewCtx(dm.dd, role, (dm.plan.get("views") or {}).get(role))
    hole_r = [h["diameter_m"] / 2 for h in dm.inv.get("holes", []) if h.get("diameter_m")]
    for h in dm.inv.get("holes", []):
        for s in h.get("steps") or []:
            hole_r.append(float(s["radius_m"]))
        if h.get("counterbore"):
            hole_r.append(float(h["counterbore"]["diameter_m"]) / 2)
    arcs = [e for e in ctx.edges if e["kind"] == "circle"]
    info = fidelity.fillet_candidates(arcs, hole_r)
    if info["radius_m"] is None:
        return {"added": False, **info}
    pick = next(e for e in arcs if not e.get("closed") and abs(e["radius_m"] - info["radius_m"]) < 2e-5)
    if not create:          # Reference Exact: a radius the source does not print is a SUPPLEMENTAL candidate, reported for approval and not drawn
        return {"added": False, "candidate": True, "supplemental": True, "view": role, "label": fidelity.fillet_note_text(info["radius_m"], info["count"], dm.units), **info}
    dm._clear()
    if not dm._select([pick["ent"]]):
        return {"added": False, "reason": "the corner arc could not be selected", **info}
    x0, y0, x1, y1 = ctx.outline
    sx, sy = pick["sc"]
    px = x1 + 0.012 if sx > (x0 + x1) / 2 else x0 - 0.012
    py = y1 + 0.012 if sy > (y0 + y1) / 2 else y0 - 0.012
    dd_obj = dm.dd.mdl.AddRadialDimension2(px, py, 0)
    if dd_obj is None:
        return {"added": False, "reason": "SOLIDWORKS did not create the radius dimension", **info}
    ann_id = dm._id("D")
    meas = dm._record(dd_obj, ann_id, "exterior radius (supplemental)", "h")
    ok = meas is not None and abs(meas - info["radius_m"]) < 5e-5
    return {"added": True, "annotation_id": ann_id, "measured_m": meas, "arc_radius_m": info["radius_m"], "count": info["count"], "value_matches_arc": ok,
            "label": fidelity.fillet_note_text(info["radius_m"], info["count"], dm.units), "view": role, "supplemental": True}
