"""Geometry runtime for scripts emitted by :mod:`pipeline.ir.compile_cadquery`.

The emitted script is a flat list of calls on :class:`Model` with numbers already
evaluated from the plan's expressions (the expressions sit beside them as comments).
All the geometry rules live here, once:

* sketch (u, v) are GLOBAL coordinates in the sketch plane (front: x, y · top: x, z ·
  right: y, z), never a local frame (IR v2 spec);
* ``face(F,±A)`` is the plane at feature F's tool-body extreme along A;
* ``op: add`` extrudes along the start ref's normal (outward for a face); ``cut`` goes
  into the material; ``depth="thru"`` cuts through everything in both directions;
* ``edge_between(A, B)`` is the set of result edges shared by a face matching A and
  a face matching B.

Lengths come in drawing units and are scaled to millimetres (STEP is written in mm).
The feature map reports both units.
"""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Optional

import cadquery as cq

from pipeline.ir.model import CSINK_ANGLE_DEFAULT, datum_frame, edge_selector, parse_edge_query, parse_ref

AXES = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0), "Z": (0.0, 0.0, 1.0)}
BOOL_FUZZY_MM = 0.01   # fuzzy tolerance for cuts (10 um, far below any drawing tolerance; E033)
if os.environ.get("MTI_BOOL_FUZZY_MM"):   # A/B check of the reference against exact booleans
    BOOL_FUZZY_MM = float(os.environ["MTI_BOOL_FUZZY_MM"]) or None
# base plane -> (normal axis, cq Plane xDir, cq Plane normal) chosen so local (u, v)
# equal the GLOBAL in-plane coordinates: front (x, y), top (x, z), right (y, z).
PLANES = {
    "front": ("Z", (1, 0, 0), (0, 0, 1)),
    "top": ("Y", (1, 0, 0), (0, -1, 0)),
    "right": ("X", (0, 1, 0), (1, 0, 0)),
}
AXIS_PLANE = {"Z": "front", "Y": "top", "X": "right"}
TOL = 1e-4  # mm
THRU_LEAD_MM = 0.01    # a through hole from a face starts this far outside it (no coplanar cap)


class CompileError(RuntimeError):
    """The plan can't be built as written (e.g. an ambiguous or empty ref)."""


