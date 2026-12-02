"""Final cohesion validator: the skeleton and the zones, planned separately, must make ONE
coherent part before anything is built (ggould, 2026-11-09; spec §3.2a).

Deterministic and $0; its findings can't be overruled (B3). Steps:
1. structure    ids unique; a zone may reference only the skeleton and itself; a zone never adds
                a body (members belong to the skeleton)
2. duplicates   the same hole / cut / pattern planned from two views is kept once (first zone);
                every reference to the dropped copy (seed, on, axis, edge queries) moves to the
                kept one (report "rebound")
3. containment  a feature that depends on a feature that is unresolved, dropped, missing or later
                in the plan becomes unresolved, with the reason (to a fixed point, again after
                Gate-1 containment); everything else still builds. A dangling ref on a feature
                that is not built is a warning, never a reject of the part
4. geometry     CadQuery reference of the assembled plan: every machining feature changes the
                part, machining never grows the envelope, members don't overlap, and every
                member touches another (one connected weldment)
5. coverage     each parts-list row is a planned or unresolved member; each zone returned a plan
                or a recorded error; share of extracted dimensions used
Verdict: cohesive | cohesive with gaps | incoherent (not built).
"""
from __future__ import annotations

import re
from typing import Any, Optional

from pipeline.ir.expr import ExprError, evaluate
from pipeline.ir.model import (BuildPlan, EdgeOp, Hole, Pattern, Prism, Revolve, parse_ref, plan_dim_ids,
                               ref_features)

POS_TOL = 1e-3      # drawing units: two features this close are the same feature
TOUCH_MM = 0.05     # members closer than this touch (welded)


def _num(e, dims) -> Optional[float]:
    try:
        return round(evaluate(e, dims).value, 4)
    except (ExprError, Exception):  # noqa: BLE001
        return None


def depends_on(f) -> set[str]:
    out = set()
    for r in f.refs():
        out |= ref_features(r)
    if isinstance(f, Pattern):
        out.add(f.seed)
    if isinstance(f, EdgeOp):
        for q in f.edges:
            for part in q.replace("edge_between(", "").rstrip(")").split("),"):
                for tok in part.replace("(", ",").replace(")", ",").split(","):
                    if tok.strip().startswith("F") and tok.strip()[1:].isdigit():
                        out.add(tok.strip())
    return out


def signature(f, dims) -> Optional[tuple]:
    """What makes two machining features the same feature (None: not compared)."""
    if isinstance(f, Hole):
        s = f.spec
        return ("hole", f.on.split(",")[-1].rstrip(")"), s.type, _num(s.d, dims), _num(f.u, dims), _num(f.v, dims),
                _num(s.depth, dims) if s.depth else None)
    if isinstance(f, Prism) and f.op == "cut":
        # the whole profile, numbers evaluated and lists frozen: a path's start/segments are lists
        # (unhashable: TypeError on MTC_BOX/MTC_COVER, 2026-11-16), and a polygon's points used to
        # be left out, so two different polygon cuts on one face at one depth counted as the same
        vals = _freeze(f.profile.model_dump(mode="json"), dims)
        return ("cut", parse_ref(f.on)[0], f.on.split(",")[-1].rstrip(")"), _num(f.offset, dims), vals,
                "thru" if f.depth == "thru" else _num(f.depth, dims))
    return None


_DEPTH_RANGE = re.compile(r"DEPTH\s+(\d+(?:\.\d+)?)\s*(?:-|TO)\s*(\d+(?:\.\d+)?)", re.I)
DEPTH_TOL = 0.02   # share of the part's depth: rounding of the printed range


