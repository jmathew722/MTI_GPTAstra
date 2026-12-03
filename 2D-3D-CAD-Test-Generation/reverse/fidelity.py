"""Drawing fidelity v2 (spec docs/solidflow-upgrades/drawing-fidelity-v2): pure logic shared by the engine, the API and the tests.

Nothing here touches SOLIDWORKS.  The native side (display modes, attached notes, radius dimensions) lives in ``reverse/drawing.py`` and the engine; this module
decides WHAT to do and scores/gates the outcome:

* ``hidden_policy``      which view shows which hole's hidden geometry (selective hidden lines, spec 04)
* ``match_notes``        source machining/drill/thread/grind notes -> the CAD feature they describe (spec 03/05); never by nearest pixel alone
* ``pitch_audit``        small-hole pitch / edge-offset completeness (spec 05, D05/D06)
* ``fillet_candidates``  exterior radius from the part's own arcs (spec 05, D07); always labelled supplemental when the source does not print it
* ``score``              drawing-specific 0-100 score, the spec-07 weights, the P0 gate and the verification state
* ``resolve_mode``       Reference Exact / Manufacturing Optimized (spec 06/08)

Unknown values are ``None``, never zero.  Raw note text is never changed here.
"""
from __future__ import annotations

import math
import re
from typing import Any, Optional

SCHEMA_VERSION = 1
MODES = ("reference_exact", "manufacturing_optimized")
SW_DISPLAY_HIDDEN_VISIBLE = 1            # swDisplayMode_e.swHIDDEN_GREYED (hidden lines shown); 2 = swHIDDEN (removed).  Verified by read-back.
SW_DISPLAY_HIDDEN_REMOVED = 2
INCH = 0.0254

# swDisplayMode / view-direction axes of SOLIDWORKS standard views, in PART space (the view looks along this axis)
VIEW_AXIS = {"*Front": "z", "*Back": "z", "*Top": "y", "*Bottom": "y", "*Left": "x", "*Right": "x"}
VIEW_SIDE = {"*Front": "+", "*Back": "-", "*Top": "+", "*Bottom": "-", "*Right": "+", "*Left": "-"}      # the side of the part the viewer stands on
ROLE_PRIORITY = ("top", "right", "front", "iso")        # which projected view gets a hole's hidden geometry first (the secondary views, not the base)

WEIGHTS = {"geometry_views": 20, "dimensions": 25, "machining_notes": 20, "hidden_centerlines": 15, "leaders_text": 10, "layout": 10}
P0_CODES = {"REFERENCE_MISMATCH", "MISSING_REQUIRED_DIMENSION", "DIMENSION_VALUE_MISMATCH", "NOTE_NOT_VERBATIM", "DETACHED_REQUIRED_LEADER", "CLIPPING", "EXPORT_INVALID",
            "HIDDEN_GEOMETRY_NOT_RENDERED", "PLACEHOLDER_NOTE", "VIEW_MISSING", "UNVERIFIED_SOURCE_CRITICAL"}


# ------------------------------------------------------------------ modes
def resolve_mode(requested: Optional[str], reference_applied: bool) -> dict:
    """Spec 08: Reference Exact is the default when a reference is applied, Manufacturing Optimized otherwise.  An explicit request wins, except that Exact
    needs a reference (without one it is refused and reported, never silently emulated)."""
    req = (requested or "").strip().lower().replace(" ", "_").replace("-", "_") or None
    if req in ("exact", "reference"):
        req = "reference_exact"
    if req in ("optimized", "optimised", "manufacturing"):
        req = "manufacturing_optimized"
    if req is not None and req not in MODES:
        return {"mode": "reference_exact" if reference_applied else "manufacturing_optimized", "requested": requested, "note": f"Unknown layout mode {requested!r}; the default was used."}
    if req == "reference_exact" and not reference_applied:
        return {"mode": "manufacturing_optimized", "requested": requested, "note": "Reference Exact needs a reference drawing; none was applied, so Manufacturing Optimized was used."}
    mode = req or ("reference_exact" if reference_applied else "manufacturing_optimized")
    return {"mode": mode, "requested": requested, "note": ""}


# ------------------------------------------------------------------ hidden geometry (spec 04)
def look_axis(sw_view: str) -> Optional[str]:
    return VIEW_AXIS.get(str(sw_view or "").strip())


