"""Numerical placement solver (Stage 6). Generic: no benchmark names, dimensions or poses appear here.

Every placement is derived from B-rep features (cylinder families, planes) and typed drawing evidence:
  candidate generation  coaxial frame (compatible cylinder pair)  x  axial shift (opposed coplanar planes = seat; flush / centred = documented assumption)
                        x  clocking angle (alignment of off-axis cylinders with already placed cylinders)
  analytic score        contacts + coaxial matches, then exact OpenCascade interference / distance checks on the best candidates
  evidence filters      contact / distance / inside relations
  search                greedy by structural size with nogood restarts (a hardware orientation that makes a later part unplaceable is banned)
The result is a rigid pose (R, t; proper rotations only, millimetres) per occurrence in the base frame, plus the evidence and residuals behind it."""
from __future__ import annotations

import itertools
import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

from .mathutil import T_from, apply_dir, apply_pt, rot_axis_angle, rot_between, unit

PARALLEL = 1e-5
COAX_TOL = 0.02
SEAT_TOL = 0.02
MIN_CONTACT_MM2 = 0.5
INTERFERENCE_MM3 = 0.01


# ------------------------------------------------------------------ features
@dataclass
class Geo:
    pid: str
    desc: dict
    shape: Any
    cyls: list = field(default_factory=list)
    planes: list = field(default_factory=list)

    @staticmethod
    def build(desc: dict, shape) -> "Geo":
        g = Geo(desc["part_id"], desc, shape)
        for c in desc["features"]["cylinders"]:
            g.cyls.append({"axis": unit(c["axis"]), "pt": np.array(c["axis_point_mm"], float), "r": float(c["radius_mm"]), "bore": bool(c["bore"]),
                           "t0": float(c["t_min_mm"]), "t1": float(c["t_max_mm"]), "faces": c["faces"], "key": c["faces"][0]})
        for p in desc["features"]["planes"]:
            b = np.array(p["box_mm"], float)
            g.planes.append({"n": unit(p["outward"]), "pt": np.array(p["point_mm"], float), "area": float(p["area_mm2"]), "box": b, "id": p["id"]})
        return g


def w_cyl(c: dict, T: np.ndarray) -> dict:
    a = unit(apply_dir(T, c["axis"]))
    return {**c, "axis": a, "pt": apply_pt(T, c["pt"]), "T": T}


def w_plane(p: dict, T: np.ndarray) -> dict:
    b = p["box"]
    corners = np.array([[x, y, z] for x in (b[0], b[3]) for y in (b[1], b[4]) for z in (b[2], b[5])])
    wc = (T[:3, :3] @ corners.T).T + T[:3, 3]
    return {**p, "n": unit(apply_dir(T, p["n"])), "pt": apply_pt(T, p["pt"]), "corners": wc}


def _basis(n):
    n = unit(n); t = np.array([1.0, 0, 0]) if abs(n[0]) < 0.9 else np.array([0, 1.0, 0])
    u = unit(np.cross(n, t)); return u, np.cross(n, u)


def _overlap_area(pa: dict, pb: dict) -> float:
    u, v = _basis(pa["n"])
    A = np.stack([pa["corners"] @ u, pa["corners"] @ v], 1); B = np.stack([pb["corners"] @ u, pb["corners"] @ v], 1)
    dx = min(A[:, 0].max(), B[:, 0].max()) - max(A[:, 0].min(), B[:, 0].min())
    dy = min(A[:, 1].max(), B[:, 1].max()) - max(A[:, 1].min(), B[:, 1].min())
    return float(max(0.0, dx) * max(0.0, dy))


