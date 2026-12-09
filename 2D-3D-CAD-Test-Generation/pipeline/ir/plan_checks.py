"""Plan self-checks (spec docs/superpowers/specs/2026-11-23-plan-self-checks-design.md).

Deterministic checks of a plan against the drawing's own dimensions, run after Gate 1 and the
CadQuery reference build ($0). Warnings go back to the planner in ONE extra call; info is recorded
only. Nothing here blocks a build.

    findings = run_checks(plan, dims, drawing, feature_map)

1. ``unused_dim``: a drawing dimension no feature uses and nothing explains.
2. ``turned_diameter`` / ``turned_swap`` / ``turned_axial``: a turned part's diameters and axial
   lengths against its revolve stations.
3. ``overall_size`` / ``containment``: the reference's envelope against the drawing's overall dims,
   and blind cuts that run out of the part across a neck (SB11780's keyway).

``PLAN_SELF_CHECKS=0`` disables the stage.
"""
from __future__ import annotations

import math
import os
import re
from typing import Iterable, Optional

from pipeline.ir.expr import ExprError, evaluate, literals
from pipeline.ir.model import (BuildPlan, Circle, Finding, Hole, Pattern, Prism, Rect, Revolve, Slot,
                               parse_ref, ref_exprs)
from pipeline.schema import DimensionType, DrawingData

RETRY_CODES = {"unused_dim", "turned_diameter", "turned_swap", "turned_axial", "overall_size", "containment"}
_TOL_WORDS = re.compile(r"perpendicularity|parallelism|flatness|straightness|runout|true[ _]?position|"
                        r"concentricity|circularity|cylindricity|tolerance|finish|roughness|title|"
                        r"general[ _]?note|scale|surface[ _]?texture|"
                        # inspection and pre-machining sizes: not the finished geometry
                        r"inspection|over[ _]?(?:pins|rolls|balls|wires)|gauge|gage|measurement|"
                        r"before[ _]?(?:coating|plating|grinding)|rough|developed|approximate|blank|"
                        # heat treatment and coatings: specified, not modelled
                        r"harden|case[ _]?depth|heat[ _]?treat|carburi|nitrid|coating|plating", re.I)
_OVERALL = re.compile(r"overall|total_length|^length$|axial_length|oal", re.I)
_FASTENER = re.compile(r"screw|bolt|fastener|thread|tap", re.I)
_DIA_WORDS = re.compile(r"dia|diameter|\bod\b|\bid\b|bore", re.I)
_CONTAIN_TOL = {"inch": 0.01, "mm": 0.25}


def enabled() -> bool:
    return os.environ.get("PLAN_SELF_CHECKS", "1") != "0"


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _val(expr, dims) -> Optional[float]:
    try:
        return evaluate(expr, dims).value
    except (ExprError, KeyError, TypeError, ValueError, ZeroDivisionError):
        return None


def precision(value: float, units: str = "inch") -> float:
    """Half a unit of the last printed place, inferred from the stored value (clamped to what
    drawings print: inch 2-4 places, mm 1-3)."""
    s = repr(float(value)).rstrip("0").rstrip(".")
    dec = len(s.split(".")[1]) if "." in s else 0
    lo, hi = (1, 3) if units == "mm" else (2, 4)
    return 0.5 * 10 ** -min(max(dec, lo), hi) + 1e-9


def _near(x: float, values: Iterable[float], tol: float) -> bool:
    return any(abs(x - v) <= tol for v in values)


def _closest(x: float, values: Iterable[float]) -> Optional[float]:
    vals = list(values)
    return min(vals, key=lambda v: abs(v - x)) if vals else None


def _units(plan: BuildPlan, drawing: Optional[DrawingData]) -> str:
    return plan.frame.units


def _label(d, units: str) -> str:
    sym = "Ø" if d.type == DimensionType.DIAMETER else ("R" if d.type == DimensionType.RADIAL else "")
    view = f", {d.view} view" if d.view and "view" not in d.view.lower() else (f", {d.view}" if d.view else "")
    what = f" {d.applies_to}" if d.applies_to else ""
    return f"{d.id} {sym}{d.value:g} ({d.type.value}{what}{view})"


