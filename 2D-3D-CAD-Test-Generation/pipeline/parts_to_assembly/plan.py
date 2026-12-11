"""Stages 5-6 (second half): datum frame fit, drawing compliance, and compilation of solved poses into a minimal, non-redundant native mate plan.

Frame: the solver works in the base part's own file frame (arbitrary). The design frame is chosen from the base's geometry (stack axis = normal of its largest planar face,
X = its longest in-plane dimension) and the sign choices are fitted to the drawing's coordinate / direction evidence - never to a reference model.
Mates: candidate relations are DETECTED in the solved pose (coaxial cylinders, opposed coincident planes, flush planes) and kept only if they add rank to the
constraint Jacobian (SE(3) twist), so no redundant constraint is ever sent to SolidWorks. What remains is closed by 'lock rotation' on the concentric mate only when the
residual freedom is exactly rotation about that axis; anything else is reported underdefined."""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from . import solver as S
from .mathutil import T_from, apply_dir, apply_pt, inv, unit


# ------------------------------------------------------------------ design frame
def canonical_axes(geo: S.Geo) -> tuple[np.ndarray, np.ndarray]:
    """(Z, X) unit vectors in the base's file frame."""
    planes = sorted(geo.planes, key=lambda p: -p["area"])
    if planes:
        z = planes[0]["n"]
    else:
        z = max(geo.cyls, key=lambda c: c["t1"] - c["t0"])["axis"]
    side = [p for p in geo.planes if abs(float(np.dot(p["n"], z))) < 1e-4]
    if side:
        # longest in-plane dimension = largest |offset| of a side plane pair
        ctr = np.array(geo.desc["centre_mm"])
        best = max(side, key=lambda p: abs(float(np.dot(p["n"], p["pt"] - ctr))))
        x = unit(best["n"] - np.dot(best["n"], z) * z)
    else:
        off = [c for c in geo.cyls if abs(float(np.linalg.norm(np.cross(c["axis"], z)))) < 1e-4 and np.linalg.norm(c["pt"] - np.dot(c["pt"], z) * z) > 0.05]
        if off:
            o = min(off, key=lambda c: (round(c["r"], 3), tuple(np.round(c["pt"], 2))))
            v = o["pt"] - np.dot(o["pt"], z) * z
            x = unit(v)
        else:
            t = np.array([1.0, 0, 0]) if abs(z[0]) < 0.9 else np.array([0, 1.0, 0])
            x = unit(np.cross(z, t))
    return unit(z), unit(x)


def frame_candidates(geo: S.Geo) -> list[np.ndarray]:
    """4 proper rotations design<-base-file (rows are the design axes in the base file frame)."""
    z, x = canonical_axes(geo)
    out = []
    for sz in (1, -1):
        for sx in (1, -1):
            Z, X = sz * z, sx * x
            Y = np.cross(Z, X)
            out.append(np.stack([X, Y, Z]))
    return out


def design_poses(poses: dict[str, np.ndarray], R: np.ndarray, centre: np.ndarray) -> dict[str, np.ndarray]:
    F = T_from(R, -R @ centre)
    return {o: F @ T for o, T in poses.items()}


def bbox_design(geos, occs, Tdes) -> dict[str, np.ndarray]:
    out = {}
    for o, T in Tdes.items():
        bb = S.moved(geos[occs[o]["part_id"]].shape, T).BoundingBox()
        out[o] = np.array([bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax])
    return out


def _val(box, axis, face):
    i = "XYZ".index(axis)
    return {"bottom": box[i], "top": box[3 + i], "center": (box[i] + box[3 + i]) / 2}[face]


def coordinate_residuals(records, occs, boxes) -> list[dict]:
    out = []
    for r in records:
        if r["kind"] != "coordinate":
            continue
        targets = S.resolve(r["subject"], occs)
        for o in sorted(targets):
            if o not in boxes:
                continue
            got = _val(boxes[o], r["axis"], r["face"])
            out.append({"record": r["id"], "occ": o, "axis": r["axis"], "face": r["face"], "drawing": r["value"], "model": round(float(got), 4), "residual": round(float(got - r["value"]), 4)})
    return out