def compat(cA: dict, cB: dict) -> str | None:
    """Radius compatibility of two cylinder families. 'insert' = boss in bore (clearance up to ~35 %), 'align' = two holes of similar size."""
    if cA["bore"] != cB["bore"]:
        bore, boss = (cA, cB) if cA["bore"] else (cB, cA)
        return "insert" if boss["r"] - 1e-6 <= bore["r"] <= boss["r"] * 1.35 + 0.3 else None
    if cA["bore"] and abs(cA["r"] - cB["r"]) <= 0.3 * max(cA["r"], cB["r"]):
        return "align"
    return None


def axis_dist(c1: dict, c2: dict) -> float:
    d = c2["pt"] - c1["pt"]
    return float(np.linalg.norm(d - np.dot(d, c1["axis"]) * c1["axis"]))


def parallel(a, b) -> bool:
    return float(np.linalg.norm(np.cross(a, b))) < PARALLEL


def _interval(c: dict, ref_axis: np.ndarray, ref_pt: np.ndarray) -> tuple[float, float]:
    """Axial interval of a world cylinder along ref_axis (measured from ref_pt)."""
    s = 1.0 if np.dot(c["axis"], ref_axis) >= 0 else -1.0
    base = float(np.dot(c["pt"] - ref_pt, ref_axis))
    a, b = base + s * c["t0"] * 1.0, base + s * c["t1"] * 1.0
    return (min(a, b), max(a, b))


# ------------------------------------------------------------------ pose bookkeeping
class Scene:
    """Placed occurrences with cached world features and exact shapes."""

    def __init__(self, geos: dict[str, Geo]):
        self.geos = geos
        self.T: dict[str, np.ndarray] = {}
        self.pid: dict[str, str] = {}
        self._wc: dict[str, list] = {}
        self._wp: dict[str, list] = {}
        self._shape: dict[str, Any] = {}

    def place(self, occ: str, pid: str, T: np.ndarray):
        self.T[occ] = T; self.pid[occ] = pid
        g = self.geos[pid]
        self._wc[occ] = [w_cyl(c, T) for c in g.cyls]
        self._wp[occ] = [w_plane(p, T) for p in g.planes]
        self._shape.pop(occ, None)

    def remove(self, occ: str):
        for d in (self.T, self.pid, self._wc, self._wp, self._shape):
            d.pop(occ, None)

    def cyls(self, occ):
        return self._wc[occ]

    def planes(self, occ):
        return self._wp[occ]

    def shape(self, occ):
        if occ not in self._shape:
            self._shape[occ] = moved(self.geos[self.pid[occ]].shape, self.T[occ])
        return self._shape[occ]

    def aabb(self, occ):
        return aabb_of(self.geos[self.pid[occ]].desc["bbox_mm"], self.T[occ])


def moved(shape, T: np.ndarray):
    import cadquery as cq
    from OCP.gp import gp_Trsf
    tr = gp_Trsf()
    R, t = T[:3, :3], T[:3, 3]
    tr.SetValues(R[0, 0], R[0, 1], R[0, 2], t[0], R[1, 0], R[1, 1], R[1, 2], t[1], R[2, 0], R[2, 1], R[2, 2], t[2])
    return shape.moved(cq.Location(tr))


def aabb_of(box, T) -> np.ndarray:
    b = box
    pts = np.array([[x, y, z] for x in (b[0], b[3]) for y in (b[1], b[4]) for z in (b[2], b[5])])
    w = (T[:3, :3] @ pts.T).T + T[:3, 3]
    return np.concatenate([w.min(0), w.max(0)])


def boxes_overlap(a, b, tol=1e-6) -> bool:
    return bool(np.all(a[:3] <= b[3:] + tol) and np.all(b[:3] <= a[3:] + tol))


def interference_mm3(sa, sb) -> float:
    try:
        return float(sa.intersect(sb).Volume())
    except Exception:      # noqa: BLE001
        return float("inf")


def min_distance_mm(sa, sb) -> float:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    d = BRepExtrema_DistShapeShape(sa.wrapped, sb.wrapped)
    d.Perform()
    return float(d.Value()) if d.IsDone() else float("nan")