def _excluded(d, drawing: DrawingData) -> bool:
    """Not geometry the plan must realize: REF, derived, tolerances / GD&T, notes, human questions."""
    rel = drawing.relationships
    return bool(d.is_reference or d.id in rel.reference_dimension_ids or d.id in rel.derived_dimension_ids
                or d.resolution_required or _tolerance(d) or re.search(r"title|note", d.view or "", re.I))


def _tolerance(d) -> bool:
    """A tolerance value (a feature control frame's 0.002), not a size. A dimension WITH a frame or a
    datum label attached (OD 6.498, datum A) is still geometry."""
    small = d.value <= (0.25 if d.unit.value == "mm" else 0.01)
    return bool(_TOL_WORDS.search(d.applies_to or "") or (d.gdt_symbol and small))


def _is_diameter(d) -> bool:
    return d.type == DimensionType.DIAMETER


def _is_length(d) -> bool:
    return d.type in (DimensionType.LINEAR, DimensionType.DEPTH) and not _DIA_WORDS.search(d.applies_to or "")


def _all_exprs(f) -> list[tuple[str, str]]:
    out = list(f.exprs())
    for r in f.refs():
        out += [("ref", e) for e in ref_exprs(r)]
    return out


def used_ids(plan: BuildPlan, dims: dict[str, float]) -> set[str]:
    used: set[str] = set()
    for f in plan.features:
        for _, e in _all_exprs(f):
            try:
                used |= evaluate(e, dims).dim_ids
            except (ExprError, KeyError, ZeroDivisionError):
                pass
    return used


def _plan_values(plan: BuildPlan, dims) -> list[float]:
    """Every evaluated expression and literal in the plan (absolute)."""
    vals: list[float] = []
    for f in plan.features:
        for _, e in _all_exprs(f):
            v = _val(e, dims)
            if v is not None:
                vals.append(abs(v))
            try:
                vals += [abs(x) for x in literals(e)]
            except ExprError:
                pass
    return vals


def _stations(f: Revolve, dims) -> list[tuple[float, float, str, str]]:
    """(z, r, z expr, r expr) of outer + inner stations that evaluate."""
    out = []
    for s in list(f.outer) + list(f.inner):
        z, r = _val(s.z, dims), _val(s.r, dims)
        if z is not None and r is not None:
            out.append((z, r, s.z, s.r))
    return out


def _revolves(plan: BuildPlan) -> list[Revolve]:
    return [f for f in plan.features if isinstance(f, Revolve)]


def _spacings(zs: list[float]) -> list[float]:
    zs = sorted(set(round(z, 9) for z in zs))
    return [b - a for i, a in enumerate(zs) for b in zs[i + 1:]]


def _centers(plan: BuildPlan, dims) -> list[tuple[str, float, float]]:
    """(on-axis, u, v) of hole centers and circle/slot/rect profile anchors, with every instance of
    a linear or circular pattern of them (a hole pattern's Cartesian TYP coordinates)."""
    seeds: dict[str, tuple[str, float, float]] = {}
    for f in plan.features:
        if isinstance(f, Hole):
            u, v = _val(f.u, dims), _val(f.v, dims)
        elif isinstance(f, Prism) and isinstance(f.profile, (Circle, Slot, Rect)):
            u, v = _val(f.profile.u, dims), _val(f.profile.v, dims)
        else:
            continue
        if u is not None and v is not None and parse_ref(f.on)[0] in ("plane", "face"):
            seeds[f.id] = (_axis_of(f.on), u, v)
    out = list(seeds.values())
    for f in plan.features:
        if isinstance(f, Pattern) and f.seed in seeds:
            out += _instances(f, seeds[f.seed], dims)
    return out