def direction_checks(steps_by_occ, occs, records, Tdes, boxes, relations_text) -> list[dict]:
    """Qualifier ordering from component names (upper above lower, top above bottom) and 'seats below/above X' from contact normals."""
    out = []
    quals = {"upper": 1, "top": 1, "lower": -1, "bottom": -1}
    parts = [(o, m["name"].lower()) for o, m in occs.items() if not any(w in m["name"].lower() for w in ("bolt", "nut", "washer", "screw"))]
    for o1, n1 in parts:
        for o2, n2 in parts:
            if o1 >= o2:
                continue
            q1 = next((v for k, v in quals.items() if k in n1.split()), 0); q2 = next((v for k, v in quals.items() if k in n2.split()), 0)
            if q1 and q2 and q1 != q2:
                hi, lo = (o1, o2) if q1 > q2 else (o2, o1)
                zc = lambda o: (boxes[o][2] + boxes[o][5]) / 2
                out.append({"kind": "component-name order", "text": f"{occs[hi]['name']} above {occs[lo]['name']}", "ok": bool(zc(hi) > zc(lo)), "weight": 1})
    for r in records:
        if r["kind"] == "contact" and r.get("relation") in ("below", "above"):
            for o in S.resolve(r["subject"], occs):
                st = steps_by_occ.get(o)
                if not st or not st.get("contacts"):
                    continue
                c0 = st["contacts"][0]
                pl = next(p for p in S_geo_planes(occs, o) if p["id"] == c0["b_face"])
                n_des = unit(apply_dir(Tdes[o], pl["n"]))
                ok = bool(n_des[2] > 0.5) if r["relation"] == "below" else bool(n_des[2] < -0.5)
                out.append({"kind": "seat direction", "text": f"{occs[o]['name']} seats {r['relation']} its mating part", "ok": ok, "weight": 1})
    return out


_GEOS: dict = {}


def S_geo_planes(occs, o):
    return _GEOS[occs[o]["part_id"]].planes


def fit_frame(geos: dict[str, S.Geo], occs: dict[str, dict], poses: dict[str, np.ndarray], steps: list[dict], records: list[dict], base: str) -> dict:
    _GEOS.clear(); _GEOS.update(geos)
    bgeo = geos[occs[base]["part_id"]]
    centre = np.array(bgeo.desc["centre_mm"])
    steps_by_occ = {s["occ"]: s for s in steps}
    best = None
    rows = []
    for k, R in enumerate(frame_candidates(bgeo)):
        Tdes = design_poses(poses, R, centre)
        boxes = bbox_design(geos, occs, Tdes)
        # datum rule: base centre at X/Y origin; Z from a drawing statement about the base, else the base mid-height
        dz = 0.0
        shift = np.zeros(3)
        bb = boxes[base]
        shift[0], shift[1] = -(bb[0] + bb[3]) / 2, -(bb[1] + bb[4]) / 2
        base_recs = [r for r in records if r["kind"] == "coordinate" and r["axis"] == "Z" and base in S.resolve(r["subject"], occs)]
        if base_recs:
            r = base_recs[0]
            shift[2] = r["value"] - _val(bb, "Z", r["face"])
        else:
            shift[2] = -(bb[2] + bb[5]) / 2
        Fs = T_from(np.eye(3), shift)
        Tdes = {o: Fs @ T for o, T in Tdes.items()}
        boxes = {o: b + np.concatenate([shift, shift]) for o, b in boxes.items()}
        res = coordinate_residuals(records, occs, boxes)
        d = direction_checks(steps_by_occ, occs, records, Tdes, boxes, None)
        coord_ok = sum(1 for r in res if abs(r["residual"]) <= 0.05)
        dir_ok = sum(1 for x in d if x["ok"])
        score = (coord_ok, dir_ok, -sum(abs(r["residual"]) for r in res), -k)
        rows.append({"candidate": k, "coordinate_ok": coord_ok, "coordinate_total": len(res), "direction_ok": dir_ok, "direction_total": len(d)})
        if best is None or score > best[0]:
            best = (score, R, Fs, Tdes, boxes, res, d, k)
    _, R, Fs, Tdes, boxes, res, d, k = best
    F = Fs @ T_from(R, -R @ centre)
    return {"F": F, "poses_design": Tdes, "boxes": boxes, "coordinate_residuals": res, "direction_checks": d, "candidates": rows, "chosen": k}


# ------------------------------------------------------------------ mate compilation
def _skew(v):
    return np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])


def _twist(T, xi, eps):
    """Pose after an infinitesimal motion xi=(w, v) of the moving part about ITS OWN origin (keeps lever arms small, so STEP-level noise stays far below the rank tolerance)."""
    w, v = xi[:3] * eps, xi[3:] * eps
    p0 = T[:3, 3]
    Rw = np.eye(3) + _skew(w)
    dT = np.eye(4); dT[:3, :3] = Rw; dT[:3, 3] = p0 - Rw @ p0 + v
    return dT @ T