# ------------------------------------------------------------------ analytic evaluation
def evaluate(scene: Scene, geo: Geo, T: np.ndarray, ignore: set[str] = frozenset()) -> dict:
    wcB = [w_cyl(c, T) for c in geo.cyls]
    wpB = [w_plane(p, T) for p in geo.planes]
    contacts, coax = [], []
    for occ in scene.T:
        if occ in ignore:
            continue
        for pb in wpB:
            for pa in scene.planes(occ):
                if np.dot(pb["n"], pa["n"]) < -1 + 1e-5 and abs(float(np.dot(pa["n"], pb["pt"] - pa["pt"]))) <= SEAT_TOL:
                    ar = _overlap_area(pa, pb)
                    if ar >= MIN_CONTACT_MM2:
                        contacts.append({"with": occ, "a_face": pa["id"], "b_face": pb["id"], "area_mm2": ar})
        for cb in wcB:
            for ca in scene.cyls(occ):
                if parallel(ca["axis"], cb["axis"]) and axis_dist(ca, cb) <= COAX_TOL and compat(ca, cb):
                    ia, ib = _interval(ca, ca["axis"], ca["pt"]), _interval(cb, ca["axis"], ca["pt"])
                    if min(ia[1], ib[1]) - max(ia[0], ib[0]) > -0.05:
                        coax.append({"with": occ, "a_cyl": ca["key"], "b_cyl": cb["key"], "kind": compat(ca, cb)})
    score = 3.0 * len(contacts) + 2.0 * len(coax) + 0.0001 * sum(c["area_mm2"] for c in contacts)
    return {"contacts": contacts, "coax": coax, "score": score}


# ------------------------------------------------------------------ candidate generation
def _norm_phi(x: float) -> float:
    x = math.fmod(x, 2 * math.pi)
    return x + 2 * math.pi if x < 0 else x


def candidates(scene: Scene, geo: Geo, max_per_frame: int = 40) -> list[dict]:
    out: list[dict] = []
    seen: set = set()
    for cB in geo.cyls:
        for occA in scene.T:
            for cA in scene.cyls(occA):
                kind = compat(cA, cB)
                if not kind:
                    continue
                for sgn in (1, -1):
                    R0 = rot_between(sgn * cB["axis"], cA["axis"])
                    t0 = cA["pt"] - R0 @ cB["pt"]
                    T0 = T_from(R0, t0)
                    a = cA["axis"]; c0 = cA["pt"]
                    key = (cB["key"], occA, cA["key"], sgn)
                    if key in seen:
                        continue
                    seen.add(key)
                    pB = [w_plane(p, T0) for p in geo.planes]
                    shifts: list[tuple[float, str]] = []
                    for plB in pB:
                        if abs(abs(float(np.dot(plB["n"], a))) - 1) > 1e-6:
                            continue
                        posB = float(np.dot(plB["pt"] - c0, a))
                        for occ2 in scene.T:
                            for plA in scene.planes(occ2):
                                if abs(abs(float(np.dot(plA["n"], a))) - 1) > 1e-6:
                                    continue
                                posA = float(np.dot(plA["pt"] - c0, a))
                                if np.dot(plB["n"], plA["n"]) < 0:
                                    shifts.append((posA - posB, "seat"))
                                else:
                                    shifts.append((posA - posB, "flush"))
                    # centred engagement of the matched cylinders (documented assumption of last resort)
                    ia = _interval(cA, a, c0); ib = _interval(w_cyl(cB, T0), a, c0)
                    shifts.append(((ia[0] + ia[1]) / 2 - (ib[0] + ib[1]) / 2, "centre"))
                    uniq: dict[tuple, tuple[float, str]] = {}
                    rank = {"seat": 0, "flush": 1, "centre": 2}
                    for s, k in shifts:
                        kk = round(s, 3)
                        if kk not in uniq or rank[k] < rank[uniq[kk][1]]:
                            uniq[kk] = (s, k)
                    # off-axis cylinders of B and of the placed parts give the clocking candidates
                    off_B = [w_cyl(c, T0) for c in geo.cyls if c is not cB and parallel(w_cyl(c, T0)["axis"], a) and axis_dist({"pt": c0, "axis": a}, w_cyl(c, T0)) > 0.05]
                    off_A = [(o, c2) for o in scene.T for c2 in scene.cyls(o) if parallel(c2["axis"], a) and axis_dist({"pt": c0, "axis": a}, c2) > 0.05]
                    phis: dict[float, float] = {}
                    for b2 in off_B:
                        vb = (b2["pt"] - c0) - np.dot(b2["pt"] - c0, a) * a
                        for _, a2 in off_A:
                            if not compat(a2, b2):
                                continue
                            va = (a2["pt"] - c0) - np.dot(a2["pt"] - c0, a) * a
                            if abs(np.linalg.norm(va) - np.linalg.norm(vb)) > 0.05:
                                continue
                            phi = math.atan2(float(np.dot(a, np.cross(vb, va))), float(np.dot(vb, va)))
                            phis[round(_norm_phi(phi), 4)] = _norm_phi(phi)
                    phi_list = [phis[k] for k in sorted(phis)] or [0.0]
                    for s, kindshift in uniq.values():
                        for phi in phi_list:
                            Rp = rot_axis_angle(a, phi)
                            Tc = T_from(Rp, c0 - Rp @ c0) @ T_from(np.eye(3), a * s) @ T0
                            out.append({"T": Tc, "shift": kindshift, "frame": kind, "phi": phi, "via": {"b_cyl": cB["key"], "a_occ": occA, "a_cyl": cA["key"], "sign": sgn},
                                        "clock_free": not bool(phis)})
    return out


