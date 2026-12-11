"""Trim / corner-treatment plan and the independent cut list for weldments (spec 04).

Conventions (stated in every result, never implied):

* The layout line of an instance is the profile's CENTERLINE. ``centerline_length`` is that line's length.
* A joint's ``type`` decides the treatment; the FIRST member of a joint (``a``) is the one that is trimmed / cut, the SECOND (``b``) is the through (dominant) member.
  ``butt`` / ``t`` / ``corner`` / ``cope``: ``a`` is trimmed back to the surface of ``b`` (``cope`` records the cope cut; the length is the same).
  ``miter``: both members end on the bisector plane of the joint. ``lap``: no trim (the members overlap). ``unspecified``: NOT trimmed (a trim is never invented) and flagged.
* ``finished_length`` is the length along the centerline between the two end planes after the treatments. ``overall_length`` is the longest edge of the finished member
  (a mitered end is longer on its outside edge). A raw stock length is never derived here.
* The trim distance of a butt joint is the support distance of ``b``'s rectangular section in the direction perpendicular to ``b`` divided by the sine of the joint angle.
  Rounded corners of a tube are ignored (the faces are treated as flat), which is exact for the face the member butts against and conservative at the corners.

``reference_check`` rebuilds the trimmed members as CadQuery solids and measures their lengths independently of these formulas (a test, and a runtime verification).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict, field
from typing import Optional

import numpy as np

from pipeline.weldments import profiles as PR
from pipeline.weldments.paths import PathReport, analyze_paths
from pipeline.weldments.schema import Instance, Joint, WeldmentIR

TRIMMING = {"butt", "t", "corner", "cope"}
CONVENTION = ("centerline-to-centerline layout; joint.a is trimmed to joint.b's surface (butt, t, corner, cope); miter ends on the bisector plane; lap and unspecified are not trimmed; "
              "finished_length is measured along the centerline between the end planes, overall_length is the longest edge")


@dataclass
class EndPlan:
    end: str                       # start | end
    joint: Optional[str] = None
    treatment: str = "square"      # square | butt | miter | cope | lap | unspecified
    trim: float = 0.0              # IR units, along the axis, positive = member made shorter
    angle_deg: float = 0.0         # cut angle from a square cut (0 = square)
    against: Optional[str] = None  # the through member
    note: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class MemberPlan:
    instance_id: str
    member_id: str
    centerline_length: float
    ends: list[EndPlan] = field(default_factory=list)
    finished_length: float = 0.0
    overall_length: float = 0.0
    section: Optional[tuple[float, float]] = None   # (w, h) after roll, IR units
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["section"] = list(self.section) if self.section else None
        return d


def _unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=float)
    return v / np.linalg.norm(v)


def _frame(ins: Instance, plane: Optional[str], roll_deg: float = 0.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(axis, e1, e2): the line direction, the section's in-plane direction (its ``w`` axis) and the plane-normal direction (its ``h`` axis) for a member in a layout plane."""
    axis = _unit(np.asarray(ins.end, dtype=float) - np.asarray(ins.start, dtype=float))
    normal = {"front": np.array([0.0, 0.0, 1.0]), "top": np.array([0.0, 1.0, 0.0]), "right": np.array([1.0, 0.0, 0.0])}.get(plane or "", None)
    if normal is None:
        normal = _unit(np.cross(axis, np.array([0.0, 0.0, 1.0]) if abs(axis[2]) < 0.9 else np.array([0.0, 1.0, 0.0])))
    e1 = _unit(np.cross(normal, axis))
    e2 = normal
    if round(roll_deg) % 180 == 90:
        e1, e2 = e2, e1
    return axis, e1, e2


def _support(section: tuple[float, float], e1: np.ndarray, e2: np.ndarray, direction: np.ndarray) -> float:
    """Half-extent of a w x h rectangle (axes e1 for w, e2 for h) along a unit direction."""
    w, h = section
    return abs(float(direction @ e1)) * w / 2.0 + abs(float(direction @ e2)) * h / 2.0


def _sections(ir: WeldmentIR) -> dict[str, Optional[tuple[float, float]]]:
    out = {}
    for ins in ir.instances:
        m = ir.member(ins.member_id)
        e, _why = PR.resolve(m.profile) if m is not None else (None, "")
        out[ins.instance_id] = PR.section_dims(e, ir.units or "inch", ins.roll_deg) if (e is not None and e.buildable) else None
    return out


