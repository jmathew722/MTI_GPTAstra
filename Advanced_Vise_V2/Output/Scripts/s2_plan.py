"""Stage 2: the mate plan, derived from the geometry inventory ONLY (Reference/ is not opened here).
Every number below is computed from inventory faces; each formula is recorded next to its result. The plan is validated with exact B-rep
interference tests of the STEP solids at the planned poses before anything is inserted into SolidWorks."""
from vise_common import *
import math


def main():
    import cadquery as cq
    inv = load(QA / "inventory.json")["parts"]
    P = {n: inv[n] for n in sorted(inv)}

    def faces(part, kind, **kw):
        out = []
        for f in P[part]["faces"]:
            if f["kind"] != kind:
                continue
            ok = True
            if kind == "plane" and "out" in kw:
                ok &= all(abs(a - b) < 1e-6 for a, b in zip(f["outward"], kw["out"]))
            if kind == "cyl":
                if "r" in kw:
                    ok &= abs(f["radius_mm"] - kw["r"]) < 1e-6
                if "bore" in kw:
                    ok &= bool(f["bore"]) == kw["bore"]
                if "axis" in kw:
                    ok &= abs(abs(np.dot(f["axis"], kw["axis"])) - 1) < 1e-6
            if "area" in kw:
                ok &= abs(f["area_mm2"] - kw["area"]) < 0.06
            if "near" in kw:                                   # box centre near a point (x or None entries are ignored)
                b = f["box_mm"]
                cx = [(b[0] + b[3]) / 2, (b[1] + b[4]) / 2, (b[2] + b[5]) / 2]
                ok &= all(v is None or abs(c - v) < 0.5 for c, v in zip(cx, kw["near"]))
            if ok:
                out.append(f)
        return out

    def one(part, kind, **kw):
        r = faces(part, kind, **kw)
        if len(r) != 1:
            raise RuntimeError(f"{part}: expected exactly one {kind} {kw}, found {len(r)}")
        return r[0]

    def off(f):                    # plane offset along its outward normal, in the part frame
        return float(np.dot(f["point_mm"], f["outward"]))

    X, Y, Z = (1, 0, 0), (0, 1, 0), (0, 0, 1)
    nX, nY, nZ = (-1, 0, 0), (0, -1, 0), (0, 0, -1)
    bb = {n: P[n]["bbox_mm"] for n in P}
    ext = lambda n, k: bb[n][3 + k] - bb[n][k]
    mid = lambda n, k: (bb[n][3 + k] + bb[n][k]) / 2
    D: dict = {"formulas": {}}

    # ---- datum values taken from the base
    base_top = one("01_Base", "plane", out=Z)
    z_top = off(base_top)
    base_end = one("01_Base", "plane", out=X)
    x_end = off(base_end)
    base_side = one("01_Base", "plane", out=Y)
    y_side = off(base_side)
    D["base"] = {"top_z": z_top, "end_x": x_end, "side_y": y_side}

    # ---- supports: rods flush with both outer faces, symmetric about the base centre
    rod_half = ext("04_Guide_rod", 0) / 2
    sup_half_t = ext("02_End_support", 0) / 2
    xs = rod_half - sup_half_t
    D["formulas"]["support_centre_x"] = f"rod half length {rod_half} - support half thickness {sup_half_t} = {xs} (rod ends flush with the support outer faces)"
    sup_z = z_top + ext("02_End_support", 2) / 2
    D["formulas"]["support_centre_z"] = f"base top {z_top} + support half height {ext('02_End_support', 2) / 2} = {sup_z} (support bottom seated on the base top)"
    d_end = x_end - rod_half
    d_side = y_side - ext("02_End_support", 1) / 2
    D["formulas"]["support_to_base_end_mm"] = f"base end {x_end} - support outer face {rod_half} = {d_end}"
    D["formulas"]["support_to_base_side_mm"] = f"base side {y_side} - support half width {ext('02_End_support', 1) / 2} = {d_side} (symmetric about the base centre line)"
    # ---- rods
    bore6 = faces("02_End_support", "cyl", r=6.0, bore=True, axis=X)
    rod_y = sorted(mid_y for mid_y in [(f["box_mm"][1] + f["box_mm"][4]) / 2 for f in bore6])
    D["formulas"]["rod_y"] = f"centres of the two support bores (r=6): {rod_y}"
    rod_z = sup_z + (mid("02_End_support", 2) - mid("02_End_support", 2))     # bore centres lie on the support's mid height
    # ---- screw
    sbore = one("02_End_support", "cyl", r=7.0, bore=True, axis=X)
    screw_half = ext("10_Lead_screw_simplified", 0) / 2
    protrude = screw_half - rod_half
    D["formulas"]["screw_protrusion_mm"] = f"screw half length {screw_half} - support outer face {rod_half} = {protrude} (symmetric)"
    # ---- collars
    col_t = ext("11_Thrust_collar", 0)
    xc = rod_half + col_t / 2
    D["formulas"]["collar_centre_x"] = f"support outer face {rod_half} + half collar thickness {col_t / 2} = {xc}"
    # ---- jaws (centres 36 mm each side of the base centre: CLAUDE.md design number)
    jx = 36.0
    jaw_cz = z_top - bb["06_Sliding_jaw"][2]
    jaw_top = jaw_cz + bb["06_Sliding_jaw"][5]
    jaw_gap_to_support = (xs - sup_half_t) - (jx + ext("06_Sliding_jaw", 0) / 2)
    d_jaw_side = y_side - ext("06_Sliding_jaw", 1) / 2
    D["formulas"]["jaw_centre_z"] = f"base top {z_top} - jaw bottom {bb['06_Sliding_jaw'][2]} = {jaw_cz}"
    D["formulas"]["jaw_to_support_gap_mm"] = f"support inner face {xs - sup_half_t} - jaw outer face {jx + ext('06_Sliding_jaw', 0) / 2} = {jaw_gap_to_support}"
    D["formulas"]["jaw_to_base_side_mm"] = f"base side {y_side} - jaw half width {ext('06_Sliding_jaw', 1) / 2} = {d_jaw_side}"
    jbore = faces("06_Sliding_jaw", "cyl", r=6.0, bore=True, axis=X)
    jaw_bore_z = jaw_cz + (jbore[0]["box_mm"][2] + jbore[0]["box_mm"][5]) / 2
    D["formulas"]["jaw_bore_axis_z_vs_rod_axis_z"] = f"jaw bore axis {jaw_bore_z:.4f} vs rod axis {sup_z:.4f}: delta {jaw_bore_z - sup_z:.5f} mm"
    # ---- plates and jaw fasteners
    plate_cz = jaw_top + ext("08_Jaw_plate", 2) / 2
    plate_top = plate_cz + bb["08_Jaw_plate"][5]
    jf = bb["17_Jaw_fastener"]
    head_under = one("17_Jaw_fastener", "plane", out=nZ, area=44.0)
    jf_z = plate_top - off(head_under) * -1 if False else plate_top - head_under["point_mm"][2]
    D["formulas"]["plate_centre_z"] = f"jaw top {jaw_top} + half plate thickness {ext('08_Jaw_plate', 2) / 2} = {plate_cz}"
    # blind hole depth check: shank length == plate thickness + blind depth
    shank_len = head_under["point_mm"][2] - jf[2]
    blind = faces("06_Sliding_jaw", "plane", out=Z, area=19.6)[0]
    blind_depth = (jaw_cz + bb["06_Sliding_jaw"][5]) - (jaw_cz + blind["point_mm"][2])
    D["formulas"]["jaw_fastener_fit"] = f"shank {shank_len:.2f} = plate {ext('08_Jaw_plate', 2):.2f} + blind hole depth {blind_depth:.2f}"
    # ---- support fasteners
    sh_under = one("21_Support_fastener", "plane", out=nZ, area=50.3)
    sup_top = sup_z + bb["02_End_support"][5]
    sf_z = sup_top - sh_under["point_mm"][2]
    sf_end = sf_z + bb["21_Support_fastener"][2]
    D["formulas"]["support_fastener"] = f"head underside on support top {sup_top}; shank end at {sf_end:.3f} (base top {z_top})"
    vhole = faces("02_End_support", "cyl", r=3.0, bore=True, axis=Z)
    vy = sorted((f["box_mm"][1] + f["box_mm"][4]) / 2 for f in vhole)
    # ---- handle
    hub_bore = one("13_Handle_hub", "cyl", r=7.0, bore=True, axis=X)
    hub_bottom = one("13_Handle_hub", "plane", out=nX, area=153.9)
    hub_x = screw_half - hub_bottom["point_mm"][0]
    D["formulas"]["hub_x"] = f"screw end {screw_half} - hub bore bottom {hub_bottom['point_mm'][0]} = {hub_x}"
    cross_bore = one("13_Handle_hub", "cyl", r=4.0, bore=True, axis=Y)
    cb_x = hub_x + cross_bore["origin_mm"][0]
    D["formulas"]["crossbar_x"] = f"hub x {hub_x} + cross-bore axis x {cross_bore['origin_mm'][0]} = {cb_x}"
    bar_half = ext("14_Crossbar", 1) / 2
    d_bar = y_side - bar_half
    knob_y = bar_half + ext("15_Handle_knob", 1) / 2
    D["formulas"]["crossbar_end_to_base_side_mm"] = f"base side {y_side} - crossbar half length {bar_half} = {d_bar} (centred)"

    # ---- poses in the design frame (R = identity for every part; the base is fixed)
    pose = {"01_Base": (0.0, 0.0, 0.0), "02_End_support": (xs, 0.0, sup_z), "03_End_support": (-xs, 0.0, sup_z),
            "04_Guide_rod": (0.0, rod_y[1], sup_z), "05_Guide_rod": (0.0, rod_y[0], sup_z),
            "06_Sliding_jaw": (jx, 0.0, jaw_cz), "07_Sliding_jaw": (-jx, 0.0, jaw_cz),
            "08_Jaw_plate": (jx, 0.0, plate_cz), "09_Jaw_plate": (-jx, 0.0, plate_cz),
            "10_Lead_screw_simplified": (0.0, 0.0, sup_z), "11_Thrust_collar": (xc, 0.0, sup_z), "12_Thrust_collar": (-xc, 0.0, sup_z),
            "13_Handle_hub": (hub_x, 0.0, sup_z), "14_Crossbar": (cb_x, 0.0, sup_z), "15_Handle_knob": (cb_x, knob_y, sup_z), "16_Handle_knob": (cb_x, -knob_y, sup_z)}
    pose["17_Jaw_fastener"], pose["18_Jaw_fastener"] = (jx, vy[1] * 0 + 18.0, jf_z), (jx, -18.0, jf_z)
    pose["19_Jaw_fastener"], pose["20_Jaw_fastener"] = (-jx, 18.0, jf_z), (-jx, -18.0, jf_z)
    pose["21_Support_fastener"], pose["22_Support_fastener"] = (xs, vy[1], sf_z), (xs, vy[0], sf_z)
    pose["23_Support_fastener"], pose["24_Support_fastener"] = (-xs, vy[1], sf_z), (-xs, vy[0], sf_z)
    # jaw / plate hole pattern y from the plate holes themselves
    ph = sorted((f["box_mm"][1] + f["box_mm"][4]) / 2 for f in faces("08_Jaw_plate", "cyl", r=2.5, bore=True, axis=Z))
    jh = sorted((f["box_mm"][1] + f["box_mm"][4]) / 2 for f in faces("06_Sliding_jaw", "cyl", r=2.5, bore=True, axis=Z))
    assert ph == jh, (ph, jh)
    D["formulas"]["jaw_fastener_y"] = f"plate / jaw hole pattern y = {ph}"
    pose["17_Jaw_fastener"], pose["18_Jaw_fastener"] = (jx, ph[1], jf_z), (jx, ph[0], jf_z)
    pose["19_Jaw_fastener"], pose["20_Jaw_fastener"] = (-jx, ph[1], jf_z), (-jx, ph[0], jf_z)

    # ---- mates (each entity is a geometric selector -> signature in the part frame)
    S = lambda part, kind, **kw: fsig(one(part, kind, **kw))
    mates: dict = {}

    def C(p, ps, q, qs, **kw):
        return {"type": "concentric", "p": ps, "q_part": q, "q": qs, "lock_rotation": True, **kw}

    def PL(t, ps, q, qs, d=0.0, why=""):
        return {"type": t, "p": ps, "q_part": q, "q": qs, "distance_mm": d, "why": why}

    sup_top_sig = lambda s: S(s, "plane", out=Z, area=1159.5)
    for s, sgn in (("02_End_support", +1), ("03_End_support", -1)):
        outer = X if sgn > 0 else nX
        mates[s] = [PL("coincident", S(s, "plane", out=nZ, area=1159.5), "01_Base", fsig(base_top), 0.0, "seat on the base top"),
                    PL("distance", S(s, "plane", out=outer, area=2659.9), "01_Base", fsig(one("01_Base", "plane", out=outer)), d_end, "distance to the base end"),
                    PL("distance", S(s, "plane", out=Y, area=640.0), "01_Base", fsig(base_side), d_side, "symmetric lateral position")]
    sf_assign = {"21_Support_fastener": ("02_End_support", vy[1]), "22_Support_fastener": ("02_End_support", vy[0]),
                 "23_Support_fastener": ("03_End_support", vy[1]), "24_Support_fastener": ("03_End_support", vy[0])}
    for f, (s, y) in sf_assign.items():
        hole = one(s, "cyl", r=3.0, bore=True, axis=Z, near=(None, y, None))
        mates[f] = [C(f, S(f, "cyl", r=3.0, bore=False, axis=Z), s, fsig(hole)),
                    PL("coincident", S(f, "plane", out=nZ, area=50.3), s, sup_top_sig(s), 0.0, "head underside on the support top")]
    for rod, y in (("04_Guide_rod", rod_y[1]), ("05_Guide_rod", rod_y[0])):
        bore = one("02_End_support", "cyl", r=6.0, bore=True, axis=X, near=(None, y, None))
        mates[rod] = [C(rod, S(rod, "cyl", r=6.0, bore=False, axis=X), "02_End_support", fsig(bore)),
                      PL("coincident", S(rod, "plane", out=X), "02_End_support", S("02_End_support", "plane", out=X, area=2659.9), 0.0, "rod end flush with the support outer face")]
    sc = "10_Lead_screw_simplified"
    mates[sc] = [C(sc, S(sc, "cyl", r=7.0, bore=False, axis=X), "02_End_support", fsig(sbore)),
                 PL("distance", S(sc, "plane", out=X), "02_End_support", S("02_End_support", "plane", out=X, area=2659.9), protrude, "screw end protrudes symmetrically")]
    mates["11_Thrust_collar"] = [C("11", S("11_Thrust_collar", "cyl", r=7.0, bore=True, axis=X), sc, S(sc, "cyl", r=7.0, bore=False, axis=X)),
                                 PL("coincident", S("11_Thrust_collar", "plane", out=nX), "02_End_support", S("02_End_support", "plane", out=X, area=2659.9), 0.0, "collar inner face on the support outer face")]
    mates["12_Thrust_collar"] = [C("12", S("12_Thrust_collar", "cyl", r=7.0, bore=True, axis=X), sc, S(sc, "cyl", r=7.0, bore=False, axis=X)),
                                 PL("coincident", S("12_Thrust_collar", "plane", out=X), "03_End_support", S("03_End_support", "plane", out=nX, area=2659.9), 0.0, "collar inner face on the support outer face")]
    for j, s, sgn in (("06_Sliding_jaw", "02_End_support", 1), ("07_Sliding_jaw", "03_End_support", -1)):
        outer = X if sgn > 0 else nX
        inner = nX if sgn > 0 else X
        mates[j] = [PL("coincident", S(j, "plane", out=nZ, area=1872.0), "01_Base", fsig(base_top), 0.0, "bottom seated on the base top"),
                    PL("distance", S(j, "plane", out=Y, area=1040.0), "01_Base", fsig(base_side), d_jaw_side, "symmetric lateral datum"),
                    PL("distance", S(j, "plane", out=outer, area=2499.9), s, S(s, "plane", out=inner, area=2659.9), jaw_gap_to_support, "jaw centre 36 mm from the base centre")]
    for pl, j in (("08_Jaw_plate", "06_Sliding_jaw"), ("09_Jaw_plate", "07_Sliding_jaw")):
        jh_ = one(j, "cyl", r=2.5, bore=True, axis=Z, near=(None, ph[1], None))
        ph_ = one(pl, "cyl", r=2.5, bore=True, axis=Z, near=(None, ph[1], None))
        mates[pl] = [PL("coincident", S(pl, "plane", out=nZ, area=1832.7), j, S(j, "plane", out=Z, area=1832.7), 0.0, "plate on the jaw top"),
                     C(pl, fsig(ph_), j, fsig(jh_))]
    for f, pl, y in (("17_Jaw_fastener", "08_Jaw_plate", ph[1]), ("18_Jaw_fastener", "08_Jaw_plate", ph[0]), ("19_Jaw_fastener", "09_Jaw_plate", ph[1]), ("20_Jaw_fastener", "09_Jaw_plate", ph[0])):
        mates[f] = [C(f, S(f, "cyl", r=2.5, bore=False, axis=Z), pl, fsig(one(pl, "cyl", r=2.5, bore=True, axis=Z, near=(None, y, None)))),
                    PL("coincident", S(f, "plane", out=nZ, area=44.0), pl, S(pl, "plane", out=Z, area=1832.7), 0.0, "head underside on the plate top")]
    hub = "13_Handle_hub"
    mates[hub] = [C(hub, fsig(hub_bore), sc, S(sc, "cyl", r=7.0, bore=False, axis=X)),
                  PL("coincident", fsig(hub_bottom), sc, S(sc, "plane", out=X), 0.0, "screw end seated on the blind-bore bottom")]
    cbar = "14_Crossbar"
    mates[cbar] = [C(cbar, S(cbar, "cyl", r=4.0, bore=False, axis=Y), hub, fsig(cross_bore)),
                   PL("distance", S(cbar, "plane", out=Y), "01_Base", fsig(base_side), d_bar, "crossbar centred (symmetric about the base centre line)")]
    mates["15_Handle_knob"] = [C("15", S("15_Handle_knob", "cyl", r=8.0, bore=False, axis=Y), cbar, S(cbar, "cyl", r=4.0, bore=False, axis=Y)),
                               PL("coincident", S("15_Handle_knob", "plane", out=nY), cbar, S(cbar, "plane", out=Y), 0.0, "knob end-to-end on the crossbar")]
    mates["16_Handle_knob"] = [C("16", S("16_Handle_knob", "cyl", r=8.0, bore=False, axis=Y), cbar, S(cbar, "cyl", r=4.0, bore=False, axis=Y)),
                               PL("coincident", S("16_Handle_knob", "plane", out=Y), cbar, S(cbar, "plane", out=nY), 0.0, "knob end-to-end on the crossbar")]

    order = ["01_Base", "02_End_support", "03_End_support", "21_Support_fastener", "22_Support_fastener", "23_Support_fastener", "24_Support_fastener",
             "04_Guide_rod", "05_Guide_rod", "10_Lead_screw_simplified", "11_Thrust_collar", "12_Thrust_collar", "06_Sliding_jaw", "07_Sliding_jaw",
             "08_Jaw_plate", "09_Jaw_plate", "17_Jaw_fastener", "18_Jaw_fastener", "19_Jaw_fastener", "20_Jaw_fastener",
             "13_Handle_hub", "14_Crossbar", "15_Handle_knob", "16_Handle_knob"]
    assert sorted(order) == sorted(P) and all(n in mates for n in order[1:])

    # ---- a concentric mate puts the two axes exactly on one line: absorb the sub-micron axis offsets present in some parts (e.g. 3e-5 mm in the hub) into the pose
    def cyl_of(part, sg):
        return next(f for f in P[part]["faces"] if fsig(f) == sg)
    refined = {}
    for part in order[1:]:
        for m in mates[part]:
            if m["type"] != "concentric":
                continue
            fp, fq = cyl_of(part, m["p"]), cyl_of(m["q_part"], m["q"])
            ap = np.array(fp["origin_mm"]) + np.array(pose[part])
            aq = np.array(fq["origin_mm"]) + np.array(pose[m["q_part"]])
            d = np.array(fq["axis"]) / np.linalg.norm(fq["axis"])
            lat = (ap - aq) - np.dot(ap - aq, d) * d
            pose[part] = tuple(float(v) for v in (np.array(pose[part]) - lat))
            refined[part] = float(np.linalg.norm(lat))
    D["formulas"]["axis_offsets_absorbed_by_concentric_mates_mm"] = {k: v for k, v in refined.items() if v > 1e-9}

    # ---- exact validation of the plan: B-rep intersection of every pair at the planned poses
    shapes = {n: cq.importers.importStep(str(IN / f"{n}.step")).val().translate(cq.Vector(*pose[n])) for n in order}
    pairs = []
    for i, a in enumerate(order):
        for b in order[i + 1:]:
            pairs.append({"a": a, "b": b, "intersection_mm3": float(shapes[a].intersect(shapes[b]).Volume()), "distance_mm": float(shapes[a].distance(shapes[b]))})
    worst = max(p["intersection_mm3"] for p in pairs)
    # ---- every planned mate must already hold at the planned pose (signed plane offset / axis coincidence)
    def world_face(part, sg):
        for f in P[part]["faces"]:
            if fsig(f) == sg:
                return f
        raise RuntimeError(f"{part}: signature {sg} not found")
    bad = []
    for part in order[1:]:
        for m in mates[part]:
            fp, fq = world_face(part, m["p"]), world_face(m["q_part"], m["q"])
            tp, tq = np.array(pose[part]), np.array(pose[m["q_part"]])
            if fp["kind"] == "cyl":
                ap = np.array(fp["origin_mm"]) + tp
                aq = np.array(fq["origin_mm"]) + tq
                d = np.array(fq["axis"]) / np.linalg.norm(fq["axis"])
                lat = np.linalg.norm((ap - aq) - np.dot(ap - aq, d) * d)
                par = abs(abs(np.dot(fp["axis"], fq["axis"])) - 1)
                m["planned_residual"] = {"axis_offset_mm": float(lat), "axis_parallel_error": float(par)}
                if lat > 1e-6 or par > 1e-9:
                    bad.append((part, m["type"], m["q_part"], float(lat)))
            else:
                np_, nq = np.array(fp["outward"]), np.array(fq["outward"])
                pp, pq = np.array(fp["point_mm"]) + tp, np.array(fq["point_mm"]) + tq
                sgn = float(np.dot(nq, pp - pq))                 # signed distance of P's plane from Q's plane along Q's outward normal
                m["align"] = "anti_aligned" if np.dot(np_, nq) < 0 else "aligned"
                m["expected_signed_offset_mm"] = sgn
                m["planned_residual"] = {"normals_parallel": bool(abs(abs(np.dot(np_, nq)) - 1) < 1e-9)}
                if abs(abs(sgn) - abs(m["distance_mm"])) > 1e-6 or abs(abs(np.dot(np_, nq)) - 1) > 1e-9:
                    bad.append((part, m["type"], m["q_part"], sgn, m["distance_mm"]))
    plan = {"order": order, "design_frame": "X along rods and screw, Y along the crossbar, Z = base normal (measured from the face axes, not from the screen)",
            "design_to_world": M_DW().tolist(), "poses_design_mm": {k: list(map(float, v)) for k, v in pose.items()}, "mates": mates, "derivation": D,
            "validation": {"max_pairwise_intersection_mm3": worst, "pairs": pairs, "plan_self_consistency_failures": bad,
                           "contact_pairs": [f"{p['a']} | {p['b']}" for p in pairs if p["distance_mm"] < 1e-6 and p["intersection_mm3"] < 1e-6]},
            "note": "Derived from Native_Parts inventory only; Reference/verification.json and the Vise*.step files were not opened."}
    dump(QA / "mate_plan.json", plan)
    print("max intersection mm3:", worst, "| self-consistency failures:", bad)
    print("contact pairs:", len(plan["validation"]["contact_pairs"]))
    for k, v in D["formulas"].items():
        print(" -", k, ":", v)


if __name__ == "__main__":
    main()