# ------------------------------------------------------------------ relations (typed drawing evidence)
def _tok(s: str) -> set[str]:
    t = re.findall(r"[a-z]+", s.lower())
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in t} - {"the", "of", "and", "a", "to"}


def name_match(text: str, name: str, pid: str, occ: str) -> bool:
    if text.strip().upper() in (pid.upper(), occ.upper()):
        return True
    a, b = _tok(text), _tok(name)
    if not a or not b:
        return False
    return a <= b or b <= a


@dataclass
class Relation:
    kind: str                       # contact | distance | inside
    subject: str
    target: str
    value: float | None = None
    evidence: str = ""
    rid: str = ""


def _toklist(s: str) -> list[str]:
    t = [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z]+", s.lower())]
    return [w for w in t if w not in ("the", "of", "and", "a", "to")]


def resolve(rel_text: str, occs: dict[str, dict]) -> set[str]:
    """BOM occurrences a drawing phrase refers to. An id matches exactly; otherwise the phrase's words must all occur in the description, and a phrase
    ending in the description's head noun (its last word) outranks one that only names a modifier ('Block' = the block, not 'Block bolt')."""
    ids = {o for o, m in occs.items() if rel_text.strip().upper() in (m["part_id"].upper(), o.upper())}
    if ids:
        return ids
    q = _toklist(rel_text)
    if not q:
        return set()
    head, mod = set(), set()
    for o, m in occs.items():
        b = _toklist(m["name"])
        if not b or not set(q) <= set(b):
            continue
        (head if q[-1] == b[-1] else mod).add(o)
    return head or mod