def _supports(ir: WeldmentIR, secs: dict) -> dict[tuple[str, str], float]:
    """For every declared joint (a, b): the distance from b's centerline to b's surface in the direction a's end approaches (the layout of an already-trimmed frame ends exactly there)."""
    out: dict[tuple[str, str], float] = {}
    for dj in ir.joints:
        for stem_id, thru_id in ((dj.a, dj.b), (dj.b, dj.a)):
            ia, ib = ir.instance(stem_id), ir.instance(thru_id)
            if ia is None or ib is None or ia.start is None or ib.start is None or secs.get(thru_id) is None:
                continue
            axis_b, e1b, e2b = _frame(ib, ib.plane, ib.roll_deg)
            b0, b1 = np.asarray(ib.start, dtype=float), np.asarray(ib.end, dtype=float)
            best = None
            for p in (np.asarray(ia.start, dtype=float), np.asarray(ia.end, dtype=float)):
                t = float(np.clip(((p - b0) @ axis_b) / np.linalg.norm(b1 - b0), 0.0, 1.0)) * np.linalg.norm(b1 - b0)
                v = p - (b0 + t * axis_b)
                n = float(np.linalg.norm(v))
                if n < 1e-9:
                    continue
                h = _support(secs[thru_id], e1b, e2b, v / n)
                best = h if best is None or abs(n - h) < abs(n - best) else best
            if best is not None:
                out[(stem_id, thru_id)] = best
    return out


def plan_trims(ir: WeldmentIR, report: Optional[PathReport] = None) -> dict[str, MemberPlan]:
    secs = _sections(ir)
    report = report or analyze_paths(ir, supports=_supports(ir, secs))
    plans: dict[str, MemberPlan] = {}
    for ins in ir.instances:
        if ins.start is None or ins.end is None:
            continue
        L = float(np.linalg.norm(np.asarray(ins.end, dtype=float) - np.asarray(ins.start, dtype=float)))
        plans[ins.instance_id] = MemberPlan(ins.instance_id, ins.member_id, L, [EndPlan("start"), EndPlan("end")], L, L, secs.get(ins.instance_id))
    declared: dict[frozenset, Joint] = {frozenset((j.a, j.b)): j for j in ir.joints}
    for jc in report.joints:
        if jc.kind == "cross":
            continue
        if jc.kind == "abut":                                    # the layout already ends at the through member's surface: nothing is cut again
            pa = plans.get(jc.a)
            if pa is not None and jc.a_end:
                ea = pa.ends[0 if jc.a_end == "start" else 1]
                ea.joint, ea.treatment, ea.against = jc.id, "abut", jc.b
                ea.note = "layout line already ends at the surface of the through member (an already-trimmed layout): no trim is applied"
            continue
        dj = declared.get(frozenset((jc.a, jc.b)))
        jtype = dj.type if dj is not None else "unspecified"
        # which instance is 'a' (trimmed): the declared order when declared, otherwise the geometric stem for a T, otherwise the pair order
        a_id, b_id = (dj.a, dj.b) if dj is not None else (jc.a, jc.b)
        if dj is None and jc.kind == "t":
            a_id, b_id = jc.a, jc.b                                         # a is the stem by construction of the candidate
        _apply(ir, plans, secs, jc, jtype, a_id, b_id, dj.id if dj is not None else jc.id)
    for p in plans.values():
        s, e = p.ends
        p.finished_length = p.centerline_length - s.trim - e.trim
        add = 0.0
        for end in p.ends:
            if end.treatment == "miter" and p.section:
                add += _miter_overhang(p, end)
        p.overall_length = p.finished_length + add
    return plans


def _end_of(ir: WeldmentIR, jc, inst_id: str) -> Optional[str]:
    if inst_id == jc.a:
        return jc.a_end
    if inst_id == jc.b and jc.kind == "end_end":
        return jc.b_end
    return None


def _dir_away(ir: WeldmentIR, inst_id: str, end: str) -> np.ndarray:
    ins = ir.instance(inst_id)
    a, b = np.asarray(ins.start, dtype=float), np.asarray(ins.end, dtype=float)
    return _unit(b - a) if end == "start" else _unit(a - b)