def _check_depth_ranges(plan: BuildPlan, skel_ids: set[str], find) -> BuildPlan:
    """A through cut planned from a table/chart row that bounds its depth ("DEPTH 70.00 TO 73.00")
    removes the whole thickness where the row asks for a slice of it (NIST MTC_BOX 2026-11-12: the
    3 mm foot relief cut through 73 mm left four columns, IoU 0.06). Such a cut is not built: it
    becomes an open question. The part's full depth is the largest range end any row prints.
    Deterministic: the LLM reviewer and Jev can't overrule it."""
    ranges = {f.id: [(float(a), float(b)) for c in f.source_callouts for a, b in _DEPTH_RANGE.findall(c)]
              for f in plan.features}
    ends = [b for rs in ranges.values() for _, b in rs]
    if not ends:
        return plan
    full = max(ends)
    tol = DEPTH_TOL * full
    out = []
    for f in plan.features:
        thru = ((isinstance(f, Prism) and f.op == "cut" and f.depth == "thru")
                or (isinstance(f, Hole) and (f.spec.type == "thru" or f.spec.depth is None)))
        bounded = [(a, b) for a, b in ranges.get(f.id, []) if a > tol or b < full - tol]
        if (f.id not in skel_ids and f.status == "planned" and thru and bounded
                and len(bounded) == len(ranges[f.id])):
            a, b = bounded[0]
            q = (f"{f.id} is planned through the part, but its row bounds it to depth {a:g} to {b:g} "
                 f"(part depth {full:g}): what is its depth?")
            find("error", "depth_range", q, f.id)
            f = f.model_copy(update={"status": "unresolved", "rationale": q})
        out.append(f)
    return plan.model_copy(update={"features": out})


_KEYWORDS = {"shape", "anchor", "kind"}


def _freeze(v, dims, key: str = ""):
    """A hashable, comparable copy of a profile: expressions evaluated (rounded), lists and dicts
    turned into tuples."""
    if isinstance(v, dict):
        return tuple(sorted((k, _freeze(x, dims, k)) for k, x in v.items()))
    if isinstance(v, (list, tuple)):
        return tuple(_freeze(x, dims, key) for x in v)
    if isinstance(v, str) and key not in _KEYWORDS:
        n = _num(v, dims)
        return n if n is not None else v
    return v


_ID_IN_REF = r"(?<=[(,])\s*{}\s*(?=[,)])"


def rebind(f, remap: dict[str, str]):
    """``f`` with every reference to a dropped id moved to its kept id: the pattern seed and every
    ref string (``on``, ``axis``, each edge query). Returns ``f`` itself when nothing changes.
    The one explicit rebinding rule: a duplicate dropped across zones has the same signature
    (kind, face, size, position) as the kept copy, so a reference to one is a reference to the other."""
    hit = {d for d in depends_on(f) if d in remap}
    if not hit:
        return f

    def sub(r: str) -> str:
        for old in hit:
            r = re.sub(_ID_IN_REF.format(re.escape(old)), remap[old], r)
        return r
    dump = f.model_dump(mode="json")
    if isinstance(f, Pattern) and f.seed in remap:
        dump["seed"] = remap[f.seed]
    for key in ("on", "axis"):
        if isinstance(dump.get(key), str):
            dump[key] = sub(dump[key])
    if isinstance(f, EdgeOp):
        dump["edges"] = [sub(q) for q in dump["edges"]]
    return type(f).model_validate(dump)


def _contain(features: list, report, find) -> list:
    """A planned feature that depends on a feature that is not built, not in the plan, or not
    earlier in it becomes unresolved, with the reason; repeated to a fixed point."""
    features = list(features)
    changed = True
    while changed:
        changed = False
        order = {f.id: i for i, f in enumerate(features)}
        bad = {f.id for f in features if f.status != "planned"}
        for i, f in enumerate(features):
            if f.status != "planned":
                continue
            deps = depends_on(f)
            gone = sorted(d for d in deps if d not in order)
            late = sorted(d for d in deps if d in order and order[d] >= i)
            open_ = sorted(d for d in deps if d in bad)
            if not (gone or late or open_):
                continue
            why = "; ".join(x for x in (
                f"refers to {', '.join(gone)}, which is not in the merged plan" if gone else "",
                f"refers to {', '.join(late)}, which comes later" if late else "",
                f"depends on {', '.join(open_)}, which is not built" if open_ else "") if x)
            features[i] = f.model_copy(update={"status": "unresolved", "rationale": why[:200]})
            report["contained"].append(f.id)
            find("warning", "contained", f"{f.id}: {why}", f.id)
            changed = True
    return features