def _instances(p: "Pattern", seed: tuple[str, float, float], dims) -> list[tuple[str, float, float]]:
    ax, u, v = seed
    n = int(round(_val(p.count, dims) or 1))
    if p.mode == "circular":
        step = _val(p.step, dims) if p.step != "equal" else None
        step = step if step else 360.0 / max(n, 1)
        a0 = math.radians(_val(p.start_angle, dims) or 0.0)
        out = []
        for k in range(n):
            t = a0 + math.radians(step) * k
            out.append((ax, u * math.cos(t) - v * math.sin(t), u * math.sin(t) + v * math.cos(t)))
        return out
    unit = {"+X": (1, 0), "-X": (-1, 0), "+Y": (0, 1), "-Y": (0, -1), "+Z": (0, 1), "-Z": (0, -1)}
    du, dv = unit.get(p.dir, (1, 0))
    pitch = _val(p.pitch, dims) or 0.0
    out = [(ax, u + du * pitch * k, v + dv * pitch * k) for k in range(n)]
    if p.mode == "grid":
        du2, dv2 = unit.get(p.dir2, (0, 1))
        p2, n2 = _val(p.pitch2, dims) or 0.0, int(round(_val(p.count2, dims) or 1))
        out = [(ax, uu + du2 * p2 * j, vv + dv2 * p2 * j) for _, uu, vv in out for j in range(n2)]
    return out


def _angle_explained(a: float, plan_vals: list[float], lits: list[float]) -> bool:
    """An angle the plan realizes as an angle (or its complement / supplement / half) or through a trig
    factor (1.7320508 = tan 60 for a 30-degree chamfer's run)."""
    angles = {a, 90 - a, 180 - a, 360 - a, a / 2, 2 * a}
    if _near(a, plan_vals, 0.05) or any(_near(x, plan_vals, 0.05) for x in angles if x > 0):
        return True
    trig = []
    for x in angles:
        r = math.radians(x)
        for t in (math.tan(r), math.sin(r), math.cos(r)):
            if abs(t) > 1e-9:
                trig += [abs(t), 1 / abs(t)]
    return any(abs(l - t) <= 1e-3 * max(1.0, t) for l in lits for t in trig)


def _axis_of(ref: str) -> str:
    kind, args = parse_ref(ref)
    if kind == "plane":
        return {"front": "Z", "top": "Y", "right": "X"}[args[0]]
    if kind == "face":
        return args[1][1]
    return "?"


def _diametric(plan: BuildPlan, dims) -> list[float]:
    """Diameters the plan builds: 2r of stations, hole/cbore/csink d, circle d, slot width, wall refs
    x2, bolt circles (2 x a center's distance from the part axis) for turned parts."""
    vals: list[float] = []
    for f in plan.features:
        if isinstance(f, Revolve):
            vals += [2 * r for _, r, _, _ in _stations(f, dims)]
        elif isinstance(f, Hole):
            for e in (f.spec.d, f.spec.cbore_d, f.spec.csink_d):
                v = _val(e, dims) if e else None
                if v:
                    vals.append(v)
        elif isinstance(f, Prism):
            p = f.profile
            if isinstance(p, Circle):
                v = _val(p.d, dims)
                if v:
                    vals.append(v)
            elif isinstance(p, Slot):
                v = _val(p.width, dims)
                if v:
                    vals.append(v)
        for r in f.refs():
            kind, args = parse_ref(r)
            if kind == "wall" and len(args) == 2:
                v = _val(args[1], dims)
                if v:
                    vals.append(2 * v)
    if plan.frame.origin_kind == "axis_end":
        vals += [2 * math.hypot(u, v) for ax, u, v in _centers(plan, dims) if ax == "Z" and (u or v)]
    return vals


def _hole_callout_values(drawing: DrawingData) -> list[float]:
    vals = []
    for h in drawing.hole_callouts:
        vals += [x for x in (h.diameter, h.depth, h.cbore_diameter, h.cbore_depth, h.csink_diameter) if x]
    return vals


def _has_hole(plan: BuildPlan) -> bool:
    return any(isinstance(f, Hole) for f in plan.features)


def _has_tap(plan: BuildPlan) -> bool:
    return any(isinstance(f, Hole) and (f.spec.type == "tapped" or f.spec.thread) for f in plan.features)


def revolve_base(plan: BuildPlan) -> Optional[Revolve]:
    first = next((f for f in plan.features if f.status == "planned" and getattr(f, "op", "") == "add"), None)
    return first if isinstance(first, Revolve) else None