def check_relations(scene: Scene, occ: str, occs: dict[str, dict], rels: list[Relation], rcache: dict, dist_cache: dict, contact_set: set | None = None,
                    exact: bool = True) -> tuple[bool, list[str]]:
    """Relations that involve `occ` must hold against what is already placed. A contact / inside relation whose targets are ALL still unplaced defers the part
    (it cannot be satisfied yet); one whose targets are partly placed is judged on the placed ones."""
    notes = []
    pending = []
    for r in rels:
        S_ = rcache.setdefault((r.rid, "s"), resolve(r.subject, occs)); Tg = rcache.setdefault((r.rid, "t"), resolve(r.target, occs))
        if occ in S_ and r.kind in ("contact", "inside") and Tg:
            others = [o for o in Tg if o in scene.T and o != occ]
            if not others:
                pending.append(r)
                continue
            if r.kind == "contact":
                have = contact_set if contact_set is not None else {c["with"] for c in evaluate_contacts(scene, occ)}
                ok = any(o in have for o in others)
            else:
                ok = _inside(scene, occ, others) if exact else True
            if not ok:
                return False, [f"{r.kind} {r.subject} -> {r.target} violated"]
            notes.append(f"{r.kind} {r.subject} -> {r.target} satisfied")
        if r.kind == "contact" and occ in Tg and not (occ in S_):
            # occ is the TARGET of a contact relation: every already placed subject must touch it (e.g. all standoffs must carry the plate)
            have = contact_set if contact_set is not None else {c["with"] for c in evaluate_contacts(scene, occ)}
            subs = [o for o in S_ if o in scene.T and o != occ]
            missing = [o for o in subs if o not in have and not any(o2 in have for o2 in ())]
            # a subject that already touches a different, placed target of the same relation family is judged there; only subjects with no other contact are required here
            if missing and any(not (evaluate_contacts(scene, o)) or True for o in missing):
                other_ok = []
                for o in missing:
                    tg_other = [t for t in Tg if t in scene.T and t != occ]
                    touches = {c["with"] for c in evaluate_contacts(scene, o)}
                    if not (set(tg_other) & touches):
                        other_ok.append(o)
                    else:
                        pass
                # subjects whose contact with this relation's other targets is satisfied still need THIS target when the relation lists it explicitly
                if missing:
                    return False, [f"{r.kind}: {', '.join(missing)} must touch {r.target}"]
        if exact and r.kind == "distance" and ((occ in S_ and Tg) or (occ in Tg and S_)):
            others = [o for o in (Tg if occ in S_ else S_) if o in scene.T and o != occ]
            for o in others:
                d = min_distance_mm(scene.shape(occ), scene.shape(o))
                if abs(d - float(r.value)) > 0.05:
                    return False, [f"distance {occ}-{o} = {d:.3f} mm, drawing says {r.value}"]
                notes.append(f"distance {occ}-{o} = {d:.3f} mm (drawing {r.value})")
    if pending and not any(n.startswith(("contact", "inside")) for n in notes):
        return False, [f"waiting for {pending[0].target}"]
    return True, notes


def evaluate_contacts(scene: Scene, occ: str) -> list[dict]:
    res = []
    for pb in scene.planes(occ):
        for o in scene.T:
            if o == occ:
                continue
            for pa in scene.planes(o):
                if np.dot(pb["n"], pa["n"]) < -1 + 1e-5 and abs(float(np.dot(pa["n"], pb["pt"] - pa["pt"]))) <= SEAT_TOL and _overlap_area(pa, pb) >= MIN_CONTACT_MM2:
                    res.append({"with": o, "a_face": pa["id"], "b_face": pb["id"]})
    return res