def _owner(fid: str, zones_ids: dict[int, set[str]]) -> Optional[int]:
    return next((k for k, ids in zones_ids.items() if fid in ids), None)


def validate(skeleton: BuildPlan, zones: list, dims: dict[str, float], refs: frozenset[str] = frozenset(),
             build_reference: bool = True) -> tuple[BuildPlan, dict[str, Any]]:
    report: dict[str, Any] = {"findings": [], "dropped": [], "contained": [], "rebound": [], "zones": {},
                              "blocking": []}

    def find(sev, code, msg, fid=""):
        report["findings"].append({"severity": sev, "code": code, "feature": fid, "message": msg})

    skel_ids = {f.id for f in skeleton.features}
    features = list(skeleton.features)
    zones_ids: dict[int, set[str]] = {}
    seen = set(skel_ids)
    # ---- 1. structure ----------------------------------------------------------------------
    for z in zones:
        if z.plan is None:
            report["zones"][z.k] = {"label": z.label, "status": "failed", "error": z.error}
            find("warning", "zone_failed", f"zone {z.k} ({z.label}) returned no plan: {z.error}")
            continue
        kept = []
        for f in z.plan.features:
            if f.id in seen:
                find("error", "duplicate_id", f"zone {z.k}: id {f.id} already used; dropped", f.id)
                report["dropped"].append(f.id)
                continue
            if isinstance(f, (Prism, Revolve)) and f.op == "add":
                find("warning", "zone_adds_body", f"zone {z.k}: {f.id} adds a body; bodies belong to "
                     "the skeleton, so it was dropped", f.id)
                report["dropped"].append(f.id)
                continue
            seen.add(f.id)
            kept.append(f)
        zones_ids[z.k] = {f.id for f in kept}
        report["zones"][z.k] = {"label": z.label, "status": "planned", "features": len(kept)}
        features += kept

    # cross-zone references
    for i, f in enumerate(features):
        k = _owner(f.id, zones_ids)
        if k is None or f.status != "planned":
            continue
        foreign = [d for d in depends_on(f) if d not in skel_ids and d not in zones_ids[k]]
        if foreign:
            features[i] = f.model_copy(update={"status": "unresolved",
                                               "rationale": f"refers to {', '.join(sorted(foreign))} outside "
                                                            f"its zone and the skeleton"})
            report["contained"].append(f.id)
            find("warning", "cross_zone_ref", f"{f.id} (zone {k}) refers to {sorted(foreign)}", f.id)

    # ---- 2. duplicates across zones ----------------------------------------------------------
    first: dict[tuple, str] = {}
    remap: dict[str, str] = {}
    out = []
    for f in features:
        sig = signature(f, dims) if f.id not in skel_ids and f.status == "planned" else None
        if sig is not None and sig in first and _owner(first[sig], zones_ids) != _owner(f.id, zones_ids):
            remap[f.id] = first[sig]
            report["dropped"].append(f.id)
            find("info", "duplicate_across_zones", f"{f.id} repeats {first[sig]} (same {sig[0]}, size and "
                 "position seen in two views); kept once", f.id)
            continue
        if sig is not None:
            first.setdefault(sig, f.id)
        out.append(f)
    features = []
    for f in out:   # references to a dropped duplicate move to the kept one (every ref field)
        g = rebind(f, remap)
        if g is not f:
            moved = sorted(d for d in depends_on(f) if d in remap)
            report["rebound"].append({"feature": f.id, "from": moved, "to": [remap[d] for d in moved]})
            find("info", "ref_rebound", f"{f.id} referred to {', '.join(moved)}, dropped as a duplicate; "
                 f"now refers to the kept {', '.join(remap[d] for d in moved)}", f.id)
        features.append(g)

    # ---- 3. containment ----------------------------------------------------------------------
    # A planned feature that refers to a feature that is missing, later in the plan or not built
    # becomes unresolved (to a fixed point); so does a zone feature Gate 1 rejects, and then
    # again whatever depended on it. A04039E (2026-11-24): two edge ops named holes dropped as
    # duplicates; only "on"/"axis" followed the kept copy, and a dangling ref on a feature that
    # was already unresolved still rejected the whole part at Gate 1.
    features = _contain(features, report, find)
    ids = {f.id for f in features}
    for f in features:   # an open feature's dangling ref is a question, never a Gate-1 reject
        gone = sorted(d for d in depends_on(f) if d not in ids)
        if f.status != "planned" and gone:
            find("warning", "dangling_ref_contained", f"{f.id} (not built) refers to {', '.join(gone)}, "
                 "which is not in the merged plan", f.id)
    plan = skeleton.model_copy(update={"features": features})
    while True:
        hard = [x for x in plan.check(dims, refs) if x.severity == "error" and x.code not in ("unresolved",)]
        hit = False
        for x in hard:
            if x.feature and x.feature not in skel_ids:   # a zone feature: contain it
                for i, f in enumerate(plan.features):
                    if f.id == x.feature and f.status == "planned":
                        plan.features[i] = f.model_copy(update={"status": "unresolved",
                                                                "rationale": f"[{x.code}] {x.message}"[:200]})
                        report["contained"].append(f.id)
                        hit = True
            elif f"[{x.code}] {x.feature}: {x.message}" not in report["blocking"]:
                report["blocking"].append(f"[{x.code}] {x.feature}: {x.message}")
                find("error", x.code, x.message, x.feature)
        if not hit:
            break
        plan = plan.model_copy(update={"features": _contain(list(plan.features), report, find)})

    # ---- 3b. depth ranges -------------------------------------------------------------------
    plan = _check_depth_ranges(plan, skel_ids, find)

    # ---- 4. geometry ---------------------------------------------------------------------------
    if build_reference and not report["blocking"]:
        contained = _geometry(plan, skel_ids, dims, report, find, zones_ids)
        if contained:   # redundant holes: dropping them leaves the same solid
            plan = plan.model_copy(update={"features": [f for f in plan.features if f.id not in contained]})
            for fid, host in contained.items():
                report["dropped"].append(fid)
                find("info", "contained_hole", f"{fid} lies inside {host}, a hole on the same axis planned "
                     "by another zone (the same hole seen in two views); kept once", fid)

    # ---- 5. coverage ---------------------------------------------------------------------------
    planned_members = {f.member for f in plan.features if getattr(f, "member", "") and f.status == "planned"}
    open_members = {f.member for f in plan.features if getattr(f, "member", "") and f.status != "planned"}
    for m in skeleton.members:
        if m.id not in planned_members and m.id not in open_members:
            find("warning", "member_missing", f"parts-list row {m.id} ({m.size}) has no body in the skeleton")
    if skeleton.members and not planned_members:
        report["blocking"].append("no member body was planned")
    used = plan_dim_ids(plan) & set(dims)
    report["coverage"] = {
        "members_planned": sorted(planned_members), "members_open": sorted(open_members - planned_members),
        "zones_planned": sum(1 for z in report["zones"].values() if z["status"] == "planned"),
        "zones_failed": sum(1 for z in report["zones"].values() if z["status"] == "failed"),
        "dimensions_used": f"{len(used)}/{len(dims)}",
        "features_planned": sum(1 for f in plan.features if f.status == "planned"),
        "features_open": sum(1 for f in plan.features if f.status != "planned"),
    }
    gaps = (report["dropped"] or report["contained"] or report["coverage"]["zones_failed"]
            or report["coverage"]["members_open"] or any(x["severity"] != "info" for x in report["findings"]))
    report["verdict"] = "incoherent" if report["blocking"] else ("cohesive with gaps" if gaps else "cohesive")
    return plan, report