# --------------------------------------------------------------------------- #
# 1. unused dimensions
# --------------------------------------------------------------------------- #
def check_unused(plan: BuildPlan, dims: dict[str, float], drawing: DrawingData) -> list[Finding]:
    units = _units(plan, drawing)
    used = used_ids(plan, dims)
    values = _plan_values(plan, dims)
    for rv in _revolves(plan):
        st = _stations(rv, dims)
        values += _spacings([z for z, _, _, _ in st]) + [2 * r for _, r, _, _ in st]
    cs = _centers(plan, dims)
    values += [abs(x) for _, u, v in cs for x in (u, v)] + [math.hypot(u, v) for _, u, v in cs]
    for i, (a1, u1, v1) in enumerate(cs):
        for a2, u2, v2 in cs[i + 1:]:
            if a1 == a2:
                values += [abs(u1 - u2), abs(v1 - v2), math.hypot(u1 - u2, v1 - v2)]
    callouts = _hole_callout_values(drawing) if _has_hole(plan) else []
    tap = _has_tap(plan)
    lits = [abs(x) for f in plan.features for _, e in _all_exprs(f) for x in _lits(e) if x not in (0, 1, 2)]
    out = []
    for d in drawing.dimensions:
        if d.id in used or d.id not in dims or _excluded(d, drawing):
            continue
        if (d.type == DimensionType.THREAD and tap) or (_has_hole(plan) and _FASTENER.search(d.applies_to or "")):
            continue   # consumed by a hole spec (tap drill, SHCS clearance / counterbore chart)
        v, tol = dims[d.id], precision(dims[d.id], units)
        if d.type == DimensionType.ANGULAR:
            if _angle_explained(v, values, lits):
                continue
            out.append(Finding(severity="warning", code="unused_dim", feature=d.id,
                               message=f"{_label(d, units)} is not used by any feature"))
            continue
        cands = list(values) + callouts
        if d.type == DimensionType.DIAMETER:
            cands += [2 * x for x in values]
        elif d.type == DimensionType.RADIAL:
            cands += [x / 2 for x in values]
        if _near(v, cands, tol):
            continue
        out.append(Finding(severity="warning", code="unused_dim", feature=d.id,
                           message=f"{_label(d, units)} is not used by any feature"))
    return out


# --------------------------------------------------------------------------- #
# 2. turned-profile completeness
# --------------------------------------------------------------------------- #
_HALF = re.compile(r"^\s*(D\d+)\s*/\s*2\s*$")