def _end_points(h: dict) -> Optional[tuple[list[float], list[float]]]:
    """The two end points of a hole's axis in part space, from its steps (d0/d1 along the axis, centre in the two perpendicular axes)."""
    steps = h.get("steps") or []
    if not steps or h.get("axis") not in ("x", "y", "z"):
        return None
    ax = "xyz".index(h["axis"])
    d0 = min(min(s["d0_m"], s["d1_m"]) for s in steps)
    d1 = max(max(s["d0_m"], s["d1_m"]) for s in steps)
    perp = [i for i in range(3) if i != ax]
    cen = h.get("center_m") or [0.0, 0.0]
    a, b = [0.0] * 3, [0.0] * 3
    for k, i in enumerate(perp):
        a[i] = b[i] = float(cen[k])
    a[ax], b[ax] = d0, d1
    return a, b


def _seg_dist(p0, p1, q0, q1) -> float:
    """Minimum distance between two 3D segments (Ericson, Real-Time Collision Detection 5.1.9)."""
    def sub(a, b): return [a[i] - b[i] for i in range(3)]
    def dot(a, b): return sum(a[i] * b[i] for i in range(3))
    def clamp(x): return max(0.0, min(1.0, x))
    d1, d2, r = sub(p1, p0), sub(q1, q0), sub(p0, q0)
    a, e, f = dot(d1, d1), dot(d2, d2), dot(d2, r)
    eps = 1e-18
    if a <= eps and e <= eps:
        s = t = 0.0
    elif a <= eps:
        s, t = 0.0, clamp(f / e)
    else:
        c = dot(d1, r)
        if e <= eps:
            s, t = clamp(-c / a), 0.0
        else:
            b = dot(d1, d2)
            den = a * e - b * b
            s = clamp((b * f - c * e) / den) if den > eps else 0.0
            t = (b * s + f) / e
            if t < 0.0:
                t, s = 0.0, clamp(-c / a)
            elif t > 1.0:
                t, s = 1.0, clamp((b - c) / a)
    c1 = [p0[i] + d1[i] * s for i in range(3)]
    c2 = [q0[i] + d2[i] * t for i in range(3)]
    return math.sqrt(sum((c1[i] - c2[i]) ** 2 for i in range(3)))


def intersecting_holes(holes: list[dict]) -> dict[str, list[str]]:
    """{hole id: [ids of holes whose bore it breaks into]} (a side port meeting a counterbored bore).  Only holes on different axes can intersect."""
    out: dict[str, list[str]] = {}
    ends = {h["id"]: _end_points(h) for h in holes}
    for i, a in enumerate(holes):
        for b in holes[i + 1:]:
            if a.get("axis") == b.get("axis") or not ends.get(a["id"]) or not ends.get(b["id"]):
                continue
            ra, rb = float(a.get("diameter_m") or 0) / 2, float(b.get("diameter_m") or 0) / 2
            if _seg_dist(*ends[a["id"]], *ends[b["id"]]) <= ra + rb:
                out.setdefault(a["id"], []).append(b["id"])
                out.setdefault(b["id"], []).append(a["id"])
    return out


def needs_hidden_geometry(h: dict, meets: dict[str, list[str]]) -> list[str]:
    """Why this hole's internal geometry must be drawn (empty = a plain through hole, whose circle says everything)."""
    why = []
    if not h.get("through"):
        why.append("blind")
    if h.get("counterbore") or len(h.get("steps") or []) > 1 and not h.get("through"):
        why.append("stepped_or_counterbored")
    if h["id"] in meets:
        why.append("intersects_" + "_".join(meets[h["id"]]))
    return why