def _apply(ir, plans, secs, jc, jtype: str, a_id: str, b_id: str, joint_id: str) -> None:
    ia, ib = ir.instance(a_id), ir.instance(b_id)
    pa, pb = plans.get(a_id), plans.get(b_id)
    if ia is None or ib is None or pa is None or pb is None:
        return
    end_a = _end_of(ir, jc, a_id)
    end_b = _end_of(ir, jc, b_id)
    if jc.kind == "t" and jc.a != a_id:
        # a declared joint names the through member first: the geometry still decides who is the stem
        a_id, b_id = jc.a, jc.b
        ia, ib, pa, pb = ir.instance(a_id), ir.instance(b_id), plans[a_id], plans[b_id]
        end_a, end_b = jc.a_end, None
    if end_a is None:
        return
    ea = pa.ends[0 if end_a == "start" else 1]
    if jtype in ("lap",):
        ea.joint, ea.treatment, ea.against, ea.note = joint_id, "lap", b_id, "lap joint: not trimmed"
        return
    if jtype == "unspecified":
        ea.joint, ea.treatment, ea.against = joint_id, "unspecified", b_id
        ea.note = "joint type not stated: the end stays square and untrimmed (a trim is never invented)"
        if end_b is not None:
            eb = pb.ends[0 if end_b == "start" else 1]
            eb.joint, eb.treatment, eb.against, eb.note = joint_id, "unspecified", a_id, ea.note
        return
    da = _dir_away(ir, a_id, end_a)
    if jtype == "miter":
        if end_b is None:
            ea.joint, ea.treatment, ea.note = joint_id, "unspecified", "a miter needs an end-to-end joint"
            return
        db = _dir_away(ir, b_id, end_b)
        phi = math.acos(max(-1.0, min(1.0, float(da @ db))))
        theta = math.degrees(math.pi / 2 - phi / 2)                          # cut angle from a square cut
        eb = pb.ends[0 if end_b == "start" else 1]
        for e, other in ((ea, b_id), (eb, a_id)):
            e.joint, e.treatment, e.angle_deg, e.against, e.trim = joint_id, "miter", theta, other, 0.0
            e.note = f"ends on the bisector plane (joint angle {math.degrees(phi):.2f} deg)"
        return
    # butt / t / corner / cope: a is trimmed to the surface of b
    sec_b = secs.get(b_id)
    if sec_b is None:
        ea.joint, ea.treatment, ea.against, ea.note = joint_id, jtype, b_id, f"{b_id} has no section in this build: not trimmed"
        return
    axis_b, e1b, e2b = _frame(ib, ib.plane, ib.roll_deg)
    d_perp = da - float(da @ axis_b) * axis_b
    sin_phi = float(np.linalg.norm(d_perp))
    if sin_phi < 1e-6:
        ea.joint, ea.treatment, ea.against, ea.note = joint_id, jtype, b_id, "the members are collinear: nothing to trim"
        return
    h_e = _support(sec_b, e1b, e2b, d_perp / sin_phi)
    ea.joint, ea.treatment, ea.against = joint_id, ("cope" if jtype == "cope" else "butt"), b_id
    ea.trim = h_e / sin_phi
    ea.angle_deg = 0.0
    ea.note = f"trimmed to the surface of {b_id}: support {h_e:.4g} / sin({math.degrees(math.asin(min(1.0, sin_phi))):.1f} deg)"


def _miter_overhang(p: MemberPlan, end: EndPlan) -> float:
    """How much longer the outside edge of a mitered end is than the centerline end: (half the section extent across the miter) x tan(cut angle)."""
    if not p.section:
        return 0.0
    return (p.section[0] / 2.0) * math.tan(math.radians(end.angle_deg))