def _res_conc(a_axis, a_pt, b_axis, b_pt):
    return np.concatenate([np.cross(a_axis, b_axis), np.cross(a_axis, b_pt - a_pt)])


def _res_plane(a_n, a_pt, b_n, b_pt, align):
    # anti: opposed normals touching; aligned: same normals coplanar. Normals deviation + signed offset.
    nb = b_n if align == "aligned" else -b_n
    return np.concatenate([np.cross(a_n, nb), [float(np.dot(a_n, b_pt - a_pt))]])


def _jac(fun, T_b, geo_b_feat) -> np.ndarray:
    J = np.zeros((len(fun(T_b)), 6))
    eps = 1e-6
    for i in range(6):
        xi = np.zeros(6); xi[i] = 1.0
        J[:, i] = (fun(_twist(T_b, xi, eps)) - fun(_twist(T_b, xi, -eps))) / (2 * eps)
    return J


def _rank(J: np.ndarray, tol=1e-4) -> int:
    if J.size == 0:
        return 0
    s = np.linalg.svd(J, compute_uv=False)
    return int((s > tol * max(1.0, s.max())).sum())


def detect_relations(scene: S.Scene, occ: str, before: list[str]) -> list[dict]:
    out = []
    wcB = scene.cyls(occ); wpB = scene.planes(occ)
    for o in before:
        for cb in wcB:
            for ca in scene.cyls(o):
                if S.parallel(ca["axis"], cb["axis"]) and S.axis_dist(ca, cb) <= S.COAX_TOL and S.compat(ca, cb):
                    ia, ib = S._interval(ca, ca["axis"], ca["pt"]), S._interval(cb, ca["axis"], ca["pt"])
                    ov = min(ia[1], ib[1]) - max(ia[0], ib[0])
                    if ov > 1e-6 or (ov > -0.05 and S.compat(ca, cb) == "align"):
                        out.append({"type": "concentric", "a": o, "a_cyl": ca["key"], "b_cyl": cb["key"], "overlap_mm": ov, "ca": ca, "cb": cb})
        for pb in wpB:
            for pa in scene.planes(o):
                dn = float(np.dot(pb["n"], pa["n"]))
                off = abs(float(np.dot(pa["n"], pb["pt"] - pa["pt"])))
                if off > S.SEAT_TOL or abs(dn) < 1 - 1e-5:
                    continue
                ov = S._overlap_area(pa, pb)
                if dn < 0 and ov >= S.MIN_CONTACT_MM2:
                    out.append({"type": "coincident", "align": "anti", "a": o, "a_face": pa["id"], "b_face": pb["id"], "area_mm2": ov, "pa": pa, "pb": pb})
                elif dn > 0 and min(pa["area"], pb["area"]) >= 100:
                    out.append({"type": "coincident", "align": "aligned", "a": o, "a_face": pa["id"], "b_face": pb["id"], "area_mm2": min(pa["area"], pb["area"]), "pa": pa, "pb": pb})
    return out


def compile_mates(scene: S.Scene, order: list[str], base: str, occs: dict[str, dict]) -> tuple[list[dict], list[dict], list[str]]:
    """Insertion order = placement order, except that a part which the relations to the already inserted parts do not fully define waits for the parts it depends on
    (a nut waits for its bolt). Returns (mates, per-occurrence summary, build order)."""
    remaining = [o for o in order if o != base]
    placed = [base]
    built: list[str] = []
    mates_all: list[dict] = []
    summary_all: list[dict] = []
    while remaining:
        pick = None
        for o in remaining:
            m, sm = _compile_one(scene, o, placed, occs)
            if sm["status"] == "fully_defined":
                pick = (o, m, sm)
                break
        if pick is None:
            o = remaining[0]
            m, sm = _compile_one(scene, o, placed, occs)
            pick = (o, m, sm)
        o, m, sm = pick
        mates_all += m; summary_all.append(sm); placed.append(o); built.append(o); remaining.remove(o)
    return mates_all, summary_all, [base] + built