def _cylinder(face):
    """gp_Cylinder of a CYLINDER face. Read through BRepAdaptor_Surface: a face trimmed by a
    later cut (e.g. a slot through a revolved disc) has a Geom_RectangularTrimmedSurface, whose
    raw _geomAdaptor() has no .Cylinder() (A050211E official run and 4C1229, 2026-10-26)."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    return BRepAdaptor_Surface(face.wrapped).Cylinder()


def _guarded(fn):
    """In non-strict mode a failing feature is recorded as skipped, not fatal (v1 parity)."""
    def wrapper(self, fid, *a, **kw):
        if self.strict:
            return fn(self, fid, *a, **kw)
        try:
            return fn(self, fid, *a, **kw)
        except Exception as e:  # OCC raises assorted types; record and continue
            self.skipped[fid] = f"failed: {type(e).__name__}: {e}"[:300]
    wrapper.__name__ = fn.__name__
    return wrapper


def _has_radius(face, radius: float) -> bool:
    """wall(F,r): a cylinder of radius r, or a cone with a rim circle of radius r (a taper is
    dimensioned at its end; SB14306 F003). _faces_for prefers the cylinder when both match."""
    if face.geomType() == "CYLINDER":
        return abs(_cylinder(face).Radius() - radius) <= TOL * 10
    if face.geomType() == "CONE":
        return any(e.geomType() == "CIRCLE" and abs(e.radius() - radius) <= TOL * 10 for e in face.Edges())
    return False


def _idx(axis: str) -> int:
    return "XYZ".index(axis)


class Model:
    def __init__(self, part: str, origin_kind: str, units: str, strict: bool = True):
        self.strict = strict
        self.part = part
        self.origin_kind = origin_kind
        self.units = units
        self.k = 25.4 if units == "inch" else 1.0
        self.solid: Optional[cq.Shape] = None
        self.tools: dict[str, cq.Shape] = {}
        self.axes: dict[str, tuple[tuple[float, float, float], str]] = {}
        self.order: list[str] = []
        self.holes: dict[str, list[dict]] = {}
        self.notes: dict[str, str] = {}
        self.cut_ops: set[str] = set()
        self.edge_points: dict[str, list[list[float]]] = {}
        self.skipped: dict[str, str] = {}
        self.datums: dict[str, dict] = {}         # reference planes built by Datum features (mm)
        self.starts: dict[str, dict] = {}         # resolved start plane per prism/hole (drawing units)
        self.volume_after: dict[str, float] = {}  # solid volume after each feature (drawing units^3)
        self.base: Optional[dict] = None          # the first body (MTI: the origin centers on it)
        self.member_of: dict[str, str] = {}       # weldment: add feature id -> member (item) id
        self.member_bodies: dict[str, cq.Shape] = {}   # weldment: member body as SolidWorks builds it
        self.weld_after: dict[str, dict] = {}     # weldment: member volumes + box after each feature

    # ------------------------------------------------------------------ refs --
    def _start(self, on: str, offset: float) -> tuple[str, float, int]:
        """(normal axis, plane coordinate in mm, outward sign) for a start ref."""
        kind, args = parse_ref(on)
        if kind == "plane":
            axis = PLANES[args[0]][0]
            return axis, offset * self.k, +1
        if kind == "face":
            fid, sd = args[0], args[1]
            tool = self._tool(fid)
            axis, sign = sd[1], (+1 if sd[0] == "+" else -1)
            if len(args) == 3:   # explicit coordinate (stepped bodies)
                coord = float(args[2]) * self.k
            else:
                bb = tool.BoundingBox()
                coord = (bb.xmax, bb.ymax, bb.zmax)[_idx(axis)] if sign > 0 else (bb.xmin, bb.ymin, bb.zmin)[_idx(axis)]
            return axis, coord + sign * offset * self.k, sign
        raise CompileError(f"{on} can't be a start ref (use plane(...) or face(...))")

    def _tool(self, fid: str) -> cq.Shape:
        if fid not in self.tools:
            raise CompileError(f"ref to {fid}, which has no geometry (not built or skipped)")
        return self.tools[fid]

    def _workplane(self, axis: str, coord: float) -> cq.Workplane:
        name = AXIS_PLANE[axis]
        _, xdir, normal = PLANES[name]
        origin = [0.0, 0.0, 0.0]
        origin[_idx(axis)] = coord
        return cq.Workplane(cq.Plane(origin=tuple(origin), xDir=xdir, normal=normal))

    def _plane_sign(self, axis: str) -> int:
        """+1 if the cq plane normal for this axis points along +axis."""
        return -1 if axis == "Y" else +1

    # -------------------------------------------------------------- apply --
    def _apply(self, fid: str, tool: cq.Shape, op: str) -> None:
        self._apply_inner(fid, tool, op)
        self.volume_after[fid] = round(self.solid.Volume() / self.k ** 3, 9)
        if self.member_bodies:   # weldment: what SolidWorks must match after this feature
            bb = self.solid.BoundingBox()
            self.weld_after[fid] = {
                "bodies": sorted(round(b.Volume() / self.k ** 3, 6) for b in self.member_bodies.values()),
                "bbox": [round(v / self.k, 6) for v in (bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax)]}

    def _apply_inner(self, fid: str, tool: cq.Shape, op: str) -> None:
        self.tools[fid] = tool
        self.order.append(fid)
        if op != "add":
            self.cut_ops.add(fid)
        # Weldment members, as SolidWorks builds them: each member is its own body from the
        # moment it is added, and every later cut reaches every body (UseAutoSelect). A cut
        # made before another member is added does not touch that member (SB18966: the saddle
        # cut in upright D, then tube C sits in it).
        if fid in self.member_of and op == "add":
            self.member_bodies[fid] = tool
        elif op != "add":
            for mfid, body in self.member_bodies.items():
                self.member_bodies[mfid] = body.cut(tool, tol=BOOL_FUZZY_MM).clean()
        if self.solid is None:
            if op != "add":
                raise CompileError(f"{fid}: the first feature must add material")
            self.solid = tool
            bb = tool.BoundingBox()
            self.base = {"fid": fid, "bbox": [round(v / self.k, 9) for v in (
                bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax)]}
        elif op == "add":
            self.solid = self.solid.fuse(tool).clean()
        else:
            before = self.solid.Volume()
            # fuzzy boolean: an exact cut mis-counted a radial hole grazing other geometry as
            # 0.551 in^3 where SolidWorks and point sampling give 0.282 (2N2664 F017, E033)
            self.solid = self.solid.cut(tool, tol=BOOL_FUZZY_MM).clean()
            if self.solid.Volume() >= before - 1e-9:
                raise CompileError(f"{fid}: cut removed no material (check position/direction)")

    def _big(self) -> float:
        if self.solid is None:
            return 1e4
        bb = self.solid.BoundingBox()
        return 4 * max(bb.xlen, bb.ylen, bb.zlen, 1.0)

    # -------------------------------------------------------------- prism --
    def _draw_profile(self, wp, fid: str, profile: dict, axis_coord: Optional[tuple[str, float]]):
        """Draw ``profile`` on the workplane ``wp``; (u, v) are the workplane's own coordinates.
        ``axis_coord`` = (axis, coord) of a base-plane start (a circle then records its axis for
        patterns); None on a datum plane."""
        k = self.k
        shape = profile["shape"]
        if shape == "rect":
            wp = wp.center(profile["u"] * k, profile["v"] * k).rect(
                profile["w"] * k, profile["h"] * k, centered=profile["anchor"] == "center")
        elif shape == "circle":
            wp = wp.center(profile["u"] * k, profile["v"] * k).circle(profile["d"] * k / 2)
            if axis_coord is not None:
                self.axes[fid] = (self._point(axis_coord[0], axis_coord[1], profile["u"] * k, profile["v"] * k), axis_coord[0])
        elif shape == "slot":
            wp = wp.center(profile["u"] * k, profile["v"] * k).slot2D(
                (profile["length"] + profile["width"]) * k, profile["width"] * k, profile["angle"])
        elif shape == "polygon":
            wp = wp.polyline([(u * k, v * k) for u, v in profile["points"]]).close()
        elif shape == "path":
            # lines and arcs (spec 2026-11-16-ir-path-profile-design.md): each arc through its
            # midpoint, found from the centre, the start radius and the direction
            su, sv = profile["start"]
            wp = wp.moveTo(su * k, sv * k)
            prev = (su, sv)
            for seg in profile["segments"]:
                eu, ev = seg["to"]
                if seg["kind"] == "arc":
                    m = arc_midpoint(prev, (eu, ev), seg["center"], seg.get("cw", False))
                    wp = wp.threePointArc((m[0] * k, m[1] * k), (eu * k, ev * k))
                else:
                    wp = wp.lineTo(eu * k, ev * k)
                prev = (eu, ev)
            wp = wp.close()
        elif shape == "tube":
            w, h, t = profile["w"], profile["h"], profile["t"]
            if not 0 < 2 * t < min(w, h):
                raise CompileError(f"{fid}: tube wall {t} doesn't fit a {w} x {h} section")
            cu, cv = profile["u"], profile["v"]
            if profile["anchor"] == "corner":
                cu, cv = cu + w / 2, cv + h / 2
            wp = wp.center(cu * k, cv * k).rect(w * k, h * k).rect((w - 2 * t) * k, (h - 2 * t) * k)
        else:
            raise CompileError(f"{fid}: unknown profile {shape}")
        return wp

    # --------------------------------------------------------------- datum --
    @_guarded
    def datum(self, fid: str, *, base: str, tilt: str, angle: float, through: tuple) -> None:
        """A reference plane tilted off a base plane (IR ``datum``; see model.datum_frame). Adds no
        material: later prisms start on it (``on='datum(F###)'``), sketching in its local (u, v)."""
        origin, u, v, n = datum_frame(base, tilt, angle, tuple(through))
        self.datums[fid] = {"origin": tuple(c * self.k for c in origin), "u": u, "v": v, "n": n,
                            "base": base, "tilt": tilt, "angle": angle,
                            "through": tuple(through)}
        self.notes[fid] = f"datum plane {angle:g} deg off {base} toward {tilt}"

    def _datum_plane(self, ref: str) -> dict:
        fid = parse_ref(ref)[1][0]
        if fid not in self.datums:
            raise CompileError(f"ref to datum {fid}, which was not built or was skipped")
        return self.datums[fid]

    def _prism_on_datum(self, fid: str, on: str, offset: float, profile: dict, depth, op: str,
                        taper: float, side: str) -> None:
        """A prism sketched on a datum plane: (u, v) are local to the plane, add and cut both go along
        the plane's +normal for ``depth`` (a finite length; there is no 'thru' along a tilted axis)."""
        d = self._datum_plane(on)
        if abs(offset) > 1e-12:
            raise CompileError(f"{fid}: a feature on a datum plane starts at it (offset 0)")
        if depth == "thru":
            raise CompileError(f"{fid}: depth 'thru' is not defined along a datum's normal")
        if taper or side != "inside":
            raise CompileError(f"{fid}: taper / outside cuts are not supported on a datum plane")
        k = self.k
        wp = cq.Workplane(cq.Plane(origin=d["origin"], xDir=d["u"], normal=d["n"]))
        wp = self._draw_profile(wp, fid, profile, None)
        tool = wp.extrude(depth * k).val()
        self.starts[fid] = {"datum": parse_ref(on)[1][0], "axis": None, "coord": 0.0, "dir": 1,
                            "thru": False}
        self._apply(fid, tool, op)

    @_guarded
    def prism(self, fid: str, *, on: str, offset: float, profile: dict, depth, op: str,
              member: str = "", taper: float = 0.0, side: str = "inside") -> None:
        if member:
            self.member_of[fid] = member
        if parse_ref(on)[0] == "datum":
            return self._prism_on_datum(fid, on, offset, profile, depth, op, taper, side)
        axis, coord, outward = self._start(on, offset)
        is_face0 = parse_ref(on)[0] == "face"
        self.starts[fid] = {"axis": axis, "coord": round(coord / self.k, 9),
                            "dir": (outward if (op == "add" or not is_face0) else -outward),
                            "thru": depth == "thru"}
        wp = self._draw_profile(self._workplane(axis, coord), fid, profile, (axis, coord))
        k = self.k
        # From a face: add goes outward, cut goes into the material. From a base plane
        # there is no "outward", so both go along +normal (offset sets the start).
        is_face = parse_ref(on)[0] == "face"
        direction = outward if (op == "add" or not is_face) else -outward
        ps = self._plane_sign(axis)
        if depth == "thru":
            if op == "add":
                raise CompileError(f"{fid}: depth 'thru' is only valid for a cut")
            if taper:
                raise CompileError(f"{fid}: a tapered prism needs a depth")
            big = self._big()
            tool = wp.extrude(big, both=True).val()
            dist = None
        else:
            dist = depth * k * direction * ps
            # taper: + shrinks the outline going deeper (CadQuery's own sign, along the extrusion)
            tool = (wp.extrude(dist, taper=taper) if taper else wp.extrude(dist)).val()
        if side == "outside":
            if op != "cut":
                raise CompileError(f"{fid}: side 'outside' is only valid for a cut")
            # everything over the same depth range that is NOT inside the profile
            big = self._big()
            slab = self._workplane(axis, coord).rect(2 * big, 2 * big)
            slab = (slab.extrude(big, both=True) if dist is None else slab.extrude(dist)).val()
            tool = slab.cut(tool)
        self._apply(fid, tool, op)

    def _point(self, axis: str, coord: float, u: float, v: float) -> tuple[float, float, float]:
        if axis == "Z":
            return (u, v, coord)
        if axis == "Y":
            return (u, coord, v)
        return (coord, u, v)

    # --------------------------------------------------------- structural --
    @_guarded
    def structural(self, fid: str, *, start: tuple, end: tuple, plane: str, profile: str,
                   section: Optional[dict], member: str = "") -> None:
        """A weldment structural member (spec 2026-11-29): the tube section, centered on the line,
        swept straight from ``start`` to ``end`` (square-cut ends, as SolidWorks builds one
        Structural Member per line). Section ``w`` across the line in the layout plane, ``h`` along
        the plane's normal (pipeline/ir/sections.py)."""
        if section is None:
            raise CompileError(f"{fid}: no reference cross-section for {profile} "
                               "(add the size to pipeline/ir/sections.py after reading it in SolidWorks)")
        k = self.k
        a, b = cq.Vector(*start) * k, cq.Vector(*end) * k
        length = (b - a).Length
        if length < TOL:
            raise CompileError(f"{fid}: the layout line has zero length")
        d = (b - a) / length
        normal = cq.Vector(*AXES[PLANES[plane][0]])
        if abs(d.dot(normal)) > 1e-9:
            raise CompileError(f"{fid}: the line leaves the {plane} layout plane")
        across = normal.cross(d)
        w, h, t, ro, ri = (section[n] * k for n in ("w", "h", "t", "ro", "ri"))
        if not 0 < 2 * t < min(w, h):
            raise CompileError(f"{fid}: tube wall {section['t']} doesn't fit a {section['w']} x {section['h']} section")

        def rounded(sw, sh, r):
            body = cq.Workplane("XY").rect(sw, sh).extrude(length)
            return (body.edges("|Z").fillet(r) if r > 0 else body).val()

        local = rounded(w, h, ro).cut(rounded(w - 2 * t, h - 2 * t, ri))
        # local x = across, y = the layout normal, z = along the line, origin at the start point
        tool = local.moved(cq.Location(cq.Plane(origin=a, xDir=across, normal=d)))
        self.member_of[fid] = member or fid
        ax = PLANES[plane][0]
        self.starts[fid] = {"axis": ax, "coord": round(start[_idx(ax)], 9), "structural": True,
                            "length": round(length / k, 9)}
        self._apply(fid, tool, "add")

    # ------------------------------------------------------------ revolve --
    @_guarded
    def revolve(self, fid: str, *, outer: list, inner: list, op: str, member: str = "") -> None:
        if member:
            self.member_of[fid] = member
        if self.origin_kind != "axis_end":
            raise CompileError(f"{fid}: revolve about axis(part) needs frame origin_kind 'axis_end'")
        k = self.k
        o = [(r * k, z * k) for z, r in outer]
        if inner:
            i = [(r * k, z * k) for z, r in inner]
            if abs(i[0][1] - o[0][1]) > TOL or abs(i[-1][1] - o[-1][1]) > TOL:
                raise CompileError(f"{fid}: inner and outer stations must start and end at the same z")
            pts = o + list(reversed(i))
        else:
            pts = [(0.0, o[0][1])] + o + [(0.0, o[-1][1])]
        pts = [p for n, p in enumerate(pts) if n == 0 or (abs(p[0] - pts[n - 1][0]) > TOL or abs(p[1] - pts[n - 1][1]) > TOL)]
        wp = cq.Workplane(cq.Plane(origin=(0, 0, 0), xDir=(1, 0, 0), normal=(0, -1, 0)))
        tool = wp.polyline(pts).close().revolve(360, (0, 0, 0), (0, 1, 0)).val()
        self.axes[fid] = ((0.0, 0.0, 0.0), "Z")
        self._apply(fid, tool, op)

    # --------------------------------------------------------------- hole --
    @_guarded
    def hole(self, fid: str, *, on: str, u: float, v: float, spec: dict) -> None:
        if parse_ref(on)[0] == "wall":
            return self._radial_hole(fid, on, u, v, spec)
        axis, coord, outward = self._start(on, 0.0)
        k = self.k
        into = -outward if parse_ref(on)[0] == "face" else +1
        start = self._point(axis, coord, u * k, v * k)
        self.starts[fid] = {"axis": axis, "coord": round(coord / k, 9), "dir": into}
        d = spec["d"] * k
        dvec = [0.0, 0.0, 0.0]
        dvec[_idx(axis)] = float(into)
        dirv = cq.Vector(*dvec)
        if spec["type"] == "csink" and not spec.get("csink_d"):
            raise CompileError(f"{fid}: a countersink needs csink_d (the diameter at the face)")
        lead = 0.0   # how far outside the face the drill starts; a counterbore starts there too
        if spec["type"] == "thru" or spec.get("depth") is None:  # null depth = through (".750-10 TAP THRU")
            big = self._big()
            if self.member_of and parse_ref(on)[0] == "face":
                lead = THRU_LEAD_MM
                # Weldments only: from a face, into the material only. Both ways also drilled
                # the members welded on the face's outer side (SB18966's base holes went up
                # through the tube). Single-body parts keep the both-ways cut: their plans and
                # SolidWorks' direction-proof through cuts already agree on it (30 verified
                # parts changed when this applied to everything, 2026-11-09).
                tool = cq.Solid.makeCylinder(d / 2, big + THRU_LEAD_MM, cq.Vector(*start) - dirv * THRU_LEAD_MM, dirv)
            else:
                tool = cq.Solid.makeCylinder(d / 2, 2 * big, cq.Vector(*start) - dirv * big, dirv)
        elif spec["type"] in ("blind", "tapped", "cbore", "csink"):
            tool = cq.Solid.makeCylinder(d / 2, spec["depth"] * k, cq.Vector(*start), dirv)
        else:
            raise CompileError(f"{fid}: hole type {spec['type']} is not supported yet")
        if spec["type"] == "cbore":
            # from the drill's own start: a counterbore cap on the face, 0.01 mm from the drill's
            # cap (= the fuzzy tolerance), made the weldment through-counterbore cut a null shape
            # (SB18461's six .750 SHCS counterbores, E049)
            cb = cq.Solid.makeCylinder(spec["cbore_d"] * k / 2, spec["cbore_depth"] * k + lead,
                                       cq.Vector(*start) - dirv * lead, dirv)
            tool = tool.fuse(cb).clean()
        if spec["type"] == "csink":
            # a cone of the included angle, csink_d wide at the start face, narrowing into the
            # material; it starts ``ext`` outside the face so no cone face lies on the part face
            half = math.radians((spec.get("csink_angle") or CSINK_ANGLE_DEFAULT[self.units]) / 2)
            R = spec["csink_d"] * k / 2
            if R <= d / 2:
                raise CompileError(f"{fid}: countersink diameter is not larger than the hole")
            ext = R
            cone = cq.Solid.makeCone(R + ext * math.tan(half), 0.0, R / math.tan(half) + ext,
                                     cq.Vector(*start) - dirv * ext, dirv)
            tool = tool.fuse(cone).clean()
        self.axes[fid] = (start, axis)
        self.holes[fid] = [{"center_mm": list(start), "axis": axis, "into": into, "d_mm": d,
                            "spec": spec}]
        self._apply(fid, tool, "cut")

    def _radial_hole(self, fid: str, on: str, u: float, v: float, spec: dict) -> None:
        """Radial hole (spec 2026-10-28-radial-holes-design.md): from wall(F, r) toward the part
        axis, u = angle in degrees from +X about +Z, v = axial station z. Not added to
        self.holes (measure_holes assumes X/Y/Z holes); verified by volume like any feature."""
        _, args = parse_ref(on)
        if self.origin_kind != "axis_end":
            raise CompileError(f"{fid}: a radial hole needs frame origin_kind 'axis_end'")
        if len(args) != 2:
            raise CompileError(f"{fid}: a radial hole needs the wall radius: wall(F, r)")
        if spec["type"] in ("cbore", "csink"):
            raise CompileError(f"{fid}: radial {spec['type']} holes are not supported yet")
        k = self.k
        r, z, th = float(args[1]) * k, v * k, math.radians(u)
        out = cq.Vector(math.cos(th), math.sin(th), 0.0)
        big = self._big()
        thru = spec["type"] == "thru" or spec.get("depth") is None
        length = 2 * big if thru else big + spec["depth"] * k
        start = out * (big if thru else r + big) + cq.Vector(0.0, 0.0, z)
        tool = cq.Solid.makeCylinder(spec["d"] * k / 2, length, start, out * -1)
        self.starts[fid] = {"radial": True, "angle": u, "z": v, "r": float(args[1]),
                            "depth": None if thru else spec["depth"]}
        self._apply(fid, tool, "cut")

    # ------------------------------------------------------------ pattern --
    @_guarded
    def pattern(self, fid: str, *, seed: str, mode: str, count: int, pitch: float, dir: str,
                count2: int, pitch2: float, dir2: str, axis: str, step, skip: list[int], op: str) -> None:
        tool = self._tool(seed)
        k = self.k
        copies = []
        if mode in ("linear", "grid"):
            d1 = cq.Vector(*AXES[dir[1]]) * (1 if dir[0] == "+" else -1)
            d2 = cq.Vector(*AXES[dir2[1]]) * (1 if dir2[0] == "+" else -1)
            n2 = count2 if mode == "grid" else 1
            n = 0
            for j in range(n2):
                for i in range(count):
                    if (i, j) != (0, 0) and n not in skip:
                        copies.append(tool.translate(d1 * (i * pitch * k) + d2 * (j * pitch2 * k)))
                    n += 1
        else:
            kind, args = parse_ref(axis)
            if args[0] == "part":
                if self.origin_kind != "axis_end":
                    raise CompileError(f"{fid}: axis(part) needs frame origin_kind 'axis_end'")
                p0, ax = (0.0, 0.0, 0.0), "Z"
            else:
                if args[0] not in self.axes:
                    raise CompileError(f"{fid}: {axis} has no axis (not a revolve, circle or hole)")
                p0, ax = self.axes[args[0]]
            ang = 360.0 / count if step == "equal" else float(step)
            for i in range(1, count):
                if i not in skip:
                    copies.append(tool.rotate(cq.Vector(*p0), cq.Vector(*p0) + cq.Vector(*AXES[ax]), ang * i))
        if not copies:
            raise CompileError(f"{fid}: pattern produced no instances")
        merged = copies[0]
        for c in copies[1:]:
            merged = merged.fuse(c)
        if seed in self.holes:
            base = self.holes[seed][0]
            inst = []
            for c in copies:
                bb = c.BoundingBox()
                ctr = [(bb.xmin + bb.xmax) / 2, (bb.ymin + bb.ymax) / 2, (bb.zmin + bb.zmax) / 2]
                ctr[_idx(base["axis"])] = base["center_mm"][_idx(base["axis"])]
                inst.append({**base, "center_mm": ctr})
            self.holes[fid] = inst
        self._apply(fid, merged, op)

    # ------------------------------------------------------------ edge_op --
    def _faces_for(self, ref: str) -> list:
        kind, args = parse_ref(ref)
        faces = self.solid.Faces()
        if kind == "face":
            sd = args[1]
            axis, coord, _ = self._start(ref, 0.0)
            want = cq.Vector(*AXES[axis]) * (1 if sd[0] == "+" else -1)
            # a cut's +X wall faces -X, into the pocket (2N2664 F023); its +Z opening is the
            # surrounding material's +Z face: for a cut, either normal at that coordinate
            wants = (want, want * -1) if args[0] in self.cut_ops else (want,)
            out = []
            for f in faces:
                if f.geomType() != "PLANE":
                    continue
                n = f.normalAt()
                c = f.Center()
                if any((n - w).Length < 1e-6 for w in wants) and abs((c.x, c.y, c.z)[_idx(axis)] - coord) < TOL * 10:
                    out.append(f)
            return out
        if kind == "plane":
            axis = PLANES[args[0]][0]
            return [f for f in faces if f.geomType() == "PLANE" and abs((lambda c: (c.x, c.y, c.z))(f.Center())[_idx(axis)]) < TOL * 10]
        if kind == "wall":
            tool = self._tool(args[0])
            radius = float(args[1]) * self.k if len(args) == 2 else None
            out = []
            for f in faces:
                if f.geomType() == "PLANE":
                    continue
                if radius is not None and not _has_radius(f, radius):
                    continue
                # Two probes, either may land on the tool: positionAt (on the surface; a revolved face's
                # Center() is on the axis) and the middle of the face's own UV bounds. positionAt can
                # fall OUTSIDE a face a later cut trimmed (the foot of a column split by a neck cut,
                # inclined_branch_base_plate F013 2026-12-09: z 18.55 for a face spanning 19.05-44.45).
                probes = [f.positionAt(0.5, 0.5)]
                try:
                    u0, u1, v0, v1 = f._uvBounds()
                    p = f._geomAdaptor().Value((u0 + u1) / 2, (v0 + v1) / 2)
                    probes.append(cq.Vector(p.X(), p.Y(), p.Z()))
                except Exception:   # noqa: BLE001 - a surface type without bounds keeps the first probe
                    pass
                if any(cq.Vertex.makeVertex(c.x, c.y, c.z).distance(tool) < TOL * 10 for c in probes):
                    out.append(f)
            if radius is not None and any(f.geomType() == "CYLINDER" for f in out):
                out = [f for f in out if f.geomType() == "CYLINDER"]   # cone rims only as a fallback
            return out
        raise CompileError(f"{ref} can't be used in an edge query")

    def _turned_corner_edges(self, kind: str) -> list:
        """Still-sharp circular edges coaxial with the part axis whose corner is ``kind``
        ('convex' = an outside corner, 'concave' = an inside corner). Decided in the profile
        half-plane through the edge: of four points diagonally around the corner, 1 inside the
        material = convex, 3 = concave, 2 = rounded/tangent (skipped). A hole or slot can sit at
        one angle, so up to three angles are tried and the first clear answer is kept."""
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        if self.origin_kind != "axis_end":
            raise CompileError("edges(convex|concave) is for turned parts (frame origin_kind 'axis_end')")
        eps, out = 0.1, []                                   # mm
        for e in self.solid.Edges():
            if e.geomType() != "CIRCLE":
                continue
            c = BRepAdaptor_Curve(e.wrapped).Circle()
            loc, ax = c.Location(), c.Axis().Direction()
            if abs(abs(ax.Z()) - 1) > 1e-6 or math.hypot(loc.X(), loc.Y()) > TOL * 10:
                continue                                     # not coaxial with the part axis
            r0, z0 = c.Radius(), loc.Z()
            for phi in (0.37, 2.46, 4.55):                   # radians, away from the usual 90-deg hole layouts
                cs, sn = math.cos(phi), math.sin(phi)
                n = sum(self.solid.isInside(cq.Vector((r0 + dr) * cs, (r0 + dr) * sn, z0 + dz), 1e-4)
                        for dr in (-eps, eps) for dz in (-eps, eps))
                if n in (1, 3):
                    if (n == 1) == (kind == "convex"):
                        out.append(e)
                    break
        return out

    @_guarded
    def edge_op(self, fid: str, *, operation: str, size: float, angle: float, edges: list[str]) -> None:
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        targets = []
        for q in edges:
            if edge_selector(q):
                found = self._turned_corner_edges(edge_selector(q))
                if not found:
                    raise CompileError(f"{fid}: {q} matched no edges")
                targets += [e for e in found if not any(e.isSame(t) for t in targets)]
                continue
            a, b = parse_edge_query(q)
            fa, fb = self._faces_for(a), self._faces_for(b)
            # two DISTINCT faces: wall(F001) also matches wall(F001,r), and a cylinder's seam
            # is an edge "between" the face and itself (4C1229 F004)
            found = [e for x in fa for e in x.Edges()
                     if any(e.isSame(y) for g in fb if not g.isSame(x) for y in g.Edges())]
            if not found:
                raise CompileError(f"{fid}: {q} matched no edges")
            for e in found:
                if not any(e.isSame(t) for t in targets):
                    targets.append(e)
        k = self.k
        d2 = size * k * math.tan(math.radians(angle))

        def treat(solid, es):
            if operation == "fillet":
                return solid.fillet(size * k, es)
            return solid.chamfer(size * k, None if abs(angle - 45) < 1e-9 else d2, es)

        selector = next((edge_selector(q) for q in edges if edge_selector(q)), None)

        def sane(before, after, es) -> bool:
            """One valid solid, changed the right way by no more than a ring of that size holds:
            a chamfer removes, an inside-corner fillet adds (2N2664: one bad fillet took 2.3 in^3)."""
            if not after.isValid() or len(after.Solids()) != 1:
                return False
            dv = after.Volume() - before.Volume()
            cap = sum(2 * math.pi * BRepAdaptor_Curve(e.wrapped).Circle().Radius() for e in es) * (size * k) ** 2
            want = 1 if (operation == "fillet" and selector == "concave") else -1
            return dv * want > 0 and abs(dv) <= 1.5 * cap

        try:
            new, done = treat(self.solid, targets), targets
            if selector and not sane(self.solid, new, targets):
                raise CompileError("the multi-edge operation gave an implausible solid")
        except Exception:
            if not selector:
                raise
            # a general note covers many edges, and one that can't take it (next to a hole,
            # too short) sinks a single multi-edge operation: apply edge by edge, keep what works,
            # re-finding each edge by its midpoint (edges are renumbered after every change)
            mids = [e.positionAt(0.5) for e in targets]
            new, done = self.solid, []
            for m in mids:
                hit = [e for e in new.Edges() if e.geomType() == "CIRCLE" and e.distance(cq.Vertex.makeVertex(m.x, m.y, m.z)) < 1e-4]
                if not hit:
                    continue
                try:
                    cand = treat(new, hit[:1])
                except Exception:
                    continue
                if sane(new, cand, hit[:1]):
                    new = cand
                    done.append(hit[0])
            if not done:
                raise CompileError(f"{fid}: no edge could take the {operation}")
            self.notes[fid] = f"{len(done)} of {len(targets)} edges (the rest can't take it)"
        self.edge_points[fid] = [[round(c / k, 6) for c in e.positionAt(0.5).toTuple()] for e in done]
        self.tools[fid] = new
        self.order.append(fid)
        self.solid = new.clean()
        self.volume_after[fid] = round(self.solid.Volume() / k ** 3, 9)

    def contains(self, x: float, y: float, z: float) -> bool:
        """Is the point (drawing units) inside the solid? (tests, Gate 2 probes)"""
        k = self.k
        return self.solid.isInside(cq.Vector(x * k, y * k, z * k))

    def skip(self, fid: str, reason: str) -> None:
        self.skipped[fid] = reason

    # ------------------------------------------------------------ measure --
    def measure_holes(self) -> dict[str, list[dict]]:
        """Each planned hole instance matched to a cylindrical face of the RESULT."""
        out: dict[str, list[dict]] = {}
        cyl = [f for f in self.solid.Faces() if f.geomType() == "CYLINDER"]
        for fid, insts in self.holes.items():
            rows = []
            for h in insts:
                ax = h["axis"]
                i, j = [n for n in range(3) if n != _idx(ax)]
                best = None
                for f in cyl:
                    c = _cylinder(f)
                    r, loc, dirn = c.Radius(), c.Location(), c.Axis().Direction()
                    p = (loc.X(), loc.Y(), loc.Z())
                    if abs(abs((dirn.X(), dirn.Y(), dirn.Z())[_idx(ax)]) - 1) > 1e-6:
                        continue
                    dist = math.hypot(p[i] - h["center_mm"][i], p[j] - h["center_mm"][j])
                    if abs(2 * r - h["d_mm"]) < 1e-3 and dist < 1e-3 and (best is None or dist < best[0]):
                        bb = f.BoundingBox()
                        best = (dist, [p[i], p[j]], 2 * r, (bb.xlen, bb.ylen, bb.zlen)[_idx(ax)])
                k = self.k
                rows.append({
                    "planned_center": [round(h["center_mm"][i] / k, 6), round(h["center_mm"][j] / k, 6)],
                    "planned_d": round(h["d_mm"] / k, 6),
                    "measured": best is not None,
                    "center": [round(best[1][0] / k, 6), round(best[1][1] / k, 6)] if best else None,
                    "d": round(best[2] / k, 6) if best else None,
                    "depth": round(best[3] / k, 6) if best else None,
                    "axis": ax,
                })
            out[fid] = rows
        return out

    def weldment_members(self) -> dict[str, Any]:
        """Weldment bodies for the SolidWorks per-body check: each member's final volume (its
        add tool as cut by every LATER cut, see _apply_inner) and any overlap between the
        finished members. Welded members touch but never overlap; an overlap would make
        SolidWorks' separate bodies sum to more than the fused reference, so it is reported.
        Edge treatments (fillets, chamfers) are not applied to member bodies."""
        k3 = self.k ** 3
        built = [(fid, m) for fid, m in self.member_of.items() if fid in self.member_bodies]
        rows = [{"fid": fid, "member": m, "volume": round(self.member_bodies[fid].Volume() / k3, 6)}
                for fid, m in built]
        overlaps = []
        for i, (a, _) in enumerate(built):
            for b, _ in built[i + 1:]:
                v = self.member_bodies[a].intersect(self.member_bodies[b]).Volume() / k3
                if v > 1e-6:
                    overlaps.append({"a": a, "b": b, "volume": round(v, 6)})
        return {"bodies": rows, "overlaps": overlaps, "after": self.weld_after}

    def feature_map(self) -> dict[str, Any]:
        bb = self.solid.BoundingBox()
        k = self.k
        extra = {"weldment": self.weldment_members()} if self.member_of else {}
        return extra | {
            "part": self.part, "units": self.units, "origin_kind": self.origin_kind,
            "bbox": [round(v / k, 6) for v in (bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax)],
            "volume": round(self.solid.Volume() / k ** 3, 6),
            "volume_mm3": round(self.solid.Volume(), 3),
            "features": self.order,
            "skipped": self.skipped,
            "holes": self.measure_holes(),
            "edge_points": self.edge_points,
            "starts": self.starts,
            "datums": {fid: {k2: v for k2, v in d.items() if k2 in ("base", "tilt", "angle", "through")}
                       for fid, d in self.datums.items()},
            "volume_after": self.volume_after,
            "base": self.base,
        }

    def finish(self, out_dir: Optional[str] = None) -> dict[str, Any]:
        if self.solid is None:
            raise CompileError("plan produced no solid")
        fmap = self.feature_map()
        if out_dir:
            out = Path(out_dir)
            out.mkdir(parents=True, exist_ok=True)
            wp = cq.Workplane().add(self.solid)
            cq.exporters.export(wp, str(out / "reference.step"))
            # A tessellated copy of the same reference solid, for viewers that cannot read
            # STEP. Named "prevalidation" because it is the CadQuery reference, not the
            # SolidWorks part: it exists even when SolidWorks never ran, and a later native
            # build writes its own .stl alongside. Best effort — a mesher failure must never
            # lose the STEP we just wrote.
            try:
                cq.exporters.export(wp, str(out / "prevalidation.stl"))
            except Exception as e:  # pragma: no cover - mesher-specific
                print(f"warning: could not export prevalidation.stl: {e}", file=sys.stderr)
            (out / "feature_map.json").write_text(json.dumps(fmap, indent=2), encoding="utf-8")
        return fmap


def arc_midpoint(start, end, center, cw: bool) -> tuple[float, float]:
    """The midpoint of the arc from ``start`` to ``end`` about ``center`` (counterclockwise unless
    ``cw``), at the start's radius. A full turn is not an arc (use a circle)."""
    a0 = math.atan2(start[1] - center[1], start[0] - center[0])
    a1 = math.atan2(end[1] - center[1], end[0] - center[0])
    sweep = (a1 - a0) % (2 * math.pi)
    if cw:
        sweep -= 2 * math.pi
    if abs(sweep) < 1e-12 or abs(abs(sweep) - 2 * math.pi) < 1e-12:
        raise CompileError(f"arc from {start} to {end} about {center} has no sweep")
    r = math.dist(start, center)
    am = a0 + sweep / 2
    return center[0] + r * math.cos(am), center[1] + r * math.sin(am)