def hidden_policy(inv: dict, plan: dict) -> dict:
    """Which views show hidden lines.  A non-trivial hole (blind, counterbored, intersecting) must be seen edge-on in at least one view; it is drawn in ONE
    such view, chosen by ``ROLE_PRIORITY`` (the secondary projected view, never the face-on view that already shows its circle).  Views that carry no such
    hole stay hidden-lines-removed so unrelated clutter is not drawn.  Returns {"views": {role: {...}}, "holes": {id: {...}}, "unplaced": [...]}."""
    holes = [h for h in inv.get("holes", []) if h.get("steps")]
    meets = intersecting_holes(holes)
    views = {role: {"sw_view": sw, "look": look_axis(sw), "mode": "removed", "holes": [], "reasons": []} for role, sw in (plan.get("views") or {}).items()
             if role in (plan.get("rects_m") or {})}
    holes_out: dict[str, dict] = {}
    unplaced: list[str] = []
    for h in holes:
        why = needs_hidden_geometry(h, meets)
        if not why:
            continue
        edge_on = [r for r in ROLE_PRIORITY if r in views and views[r]["look"] and views[r]["look"] != h["axis"]]
        if not edge_on:
            unplaced.append(h["id"])
            holes_out[h["id"]] = {"why": why, "view": None}
            continue
        r = edge_on[0]
        views[r]["mode"] = "visible"
        views[r]["holes"].append(h["id"])
        views[r]["reasons"] = sorted(set(views[r]["reasons"]) | set(why))
        holes_out[h["id"]] = {"why": why, "view": r, "also": []}
    for h in holes:         # a hole that opens on the far side of a face-on view is invisible there unless hidden lines are shown (its circle is behind the material)
        if h["id"] not in holes_out or h.get("entry_side") not in ("+", "-"):
            continue
        for r, v in views.items():
            if v["look"] == h["axis"] and VIEW_SIDE.get(v["sw_view"]) not in (None, h["entry_side"]):
                v["mode"] = "visible"
                v["holes"].append(h["id"])
                v["reasons"] = sorted(set(v["reasons"]) | {"opens_on_far_side"})
                holes_out[h["id"]]["also"].append(r)
    return {"views": views, "holes": holes_out, "unplaced": unplaced, "schema_version": SCHEMA_VERSION}


def dashed_strokes_in_rect(drawings: list[dict], rect_pt: tuple[float, float, float, float], min_len_pt: float = 1.0) -> int:
    """Count dashed strokes (PyMuPDF ``page.get_drawings()`` records) that fall inside a rectangle of the page (points).  Used to prove on the EXPORTED PDF that
    the hidden lines of a view survive: a display mode that read back correctly but exported solid or nothing is not a pass."""
    x0, y0, x1, y1 = rect_pt
    n = 0
    for d in drawings:
        dash = str(d.get("dashes") or "")
        if not dash or dash.startswith("[] 0") or dash.strip() in ("", "[]"):
            continue
        r = d.get("rect")
        if r is None:
            continue
        if r.x0 >= x0 - 1 and r.x1 <= x1 + 1 and r.y0 >= y0 - 1 and r.y1 <= y1 + 1 and max(r.width, r.height) >= min_len_pt:
            n += 1
    return n


# ------------------------------------------------------------------ source notes -> CAD features (spec 03/05)
_FRAC = re.compile(r"(?<![\d.])(\d{1,3})\s*/\s*(\d{1,3})(?![\d])")
_DEC = re.compile(r"(?<![\d/])(\d*\.\d+|\d+)(?![\d/])")
_DEPTH = re.compile(r"(\d*\.\d+|\d+)\s*(?:DP|DEEP)\b", re.I)
_QTY = re.compile(r"\(\s*(\d+)\s*\)\s*(?:PL|HL|PLS|PL'S|HL'S|PLACES|HOLES)", re.I)
_THREAD = re.compile(r"\b(\d+/\d+|\d+)\s*-\s*(\d+)\s*(NPTF|NPT|UNC|UNF|NPS|BSP|UN)\b", re.I)


def parse_note(text: str) -> dict:
    """Structured reading of a machining note; the raw text is untouched.  Fields not present in the note are None."""
    t = " ".join(str(text or "").replace("\r", " ").replace("\n", " ").split())
    up = t.upper()
    drill = None
    m = re.search(r"(\d{1,3})\s*/\s*(\d{1,3})\s*(?:DR|DRILL)\b", up) or re.search(r"(\d{1,3})\s*/\s*(\d{1,3})\s*DIA", up)
    if m:
        drill = int(m.group(1)) / int(m.group(2))
    else:
        m = re.search(r"(?<![\d/])(\d*\.\d+)\s*(?:DR|DRILL)\b", up)
        if m:
            drill = float(m.group(1))
    depth = None
    md = _DEPTH.search(up)
    if md:
        depth = float(md.group(1))
    th = _THREAD.search(up)
    qty = _QTY.search(up)
    return {
        "drill_in": drill, "depth_in": depth, "thru": bool(re.search(r"\bTHRU\b", up)), "cbore": bool(re.search(r"C['’]?\s*BORE|COUNTERBORE|CBORE", up)),
        "thread": bool(th) or bool(re.search(r"\b(THD|NPT|NPTF|TAP)\b", up)), "thread_spec": th.group(0) if th else None,
        "grind": bool(re.search(r"\bGR\.?\s*(FLAT|SURF)|\bGRIND\b|\bGROUND\b", up)), "qty": int(qty.group(1)) if qty else None,
        "radius": bool(re.search(r"(?<![A-Z])R\s*\d|\bRAD(IUS)?\b|\bFILLET\b", up)),
        "chars": len(t),
    }