def _inside(scene: Scene, occ: str, targets: list[str]) -> bool:
    """'inside' = the subject sits in / passes through a bore of one of the targets: its centre lies in the bore, or one of its bosses runs coaxially through
    at least a third of the bore's length (a bolt through a flange, a shaft in a hub)."""
    bb = scene.shape(occ).BoundingBox(); ctr = np.array([(bb.xmin + bb.xmax) / 2, (bb.ymin + bb.ymax) / 2, (bb.zmin + bb.zmax) / 2])
    for o in targets:
        for c in scene.cyls(o):
            if not c["bore"]:
                continue
            t = float(np.dot(ctr - c["pt"], c["axis"]))
            lat = float(np.linalg.norm((ctr - c["pt"]) - t * c["axis"]))
            if lat < c["r"] + 0.5 and c["t0"] - 1e-6 <= t <= c["t1"] + 1e-6:
                return True
            for b in scene.cyls(occ):
                if b["bore"] or not parallel(b["axis"], c["axis"]) or axis_dist(b, c) > 0.05 or b["r"] > c["r"] + 1e-6:
                    continue
                ia, ib = _interval(c, c["axis"], c["pt"]), _interval(b, c["axis"], c["pt"])
                if min(ia[1], ib[1]) - max(ia[0], ib[0]) >= (ia[1] - ia[0]) / 3.0:
                    return True
    return False


# ------------------------------------------------------------------ search
@dataclass
class SolveResult:
    poses: dict[str, np.ndarray]
    steps: list[dict]
    unplaced: list[str]
    assumptions: list[dict]
    restarts: int
    log: list[str]


def signature(scene: Scene, occ: str) -> tuple:
    """Which faces of which parts the occurrence seats on (face ids, so 'on the top of the plate' differs from 'under the plate')."""
    return tuple(sorted({(c["with"], c["a_face"]) for c in evaluate_contacts(scene, occ)}))


def _classes(occs: dict[str, dict], geos: dict[str, Geo]) -> dict[str, list[str]]:
    cl: dict[str, list[str]] = {}
    for o, m in occs.items():
        cl.setdefault(m["part_id"] if m.get("class") is None else m["class"], []).append(o)
    return cl


def _lookahead_ok(scene: Scene, occ: str, occs: dict, rels: list, rcache: dict, geo: Geo, ev: dict) -> bool:
    """A shank (boss) must pass through a hole of any placed part that a still-unplaced part with a matching bore is required to seat on
    (e.g. 'nuts seat below the base' means the bolt has to reach the base through one of its holes)."""
    for cB in geo.cyls:
        if cB["bore"]:
            continue
        for r in rels:
            if r.kind != "contact":
                continue
            Sx = rcache.setdefault((r.rid, "s"), resolve(r.subject, occs)); Tg = rcache.setdefault((r.rid, "t"), resolve(r.target, occs))
            subs = [o for o in Sx if o not in scene.T and o != occ]
            tgs = [t for t in Tg if t in scene.T]
            if not subs or not tgs:
                continue
            if not any(compat({"bore": True, "r": b["r"]}, cB) == "insert" for b in scene.geos[occs[subs[0]]["part_id"]].cyls if b["bore"]):
                continue
            if not any(k["with"] in tgs and k["b_cyl"] == cB["key"] for k in ev["coax"]):
                return False
    return True


def _boss_clash(scene: Scene, geo: Geo, T: np.ndarray) -> bool:
    """Two solid cylinders (bosses) sharing space: parallel axes closer than the sum of radii with overlapping axial extents. A boss that sits inside a coaxial
    bore of the other part (a bolt in a standoff) is not a clash; the exact check decides the rest."""
    wcs = [w_cyl(c, T) for c in geo.cyls]
    for wb in wcs:
        if wb["bore"]:
            continue
        for o in scene.T:
            placed = scene.cyls(o)
            for ca in placed:
                if ca["bore"] or not parallel(ca["axis"], wb["axis"]):
                    continue
                if axis_dist(ca, wb) < ca["r"] + wb["r"] - 1e-3:
                    ia, ib = _interval(ca, ca["axis"], ca["pt"]), _interval(wb, ca["axis"], ca["pt"])
                    if min(ia[1], ib[1]) - max(ia[0], ib[0]) <= 1e-3:
                        continue
                    holds = lambda bores, boss: any(x["bore"] and parallel(x["axis"], boss["axis"]) and axis_dist(x, boss) < 0.05 and x["r"] >= boss["r"] - 1e-6 for x in bores)
                    if holds(placed, wb) or holds(wcs, ca):
                        continue
                    return True
    return False