def _contained_holes(plan: BuildPlan, m, fm, skel_ids: set[str], zones_ids) -> dict[str, str]:
    """Plain holes whose material lies entirely inside a coaxial hole from another zone:
    {dropped id: kept id}. NIST MTC_PLATE (2026-11-12): the chart's rear cylinder of each
    countersunk mounting hole was planned as a blind hole beside the full countersunk hole;
    building both made SolidWorks credit a Hole Wizard drill point the through drill then
    removed. Tested on the geometry: the hole's cut, clipped to the part's box, minus the
    other hole's cut, is empty."""
    import cadquery as cq
    holes = [f for f in plan.features if isinstance(f, Hole) and f.status == "planned" and f.id in m.tools]
    starts = fm.get("starts", {})
    bb = m.solid.BoundingBox() if getattr(m, "solid", None) is not None else None
    if bb is None:
        return {}
    box = cq.Solid.makeBox(bb.xlen, bb.ylen, bb.zlen, cq.Vector(bb.xmin, bb.ymin, bb.zmin))
    out: dict[str, str] = {}
    import json as _json
    dumps = {g.id: _json.dumps(g.model_dump(mode="json")) for g in plan.features}
    for f in holes:
        if f.id in skel_ids or f.spec.type not in ("thru", "blind") or starts.get(f.id, {}).get("radial"):
            continue
        if any(f.id in s for gid, s in dumps.items() if gid != f.id):
            continue   # something refers to it (a pattern seed, a face): keep it
        for g in holes:
            if g is f or g.id in out or _owner(g.id, zones_ids) == _owner(f.id, zones_ids):
                continue
            if starts.get(g.id, {}).get("axis") != starts.get(f.id, {}).get("axis"):
                continue
            try:
                inside = m.tools[f.id].intersect(box)
                rest = inside.cut(m.tools[g.id])
            except Exception:  # noqa: BLE001
                continue
            if inside.Volume() > 1e-9 and rest.Volume() <= 1e-6 * inside.Volume():
                out[f.id] = g.id
                break
    return out