def _hole_in(h: dict, key: str = "diameter_m") -> float:
    return float(h.get(key) or 0) / INCH


def match_notes(notes: list[dict], inv: dict, tol_in: float = 0.004) -> list[dict]:
    """Match each source note to the holes it describes.  Evidence: drill diameter against the hole's bore, C'BORE / THRU / thread words against the hole's
    actual construction (counterbore, through, blind), depth and quantity against the model.  A note that cannot be matched stays unmatched (reported, no
    leader invented).  Returns one record per note: {id, kind, hole_ids, view_axis, evidence[], conflicts[], confidence}."""
    holes = [h for h in inv.get("holes", []) if h.get("diameter_m")]
    out = []
    for n in notes:
        info = parse_note(n.get("text", ""))
        rec: dict[str, Any] = {"id": n.get("id"), "text": n.get("text"), "parsed": info, "kind": "unmatched", "hole_ids": [], "evidence": [], "conflicts": [], "confidence": "none"}
        if info["grind"]:
            rec.update(kind="surface_grind", confidence="medium", evidence=["GR. FLAT / grind wording: anchored to the silhouette edge nearest the source note (the model does not carry process intent)"])
            out.append(rec)
            continue
        if info["drill_in"] is None:
            out.append(rec)
            continue
        cand = [h for h in holes if abs(_hole_in(h) - info["drill_in"]) <= tol_in]
        ev = [f"drill {info['drill_in']:.4f} in matches bore diameter"] if cand else []
        if info["cbore"]:
            c2 = [h for h in cand if h.get("counterbore")]
            if c2:
                cand, ev = c2, ev + ["C'BORE wording matches a counterbored hole"]
            elif cand:
                rec["conflicts"].append("note says C'BORE but no matching hole has a counterbore in the model")
        elif info["thread"]:
            c2 = [h for h in cand if not h.get("through") and not h.get("counterbore")]
            if c2:
                cand, ev = c2, ev + ["thread/drill depth wording matches a blind plain bore"]
        elif info["thru"]:
            c2 = [h for h in cand if h.get("through")]
            if c2:
                cand, ev = c2, ev + ["THRU wording matches through holes"]
            elif cand:
                rec["conflicts"].append("note says THRU but the matching holes are blind in the model")
        if cand and info["depth_in"] is not None and not info["thru"]:
            depths = [_hole_in(h, "depth_m") for h in cand]
            if all(abs(d - info["depth_in"]) > 0.02 for d in depths) and not info["cbore"]:
                rec["conflicts"].append(f"note depth {info['depth_in']} in vs model {', '.join(f'{d:.3f}' for d in depths)} in")
        if cand and info["qty"] is not None and info["qty"] != len(cand):
            rec["conflicts"].append(f"note quantity {info['qty']} vs {len(cand)} matching holes in the model")
        if cand:
            rec.update(kind="hole_callout", hole_ids=[h["id"] for h in cand], evidence=ev,
                       confidence="high" if len(ev) >= 2 and not rec["conflicts"] else "medium")
        out.append(rec)
    return out


# ------------------------------------------------------------------ dimension completeness (spec 05)
def pitch_audit(inv: dict) -> list[dict]:
    """For every rectangular hole pattern: the horizontal and vertical pitch and the edge offsets that locate it, as REQUIRED characteristics (unknown
    until a dimension is matched).  Offsets are measured from the body's own extreme faces so they do not depend on the origin convention."""
    bbox = inv.get("bbox_m") or []
    res = []
    for p in inv.get("patterns", []):
        if not p.get("rectangular_grid") or len(p.get("axes") or []) != 2:
            continue
        for k, axname in enumerate(p["axes"]):
            ai = "xyz".index(axname)
            vals = p["u_m"] if k == 0 else p["v_m"]
            pitch = p.get("u_pitch_m") if k == 0 else p.get("v_pitch_m")
            if len(vals) > 1 and pitch:
                res.append({"pattern": p["ids"], "kind": "pitch", "axis": axname, "value_m": float(pitch), "count": len(vals)})
            if len(bbox) == 6 and vals:
                lo, hi = bbox[ai], bbox[3 + ai]
                res.append({"pattern": p["ids"], "kind": "edge_offset", "axis": axname, "side": "min", "value_m": float(min(vals) - lo)})
                res.append({"pattern": p["ids"], "kind": "edge_offset", "axis": axname, "side": "max", "value_m": float(hi - max(vals))})
    return res