def check_relations_fast(scene, tmp, occ, occs, rels, rcache, contact_set):
    # relations are resolved by the real occurrence id; the candidate is judged on its analytic contacts only (distance relations wait for the exact stage)
    saved = scene.T.get(occ)
    return check_relations(scene, occ, occs, rels, rcache, {}, contact_set=contact_set, exact=False)


def place_one(scene: Scene, occ: str, occs: dict[str, dict], rels: list[Relation], banned: set, rcache: dict, dist_cache: dict, top_k: int = 14,
              progress: Callable[[str], None] | None = None, require_sig: tuple | None = None) -> dict | None:
    geo = scene.geos[occs[occ]["part_id"]]
    raw = candidates(scene, geo)
    scored = []
    for c in raw:
        ev = evaluate(scene, geo, c["T"])
        c["ev"] = ev
        seated = c["shift"] == "seat" and len(ev["contacts"]) >= 1
        assumed = not seated
        # a seated candidate needs a contact; an assumed one needs at least its coaxial match
        if not ev["coax"] and not ev["contacts"]:
            continue
        if _boss_clash(scene, geo, c["T"]):
            continue
        if not _lookahead_ok(scene, occ, occs, rels, rcache, geo, ev):
            continue
        okr, _ = check_relations_fast(scene, f"__cand_{occ}", occ, occs, rels, rcache, {k["with"] for k in ev["contacts"]})
        if not okr:
            continue
        c["assumed"] = assumed
        c["rank"] = (0 if seated else {"flush": 1, "centre": 2}.get(c["shift"], 3), -ev["score"], round(c["phi"], 4), c["shift"])
        scored.append(c)
    scored.sort(key=lambda c: c["rank"])
    # keep distinct poses only
    uniq, seen = [], set()
    for c in scored:
        k = tuple(np.round(c["T"], 3).reshape(-1))
        if k not in seen:
            seen.add(k); uniq.append(c)
    tried = 0
    for tier in (0, 1, 2, 3):
        for c in [x for x in uniq if x["rank"][0] == tier][:60]:
            if tried > 120:
                break
            tried += 1
            tmp = f"__cand_{occ}"
            scene.place(tmp, geo.pid, c["T"])
            try:
                bad = False
                bt = scene.aabb(tmp)
                sh = None
                for o in list(scene.T):
                    if o == tmp or not boxes_overlap(bt, scene.aabb(o)):
                        continue
                    sh = sh or scene.shape(tmp)
                    vol = interference_mm3(sh, scene.shape(o))
                    # the part frames carry ~1e-5 rad of STEP noise: over a large seated face that is a sliver of "volume" (penetration depth < 5 um)
                    area = sum(k["area_mm2"] for k in c["ev"]["contacts"] if k["with"] == o)
                    if vol > max(INTERFERENCE_MM3, 0.005 * area):
                        bad = True
                        break
                if bad:
                    continue
                scene.remove(tmp); scene.place(occ, geo.pid, c["T"])
                ok, notes = check_relations(scene, occ, occs, rels, rcache, dist_cache)
                sig = signature(scene, occ)
                cls = occs[occ].get("class") or occs[occ]["part_id"]
                if not ok or (cls, sig) in banned or (require_sig is not None and sig != require_sig):
                    scene.remove(occ)
                    continue
                scene.remove(occ)
                c["notes"] = notes; c["signature"] = sig
                return c
            finally:
                scene.remove(tmp)
    return None