def _geometry(plan: BuildPlan, skel_ids: set[str], dims, report, find, zones_ids=None) -> dict[str, str]:
    from pipeline.ir.compile_cadquery import build
    try:
        r = build(plan, dims, strict=False)
    except Exception as e:  # noqa: BLE001
        report["blocking"].append(f"the assembled plan does not build in CadQuery: {type(e).__name__}: {e}"[:300])
        return {}
    fm, m = r.feature_map, r.model
    contained = _contained_holes(plan, m, fm, skel_ids, zones_ids or {})
    vol = fm.get("volume_after", {})
    order = [fid for fid in fm.get("features", []) if fid in vol]
    prev = None
    last_skel = None
    for fid in order:
        if fid in skel_ids:
            last_skel = fid
        elif prev is not None and abs(vol[fid] - vol[prev]) < 1e-9:
            find("warning", "no_effect", f"{fid} changes nothing in the assembled part", fid)
        prev = fid
    weld = fm.get("weldment") or {}
    for o in weld.get("overlaps", []):
        report["blocking"].append(f"members {o['a']} and {o['b']} overlap by {o['volume']}")
    after = weld.get("after", {})
    if last_skel and last_skel in after and order:
        b0, b1 = after[last_skel]["bbox"], fm["bbox"]
        grow = max(max(b0[i] - b1[i] for i in range(3)), max(b1[i + 3] - b0[i + 3] for i in range(3)))
        if grow > POS_TOL:
            find("error", "envelope_grew", f"machining grew the part's box by {grow:.4f}")
    bodies = getattr(m, "member_bodies", {}) or {}
    if len(bodies) > 1:
        ids = list(bodies)
        touching = {i: set() for i in ids}
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                try:
                    d = bodies[a].distance(bodies[b])
                except Exception:  # noqa: BLE001
                    continue
                if d <= TOUCH_MM:
                    touching[a].add(b)
                    touching[b].add(a)
        for i in ids:
            if not touching[i]:
                find("warning", "member_floating", f"member body {i} ({plan.feature(i).member}) touches no "
                     "other member: check its position", i)
    report["reference_volume"] = fm.get("volume")
    return contained