# ------------------------------------------------------------------ exterior radius (spec 05, D07)
def fillet_candidates(arcs: list[dict], hole_radii_m: list[float], tol_m: float = 2e-5) -> dict:
    """Exterior corner radii from a face-on view's arc edges ({radius_m, closed}).  An arc whose radius equals a hole's is the hole, not a fillet.  Returns
    {"radius_m", "count"} only when at least two equal arcs remain (a real corner treatment); never a guessed value."""
    cand = [a for a in arcs if not a.get("closed") and all(abs(a["radius_m"] - r) > tol_m for r in hole_radii_m)]
    if len(cand) < 2:
        return {"radius_m": None, "count": len(cand), "reason": "no repeated exterior arc in this view"}
    groups: dict[int, list[dict]] = {}
    for a in cand:
        groups.setdefault(round(a["radius_m"] / tol_m), []).append(a)
    k, g = max(groups.items(), key=lambda kv: len(kv[1]))
    if len(g) < 2:
        return {"radius_m": None, "count": len(cand), "reason": "arcs differ in radius"}
    return {"radius_m": sum(a["radius_m"] for a in g) / len(g), "count": len(g), "reason": ""}


def fillet_note_text(radius_m: float, count: int, units: str = "inch") -> str:
    if units == "inch":
        v = radius_m / INCH
        txt = (f"R{v:.3f}" if abs(v * 1000 - round(v * 1000)) < 1e-6 else f"R{v:.4f}")
    else:
        txt = f"R{radius_m * 1000:.2f}"
    return f"{count}X {txt}" if count > 1 else txt


# ------------------------------------------------------------------ score + gate (spec 07)
def score(findings: dict) -> dict:
    """Drawing-specific score from per-requirement evidence.  ``findings`` = {category: {"applicable": n, "passed": n}} for the six categories.  A category
    with nothing applicable is redistributed and disclosed; unknown required checks count as FAILED (never as not-applicable)."""
    cats = {}
    applicable_w = 0.0
    for k, w in WEIGHTS.items():
        f = findings.get(k) or {"applicable": 0, "passed": 0}
        a, p = int(f.get("applicable", 0)), int(f.get("passed", 0))
        cats[k] = {"weight": w, "applicable": a, "passed": min(p, a), "fraction": (min(p, a) / a) if a else None}
        if a:
            applicable_w += w
    total = 0.0
    redistributed = []
    for k, c in cats.items():
        if c["fraction"] is None:
            redistributed.append(k)
            c["points"] = None
            continue
        eff = c["weight"] * (100.0 / applicable_w) if applicable_w else 0.0
        c["points"] = round(c["fraction"] * eff, 2)
        c["effective_weight"] = round(eff, 2)
        total += c["points"]
    return {"score": round(total, 1) if applicable_w else None, "categories": cats, "redistributed": redistributed, "weights": dict(WEIGHTS), "schema_version": SCHEMA_VERSION}


def verification_state(score_value: Optional[float], issues: list[dict], target: float = 95.0, exported: bool = True, reopened: bool = True) -> dict:
    """VERIFIED only when the score target is met, there is no P0 issue, no unresolved review item that the spec treats as blocking, and the export reopened.
    Otherwise NEEDS_REVIEW (a drawing exists and is usable as a draft) or FAILED / BLOCKED (nothing usable)."""
    p0 = [i for i in issues if i.get("code") in P0_CODES and i.get("severity") in ("critical", "high") and i.get("status", "open") != "resolved"]
    crit = [i for i in issues if i.get("severity") == "critical"]
    if not exported:
        return {"state": "FAILED", "reason": "the drawing was not exported", "p0": [i["code"] for i in p0]}
    if not reopened:
        return {"state": "FAILED", "reason": "the saved drawing could not be reopened", "p0": [i["code"] for i in p0]}
    if crit:
        return {"state": "FAILED", "reason": "critical issue: " + crit[0].get("code", ""), "p0": [i["code"] for i in p0]}
    if p0:
        return {"state": "NEEDS_REVIEW", "reason": f"{len(p0)} P0 issue(s): " + ", ".join(sorted({i['code'] for i in p0})), "p0": [i["code"] for i in p0]}
    if score_value is None or score_value < target:
        return {"state": "NEEDS_REVIEW", "reason": f"score {score_value} is below the {target:g} target", "p0": []}
    return {"state": "VERIFIED", "reason": "all gates passed", "p0": []}