def solve(geos: dict[str, Geo], occs: dict[str, dict], rels: list[Relation], base: str, order_key: Callable[[str], tuple],
          progress: Callable[[str], None] | None = None, max_restarts: int = 6, cancelled: Callable[[], bool] = lambda: False) -> SolveResult:
    banned: set = set()
    log: list[str] = []
    result = None
    for attempt in range(max_restarts + 1):
        scene = Scene(geos)
        scene.place(base, occs[base]["part_id"], np.eye(4))
        steps = [{"occ": base, "part_id": occs[base]["part_id"], "role": "base", "pose": np.eye(4).tolist(), "assumption": None, "notes": ["anchored base"]}]
        remaining = [o for o in occs if o != base]
        remaining.sort(key=order_key)
        rcache: dict = {}; dcache: dict = {}
        placed_class_sigs: list[tuple] = []
        progress_made = True
        while remaining and progress_made:
            if cancelled():
                raise RuntimeError("cancelled")
            progress_made = False
            seen_classes = set()
            for occ in list(remaining):
                cls = occs[occ].get("class") or occs[occ]["part_id"]
                if cls in seen_classes:
                    continue
                c = place_one(scene, occ, occs, rels, banned, rcache, dcache, progress=progress)
                if c is None:
                    seen_classes.add(cls)          # no candidate for this class right now
                    continue
                # exhaust the class: identical parts are placed together (so a plate is never positioned from a single support while its siblings are still free)
                members = [occ] + [o for o in remaining if o != occ and (occs[o].get("class") or occs[o]["part_id"]) == cls]
                for m in members:
                    cm = c if m == occ else place_one(scene, m, occs, rels, banned, rcache, dcache, progress=progress, require_sig=tuple(c["signature"]))
                    if cm is None and m != occ:
                        cm = place_one(scene, m, occs, rels, banned, rcache, dcache, progress=progress)     # siblings that cannot attach alike attach any valid way
                    if cm is None:
                        break
                    scene.place(m, occs[m]["part_id"], cm["T"])
                    remaining.remove(m)
                    steps.append({"occ": m, "part_id": occs[m]["part_id"], "pose": cm["T"].tolist(), "via": cm["via"], "shift_kind": cm["shift"], "frame_kind": cm["frame"],
                                  "contacts": cm["ev"]["contacts"], "coax": cm["ev"]["coax"], "signature": list(cm["signature"]), "notes": cm["notes"], "clock_free": cm["clock_free"],
                                  "assumption": None if not cm["assumed"] else f"axial position set by {cm['shift']} alignment: no seating face fixes it in the supplied data"})
                    placed_class_sigs.append((cls, cm["signature"]))
                    if progress:
                        progress(f"placed {m} ({occs[m]['name']}) via {cm['frame']} / {cm['shift']}")
                progress_made = True
                break                               # re-evaluate priorities (earlier-ordered classes may now have candidates)
        if not remaining:
            result = SolveResult({o: np.array(scene.T[o]) for o in scene.T}, steps, [], [s for s in steps if s.get("assumption")], attempt, log)
            break
        # dead end: ban the most recent placed class' signature (nogood) and restart
        log.append(f"attempt {attempt}: could not place {remaining}; banning {placed_class_sigs[-1] if placed_class_sigs else None}")
        if not placed_class_sigs:
            break
        # ban signatures of placed hardware classes in reverse placement order, one per restart
        pool = [s for s in reversed(placed_class_sigs) if s not in banned and any(occs[o].get('class') in (None, s[0]) or True for o in occs)]
        # prefer classes that are not the base-adjacent structure: those whose parts are smaller than the failing one
        if not pool:
            break
        banned.add(pool[0])
        result = SolveResult({o: np.array(scene.T[o]) for o in scene.T}, steps, remaining, [s for s in steps if s.get("assumption")], attempt, log)
    return result


def contact_area_pair(scene: Scene, a: str, b: str) -> float:
    tot = 0.0
    for pb in scene.planes(b):
        for pa in scene.planes(a):
            if np.dot(pb["n"], pa["n"]) < -1 + 1e-5 and abs(float(np.dot(pa["n"], pb["pt"] - pa["pt"]))) <= SEAT_TOL:
                tot += _overlap_area(pa, pb)
    return tot
