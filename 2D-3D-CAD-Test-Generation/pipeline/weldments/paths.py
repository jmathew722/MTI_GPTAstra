"""Path analysis for weldments (spec 04): continuity, duplicates, zero lengths, crossings, gaps, and the joints the layout implies (no CAD, no API).

A member's layout line is its ``Instance.start`` -> ``Instance.end`` (centerline of the profile). This module reads ONLY those and reports what the lines imply:

* ``end_end``  two endpoints that coincide (a corner, or a splice when the lines are collinear),
* ``t``        an endpoint lying on the interior of another line (a T-junction: stem and through member),
* ``cross``    two lines crossing at interior points of both (a finding: members pass through each other with no joint),
* ``gap``      endpoints that almost meet (within ``GAP_FACTOR`` x tolerance .. ``NEAR_GAP``) but do not: a drawing that does not close.

Findings carry stable codes. Nothing is repaired silently: a gap is reported, not closed.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, asdict, field
from typing import Optional

import numpy as np

from pipeline.weldments.schema import Instance, WeldmentIR

NEAR_GAP_FACTOR = 25.0          # endpoints closer than this many tolerances (but not coincident) are reported as a gap


@dataclass
class PathFinding:
    code: str
    severity: str           # error | warning | info
    message: str
    entity: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class JointCandidate:
    id: str
    kind: str               # end_end | t | cross | abut
    a: str                  # instance ids
    b: str
    point: tuple[float, float, float]
    angle_deg: float        # angle between the lines at the joint (0..180 for end_end between directions pointing AWAY from the joint; 0..90 for t / cross)
    a_end: Optional[str] = None     # 'start' | 'end' (the end of a at the joint)
    b_end: Optional[str] = None     # for end_end
    param_b: Optional[float] = None  # t: position of the joint along b (0..1)
    collinear: bool = False

    def as_dict(self) -> dict:
        d = asdict(self)
        d["point"] = list(self.point)
        return d


@dataclass
class PathReport:
    findings: list[PathFinding] = field(default_factory=list)
    joints: list[JointCandidate] = field(default_factory=list)
    groups: list[list[str]] = field(default_factory=list)       # connected groups of instances
    free_ends: list[tuple[str, str]] = field(default_factory=list)
    tol: float = 0.0
    units: str = ""

    def as_dict(self) -> dict:
        return {"findings": [f.as_dict() for f in self.findings], "joints": [j.as_dict() for j in self.joints], "groups": self.groups,
                "free_ends": [list(x) for x in self.free_ends], "tolerance": self.tol, "units": self.units}

    def errors(self) -> list[PathFinding]:
        return [f for f in self.findings if f.severity == "error"]


def default_tolerance(ir: WeldmentIR) -> float:
    """0.05 mm expressed in the IR's units."""
    return 0.05 / 25.4 if ir.units == "inch" else 0.05


def _seg(ins: Instance):
    return np.asarray(ins.start, dtype=float), np.asarray(ins.end, dtype=float)


def segment_distance(p0, p1, q0, q1) -> tuple[float, float, float]:
    """(distance, s, t): closest approach of segments p0->p1 and q0->q1 with parameters s, t in [0, 1] (standard clamped solution)."""
    u, v, w0 = p1 - p0, q1 - q0, p0 - q0
    a, b, c, d, e = float(u @ u), float(u @ v), float(v @ v), float(u @ w0), float(v @ w0)
    den = a * c - b * b
    sN, sD, tN, tD = 0.0, den, 0.0, den
    if den < 1e-12 * max(a * c, 1e-30):          # parallel
        sN, sD, tN, tD = 0.0, 1.0, e, c
    else:
        sN, tN = (b * e - c * d), (a * e - b * d)
        if sN < 0.0:
            sN, tN, tD = 0.0, e, c
        elif sN > sD:
            sN, tN, tD = sD, e + b, c
    if tN < 0.0:
        tN = 0.0
        sN, sD = (0.0, 1.0) if -d < 0.0 else ((sD, sD) if -d > a else (-d, a))
    elif tN > tD:
        tN = tD
        sN, sD = (0.0, 1.0) if (-d + b) < 0.0 else ((sD, sD) if (-d + b) > a else ((-d + b), a))
    s = 0.0 if abs(sN) < 1e-14 else sN / sD
    t = 0.0 if abs(tN) < 1e-14 else tN / tD
    s, t = min(max(s, 0.0), 1.0), min(max(t, 0.0), 1.0)
    dist = float(np.linalg.norm((w0 + s * u) - t * v))
    return dist, s, t