def check_turned(plan: BuildPlan, dims: dict[str, float], drawing: DrawingData,
                 feature_map: Optional[dict] = None) -> list[Finding]:
    if revolve_base(plan) is None:
        return []
    units = _units(plan, drawing)
    byid = {d.id: d for d in drawing.dimensions}
    out: list[Finding] = []
    diam = _diametric(plan, dims)
    turned = sorted({round(2 * r, 6) for rv in _revolves(plan) for _, r, _, _ in _stations(rv, dims)})
    callouts = _hole_callout_values(drawing) if _has_hole(plan) else []
    for d in drawing.dimensions:
        if not _is_diameter(d) or d.id not in dims or _excluded(d, drawing):
            continue
        v, tol = dims[d.id], precision(dims[d.id], units)
        if _near(v, diam + callouts, tol):
            continue
        near = _closest(v, turned)
        out.append(Finding(severity="warning", code="turned_diameter", feature=d.id,
                           message=f"{_label(d, units)} matches no turned diameter, hole or bore of the plan"
                                   + (f"; the closest turned diameter is Ø{near:g}" if near is not None else "")))
    # swaps and axial lengths: stations of every revolve together (a cut revolve's grooves are
    # spaced from the base's shoulders), positions from either end of the part
    zs = [z for rv in _revolves(plan) for z, _, _, _ in _stations(rv, dims)]
    if not zs:
        return out
    lo, hi = min(zs), max(zs)
    if feature_map and feature_map.get("bbox"):
        lo, hi = min(lo, feature_map["bbox"][2]), max(hi, feature_map["bbox"][5])
    allowed = _spacings(zs + [lo, hi]) + [z - lo for z in zs] + [hi - z for z in zs]
    seen: set[str] = set()
    z_use: dict[str, tuple[str, str]] = {}
    for rv in _revolves(plan):
        for s in list(rv.outer) + list(rv.inner):
            if _trig(s.z):
                continue      # a cone or chamfer station: diameters legitimately set its z
            dia_in_z = [i for i in _ids(s.z) if byid.get(i) is not None and _is_diameter(byid[i])]
            for i in sorted(_ids(s.z)):
                d = byid.get(i)
                if _additive(s.z):    # only a plain chain of lengths is checked against the stations
                    z_use.setdefault(i, (rv.id, s.z))
                # one diameter alone in a z is a swap; (D020 - D019) / 2 is a 45-degree chamfer's run
                if d is not None and _is_diameter(d) and len(dia_in_z) == 1 and i not in seen:
                    seen.add(i)
                    out.append(Finding(severity="warning", code="turned_swap", feature=i,
                                       message=f"{_label(d, units)} is a diameter but {rv.id} uses it as an "
                                               f"axial position (z = {s.z})"))
            m = _HALF.match(s.r)
            if m:
                d = byid.get(m.group(1))
                if d is not None and _is_length(d) and d.id not in seen:
                    seen.add(d.id)
                    out.append(Finding(severity="warning", code="turned_swap", feature=d.id,
                                       message=f"{_label(d, units)} is a length but {rv.id} uses it as a "
                                               f"diameter (r = {s.r})"))
    for i, (fid, z) in sorted(z_use.items()):
        d = byid.get(i)
        if d is None or i in seen or not _is_length(d) or i not in dims or _excluded(d, drawing):
            continue
        if not _near(dims[i], allowed, precision(dims[i], units)):
            near = _closest(dims[i], [a for a in allowed if a > 0])
            out.append(Finding(severity="warning", code="turned_axial", feature=i,
                               message=f"{_label(d, units)} is used in {fid}'s stations (z = {z}) but matches no "
                                       f"station spacing or position from either end of the part"
                                       + (f" (closest {near:.4g})" if near is not None else "")))
    return out


def _additive(expr: str) -> bool:
    """Only + and - of dimensions (a center-referenced z, D002 - D004 - D003 / 2, is not checked)."""
    import ast
    try:
        tree = ast.parse(str(expr), mode="eval")
    except SyntaxError:
        return False
    ok = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Name, ast.Load, ast.Add, ast.Sub, ast.USub, ast.UAdd)
    return all(isinstance(n, ok) or (isinstance(n, ast.Constant) and n.value == 0) for n in ast.walk(tree))


def _lits(expr: str) -> list[float]:
    try:
        return list(literals(expr))
    except ExprError:
        return []


def _trig(expr: str) -> bool:
    """A literal other than 0/1/2 (tan/cos factors of a cone or chamfer station)."""
    try:
        return any(x not in (0.0, 1.0, 2.0) for x in literals(expr))
    except ExprError:
        return True


def _ids(expr: str) -> set[str]:
    return set(re.findall(r"\bD\d+\b", expr))


# --------------------------------------------------------------------------- #
# 3. overall size and containment
# --------------------------------------------------------------------------- #
def _dim_tol(d, dims, units) -> float:
    return max(precision(dims[d.id], units), d.tolerance_plus or 0.0, d.tolerance_minus or 0.0)