def _compile_one(scene: S.Scene, occ: str, placed: list[str], occs: dict[str, dict]) -> tuple[list[dict], dict]:
    mates: list[dict] = []
    if True:
        cands = detect_relations(scene, occ, placed)
        cands.sort(key=lambda c: (0 if c["type"] == "concentric" else 1 if (c["type"] == "coincident" and c["align"] == "anti") else 2,
                                  -(c.get("overlap_mm", 0) + c.get("area_mm2", 0) / 1000.0), c.get("a", ""), c.get("b_face", c.get("b_cyl", ""))))
        T = scene.T[occ]
        J = np.zeros((0, 6))
        chosen = []
        axes_used: list[np.ndarray] = []
        for c in cands:
            if _rank(J) >= 6:
                break
            if c["type"] == "concentric":
                if any(S.parallel(c["ca"]["axis"], ax) for ax in axes_used):
                    continue                       # a second concentric on a parallel axis is redundant in SolidWorks (over-defined)
                b_loc_axis, b_loc_pt = np.linalg.inv(T[:3, :3]) @ c["cb"]["axis"], np.linalg.inv(T[:3, :3]) @ (c["cb"]["pt"] - T[:3, 3])
                fun = lambda Tt, c=c, bl=(b_loc_axis, b_loc_pt): _res_conc(c["ca"]["axis"], c["ca"]["pt"], apply_dir(Tt, bl[0]), apply_pt(Tt, bl[1]))
            else:
                bn = np.linalg.inv(T[:3, :3]) @ c["pb"]["n"]; bp = np.linalg.inv(T[:3, :3]) @ (c["pb"]["pt"] - T[:3, 3])
                fun = lambda Tt, c=c, bl=(bn, bp): _res_plane(c["pa"]["n"], c["pa"]["pt"], apply_dir(Tt, bl[0]), apply_pt(Tt, bl[1]), c["align"])
            Jc = _jac(fun, T, None)
            if _rank(np.vstack([J, Jc])) > _rank(J):
                J = np.vstack([J, Jc]); chosen.append(c)
                if c["type"] == "concentric":
                    axes_used.append(c["ca"]["axis"])
        rk = _rank(J)
        lock = False
        status = "fully_defined"
        remaining = 6 - rk
        if remaining:
            conc = [c for c in chosen if c["type"] == "concentric"]
            ok = False
            if remaining == 1 and conc:
                u, sv, vt = np.linalg.svd(J)
                nv = vt[-1]
                a, p = conc[0]["ca"]["axis"], conc[0]["ca"]["pt"]
                exp = np.concatenate([a, -np.cross(a, p - T[:3, 3])])
                exp = exp / np.linalg.norm(exp)
                # null vector is in (w, v) units; compare after scaling the v part to the same conditioning as the expected twist
                if abs(float(np.dot(nv, exp))) > 0.999:
                    ok = True
            if ok:
                lock = True; remaining = 0
            else:
                status = "underdefined"
        for k, c in enumerate(chosen):
            m = {"occ": occ, "type": c["type"], "with": c["a"], "b_face": c.get("b_face") or c.get("b_cyl"), "a_face": c.get("a_face") or c.get("a_cyl"),
                 "align": c.get("align"), "lock_rotation": bool(lock and c is [x for x in chosen if x["type"] == "concentric"][0]) if c["type"] == "concentric" else False,
                 "intent": ("coaxial alignment" if c["type"] == "concentric" else "seat (opposed faces coincident)" if c["align"] == "anti" else "flush faces coplanar (orientation)"),
                 "overlap_mm": c.get("overlap_mm"), "area_mm2": c.get("area_mm2")}
            m["dof_after_independent_model"] = max(0, 6 - _rank(np.vstack([_jac_for(scene, occ, x) for x in chosen[:k + 1]])) - (1 if lock and k == len(chosen) - 1 else 0)) if chosen else 6
            mates.append(m)
        sm = {"occ": occ, "name": occs[occ]["name"], "mates": len(chosen), "rank": rk, "lock_rotation": lock, "status": status, "remaining_dof": remaining}
    return mates, sm


def _jac_for(scene, occ, c):
    T = scene.T[occ]
    if c["type"] == "concentric":
        bl = (np.linalg.inv(T[:3, :3]) @ c["cb"]["axis"], np.linalg.inv(T[:3, :3]) @ (c["cb"]["pt"] - T[:3, 3]))
        fun = lambda Tt: _res_conc(c["ca"]["axis"], c["ca"]["pt"], apply_dir(Tt, bl[0]), apply_pt(Tt, bl[1]))
    else:
        bl = (np.linalg.inv(T[:3, :3]) @ c["pb"]["n"], np.linalg.inv(T[:3, :3]) @ (c["pb"]["pt"] - T[:3, 3]))
        fun = lambda Tt: _res_plane(c["pa"]["n"], c["pa"]["pt"], apply_dir(Tt, bl[0]), apply_pt(Tt, bl[1]), c["align"])
    return _jac(fun, T, None)