# --------------------------------------------------------------------------------------------- cut list
def cut_list(ir: WeldmentIR, plans: Optional[dict[str, MemberPlan]] = None, density_kg_m3: Optional[float] = None, density_source: str = "") -> list[dict]:
    """Independent cut list from the layout and the trim plan. Groups instances with identical fabrication requirements: profile, size, material, finished length (to the
    display precision), the two end treatments and cut angles. ``mass_kg`` is None unless a density was given (and says so)."""
    plans = plans or plan_trims(ir)
    units = ir.units or "inch"
    nd = 3 if units == "inch" else 2
    groups: dict[tuple, dict] = {}
    for ins in ir.instances:
        p = plans.get(ins.instance_id)
        m = ir.member(ins.member_id)
        if p is None or m is None:
            continue
        e = PR.resolve(m.profile)[0] if m.profile else None
        ends = tuple((x.treatment, round(x.angle_deg, 2)) for x in p.ends)
        key = (m.profile.standard if m.profile else None, m.profile.shape if m.profile else None, m.profile.size if m.profile else None, m.material,
               round(p.finished_length, nd), round(p.overall_length, nd), ends)
        g = groups.setdefault(key, {"id": f"C{len(groups) + 1}", "members": [], "member_ids": [], "description": m.description or (f"{m.profile.shape} {m.profile.size}" if m.profile else ""),
                                    "profile": (f"{m.profile.standard} / {m.profile.shape}" if m.profile else None), "size": m.profile.size if m.profile else None,
                                    "material": m.material or None, "quantity": 0, "centerline_length": round(p.centerline_length, nd + 1),
                                    "finished_length": round(p.finished_length, nd), "overall_length": round(p.overall_length, nd), "units": units,
                                    "end_a": {"treatment": ends[0][0], "angle_deg": ends[0][1]}, "end_b": {"treatment": ends[1][0], "angle_deg": ends[1][1]},
                                    "trims": [x.as_dict() for x in p.ends], "convention": CONVENTION, "raw_length": m.raw_length, "section": list(p.section) if p.section else None,
                                    "mass_each_kg": None, "mass_note": "no density given: mass unknown"})
        g["quantity"] += 1
        g["members"].append(ins.instance_id)
        if ins.member_id not in g["member_ids"]:
            g["member_ids"].append(ins.member_id)
        if e is not None and density_kg_m3 is not None:
            mpl = PR.mass_per_length_kg_m(e, density_kg_m3)
            if mpl is not None:
                length_m = p.finished_length * (0.0254 if units == "inch" else 0.001)
                g["mass_each_kg"] = round(mpl * length_m, 4)
                g["mass_note"] = f"density {density_kg_m3:g} kg/m3 ({density_source or 'user value'}); straight-section mass x finished length (corner radii included, end cuts and welds not)"
    out = list(groups.values())
    for g in out:
        g["mass_total_kg"] = None if g["mass_each_kg"] is None else round(g["mass_each_kg"] * g["quantity"], 4)
    return out


def cut_list_csv(rows: list[dict]) -> str:
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    u = rows[0]["units"] if rows else ""
    w.writerow(["item", "description", "profile", "size", "material", "quantity", f"centerline_length_{u}", f"finished_length_{u}", f"overall_length_{u}", "end_a", "end_b", "mass_each_kg", "mass_total_kg", "members"])
    for r in rows:
        w.writerow([r["id"], r["description"], r["profile"] or "", r["size"] or "", r["material"] or "", r["quantity"], r["centerline_length"], r["finished_length"], r["overall_length"],
                    f"{r['end_a']['treatment']} {r['end_a']['angle_deg']}", f"{r['end_b']['treatment']} {r['end_b']['angle_deg']}", "" if r["mass_each_kg"] is None else r["mass_each_kg"],
                    "" if r["mass_total_kg"] is None else r["mass_total_kg"], " ".join(r["members"])])
    return buf.getvalue()