def check_overall(plan: BuildPlan, dims: dict[str, float], drawing: DrawingData,
                  feature_map: Optional[dict]) -> list[Finding]:
    """The reference's envelope against the drawing. Too small: a dimension larger than the part
    along its direction (a turned length or diameter, or any length of a prismatic part) can't be
    on it. Too big: an envelope no dimension (or sum of two, a chain) gives, and larger than every
    dimension of its kind, was invented."""
    if not feature_map or not feature_map.get("bbox"):
        return []
    units = _units(plan, drawing)
    bb = feature_map["bbox"]
    span = [bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2]]
    base = (feature_map.get("base") or {}).get("bbox") or bb
    bspan = [base[3] - base[0], base[4] - base[1], base[5] - base[2]]
    geo = [d for d in drawing.dimensions if d.id in dims and dims[d.id] > 0 and d.type != DimensionType.ANGULAR
           and not (d.id in drawing.relationships.derived_dimension_ids or _tolerance(d))]
    sizes = [dims[d.id] for d in geo] + [2 * dims[d.id] for d in geo if d.type == DimensionType.RADIAL]
    chains = sizes + [a + b for i, a in enumerate(sizes) for b in sizes[i:]]
    lin = (DimensionType.LINEAR, DimensionType.DEPTH)
    out: list[Finding] = []

    def too_big(built: float, kinds, what: str):
        cands = [d for d in geo if d.type in kinds]
        if not cands:
            return
        top = max(cands, key=lambda d: dims[d.id])
        tol = max(_dim_tol(top, dims, units), _CONTAIN_TOL.get(units, 0.01))
        if built > dims[top.id] + tol and not _near(built, chains, tol):
            out.append(Finding(severity="warning", code="overall_size", feature=top.id,
                               message=f"{what} is {built:.4g}, larger than every dimension of the drawing "
                                       f"(largest {_label(top, units)}) and not a sum of two: check the overall "
                                       f"body size"))

    def too_small(d, built: float, what: str):
        if d is not None and dims[d.id] > built + _dim_tol(d, dims, units):
            out.append(Finding(severity="warning", code="overall_size", feature=d.id,
                               message=f"{_label(d, units)} is larger than {what} ({built:.4g}): check the "
                                       f"overall body size"))

    if plan.frame.origin_kind == "axis_end" and revolve_base(plan) is not None:
        # axial lengths only: those the plan uses in a station z, or named overall/length (a disc's
        # largest linear dim is often a hole position in the end view)
        z_ids = {i for rv in _revolves(plan) for s in list(rv.outer) + list(rv.inner) for i in _ids(s.z)}
        axial = [d for d in geo if d.type in lin and (d.id in z_ids or _OVERALL.search(d.applies_to or ""))]
        too_small(max(axial, key=lambda d: dims[d.id]) if axial else None, span[2],
                  "the part's length along its axis (Z)")
        dias = [d for d in geo if d.type == DimensionType.DIAMETER]
        od = max(span[0], span[1], bspan[0], bspan[1])
        too_small(max(dias, key=lambda d: dims[d.id]) if dias else None, od, "the part's largest diameter")
        too_big(od, (DimensionType.DIAMETER,) + lin, "the part's largest diameter")
    else:
        too_big(max(span), lin + (DimensionType.DIAMETER,), "the part's largest overall size")
    out += check_containment(plan, dims, feature_map)
    return out


def _size_finding(d, dims, units, built: float, what: str) -> Finding:
    return Finding(severity="warning", code="overall_size", feature=d.id,
                   message=f"{what} is {built:.4g} but the drawing's largest such dimension is "
                           f"{_label(d, units)}: check the overall body size")


def _profile_min_dist(p, dims) -> Optional[float]:
    """Closest distance from the part axis (u=v=0 on a Z sketch) to a rect/circle/slot profile."""
    if isinstance(p, Rect):
        w, h, u, v = (_val(x, dims) for x in (p.w, p.h, p.u, p.v))
        if None in (w, h, u, v):
            return None
        if p.anchor == "center":
            u, v = u - w / 2, v - h / 2
        x0, x1, y0, y1 = min(u, u + w), max(u, u + w), min(v, v + h), max(v, v + h)
        dx = max(x0, 0.0, -x1) if not (x0 <= 0 <= x1) else 0.0
        dy = max(y0, 0.0, -y1) if not (y0 <= 0 <= y1) else 0.0
        return math.hypot(dx, dy)
    if isinstance(p, Circle):
        d, u, v = (_val(x, dims) for x in (p.d, p.u, p.v))
        return None if None in (d, u, v) else max(0.0, math.hypot(u, v) - d / 2)
    return None


def _outer_r(base: Revolve, dims):
    pts = [(z, r) for z, r in ((_val(s.z, dims), _val(s.r, dims)) for s in base.outer)
           if z is not None and r is not None]
    return pts


