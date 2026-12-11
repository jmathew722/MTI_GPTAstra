"""Geometry-derived explode plan (design frame). Inputs: the assembled poses (QA/mate_plan.json) + the STEP solids of Input_Parts
(construction inputs, NOT the Reference folder) and the mate plan (contact / concentric axes). Output: QA/explode_plan.json.
Method: iterative disassembly. Round r removes every component that can translate to infinity along one axis direction without a
swept-path collision against the components still assembled. Direction preference comes from the mate DOF (concentric axis, else the
outward axis of the support planes). Distances are then laid out inner-to-outer so that explosion layers never collide, with a clearance
margin between envelopes that overlap in projection."""
from vise_common import *
import itertools, math
import cadquery as cq
CLEAR = 10.0; STEP = 1.5; VOLTOL = 1e-3

def main():
    plan = load(QA / "mate_plan.json"); order = plan["order"]; pose = plan["poses_design_mm"]
    inv = load(QA / "inventory.json")
    sh = {n: cq.importers.importStep(str(IN / f"{n}.step")).val().translate(cq.Vector(*pose[n])) for n in order}
    bb = {n: sh[n].BoundingBox() for n in order}
    def box(n, off=(0, 0, 0)):
        b = bb[n]; return (b.xmin + off[0], b.xmax + off[0], b.ymin + off[1], b.ymax + off[1], b.zmin + off[2], b.zmax + off[2])
    def overlap(a, b, tol=1e-6):
        return a[0] < b[1] - tol and b[0] < a[1] - tol and a[2] < b[3] - tol and b[2] < a[3] - tol and a[4] < b[5] - tol and b[4] < a[5] - tol
    def hit(sa, na, off, sb, nb, offb):
        if not overlap(box(na, off), box(nb, offb)): return False
        A = sa.translate(cq.Vector(*off)) if any(off) else sa; B = sb.translate(cq.Vector(*offb)) if any(offb) else sb
        try: return A.intersect(B).Volume() > VOLTOL
        except Exception: return True
    allb = [min(bb[n].xmin for n in order), max(bb[n].xmax for n in order), min(bb[n].ymin for n in order), max(bb[n].ymax for n in order), min(bb[n].zmin for n in order), max(bb[n].zmax for n in order)]
    span = max(allb[1] - allb[0], allb[3] - allb[2], allb[5] - allb[4]) + 80
    centre = [(allb[0] + allb[1]) / 2, (allb[2] + allb[3]) / 2, (allb[4] + allb[5]) / 2]
    DIRS = [(a, s) for a in range(3) for s in (1, -1)]
    def vec(a, s, t): v = [0.0, 0.0, 0.0]; v[a] = s * t; return tuple(v)
    state = {n: (0.0, 0.0, 0.0) for n in order}      # current offsets while simulating
    round_why = []

    def exit_distance(c, a, s, others, st):
        """None if the straight sweep of c along (a, s) hits any other component at any sample; otherwise the travel at which the
        envelope of c has passed every component whose projection overlaps it (projected-envelope travel)."""
        perp = [i for i in range(3) if i != a]; cb0 = box(c)
        ahead = []
        for o in others:
            ob = box(o, st[o])
            if all(cb0[2*i] <= ob[2*i+1] + 1e-6 and ob[2*i] <= cb0[2*i+1] + 1e-6 for i in perp):
                ahead.append(ob)
        env = 0.0
        for ob in ahead:
            reach = (ob[2*a+1] - cb0[2*a]) if s > 0 else (cb0[2*a+1] - ob[2*a])
            env = max(env, reach)
        T = max(env, 0.0) + 1.0
        t = 0.0
        while t < T:
            t = min(T, t + STEP)
            off = vec(a, s, t)
            for o in others:
                if overlap(box(c, off), box(o, st[o])) and hit(sh[c], c, off, sh[o], o, st[o]): return None
        return max(env, 0.0)
    # ---- mate-derived preferred axes: the concentric mate axis (the remaining translation DOF of a concentric + planar pair)
    mates = plan["mates"]
    def axis_of(n):
        for m in mates[n]:
            if m["type"] == "concentric":
                for f in inv["parts"][n]["faces"]:
                    if f["kind"] == "cyl" and fsig(f) == m["p"]:
                        ax = f.get("axis") or f.get("axis_dir")
                        if ax: return max(range(3), key=lambda i: abs(ax[i]))
        return None
    def plane_axis_of(n):
        for m in mates[n]:
            if m["type"] == "coincident":
                p = m["p"]
                if p[0] == "plane": return max(range(3), key=lambda i: abs(p[1 + i]))
        return None
    ax_pref = {n: (axis_of(n) if axis_of(n) is not None else plane_axis_of(n)) for n in order[1:]}
    depends = {n: sorted({m["q_part"] for m in mates[n]} - {order[0]}) for n in order[1:]}
    dependents = {n: sorted(o for o in order[1:] if n in depends[o]) for n in order[1:]}
    remaining = list(order); removed = []; rounds = []
    while len(remaining) > 1:
        free = []
        leaf = [c for c in remaining[1:] if not any(d in remaining for d in dependents[c])]
        for pool, why in ((leaf, "leaf: every component located by it is already removed"), (remaining[1:], "fallback: dependency order blocked, geometry decides")):
            for c in pool:
                others = [o for o in remaining if o != c]
                cands = []
                for (a, s) in DIRS:
                    d = exit_distance(c, a, s, others, state)
                    if d is not None: cands.append((a, s, d))
                if not cands: continue
                def cost(x):
                    a, s, d = x
                    outward = (bb[c].center.toTuple()[a] - centre[a]) * s >= 0
                    return (0 if ax_pref[c] == a else 1, d, 0 if outward else 1)
                free.append((c,) + min(cands, key=cost) + (why,))
            if free: break
        if not free: raise RuntimeError("no component is removable: " + ",".join(remaining))
        rounds.append([f[:4] for f in free]); round_why.append({f[0]: f[4] for f in free})
        for f in free: remaining.remove(f[0]); removed.append(f[0])
    # sweeps were measured against the components that remained at that moment, in the ORIGINAL positions (state all zero)
    # ---- layered distances, innermost (last removed) first
    dist = {}; dirs = {}
    for r in reversed(range(len(rounds))):
        for (c, a, s, d0) in rounds[r]:
            t = d0 + CLEAR
            inner = [o for rr in range(r + 1, len(rounds)) for (o, *_x) in rounds[rr]]
            while True:
                off = vec(a, s, t); ok = True
                for o in inner:
                    ob = box(o, vec(dirs[o][0], dirs[o][1], dist[o]))
                    cb = box(c, off)
                    # envelope clearance when projections overlap in the plane perpendicular to the explode axis
                    perp = [i for i in range(3) if i != a]
                    if all(cb[2*i] < ob[2*i+1] and ob[2*i] < cb[2*i+1] for i in perp):
                        ahead_of = (bb[c].center.toTuple()[a] - bb[o].center.toTuple()[a]) * s > 0      # c started on the leading side of o
                        gap = (cb[2*a] - ob[2*a+1]) if s > 0 else (ob[2*a] - cb[2*a+1])
                        if ahead_of and gap < CLEAR - 1e-9: ok = False; break
                        if not ahead_of and hit(sh[c], c, off, sh[o], o, vec(dirs[o][0], dirs[o][1], dist[o])): ok = False; break
                    elif hit(sh[c], c, off, sh[o], o, vec(dirs[o][0], dirs[o][1], dist[o])): ok = False; break
                if ok: break
                t += 1.0
            dist[c] = round(t, 1); dirs[c] = (a, s)
    # ---- steps: group per (round, axis, sign)
    steps = []
    for r, free in enumerate(rounds):
        g = {}
        for (c, a, s, d0) in free: g.setdefault((a, s), []).append(c)
        for (a, s), comps in sorted(g.items()):
            ds = sorted({dist[c] for c in comps})
            for dd in ds:
                members = [c for c in comps if dist[c] == dd]
                steps.append({"round": r, "axis": "XYZ"[a], "axis_index_design": a, "sign": s, "distance_mm": dd, "components": members})
    # ---- validation (sequential simulation: each step's sweep against the current state, final state pairwise)
    st = {n: (0.0, 0.0, 0.0) for n in order}; viol = []
    for i, stp in enumerate(steps):
        a, s, dd = stp["axis_index_design"], stp["sign"], stp["distance_mm"]
        for c in stp["components"]:
            t = 0.0
            while t < dd:
                t = min(dd, t + STEP); off = vec(a, s, t)
                for o in order:
                    if o == c or o in stp["components"]: continue
                    if overlap(box(c, off), box(o, st[o])) and hit(sh[c], c, off, sh[o], o, st[o]): viol.append({"step": i, "part": c, "hits": o, "at_mm": t})
        for c in stp["components"]: st[c] = vec(a, s, dd)
    end_pairs = [(p, q) for p, q in itertools.combinations(order, 2) if overlap(box(p, st[p]), box(q, st[q])) and hit(sh[p], p, st[p], sh[q], q, st[q])]
    minpair = min(((max(box(p, st[p])[2*i] - box(q, st[q])[2*i+1], box(q, st[q])[2*i] - box(p, st[p])[2*i+1]), p, q) for p, q in itertools.combinations(order, 2) for i in range(3)), default=None)
    out = {"clearance_mm": CLEAR, "sweep_step_mm": STEP, "design_to_world": M_DW().tolist(), "base_stationary": order[0],
           "preferred_axis_from_mates": {k: (None if v is None else "XYZ"[v]) for k, v in ax_pref.items()},
           "rounds": [[{"part": c, "axis": "XYZ"[a], "sign": s, "free_exit_mm": round(d0, 2), "why": round_why[i][c]} for (c, a, s, d0) in fr] for i, fr in enumerate(rounds)],
           "depends_on": depends,
           "steps": steps, "final_offsets_design_mm": {k: list(v) for k, v in st.items()}, "components_exploded": sorted(dist),
           "all_components_covered": sorted(dist) == sorted(order[1:]), "swept_path_collisions": viol, "endpoint_intersections": end_pairs}
    dump(QA / "explode_plan.json", out)
    print(json.dumps({"steps": [(s_["round"], s_["axis"], s_["sign"], s_["distance_mm"], s_["components"]) for s_ in steps], "viol": viol, "end": end_pairs, "covered": out["all_components_covered"]}, indent=1))
if __name__ == "__main__": main()