def analyze_paths(ir: WeldmentIR, tol: Optional[float] = None, supports: Optional[dict] = None) -> PathReport:
    """``supports``: optional {(stem_id, through_id): distance} giving, for a declared joint, the distance from the through member's centerline to its SURFACE in the direction of the
    stem; a declared joint whose stem END lies at that distance (within 4 tolerances) is an ``abut``: the layout is already trimmed to the face, so nothing is cut again."""
    tol = tol if tol is not None else default_tolerance(ir)
    rep = PathReport(tol=tol, units=ir.units or "")
    insts = [i for i in ir.instances if i.start is not None and i.end is not None]
    # ---- zero length and duplicates
    for i in insts:
        a, b = _seg(i)
        if float(np.linalg.norm(b - a)) <= tol:
            rep.findings.append(PathFinding("ZERO_LENGTH", "error", f"{i.instance_id} has zero length", i.instance_id))
    for i, j in itertools.combinations(insts, 2):
        a0, a1 = _seg(i)
        b0, b1 = _seg(j)
        same = np.linalg.norm(a0 - b0) <= tol and np.linalg.norm(a1 - b1) <= tol
        rev = np.linalg.norm(a0 - b1) <= tol and np.linalg.norm(a1 - b0) <= tol
        if same or rev:
            rep.findings.append(PathFinding("DUPLICATE_SEGMENT", "error", f"{i.instance_id} and {j.instance_id} occupy the same line", f"{i.instance_id},{j.instance_id}"))
    bad = {f.entity for f in rep.findings if f.code == "ZERO_LENGTH"}
    # ---- pairwise relations
    adj: dict[str, set[str]] = {i.instance_id: set() for i in insts}
    touched: set[tuple[str, str]] = set()
    n = 0
    for i, j in itertools.combinations(insts, 2):
        if i.instance_id in bad or j.instance_id in bad:
            continue
        a0, a1 = _seg(i)
        b0, b1 = _seg(j)
        # end-end
        found_end_end = False
        for (pa, ea), (pb, eb) in itertools.product((((a0, "start")), (a1, "end")), ((b0, "start"), (b1, "end"))):
            if np.linalg.norm(pa - pb) <= tol:
                da = (a1 - a0) if ea == "start" else (a0 - a1)
                db = (b1 - b0) if eb == "start" else (b0 - b1)
                cosang = float(da @ db) / (np.linalg.norm(da) * np.linalg.norm(db))
                ang = math.degrees(math.acos(max(-1.0, min(1.0, cosang))))
                n += 1
                rep.joints.append(JointCandidate(f"J{n:02d}", "end_end", i.instance_id, j.instance_id, tuple(float(x) for x in pa), ang, ea, eb, None, abs(ang - 180.0) < 1e-6))
                adj[i.instance_id].add(j.instance_id)
                adj[j.instance_id].add(i.instance_id)
                touched.add((i.instance_id, ea))
                touched.add((j.instance_id, eb))
                found_end_end = True
        if found_end_end:
            continue
        # t-junction: an endpoint of one on the interior of the other
        for (stem, th) in ((i, j), (j, i)):
            s0, s1 = _seg(stem)
            t0, t1 = _seg(th)
            for p, end in ((s0, "start"), (s1, "end")):
                dist, _, t = segment_distance(p, p, t0, t1)
                if dist <= tol and tol / max(np.linalg.norm(t1 - t0), 1e-12) < t < 1 - tol / max(np.linalg.norm(t1 - t0), 1e-12):
                    ds = (s1 - s0) if end == "start" else (s0 - s1)
                    dt = t1 - t0
                    cosang = abs(float(ds @ dt)) / (np.linalg.norm(ds) * np.linalg.norm(dt))
                    ang = math.degrees(math.acos(max(-1.0, min(1.0, cosang))))
                    n += 1
                    rep.joints.append(JointCandidate(f"J{n:02d}", "t", stem.instance_id, th.instance_id, tuple(float(x) for x in p), ang, end, None, float(t)))
                    adj[i.instance_id].add(j.instance_id)
                    adj[j.instance_id].add(i.instance_id)
                    touched.add((stem.instance_id, end))
        # crossing (interior of both)
        dist, s, t = segment_distance(a0, a1, b0, b1)
        la, lb = np.linalg.norm(a1 - a0), np.linalg.norm(b1 - b0)
        if (dist <= tol and tol / la < s < 1 - tol / la and tol / lb < t < 1 - tol / lb
                and not any(jc.a in (i.instance_id, j.instance_id) and jc.b in (i.instance_id, j.instance_id) for jc in rep.joints)):
            da, db = a1 - a0, b1 - b0
            ang = math.degrees(math.acos(min(1.0, abs(float(da @ db)) / (la * lb))))
            pt = a0 + s * (a1 - a0)
            n += 1
            rep.joints.append(JointCandidate(f"J{n:02d}", "cross", i.instance_id, j.instance_id, tuple(float(x) for x in pt), ang))
            rep.findings.append(PathFinding("CROSSING", "warning", f"{i.instance_id} and {j.instance_id} cross at interior points with no joint treatment implied", f"{i.instance_id},{j.instance_id}"))
            adj[i.instance_id].add(j.instance_id)
            adj[j.instance_id].add(i.instance_id)
        # near miss between endpoints (a drawing that does not close)
        for (pa, ea), (pb, eb) in itertools.product(((a0, "start"), (a1, "end")), ((b0, "start"), (b1, "end"))):
            d = float(np.linalg.norm(pa - pb))
            if tol < d <= tol * NEAR_GAP_FACTOR:
                rep.findings.append(PathFinding("GAP", "warning", f"{i.instance_id}.{ea} and {j.instance_id}.{eb} stop {d:.4g} {ir.units or ''} apart (not joined, not closed)", f"{i.instance_id},{j.instance_id}"))
    # ---- groups and free ends
    seen: set[str] = set()
    for iid in adj:
        if iid in seen:
            continue
        comp, stack = [], [iid]
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            comp.append(x)
            stack.extend(adj[x])
        rep.groups.append(sorted(comp))
    if len(rep.groups) > 1 and len(insts) > 1:
        rep.findings.append(PathFinding("DISCONNECTED", "warning", f"the layout has {len(rep.groups)} separate groups: " + "; ".join(",".join(g) for g in rep.groups), ""))
    for i in insts:
        for end in ("start", "end"):
            if (i.instance_id, end) not in touched:
                rep.free_ends.append((i.instance_id, end))
    # ---- declared joints whose layout lines do not meet: an abutting end (layout already trimmed to the face) or a joint that does not exist
    implied = {frozenset((c.a, c.b)) for c in rep.joints}
    for dj in ir.joints:
        pair = frozenset((dj.a, dj.b))
        if pair in implied:
            continue
        found = False
        for stem_id, thru_id in ((dj.a, dj.b), (dj.b, dj.a)):          # the geometry decides which of the two is the stem
            ia, ib = ir.instance(stem_id), ir.instance(thru_id)
            if found or ia is None or ib is None or ia.start is None or ib.start is None or not supports:
                continue
            b0, b1 = _seg(ib)
            for end, p in (("start", np.asarray(ia.start, dtype=float)), ("end", np.asarray(ia.end, dtype=float))):
                dist, _, t = segment_distance(p, p, b0, b1)
                want = supports.get((stem_id, thru_id))
                if want is not None and abs(dist - want) <= 4 * tol and 0.0 <= t <= 1.0:
                    n += 1
                    rep.joints.append(JointCandidate(f"J{n:02d}", "abut", stem_id, thru_id, tuple(float(x) for x in p), 90.0, end, None, float(t)))
                    adj[stem_id].add(thru_id)
                    adj[thru_id].add(stem_id)
                    touched.add((stem_id, end))
                    found = True
                    break
        if not found:
            rep.findings.append(PathFinding("JOINT_WITHOUT_CONTACT", "warning", f"the plan declares a joint between {dj.a} and {dj.b} but their layout lines neither meet nor abut", f"{dj.a},{dj.b}"))
    # groups again, now that abutting joints connect members
    seen = set()
    rep.groups = []
    for iid in adj:
        if iid in seen:
            continue
        comp, stack = [], [iid]
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            comp.append(x)
            stack.extend(adj[x])
        rep.groups.append(sorted(comp))
    rep.findings = [f for f in rep.findings if f.code != "DISCONNECTED"]
    if len(rep.groups) > 1 and len(insts) > 1:
        rep.findings.append(PathFinding("DISCONNECTED", "warning", f"the layout has {len(rep.groups)} separate groups: " + "; ".join(",".join(g) for g in rep.groups), ""))
    rep.free_ends = [(i.instance_id, e) for i in insts for e in ("start", "end") if (i.instance_id, e) not in touched]
    return rep