def _interrupted(base: Revolve, dims, floor: float, z0: float, z1: float, tol: float) -> bool:
    """The outer profile drops to the cut's floor or below somewhere strictly inside (z0, z1)."""
    pts = _outer_r(base, dims)
    for (za, ra), (zb, rb) in zip(pts, pts[1:]):
        lo, hi = min(za, zb), max(za, zb)
        if hi <= z0 + tol or lo >= z1 - tol:
            continue
        if min(ra, rb) < floor - tol:
            return True
    return False


def check_containment(plan: BuildPlan, dims: dict[str, float], feature_map: dict) -> list[Finding]:
    tol = _CONTAIN_TOL.get(plan.frame.units, 0.01)
    bb = feature_map["bbox"]
    lo_hi = {"X": (bb[0], bb[3]), "Y": (bb[1], bb[4]), "Z": (bb[2], bb[5])}
    starts = feature_map.get("starts") or {}
    base = revolve_base(plan)
    out = []
    for f in plan.features:
        if not (isinstance(f, Prism) and f.op == "cut" and f.status == "planned" and f.depth != "thru"):
            continue
        st = starts.get(f.id)
        depth = _val(f.depth, dims)
        if not st or st.get("axis") is None or depth is None:   # a datum start has no global axis
            continue
        a = st["axis"]
        c0, c1 = sorted((st["coord"], st["coord"] + st.get("dir", 1) * depth))
        e0, e1 = lo_hi[a]
        past_lo, past_hi = e0 - c0, c1 - e1
        if past_lo <= tol and past_hi <= tol:
            continue
        rng = f"{a.lower()} {c0:.4g}..{c1:.4g}"
        env = f"the part's {a.lower()} {e0:.4g}..{e1:.4g}"
        floor = _profile_min_dist(f.profile, dims) if (base is not None and a == "Z") else None
        if floor is not None and floor > tol and _interrupted(base, dims, floor, max(c0, e0), min(c1, e1), tol):
            out.append(Finding(severity="warning", code="containment", feature=f.id,
                               message=f"{f.id} (cut) runs {rng}, past {env}, and crosses a neck or shoulder of "
                                       f"{base.id} smaller than its floor (r {floor:.4g}), so it removes material "
                                       f"in separate pieces. If the drawing shows it along one section only (e.g. "
                                       f"between shoulders), start and end it there with the printed lengths."))
        elif past_lo > tol and past_hi > tol:
            out.append(Finding(severity="info", code="containment", feature=f.id,
                               message=f"{f.id} (cut) runs {rng}, past both ends of {env}: a full-length cut"))
    return out


# --------------------------------------------------------------------------- #
# entry points
# --------------------------------------------------------------------------- #
def run_checks(plan: BuildPlan, dims: dict[str, float], drawing: DrawingData,
               feature_map: Optional[dict] = None) -> list[Finding]:
    out = check_unused(plan, dims, drawing)
    out += check_turned(plan, dims, drawing, feature_map)
    out += check_overall(plan, dims, drawing, feature_map)
    # one finding per dimension: the most specific (turned/overall) wins over "unused"
    specific = {f.feature for f in out if f.code != "unused_dim"}
    return [f for f in out if not (f.code == "unused_dim" and f.feature in specific)]


def retry_worthy(findings: list[Finding]) -> list[Finding]:
    return [f for f in findings if f.severity == "warning" and f.code in RETRY_CODES]


def feedback(plan: BuildPlan, findings: list[Finding]) -> str:
    import json
    return ("Deterministic plan checks compared your previous plan with the drawing's dimensions and found "
            "the problems below. Re-read the drawing for each one. Fix the plan where the drawing supports the "
            "finding and keep everything else unchanged. If a finding is wrong (the dimension is not geometry, "
            "or the plan already realizes it another way), keep that part of the plan and say why in notes.\n"
            + "\n".join(f"- [{f.code}] {f.message}" for f in findings)
            + "\n\nYour previous plan:\n" + json.dumps(plan.model_dump(mode="json"), separators=(",", ":")))