# ----------------------------------------------------------------------- independent geometric check
def reference_lengths(ir: WeldmentIR, plans: Optional[dict[str, MemberPlan]] = None, keep: Optional[dict] = None) -> dict[str, dict]:
    """Measure the trimmed members as CadQuery solids, independent of the formulas: the member is swept from the centerline, butt ends are cut by the through member's solid,
    and the length along the axis between the end faces is read from the solid. Returns {instance: {"measured_finished": ..., "volume": ...}} (IR units). Needs cadquery."""
    import cadquery as cq
    plans = plans or plan_trims(ir)
    units = ir.units or "inch"
    k = 25.4 if units == "inch" else 1.0                     # build in mm
    solids: dict[str, object] = {}
    frames: dict[str, tuple] = {}
    for ins in ir.instances:
        sec = plans[ins.instance_id].section if ins.instance_id in plans else None
        if sec is None or ins.start is None:
            continue
        a, b = np.asarray(ins.start, dtype=float) * k, np.asarray(ins.end, dtype=float) * k
        axis, e1, e2 = _frame(ins, ins.plane, ins.roll_deg)
        L = float(np.linalg.norm(b - a))
        w, h = sec[0] * k, sec[1] * k
        # a w x h box centred on the line (sharp corners: the reference length check does not depend on the corner radius)
        # a mitered end must be able to reach its outer corner BEYOND the centerline end: extend those ends before the bisector cut
        ext = 2.0 * max(w, h)
        pl = plans[ins.instance_id]
        s_ext = ext if pl.ends[0].treatment == "miter" else 0.0
        e_ext = ext if pl.ends[1].treatment == "miter" else 0.0
        loc = cq.Plane(origin=tuple(a - axis * s_ext), xDir=tuple(e1), normal=tuple(axis))
        solid = cq.Workplane(loc).rect(w, h).extrude(L + s_ext + e_ext).val()
        solids[ins.instance_id] = solid
        frames[ins.instance_id] = (a, b, axis)
    out: dict[str, dict] = {}
    for iid, plan in plans.items():
        if iid not in solids:
            continue
        s = solids[iid]
        a0, a1, _ax = frames[iid]
        for end in plan.ends:
            if end.treatment in ("butt", "cope") and end.against in solids:
                s = s.cut(solids[end.against])
            elif end.treatment == "miter" and end.against in frames:
                p = a0 if end.end == "start" else a1
                da = _unit((a1 - a0) if end.end == "start" else (a0 - a1))
                b0, b1, _ = frames[end.against]
                q = b0 if np.linalg.norm(b0 - p) < np.linalg.norm(b1 - p) else b1
                db = _unit((b1 - b0) if q is b0 else (b0 - b1))
                n = _unit(da - db)                                    # bisector plane normal, pointing to this member's side
                half = cq.Workplane(cq.Plane(origin=tuple(p), xDir=tuple(_unit(np.cross(n, np.array([0.0, 0.0, 1.0])) if abs(n[2]) < 0.9 else np.cross(n, np.array([1.0, 0.0, 0.0])))), normal=tuple(-n))).rect(1e4, 1e4).extrude(1e4).val()
                s = s.cut(half)
        if keep is not None:
            keep[iid] = s                                          # the trimmed (mitered / butted) reference solid, for the pairwise interference check
        # the finished length along the CENTERLINE: intersect the trimmed solid with the centerline segment; the overall length from all the solid's vertices
        a, b, axis = frames[iid]
        line = cq.Edge.makeLine(cq.Vector(*a), cq.Vector(*b))
        try:
            inter = s.intersect(line)
            ts = [float((np.array([v.X, v.Y, v.Z]) - a) @ axis) for v in inter.Vertices()]
        except Exception:      # noqa: BLE001
            ts = []
        verts = [np.array([v.X, v.Y, v.Z]) for v in s.Vertices()]
        allt = [float((v - a) @ axis) for v in verts]
        if ts and allt:
            out[iid] = {"measured_finished": (max(ts) - min(ts)) / k, "measured_overall": (max(allt) - min(allt)) / k, "volume": float(s.Volume()) / k ** 3,
                        "start_t": min(ts) / k, "end_t": max(ts) / k}
    return out


# ------------------------------------------------------------------------------------- effective layout for the native build
UNSUPPORTED_NATIVE = ("miter",)


def effective_ir(ir: WeldmentIR, plans: Optional[dict[str, MemberPlan]] = None) -> WeldmentIR:
    """A copy of the plan whose instances run between their FINISHED end planes: every butt / t / corner / cope end is moved inward by its trim distance, so the members abut
    instead of overlapping (SOLIDWORKS merges overlapping structural members, which the per-member volume check reports as a mismatch). Mitered ends cannot be built natively in
    this release: they stay on the centerline (square) and ``native_unsupported`` lists them. The original IR is the record; this copy is only what gets built and checked."""
    plans = plans or plan_trims(ir)
    eff = ir.model_copy(deep=True)
    for ins in eff.instances:
        p = plans.get(ins.instance_id)
        if p is None or ins.start is None or ins.end is None:
            continue
        a, b = np.asarray(ins.start, dtype=float), np.asarray(ins.end, dtype=float)
        axis = _unit(b - a)
        ts, te = p.ends[0].trim, p.ends[1].trim
        if ts or te:
            ins.start = tuple(float(x) for x in (a + axis * ts))
            ins.end = tuple(float(x) for x in (b - axis * te))
    return eff


def native_unsupported(plans: dict[str, MemberPlan]) -> list[str]:
    """Human-readable list of end treatments the native build cannot make in this release (they are built square and reported)."""
    out = []
    for iid, p in plans.items():
        for e in p.ends:
            if e.treatment in UNSUPPORTED_NATIVE:
                out.append(f"{iid}.{e.end}: {e.treatment} {e.angle_deg:.1f} deg (built square)")
    return out
