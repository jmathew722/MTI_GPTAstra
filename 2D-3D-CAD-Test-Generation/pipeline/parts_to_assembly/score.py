"""Separate evaluator (Architecture/17). Final stage only: it never runs inside a job.

    python -m pipeline.parts_to_assembly.score --output <Output dir> --evaluator <Evaluator_Only/Level_X dir> --level 3|4

Guards: the Output folder must carry ``QA/outputs_frozen.json`` (written by the lead after the last output is final). The evaluator hashes the Output folder and
REFUSES to run when any file is newer than that marker, or when the marker carries ``tree_sha256`` and it no longer matches. The reference is read only after that.
Nothing is invented: no reference STEP -> ``UNSCORED``; a native result file that is missing is ``unmeasured`` and earns 0 for the lines it feeds (and is listed).

Reference (evaluator dir, adapts at run time): any ``*.step|*.stp`` file = reference assembly (solids, placements applied by the reader); any ``*.json`` is loaded
defensively, its top-level keys are reported, and numeric ``expected`` entries whose ``id`` equals a native ``dimension_checks`` id are compared (level 4).

Native results read from ``<Output>/QA`` (all optional; missing = unmeasured):
  native_verification.json  {"full_definition": {"pass": bool, "fixed_components": [occ], "not_fully_constrained": [occ], "overdefined": [occ]},
                             "mates_planned": int, "mates_built": int, "mate_errors": [..], "dimension_checks": [{"id","expected","measured","tolerance","pass"}],
                             "poses_native": {occ: 4x4 mm in the design frame}   # read-back poses; absent -> plan poses are used and flagged
                             "reopen_ok": bool}
  component_status.csv      columns: occ (or id), part_id, fixed (true/false), status (fixed | fully constrained | under | over), mate_errors (int, optional)
  interference_report.json  {"count": int, "pairs": [{"a","b","volume_mm3","intended": bool}]}   (count = unintended pairs when "pairs" is absent)
  explode_report.json       {"native": bool, "verified": bool, "name": str, "steps": int}
  recording_report.json     {"requested": bool, "verified": bool, "mkv": rel, "mp4": rel}
Plan/inputs read: QA/mate_plan.json (base, occurrences, poses_design, assumptions), QA/inputs_manifest.json (files), artifacts.json, job.json (request.recording/exploded).

Pose rule: the reference is aligned to our frame at the BASE (the plan's base occurrence; best of all 24 proper axis rotations x same-class base candidates), solids are
matched by CLASS (volume + principal moments) with a minimum-cost assignment, so identical hardware is interchangeable. Residuals are centre-of-mass translation and the
principal-axis angle (skipped for axisymmetric / spherical bodies, which carry no clocking). Level 3: translation along the symmetry axis of an axisymmetric part that
the plan lists as an ASSUMPTION is excluded from the residual and reported separately (chosen assumption vs reference). Level 4: 0.10 mm / 0.5 deg, explicit per-axis checks.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Optional

import numpy as np

WEIGHTS = {"completeness": 10, "mates": 20, "pose": 20, "full_definition": 15, "interference": 10, "drawing_compliance": 10, "exploded": 5, "exports": 5, "recording": 5}
TOL = {3: {"mm": 2.0, "deg": 5.0}, 4: {"mm": 0.10, "deg": 0.5}}
TOUCH_MM = 0.05
EXCLUDE = {"QA/score.json", "QA/score_report.md", "QA/outputs_frozen.json"}
MARKER = "QA/outputs_frozen.json"


class Refused(RuntimeError):
    pass


# ------------------------------------------------------------------ freeze guard
def tree_hash(out: Path) -> tuple[str, dict[str, str]]:
    files = {}
    for p in sorted(Path(out).rglob("*")):
        if p.is_file():
            rel = p.relative_to(out).as_posix()
            if rel in EXCLUDE:
                continue
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for c in iter(lambda: f.read(1 << 20), b""):
                    h.update(c)
            files[rel] = h.hexdigest()
    agg = hashlib.sha256("\n".join(f"{k}:{v}" for k, v in files.items()).encode()).hexdigest()
    return agg, files


def check_frozen(out: Path) -> dict:
    out = Path(out); mk = out / MARKER
    if not mk.is_file():
        raise Refused(f"refusing to score: {MARKER} is missing (the outputs are not frozen)")
    t = mk.stat().st_mtime
    newer = [p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file() and p.relative_to(out).as_posix() not in EXCLUDE and p.stat().st_mtime > t + 1e-6]
    if newer:
        raise Refused(f"refusing to score: {len(newer)} file(s) are newer than the freeze marker, e.g. {newer[:5]}")
    agg, files = tree_hash(out)
    try:
        marker = json.loads(mk.read_text(encoding="utf-8"))
    except Exception:      # noqa: BLE001
        marker = {}
    want = marker.get("tree_sha256") if isinstance(marker, dict) else None
    if want and want != agg:
        raise Refused("refusing to score: the Output folder no longer matches the hash recorded in the freeze marker")
    return {"tree_sha256": agg, "files": len(files), "marker_tree_sha256": want, "marker_mtime": t}


# ------------------------------------------------------------------ small loaders
def _json(p: Path):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:      # noqa: BLE001
        return None


def _csv(p: Path) -> list[dict]:
    try:
        return list(csv.DictReader(open(p, encoding="utf-8-sig")))
    except Exception:      # noqa: BLE001
        return []


def _truthy(v) -> bool:
    return str(v).strip().lower() in ("1", "true", "yes", "y", "fixed")


def load_native(out: Path) -> dict:
    qa = Path(out) / "QA"
    n = {"verification": _json(qa / "native_verification.json"), "components": _csv(qa / "component_status.csv"), "interference": _json(qa / "interference_report.json"),
         "explode": _json(qa / "explode_report.json"), "recording": _json(qa / "recording_report.json"), "artifacts": (_json(Path(out) / "artifacts.json") or {}).get("artifacts", []),
         "job": _json(Path(out) / "job.json") or {}, "plan": _json(qa / "mate_plan.json") or {}, "inputs": _json(qa / "inputs_manifest.json") or {}}
    n["missing"] = [k for k in ("verification", "interference", "explode") if n[k] is None] + (["component_status"] if not n["components"] else [])
    return n


# ------------------------------------------------------------------ geometry
def _inertia(shape) -> tuple[float, np.ndarray, np.ndarray, np.ndarray]:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps(); BRepGProp.VolumeProperties_s(shape.wrapped, g)
    m = g.MatrixOfInertia(); A = np.array([[m.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)])
    w, v = np.linalg.eigh((A + A.T) / 2); c = g.CentreOfMass()
    return float(g.Mass()), np.array([c.X(), c.Y(), c.Z()]), w, v


class Body:
    def __init__(self, label: str, shape):
        self.label = label; self.shape = shape
        self.vol, self.com, self.w, self.axes = _inertia(shape)
        self.box = None

    def same_class(self, o: "Body") -> bool:
        if abs(self.vol - o.vol) > 0.01 * max(self.vol, o.vol) + 1e-6:
            return False
        return bool(np.all(np.abs(self.w - o.w) <= 0.02 * np.maximum(self.w, o.w) + 1e-6))

    def symmetry_axis(self) -> Optional[np.ndarray]:
        """Unit axis of an axisymmetric body (two equal principal moments), else None; None also for spheres / fully asymmetric bodies."""
        w = self.w; sc = max(w.max(), 1e-12); eq = lambda a, b: abs(a - b) <= 0.02 * sc
        pairs = [(0, 1), (1, 2), (0, 2)]
        e = [p for p in pairs if eq(w[p[0]], w[p[1]])]
        if len(e) == 1:
            return self.axes[:, ({0, 1, 2} - set(e[0])).pop()]
        return None

    def distinct_axes(self) -> list[np.ndarray]:
        w = self.w; sc = max(w.max(), 1e-12)
        if all(abs(w[i] - w[j]) > 0.02 * sc for i, j in ((0, 1), (1, 2), (0, 2))):
            return [self.axes[:, k] for k in range(3)]
        ax = self.symmetry_axis()
        return [ax] if ax is not None else []


def _rot24() -> list[np.ndarray]:
    out = []
    for perm in itertools.permutations(range(3)):
        for sg in itertools.product((1, -1), repeat=3):
            R = np.zeros((3, 3))
            for i, p in enumerate(perm):
                R[i, p] = sg[i]
            if abs(np.linalg.det(R) - 1) < 1e-9:
                out.append(R)
    return out


def _angle(a, b) -> float:
    return float(np.degrees(np.arccos(min(1.0, abs(float(np.dot(a, b)))))))


def load_reference_step(path: Path) -> list[Body]:
    import cadquery as cq
    solids = cq.importers.importStep(str(path)).val().Solids()
    return [Body(f"ref#{i + 1}", s) for i, s in enumerate(solids)]


def our_bodies(out: Path, native: dict) -> tuple[list[Body], dict]:
    from .exports import move_shape
    from .geometry import load_solid
    plan = native["plan"]; files = native["inputs"].get("files") or {}; occs = plan.get("occurrences") or {}
    nat_poses = ((native["verification"] or {}).get("poses_native")) or None
    poses = nat_poses or plan.get("poses_design") or {}
    cache, bodies = {}, []
    for o, m in occs.items():
        pid = occs[o]["part_id"]
        if pid not in cache:
            cache[pid] = load_solid(Path(files[pid]))[1][0]
        M = np.asarray(poses[o], float).reshape(4, 4)
        bodies.append(Body(o, move_shape(cache[pid], M)))
    return bodies, {"pose_source": "native read-back (poses_native)" if nat_poses else "plan poses_design (NOT a native read-back)"}


def align_and_match(ours: list[Body], ref: list[Body], base_label: str) -> dict:
    """Best (rotation, base candidate) by total assignment cost; returns the matching and the frame transform."""
    from scipy.optimize import linear_sum_assignment
    base = next((b for b in ours if b.label == base_label), None) or max(ours, key=lambda b: b.vol)
    cands = [j for j, r in enumerate(ref) if r.same_class(base)] or list(range(len(ref)))
    cls = np.array([[o.same_class(r) for r in ref] for o in ours])
    best = None
    for j in cands:
        for R in _rot24():
            P = np.array([R @ (r.com - ref[j].com) + base.com for r in ref])
            D = np.linalg.norm(np.array([o.com for o in ours])[:, None, :] - P[None, :, :], axis=2)
            cost = np.where(cls, D, 1e6)
            ri, ci = linear_sum_assignment(cost)
            tot = float(sum(cost[a, b] for a, b in zip(ri, ci) if cost[a, b] < 1e5)) + 1e4 * sum(1 for a, b in zip(ri, ci) if cost[a, b] >= 1e5)
            if best is None or tot < best["total"]:
                best = {"total": tot, "R": R, "ref_base": j, "pairs": [(int(a), int(b)) for a, b in zip(ri, ci) if cost[a, b] < 1e5]}
    best["base"] = base.label
    # Refine the rotation over ALL matched centroids (rigid Kabsch, proper rotations only): the 24 axis rotations cannot see a rotation about the axis shared by
    # centroid-on-axis parts (hubs, shafts), so a reference assembly turned about that axis would otherwise score as a pattern offset. Accepted only if the total cost drops.
    ours_c = np.array([o.com for o in ours]); rb = ref[best["ref_base"]]
    for _ in range(4):
        pairs = best["pairs"]
        if len(pairs) < 3:
            break
        A = np.array([ref[b].com - rb.com for a, b in pairs]); B = np.array([ours[a].com - base.com for a, b in pairs])
        U, _, Vt = np.linalg.svd(A.T @ B)
        d = np.sign(np.linalg.det(Vt.T @ U.T)) or 1.0
        Rn = Vt.T @ np.diag([1.0, 1.0, d]) @ U.T
        P = np.array([Rn @ (r.com - rb.com) + base.com for r in ref])
        D = np.linalg.norm(ours_c[:, None, :] - P[None, :, :], axis=2)
        cost = np.where(cls, D, 1e6)
        ri, ci = linear_sum_assignment(cost)
        tot = float(sum(cost[a, b] for a, b in zip(ri, ci) if cost[a, b] < 1e5)) + 1e4 * sum(1 for a, b in zip(ri, ci) if cost[a, b] >= 1e5)
        if tot < best["total"] - 1e-9:
            best.update(total=tot, R=Rn, pairs=[(int(a), int(b)) for a, b in zip(ri, ci) if cost[a, b] < 1e5])
        else:
            break
    return best


def contact_pairs(bodies: list[Body]) -> set[frozenset]:
    out = set()
    for i, a in enumerate(bodies):
        ba = a.shape.BoundingBox()
        for j in range(i + 1, len(bodies)):
            b = bodies[j]; bb = b.shape.BoundingBox(); e = TOUCH_MM
            if ba.xmin - e > bb.xmax or bb.xmin - e > ba.xmax or ba.ymin - e > bb.ymax or bb.ymin - e > ba.ymax or ba.zmin - e > bb.zmax or bb.zmin - e > ba.zmax:
                continue
            try:
                if a.shape.distance(b.shape) <= TOUCH_MM:
                    out.add(frozenset((i, j)))
            except Exception:      # noqa: BLE001
                pass
    return out


# ------------------------------------------------------------------ the scoring pieces
def score_pose(ours, ref, match, level, assumed_occs: set[str]) -> dict:
    tol = TOL[level]; R = match["R"]; rb = ref[match["ref_base"]]
    base = next(b for b in ours if b.label == match["base"])
    rows = []
    for a, b in match["pairs"]:
        o, r = ours[a], ref[b]
        p = R @ (r.com - rb.com) + base.com; d = o.com - p
        full = float(np.linalg.norm(d)); eff = full; excluded = None
        ax = o.symmetry_axis()
        if level == 3 and ax is not None and o.label in assumed_occs:
            eff = float(np.linalg.norm(d - np.dot(d, ax) * ax)); excluded = float(abs(np.dot(d, ax)))
        ang = None
        oa, ra = o.distinct_axes(), r.distinct_axes()
        if oa and len(oa) == len(ra):
            ang = max(_angle(x, R @ y) for x, y in zip(oa, ra))
        rows.append({"occ": o.label, "ref": r.label, "translation_mm": round(full, 4), "translation_scored_mm": round(eff, 4), "axial_assumption_excluded_mm": excluded, "axis_angle_deg": None if ang is None else round(ang, 3),
                     "per_axis_mm": [round(float(v), 4) for v in d], "is_base": o.label == match["base"]})
    pts = []
    for r in rows:
        f = max(0.0, 1 - max(0.0, r["translation_scored_mm"] - tol["mm"]) / (4 * tol["mm"]))
        if r["axis_angle_deg"] is not None:
            f = min(f, max(0.0, 1 - max(0.0, r["axis_angle_deg"] - tol["deg"]) / (4 * tol["deg"])))
        r["pass"] = r["translation_scored_mm"] <= tol["mm"] and (r["axis_angle_deg"] is None or r["axis_angle_deg"] <= tol["deg"]); pts.append(f)
    frac = sum(pts) / max(1, len(match["pairs"]))
    out = {"tolerance": tol, "instances_compared": len(rows), "pass_count": sum(r["pass"] for r in rows), "rows": rows, "fraction": round(frac, 4),
           "max_translation_mm": max((r["translation_mm"] for r in rows), default=None), "rotation_note": "principal-axis angle; axisymmetric bodies carry no clocking and are compared on their symmetry axis only"}
    if level == 4:
        checks = [{"occ": r["occ"], "axis": "XYZ"[i], "delta_mm": v, "pass": abs(v) <= tol["mm"]} for r in rows if not r["is_base"] for i, v in enumerate(r["per_axis_mm"])]
        out["explicit_dimension_checks"] = {"count": len(checks), "passed": sum(c["pass"] for c in checks), "checks": checks}
    return out


def score_all(out: Path, ev_dir: Path, level: int, frozen: dict) -> dict:
    out = Path(out); ev_dir = Path(ev_dir)
    native = load_native(out)
    res: dict[str, Any] = {"level": level, "evaluated": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "output_frozen": frozen, "weights": WEIGHTS, "hard_fails": [], "review": [], "unmeasured": list(native["missing"]), "categories": {}}
    names = sorted(p.name for p in ev_dir.iterdir()) if ev_dir.is_dir() else []
    steps = [p for p in ev_dir.glob("*") if p.suffix.lower() in (".step", ".stp")] if ev_dir.is_dir() else []
    ref_json = {}
    for p in (ev_dir.glob("*.json") if ev_dir.is_dir() else []):
        d = _json(p); ref_json[p.name] = {"keys": sorted(d)[:40] if isinstance(d, dict) else f"{type(d).__name__}", "loaded": d is not None}
    res["reference"] = {"dir_files": names, "step": [p.name for p in steps], "json": ref_json}
    if not steps:
        res.update({"status": "UNSCORED", "total": None, "reason": "no reference STEP assembly in the evaluator folder; no score is invented (internal QA only)"})
        return res
    ref = load_reference_step(steps[0]); ours, info = our_bodies(out, native); res["pose_source"] = info["pose_source"]
    plan = native["plan"]; base = plan.get("base")
    assumed = {o for o in (plan.get("occurrences") or {}) if any(o in str(a) or (plan["occurrences"][o].get("name") or "\0") in str(a) for a in (plan.get("assumptions") or []))}
    match = align_and_match(ours, ref, base)
    mapped = {a: b for a, b in match["pairs"]}
    cats = res["categories"]
    job_req = (native["job"].get("request") or {})

    # completeness
    nref, nour, nm = len(ref), len(ours), len(match["pairs"])
    present = 1.0
    if native["components"]:
        have = {re.sub(r"-\d+$", "", (r.get("occ") or r.get("occurrence") or r.get("id") or "").strip()) for r in native["components"]}
        present = len(have & {b.label for b in ours}) / max(1, nour)
    comp = (nm / max(nref, nour, 1)) * present
    cats["completeness"] = {"fraction": round(comp, 4), "reference_solids": nref, "our_instances": nour, "matched_by_class": nm, "native_components_present_fraction": round(present, 4)}
    if nm < nref:
        res["hard_fails"].append(f"missing parts: {nref - nm} reference solid(s) have no matching instance")
    if nm < nour:
        res["hard_fails"].append(f"{nour - nm} instance(s) match no reference solid (extra or wrong part)")

    # pose
    pose = score_pose(ours, ref, match, level, assumed); cats["pose"] = {"fraction": pose["fraction"], **pose}
    if level == 3 and assumed:
        cats["pose"]["assumption_vs_reference"] = [{k: r[k] for k in ("occ", "translation_mm", "axial_assumption_excluded_mm")} for r in pose["rows"] if r["occ"] in assumed]

    # mates: native build (half) + relationship agreement with the reference (half)
    v = native["verification"] or {}
    planned, built, errs = v.get("mates_planned"), v.get("mates_built"), v.get("mate_errors")
    if planned is None or built is None or errs is None:
        nat_part = 0.0; res["unmeasured"].append("mates: native_verification.mates_planned/mates_built/mate_errors")
    else:
        nat_part = (min(built, planned) / max(planned, 1)) * (1.0 if not errs else 0.0)
        if errs:
            res["hard_fails"].append(f"{len(errs)} mate error(s)")
    ca, cr = contact_pairs(ours), contact_pairs(ref)
    inv = {b: a for a, b in mapped.items()}
    cr_m = {frozenset(inv[i] for i in pr) for pr in cr if all(i in inv for i in pr)}
    tp = len(ca & cr_m); prec = tp / max(1, len(ca)); rec = tp / max(1, len(cr)); f1 = 0.0 if tp == 0 else 2 * prec * rec / (prec + rec)
    cats["mates"] = {"fraction": round(0.5 * nat_part + 0.5 * f1, 4), "native_part": round(nat_part, 4), "relationship_f1": round(f1, 4), "contacts_ours": len(ca), "contacts_reference": len(cr), "contacts_agreeing": tp,
                     "missing_vs_reference": sorted(sorted(ours[i].label for i in pr) for pr in cr_m - ca)[:20], "extra_vs_reference": sorted(sorted(ours[i].label for i in pr) for pr in ca - cr_m)[:20]}

    # full definition
    fd = (v.get("full_definition") or {}) if v else {}
    comps = native["components"]
    nonbase = [b.label for b in ours if b.label != base]
    def _occ(x):                                   # a native component name 'P001-1' is occurrence 'P001'
        return re.sub(r"-\d+$", "", str(x)) if x else x

    def _rid(r):
        return _occ(r.get("occ") or r.get("occurrence") or r.get("id"))

    def _st(r):
        return str(r.get("status") or r.get("constrained_status") or "").lower()
    fixed = {_occ(x) for x in (fd.get("fixed_components") or [])} | {_rid(r) for r in comps if _truthy(r.get("fixed"))}
    under = {_occ(x) for x in (fd.get("not_fully_constrained") or [])} | {_rid(r) for r in comps if _st(r).startswith("under")}
    over = {_occ(x) for x in (fd.get("overdefined") or [])} | {_rid(r) for r in comps if _st(r).startswith("over")}
    if not v and not comps:
        cats["full_definition"] = {"fraction": 0.0, "unmeasured": True}; res["unmeasured"].append("full_definition")
    else:
        bad_fixed = sorted(f for f in fixed if f and f != base)
        if bad_fixed:
            res["hard_fails"].append(f"non-base component(s) fixed: {bad_fixed}")
        if base not in fixed:
            res["hard_fails"].append(f"base {base} is not fixed")
        if under:
            res["hard_fails"].append(f"under-defined: {sorted(under)}")
        if over:
            res["hard_fails"].append(f"over-defined: {sorted(over)}")
        good = [o for o in nonbase if o not in under and o not in over and o not in bad_fixed]
        fr = len(good) / max(1, len(nonbase)) * (1.0 if base in fixed else 0.5) * (1.0 if (fd.get("pass", True)) else 0.0)
        cats["full_definition"] = {"fraction": round(fr, 4), "under": sorted(under), "over": sorted(over), "fixed": sorted(fixed)}

    # interference
    it = native["interference"]
    if it is None:
        cats["interference"] = {"fraction": 0.0, "unmeasured": True}; res["unmeasured"].append("interference")
    else:
        pairs = [p for p in (it.get("pairs") or []) if not p.get("intended")]
        cnt = len(pairs) if "pairs" in it else int(it.get("count") or 0)
        cats["interference"] = {"fraction": round(max(0.0, 1 - 0.25 * cnt), 4), "unintended_count": cnt, "pairs": pairs[:20]}
        if cnt:
            res["hard_fails"].append(f"{cnt} unintended interference(s)")

    # drawing compliance: native explicit dimension checks (+ evaluator geometry_qa matches at level 4)
    dc = list(v.get("dimension_checks") or []) if v else []
    qa_hits = []
    if level == 4:
        ids = {str(d.get("id")): d for d in dc}
        for name, d in [(n, _json(ev_dir / n)) for n in names if n.endswith(".json")]:
            items = d if isinstance(d, list) else [x for val in (d.values() if isinstance(d, dict) else []) if isinstance(val, list) for x in val]
            for it_ in items:
                if isinstance(it_, dict) and str(it_.get("id")) in ids and isinstance(it_.get("expected"), (int, float)):
                    m = ids[str(it_["id"])].get("measured"); t = float(it_.get("tolerance", TOL[4]["mm"]))
                    if isinstance(m, (int, float)):
                        qa_hits.append({"id": it_["id"], "expected": it_["expected"], "measured": m, "tolerance": t, "pass": abs(m - it_["expected"]) <= t})
    if not dc:
        cats["drawing_compliance"] = {"fraction": 0.0, "unmeasured": True}; res["unmeasured"].append("drawing_compliance: native_verification.dimension_checks")
    else:
        ok = sum(1 for d in dc if d.get("pass")); parts = [ok / len(dc)]
        if qa_hits:
            parts.append(sum(h["pass"] for h in qa_hits) / len(qa_hits))
        cats["drawing_compliance"] = {"fraction": round(sum(parts) / len(parts), 4), "native_checks": len(dc), "native_passed": ok, "evaluator_matches": qa_hits}

    # exploded
    xp = native["explode"]; want_ex = bool(job_req.get("exploded", True))
    if xp is None:
        cats["exploded"] = {"fraction": 0.0, "unmeasured": True}; res["unmeasured"].append("exploded")
        if want_ex:
            res["hard_fails"].append("native exploded view missing (no explode_report.json)")
    else:
        ok = bool(xp.get("native")) and bool(xp.get("verified", True)) and int(xp.get("steps") or 0) > 0
        cats["exploded"] = {"fraction": 1.0 if ok else 0.0, "report": {k: xp.get(k) for k in ("native", "verified", "name", "steps")}}
        if want_ex and not ok:
            res["hard_fails"].append("native exploded view missing or unverified")

    # exports
    arts = {a["id"]: a for a in native["artifacts"]}
    need = [("step", 1), ("stl_assembled", 1), ("transforms", 1), ("mesh", nour), ("native_assembly", 1), ("pack_and_go", 1)] + ([("stl_exploded", 1)] if want_ex else [])
    rows, got = [], 0.0
    for t, n in need:
        have = [a for a in arts.values() if a["type"] == t and a.get("verified") and (out / a["path"]).is_file()]
        okc = min(len(have), n) / n; got += okc; rows.append({"type": t, "required": n, "verified_present": len(have)})
    cats["exports"] = {"fraction": round(got / len(need), 4), "rows": rows}

    # recording
    rc = native["recording"]; asked = bool(job_req.get("recording") or (rc or {}).get("requested"))
    if not asked:
        cats["recording"] = {"fraction": None, "applicable": False, "note": "recording not requested: the 5 points are removed from the total"}
    elif not rc:
        cats["recording"] = {"fraction": 0.0, "unmeasured": True}; res["hard_fails"].append("recording requested but no recording_report.json"); res["unmeasured"].append("recording")
    else:
        files_ok = [bool(rc.get(k)) and (out / rc[k]).is_file() and (out / rc[k]).stat().st_size > 0 for k in ("mkv", "mp4")]
        ok = all(files_ok) and bool(rc.get("verified", True))
        cats["recording"] = {"fraction": 1.0 if ok else 0.0, "applicable": True, "files_ok": files_ok}
        if not ok:
            res["hard_fails"].append("requested recording missing or unverified")

    # totals
    earned = applicable = 0.0
    for k, w in WEIGHTS.items():
        c = cats.get(k, {}); f = c.get("fraction")
        c["points"] = None if f is None else round(w * f, 2); c["max"] = w if f is not None else 0
        if f is not None:
            earned += w * f; applicable += w
    res["total"] = round(100.0 * earned / applicable, 2) if applicable else None; res["points"] = round(earned, 2); res["points_applicable"] = applicable
    if plan.get("assumptions"):
        res["review"].append(f"{len(plan['assumptions'])} plan assumption(s) recorded (design-intent ambiguity is REVIEW_REQUIRED until accepted)")
    res["status"] = "FAIL" if res["hard_fails"] else ("REVIEW_REQUIRED" if res["review"] else "PASS")
    return res


def report_md(r: dict) -> str:
    L = [f"# Score report (level {r['level']})", "", f"Status: **{r['status']}**" + (f"   Total: **{r['total']}** / 100 ({r.get('points')} of {r.get('points_applicable')} applicable points)" if r.get("total") is not None else "")]
    if r["status"] == "UNSCORED":
        L += ["", r.get("reason", "")]
    L += ["", f"Output tree sha256: `{r['output_frozen']['tree_sha256']}` ({r['output_frozen']['files']} files)", ""]
    if r.get("hard_fails"):
        L += ["## Hard fails", ""] + [f"- {h}" for h in r["hard_fails"]] + [""]
    if r.get("review"):
        L += ["## Review required", ""] + [f"- {h}" for h in r["review"]] + [""]
    if r.get("categories"):
        L += ["## Categories", "", "| category | points | max | note |", "|---|---|---|---|"]
        for k in WEIGHTS:
            c = r["categories"].get(k, {})
            L.append(f"| {k} | {c.get('points')} | {c.get('max')} | {'unmeasured' if c.get('unmeasured') else ''} |")
        p = r["categories"].get("pose", {})
        if p.get("rows"):
            L += ["", f"## Pose (relative to the base datum; source: {r.get('pose_source')})", "", "| occ | translation mm | scored mm | axis deg | pass |", "|---|---|---|---|---|"]
            L += [f"| {x['occ']} | {x['translation_mm']} | {x['translation_scored_mm']} | {x['axis_angle_deg']} | {x['pass']} |" for x in p["rows"]]
        if p.get("assumption_vs_reference"):
            L += ["", "Chosen assumption vs reference (level 3, axial pose not scored):", ""] + [f"- {x['occ']}: full offset {x['translation_mm']} mm, axial part {x['axial_assumption_excluded_mm']} mm" for x in p["assumption_vs_reference"]]
    if r.get("unmeasured"):
        L += ["", "## Unmeasured (earned 0)", ""] + [f"- {u}" for u in r["unmeasured"]]
    L += ["", "Reference files: " + ", ".join(r.get("reference", {}).get("dir_files", [])), ""]
    return "\n".join(L)


def run(output: Path, evaluator: Path, level: int) -> dict:
    output = Path(output)
    frozen = check_frozen(output)
    r = score_all(output, Path(evaluator), level, frozen)
    (output / "QA").mkdir(exist_ok=True)
    (output / "QA" / "score.json").write_text(json.dumps(r, indent=2, default=str), encoding="utf-8")
    (output / "QA" / "score_report.md").write_text(report_md(r), encoding="utf-8")
    return r


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pipeline.parts_to_assembly.score", description="Final-stage evaluator (never run inside a job)")
    ap.add_argument("--output", required=True); ap.add_argument("--evaluator", required=True); ap.add_argument("--level", type=int, choices=(3, 4), required=True)
    a = ap.parse_args(argv)
    try:
        r = run(Path(a.output), Path(a.evaluator), a.level)
    except Refused as e:
        print(str(e), file=sys.stderr); return 2
    print(f"{r['status']} total={r.get('total')}")
    return 3 if r["status"] == "UNSCORED" else 0


if __name__ == "__main__":
    sys.exit(main())
