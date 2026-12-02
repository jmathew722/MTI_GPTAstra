"""Feature location chart for generated public-demo drawings ($0; no SolidWorks).

The model dimensions SolidWorks inserts into a generated drawing are each feature's own sketch
dimensions: sizes and some spacings, but often no position from a datum (MTC_PLATE asked 22
"what locates this?" questions, MTC_COVER's main opening stayed solid). Real shop drawings
solve this with a tabulated chart (a hole chart). This computes one, exactly, from the 3D model:

  removed material = the part's bounding stock minus the part; each separate region is a
  feature. Round regions are holes (centre, diameter(s), depth or THRU); the rest are openings,
  pockets, slots and steps (X/Y/Z extents). Thin slivers along edges (fillets, chamfers, edge
  breaks) are left out.

Frame (stated on the drawing): X right and Y up as in the FRONT view, origin at the part's
lower-left corner in that view; depth Z measured from the front face (the face toward the
viewer of the front view) into the part.
"""
from __future__ import annotations

from dataclasses import dataclass, field

SLIVER = 0.03          # a region thinner than this share of the stock in two axes is an edge treatment
MIN_VOLUME = 2e-4      # regions smaller than this share of the stock volume are ignored
ROUND_TOL = 0.02       # relative tolerance for "round" (diameter matches both cross extents)
DIA = "<MOD-DIAM>"     # the diameter symbol in a SolidWorks note
CORNER_FILL = 0.6      # a region on 2+ outside faces filling less of its box is a round/chamfer
                       # (a corner round fills ~0.21, a chamfer 0.5; a square notch fills 1.0)
MAX_ROWS = 60
MARK_MIN = 4           # this many small, shallow pockets at one depth are engraved text: one row
MARK_SIZE = 0.1        # "small": under this share of the stock in X and in Y


@dataclass
class Row:
    kind: str                      # HOLE | OPENING | STEP | MARKING
    x: tuple[float, float]         # extent (or centre twice for a hole), drawing units
    y: tuple[float, float]
    z: tuple[float, float]         # depth from the front face
    thru: bool = False
    diameters: list[float] = field(default_factory=list)
    axis: str = ""
    span: tuple[float, float] = (0.0, 0.0)   # side holes: extent along their axis (X or Y)


def _fmt(v: float, metric: bool) -> str:
    return f"{v:.1f}" if metric else f"{v:.3f}"


FULL_TURN = 0.8       # a hole's cylinder faces cover at least this share of a full circle


def holes(shape, k: float, lo, bb) -> list[Row]:
    """Holes from the part's own concave cylinder faces: robust when the removed material around
    them is all connected (MTC_COVER's rebated lip joined every hole into one region). Coaxial
    faces are one hole (a counterbore lists both diameters); partial cylinders (fillets, the
    round ends of slots) cover less than FULL_TURN of a circle and are not holes."""
    import math

    import cadquery as cq
    from pipeline.ir.cq_runtime import _cylinder

    groups: dict[tuple, dict] = {}
    for f in shape.Faces():
        if f.geomType() != "CYLINDER":
            continue
        c = _cylinder(f)
        d, p = c.Axis().Direction(), c.Axis().Location()
        axis = max("XYZ", key=lambda a: abs({"X": d.X(), "Y": d.Y(), "Z": d.Z()}[a]))
        i = "XYZ".index(axis)
        if abs([d.X(), d.Y(), d.Z()][i]) < 0.999:          # only holes along a view axis
            continue
        fb = f.BoundingBox()
        lo_ax, hi_ax = [(fb.xmin, fb.xmax), (fb.ymin, fb.ymax), (fb.zmin, fb.zmax)][i]
        centre = [p.X(), p.Y(), p.Z()]
        centre[i] = (lo_ax + hi_ax) / 2
        if shape.isInside(cq.Vector(*centre), 1e-6):       # convex: a boss, not a hole
            continue
        key = (axis,) + tuple(round(centre[j], 3) for j in range(3) if j != i)
        g = groups.setdefault(key, {"axis": axis, "centre": centre, "span": [lo_ax, hi_ax], "cyl": {}})
        g["span"] = [min(g["span"][0], lo_ax), max(g["span"][1], hi_ax)]
        r = round(c.Radius(), 4)
        a = g["cyl"].setdefault(r, [0.0, hi_ax - lo_ax])
        a[0] += f.Area()
        a[1] = max(a[1], hi_ax - lo_ax)
    out = []
    ext = (bb.xlen, bb.ylen, bb.zlen)
    for g in groups.values():
        full = [r for r, (area, h) in g["cyl"].items() if h > 0 and area >= FULL_TURN * 2 * math.pi * r * h]
        if not full:
            continue
        i = "XYZ".index(g["axis"])
        c = g["centre"]
        thru = abs((g["span"][1] - g["span"][0]) - ext[i]) <= 1e-3 * ext[i]
        cx, cy = (c[0] - lo[0]) / k, (c[1] - lo[1]) / k
        span = (0.0, 0.0)
        if g["axis"] == "Z":
            rz = ((bb.zmax - g["span"][1]) / k, (bb.zmax - g["span"][0]) / k)
        else:
            rz = ((bb.zmax - c[2]) / k,) * 2
            span = ((g["span"][0] - lo[i]) / k, (g["span"][1] - lo[i]) / k)
        out.append(Row("HOLE", (cx, cx), (cy, cy), rz, thru, sorted(2 * r / k for r in full), g["axis"], span))
    return out


def _is_hole_material(rows: list[Row], rx, ry, rz) -> bool:
    """A removed region that is exactly a charted hole (any axis): its two cross extents equal
    the hole's largest diameter and its box contains the hole's centre line."""
    for h in rows:
        if h.kind != "HOLE":
            continue
        d = max(h.diameters)
        ok = lambda span: abs((span[1] - span[0]) - d) <= ROUND_TOL * d   # noqa: E731
        if h.axis == "Z" and ok(rx) and ok(ry) and rx[0] <= h.x[0] <= rx[1] and ry[0] <= h.y[0] <= ry[1]:
            return True
        if h.axis == "X" and ok(ry) and ok(rz) and ry[0] <= h.y[0] <= ry[1] and rz[0] <= h.z[0] <= rz[1]:
            return True
        if h.axis == "Y" and ok(rx) and ok(rz) and rx[0] <= h.x[0] <= rx[1] and rz[0] <= h.z[0] <= rz[1]:
            return True
    return False


def feature_rows(shape, k: float) -> tuple[list[Row], tuple[float, float, float]]:
    """Rows in drawing units (k = mm per drawing unit) and the stock size."""
    import cadquery as cq

    bb = shape.BoundingBox()
    lo = (bb.xmin, bb.ymin, bb.zmin)
    ext = (bb.xlen, bb.ylen, bb.zlen)
    rows: list[Row] = holes(shape, k, lo, bb)
    stock = cq.Solid.makeBox(*ext, pnt=cq.Vector(*lo))
    removed = stock.cut(shape, tol=0.001).clean()
    vstock = stock.Volume()
    for r in removed.Solids():
        rb = r.BoundingBox()
        rext = (rb.xlen, rb.ylen, rb.zlen)
        if r.Volume() < MIN_VOLUME * vstock:
            continue
        if sum(1 for i in range(3) if rext[i] < SLIVER * ext[i]) >= 2:
            continue                                       # fillet / chamfer / edge break along an edge
        rx = ((rb.xmin - lo[0]) / k, (rb.xmax - lo[0]) / k)
        ry = ((rb.ymin - lo[1]) / k, (rb.ymax - lo[1]) / k)
        rz = ((bb.zmax - rb.zmax) / k, (bb.zmax - rb.zmin) / k)   # depth from the front face (max Z)
        if _is_hole_material(rows, rx, ry, rz):
            continue                                       # the material of a hole already charted
        touches = sum(1 for i in range(3) for side in (0, 1)
                      if abs((rb.xmin, rb.ymin, rb.zmin)[i] - lo[i] if side == 0 else
                             (rb.xmax, rb.ymax, rb.zmax)[i] - (lo[i] + ext[i])) < 1e-6 * max(ext))
        fill = r.Volume() / max(rext[0] * rext[1] * rext[2], 1e-12)
        small = sum(1 for i in range(3) if rext[i] < 0.25 * ext[i])
        if touches >= 2 and fill < CORNER_FILL and small >= 2:
            continue                                       # a rounded or chamfered corner / edge
        full_xy = rext[0] >= 0.999 * ext[0] and rext[1] >= 0.999 * ext[1]
        thru = abs(rb.zlen - ext[2]) <= 1e-3 * ext[2]
        rows.append(Row("STEP" if full_xy else "OPENING", rx, ry, rz, thru and not full_xy))
    rows = markings(rows, tuple(e / k for e in ext))
    rows.sort(key=lambda r: ({"HOLE": 0, "OPENING": 1, "MARKING": 2, "STEP": 3}[r.kind], round(r.y[0], 3), round(r.x[0], 3)))
    return rows[:MAX_ROWS], tuple(e / k for e in ext)


def markings(rows: list[Row], stock) -> list[Row]:
    """Engraved lettering ("NIST - MTC CRADA" on the MTC parts) comes out as one pocket per letter:
    16 rows on MTC_PLATE, each read as several dimensions, which pushed the extraction past its
    output limit (2026-11-12). MARK_MIN or more small blind pockets at the same depth are one
    MARKING row: the box around them and the depth."""
    groups: dict[tuple, list[Row]] = {}
    for r in rows:
        if (r.kind == "OPENING" and not r.thru and r.x[1] - r.x[0] < MARK_SIZE * stock[0]
                and r.y[1] - r.y[0] < MARK_SIZE * stock[1]):
            groups.setdefault((round(r.z[0], 2), round(r.z[1], 2)), []).append(r)
    marks = [g for g in groups.values() if len(g) >= MARK_MIN]
    drop = {id(r) for g in marks for r in g}
    out = [r for r in rows if id(r) not in drop]
    for g in marks:
        out.append(Row("MARKING", (min(r.x[0] for r in g), max(r.x[1] for r in g)),
                       (min(r.y[0] for r in g), max(r.y[1] for r in g)), g[0].z))
    return out


def chart_text(rows: list[Row], stock, metric: bool) -> str:
    u = "MM" if metric else "IN"
    f = lambda v: _fmt(v, metric)   # noqa: E731
    lines = [f"FEATURE LOCATION CHART ({u}). X RIGHT, Y UP AS SHOWN IN THE VIEW MARKED \"CHART VIEW\",",
             "FROM THE PART'S LOWER-LEFT CORNER IN THAT VIEW. DEPTH = DISTANCE INTO THE PART FROM THE",
             "FACE TOWARD THE VIEWER OF THAT VIEW.",
             f"STOCK {f(stock[0])} X {f(stock[1])} X {f(stock[2])}"]
    h = o = 0
    for r in rows:
        if r.kind == "HOLE":
            h += 1
            ds = " / ".join(f"{DIA}{f(d)}" for d in r.diameters)
            if r.axis == "Z":
                depth = "THRU" if r.thru else f"DEPTH {f(r.z[0])}-{f(r.z[1])}"
                lines.append(f"H{h}  {ds}  X {f(r.x[0])}  Y {f(r.y[0])}  {depth}")
            else:   # a side hole: drilled along X or Y, located by the other in-view axis and depth
                other = f"Y {f(r.y[0])}" if r.axis == "X" else f"X {f(r.x[0])}"
                run = "THRU" if r.thru else f"{r.axis} {f(r.span[0])}-{f(r.span[1])}"
                lines.append(f"H{h}  {ds}  SIDE HOLE ALONG {r.axis}  {other}  AT DEPTH {f(r.z[0])}  {run}")
        elif r.kind == "MARKING":
            lines.append(f"MARKING (engraved text)  X {f(r.x[0])}-{f(r.x[1])}  Y {f(r.y[0])}-{f(r.y[1])}  "
                         f"DEPTH {f(r.z[0])}-{f(r.z[1])}")
        elif r.kind == "STEP":
            lines.append(f"STEP (material removed around the outside)  DEPTH {f(r.z[0])}-{f(r.z[1])}")
        else:
            o += 1
            depth = "THRU" if r.thru else f"DEPTH {f(r.z[0])}-{f(r.z[1])}"
            lines.append(f"P{o}  X {f(r.x[0])}-{f(r.x[1])}  Y {f(r.y[0])}-{f(r.y[1])}  {depth}")
    return "\n".join(lines)


def snapped(rotation) -> list[list[float]]:
    """The 3x3 of a view transform as a signed permutation (standard views are axis-aligned)."""
    r = [[float(round(v / max(abs(x) for x in rotation[:9]))) for v in rotation[i:i + 3]] for i in (0, 3, 6)]
    det = (r[0][0] * (r[1][1] * r[2][2] - r[1][2] * r[2][1]) - r[0][1] * (r[1][0] * r[2][2] - r[1][2] * r[2][0])
           + r[0][2] * (r[1][0] * r[2][1] - r[1][1] * r[2][0]))
    if abs(abs(det) - 1) > 1e-9:
        raise ValueError(f"view transform is not axis-aligned: {rotation[:9]}")
    return r


def view_matrix(array_data, model_box, view_scale: float, outline) -> list[list[float]]:
    """Which way IView.ModelToViewTransform maps model to view isn't assumed (row- or column-
    major): both readings put the part's box on the sheet (rotation, view scale, translation)
    and the one that lands on the view's outline is kept. Matching the outline's shape alone
    can't tell them apart: the two readings differ by a half turn (MTC_PLATE came out 180° off)."""
    r = snapped(array_data)
    t = array_data[9:12]
    corners = [(x, y, z) for x in (model_box[0], model_box[3]) for y in (model_box[1], model_box[4])
               for z in (model_box[2], model_box[5])]
    best = None
    for m in (r, [list(c) for c in zip(*r)]):
        pts = [[sum(m[i][j] * p[j] for j in range(3)) for i in range(2)] for p in corners]
        lo = [min(p[i] for p in pts) for i in range(2)]
        hi = [max(p[i] for p in pts) for i in range(2)]
        # The sheet scale the transform uses isn't relied on: fit it from the outline, then ask
        # where the model origin must sit for the part to fill the outline. The two readings put
        # it on opposite sides; the one matching the reported translation is the transform.
        s = (outline[2] - outline[0]) / max(hi[0] - lo[0], 1e-12)
        origin = [outline[i] - s * lo[i] for i in range(2)]
        err = abs(origin[0] - t[0]) + abs(origin[1] - t[1])
        if best is None or err < best[0]:
            best = (err, m)
    return best[1]


def in_view_frame(shape, m: list[list[float]]):
    """The shape rotated into a drawing view's frame (X right, Y up, Z toward the viewer). Built
    with gp_Trsf: cq.Matrix -> transformShape rejects even an exact signed permutation
    ("non-orthogonal GTrsf"), and transformGeometry converts to NURBS (drifts ~1%)."""
    import cadquery as cq
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf
    t = gp_Trsf()
    t.SetValues(*m[0], 0.0, *m[1], 0.0, *m[2], 0.0)
    return cq.Shape.cast(BRepBuilderAPI_Transform(shape.wrapped, t, True).Shape())


def chart_for_step(step, metric: bool, matrix=None) -> str:
    """The chart for a STEP model, in a view's frame when ``matrix`` (view_matrix) is given."""
    from pipeline.ir.score import load_one_solid
    shape = load_one_solid(step)
    if matrix is not None:
        shape = in_view_frame(shape, matrix)
    return chart_with_outlines(shape, metric)


# ----------------------------------------------------------------------------------------------
# Pocket outlines by level (2026-11-12). The rows above give a pocket only as a box and a depth,
# and they group removed material by connectivity: on MTC_BOX the side holes and wall slots joined
# the cavity to the material around the outside, so the cavity was reported as "STEP", and
# neither MTC_COVER's nor MTC_BOX's pocket outline was on the drawing (18 and 14 questions, the
# pockets not cut). Here the removed material is sliced at every pocket floor seen from the chart
# view; each slice gives exact outlines (lines and arcs), listed once with the depths they span.

FLOOR_PROBES = 12      # points along the line of sight from a floor to the viewer
SLICE_SAMPLES = 9      # heights tried within a level; the one with the least removed area is
                       # clear of side holes and slots (they only add area)
MAX_CHART_CHARS = 9000
WRAP = 110             # characters per chart line on the sheet; continuation lines are indented


def _floors(shape) -> list[float]:
    """Z of every planar face normal to the view axis that is seen from the front (+Z) or the
    back (-Z): pocket floors and ceilings, steps, the top and bottom. A side slot's flat walls are
    hidden behind material, so they are not levels."""
    import cadquery as cq
    bb = shape.BoundingBox()
    out = {bb.zmin, bb.zmax}
    for face in shape.Faces():
        if face.geomType() != "PLANE":
            continue
        nz = face.normalAt().z
        if abs(nz) < 0.999:
            continue
        end = bb.zmax if nz > 0 else bb.zmin
        # points ON the face: its center of mass can lie off it (a floor around a land, the land
        # in the middle: the centre is under the land)
        u0, u1, v0, v1 = face._uvBounds()
        pts = [face.positionAt(u0 + (u1 - u0) * a, v0 + (v1 - v0) * b)
               for a in (0.1, 0.3, 0.5, 0.7, 0.9) for b in (0.1, 0.3, 0.5, 0.7, 0.9)]
        pts = [p for p in pts if face.distance(cq.Vertex.makeVertex(p.x, p.y, p.z)) < 1e-6] or [face.Center()]
        for c in pts:
            if not any(shape.isInside(cq.Vector(c.x, c.y, c.z + (end - c.z) * i / FLOOR_PROBES), 1e-6)
                       for i in range(1, FLOOR_PROBES)):
                out.add(round(c.z, 6))
                break
    return sorted(out)


def _section(solid, z: float, bb):
    import cadquery as cq
    plane = cq.Face.makePlane(bb.xlen * 3, bb.ylen * 3,
                              basePnt=cq.Vector((bb.xmin + bb.xmax) / 2, (bb.ymin + bb.ymax) / 2, z),
                              dir=cq.Vector(0, 0, 1))
    try:
        return [x for x in solid.intersect(plane).Faces() if x.Area() > 1e-6]
    except Exception:  # noqa: BLE001  an empty or degenerate slice
        return []


def _is_circle(wire) -> bool:
    es = wire.Edges()
    return len(es) == 1 and es[0].geomType() == "CIRCLE"


def _wire_text(wire, lo, k: float, f) -> str:
    """A closed outline in drawing units: FROM x,y then each edge's end point; an arc as
    "ARC R r C cx,cy TO x,y"; a single full circle as "CIRCLE D d C cx,cy"."""
    import cadquery as cq
    from OCP.BRepTools import BRepTools_WireExplorer

    def p(v) -> str:
        return f"{f((v.x - lo[0]) / k)},{f((v.y - lo[1]) / k)}"

    exp = BRepTools_WireExplorer(wire.wrapped)
    edges = []
    while exp.More():
        edges.append(cq.Edge(exp.Current()))
        exp.Next()
    if len(edges) == 1 and edges[0].geomType() == "CIRCLE":
        e = edges[0]
        return f"CIRCLE D{f(2 * e.radius() / k)} C {p(e.arcCenter())}"
    chain = []
    for i, e in enumerate(edges):
        a, b = e.startPoint(), e.endPoint()
        if chain:
            if (chain[-1][2] - a).Length > (chain[-1][2] - b).Length:
                a, b = b, a
        elif len(edges) > 1:
            n = edges[1]
            da = min((a - n.startPoint()).Length, (a - n.endPoint()).Length)
            db = min((b - n.startPoint()).Length, (b - n.endPoint()).Length)
            if da < db:
                a, b = b, a
        chain.append((e, a, b))
    out = [f"FROM {p(chain[0][1])}"]
    for e, a, b in chain:
        if e.geomType() == "CIRCLE":
            # direction of travel a -> b, from the arc's own midpoint: a semicircular lobe is
            # 180 deg either way, so centre and end alone don't fix it (spec 2026-11-16)
            c, m = e.arcCenter(), e.positionAt(0.5)
            turn = (a.x - c.x) * (m.y - c.y) - (a.y - c.y) * (m.x - c.x)
            out.append(f"ARC R{f(e.radius() / k)} C {p(c)} TO {p(b)} {'CCW' if turn > 0 else 'CW'}")
        else:
            out.append(p(b))
    return " > ".join(out)


SLOPE_MIN_AREA = 0.002     # share of the stock's largest side: smaller sloped faces are engraving


def _slopes(shape) -> list[tuple[float, float, float]]:
    """(zmin, zmax, wall angle from the view axis in degrees) of every sloped planar face big
    enough to be a wall: NIST MTC_BOX's flange flares out 21.8 deg over its top 9.43 mm and
    MTC_COVER has 45 deg chamfers. A level slice taken mid-way lost the slope (the box came out
    2.2 mm narrow, 2026-11-16). Cones (countersinks) are charted with their holes."""
    import math
    bb = shape.BoundingBox()
    big = SLOPE_MIN_AREA * max(bb.xlen * bb.ylen, bb.xlen * bb.zlen, bb.ylen * bb.zlen)
    out = []
    for face in shape.Faces():
        if face.geomType() != "PLANE":
            continue
        nz = abs(face.normalAt().z)
        if not 0.02 < nz < 0.98 or face.Area() < big:
            continue
        fb = face.BoundingBox()
        out.append((fb.zmin, fb.zmax, 90.0 - math.degrees(math.acos(nz))))
    return out


def _point_on(face):
    """A point that is on ``face`` (its centre of mass is not, for a ring: it falls in the hole)."""
    import cadquery as cq
    u0, u1, v0, v1 = face._uvBounds()
    for a in (0.5, 0.3, 0.7, 0.1, 0.9, 0.2, 0.8):
        for b in (0.5, 0.3, 0.7, 0.1, 0.9, 0.2, 0.8):
            p = face.positionAt(u0 + (u1 - u0) * a, v0 + (v1 - v0) * b)
            if face.distance(cq.Vertex.makeVertex(p.x, p.y, p.z)) < 1e-6:
                return p
    return face.Center()


def _on_face(point, face) -> bool:
    """Is ``point`` (projected onto ``face``'s plane) on the face itself, not in one of its
    islands? Decides whether a mid-slab slice face is the same feature as a tapered slice face:
    MTC_BOX's cavity lies in its tapered groove's island and must stay; a V-shaped slot's mid
    slice lies on its own tapered face and is skipped (2026-11-16)."""
    import cadquery as cq
    z = face.Center().z
    return face.distance(cq.Vertex.makeVertex(point.x, point.y, z)) < 1e-6


def _box_iou(p, q) -> float:
    """Overlap of two boxes in plan (x, y): pairs a slice's faces with the next slice's. Centre
    distance alone paired MTC_BOX's cavity with its sealing groove (both centred on the part)."""
    w = max(0.0, min(p.xmax, q.xmax) - max(p.xmin, q.xmin))
    h = max(0.0, min(p.ymax, q.ymax) - max(p.ymin, q.ymin))
    inter = w * h
    union = p.xlen * p.ylen + q.xlen * q.ylen - inter
    return inter / union if union > 0 else 0.0


def _same_outline(w1, w2, tol: float = 1e-3) -> bool:
    """Two section outlines are the same wall (not a taper): same enclosed area and box, to a
    small tolerance. Comparing printed text failed: an arc printed R3.18 at one height and R3.17
    at another (MTC_BOX's straight cavity came out "tapered", 2026-11-16)."""
    import cadquery as cq
    try:
        a1, a2 = cq.Face.makeFromWires(w1).Area(), cq.Face.makeFromWires(w2).Area()
    except Exception:  # noqa: BLE001
        return False
    b1, b2 = w1.BoundingBox(), w2.BoundingBox()
    size = max(b1.xlen, b1.ylen, 1e-9)
    return (abs(a1 - a2) <= tol * max(a1, a2) and
            all(abs(p - q) <= tol * size for p, q in ((b1.xmin, b2.xmin), (b1.xmax, b2.xmax),
                                                      (b1.ymin, b2.ymin), (b1.ymax, b2.ymax))))


def _tapered_rows(removed, a, b, sloped, bb, lo, k, f, touches) -> tuple[list[str], list]:
    """A slab with sloped walls: for each outline that CHANGES between just inside the slab's top
    and just inside its bottom, a row with both outlines and the wall angle, plus that outline's
    box (the rest of the slab is charted as usual). Depth runs from the slab's top, nearer the
    viewer, to its bottom."""
    from collections import Counter
    angle = Counter(round(s[2], 2) for s in sloped).most_common(1)[0][0]
    # slices a quarter of the way in from each end: right at the ends, a small edge fillet looked
    # like a taper (MTC_BOX's groove, 2026-11-16). A linear change is exact between any two depths.
    z_top, z_bot = b - 0.25 * (b - a), a + 0.25 * (b - a)
    top = [x for x in _section(removed, z_top, bb) if not (_is_circle(x.outerWire()) and not x.innerWires())]
    bot = [x for x in _section(removed, z_bot, bb) if not (_is_circle(x.outerWire()) and not x.innerWires())]
    d_top, d_bot = f((bb.zmax - z_top) / k), f((bb.zmax - z_bot) / k)
    rows, boxes = [], []
    def ring(x):
        return bool(touches(x) and x.innerWires())
    for ft in top:
        c = ft.Center()
        # pair like with like: the cavity and the outside ring are both centred on the part, so
        # nearest-centre alone matched the cavity to the ring (MTC_BOX, 2026-11-16)
        same = [x for x in bot if ring(x) == ring(ft)]
        fb = max(same, key=lambda x: _box_iou(x.BoundingBox(), ft.BoundingBox()), default=None)
        if fb is None:
            continue
        outside = ring(ft)
        if not outside and any(not _is_circle(w) for w in ft.innerWires()):
            continue        # a pocket that leaves an island: a tapered row has no LEAVE, so cutting
            #               # "inside the outline" would remove the island (MTC_BOX's groove wall)
        wt, wb = (ft.innerWires()[0], fb.innerWires()[0]) if outside else (ft.outerWire(), fb.outerWire())
        if _same_outline(wt, wb):
            continue                                       # a straight wall: charted as usual
        boxes.append("OUTSIDE" if outside else ft)
        if outside:
            rows.append(f"PART OUTLINE TAPERED {_wire_text(wt, lo, k, f)} AT DEPTH {d_top} ; "
                        f"{_wire_text(wb, lo, k, f)} AT DEPTH {d_bot} ; WALLS {angle:.2f} DEG FROM THE VIEW DIRECTION")
        else:
            kind = "NOTCH" if touches(ft) else "POCKET"
            rows.append(f"{kind} TAPERED {_wire_text(wt, lo, k, f)} AT DEPTH {d_top} ; "
                        f"{_wire_text(wb, lo, k, f)} AT DEPTH {d_bot} ; WALLS {angle:.2f} DEG FROM THE VIEW DIRECTION")
    return rows, boxes


def level_rows(shape, k: float, metric: bool) -> list[str]:
    """Outline rows for everything removed from the stock that is not a charted hole: pockets,
    slots, notches, grooves, engraving (one MARKING box), and the part's own outline wherever
    material is removed around the outside. Depth from the face toward the viewer."""
    import cadquery as cq

    def f(v):   # one more place than the hole rows: a 1/8 in (3.175 mm) arc printed as R3.2 with
        # endpoints at 0.1 mm did not close (MTC_COVER, 17 questions, 2026-11-12)
        return f"{v:.2f}" if metric else f"{v:.4f}"

    bb = shape.BoundingBox()
    lo = (bb.xmin, bb.ymin, bb.zmin)
    stock = cq.Solid.makeBox(bb.xlen, bb.ylen, bb.zlen, pnt=cq.Vector(*lo))
    removed = stock.cut(shape, tol=0.001).clean()
    slopes = _slopes(shape)
    levels = sorted(set(_floors(shape)) | {round(z, 6) for s in slopes for z in (s[0], s[1])})
    tol = 1e-4 * max(bb.xlen, bb.ylen)
    found: dict[str, list[list[float]]] = {}       # outline text -> depth ranges
    order: list[str] = []

    def add(text, d0, d1):
        if text not in found:
            found[text] = []
            order.append(text)
        found[text].append([d0, d1])

    def touches(face) -> bool:
        fb = face.BoundingBox()
        return (abs(fb.xmin - bb.xmin) < tol or abs(fb.xmax - bb.xmax) < tol
                or abs(fb.ymin - bb.ymin) < tol or abs(fb.ymax - bb.ymax) < tol)

    for a, b in zip(levels, levels[1:]):
        if b - a < 1e-3:
            continue
        sloped = [s for s in slopes if s[0] <= a + 1e-6 and s[1] >= b - 1e-6]
        changed = []
        if sloped:
            texts, changed = _tapered_rows(removed, a, b, sloped, bb, lo, k, f, touches)
            for text in texts:
                add(text, (bb.zmax - b) / k, (bb.zmax - a) / k)
        best = None
        for t in range(1, SLICE_SAMPLES + 1):
            z = a + (b - a) * t / (SLICE_SAMPLES + 1)
            faces = _section(removed, z, bb)
            area = sum(x.Area() for x in faces)
            if best is None or area < best[0] - 1e-9:
                best = (area, faces)
        d0, d1 = (bb.zmax - b) / k, (bb.zmax - a) / k
        small = []
        for face in best[1]:
            ow = face.outerWire()
            if _is_circle(ow) and not face.innerWires():
                continue                                    # a hole: charted above
            if "OUTSIDE" in changed and touches(face) and face.innerWires():
                continue                                    # the outside ring: charted as tapered
            if changed and any(x != "OUTSIDE" and _on_face(_point_on(face), x) for x in changed):
                continue                                    # the same face, charted as tapered above
            if touches(face) and face.innerWires():          # the ring around the outside
                for w in face.innerWires():
                    add("PART OUTLINE " + _wire_text(w, lo, k, f), d0, d1)
                continue
            fb = face.BoundingBox()
            if fb.xlen < MARK_SIZE * bb.xlen and fb.ylen < MARK_SIZE * bb.ylen:
                small.append(face)
                continue
            text = ("NOTCH " if touches(face) else "POCKET ") + _wire_text(ow, lo, k, f)
            text += "".join(f" ; ISLAND {_wire_text(w, lo, k, f)}" for w in face.innerWires() if not _is_circle(w))
            add(text, d0, d1)
        # engraved letters: MARK_MIN or more small pieces close together (MTC_COVER also has
        # small pieces far apart at the same level; those are listed one by one)
        gap = 0.05 * max(bb.xlen, bb.ylen)
        boxes = [x.BoundingBox() for x in small]
        cluster = list(range(len(small)))

        def root(i):
            while cluster[i] != i:
                i = cluster[i]
            return i
        for i in range(len(small)):
            for j in range(i + 1, len(small)):
                p, q = boxes[i], boxes[j]
                if (p.xmin - gap <= q.xmax and q.xmin - gap <= p.xmax
                        and p.ymin - gap <= q.ymax and q.ymin - gap <= p.ymax):
                    cluster[root(j)] = root(i)
        groups: dict[int, list[int]] = {}
        for i in range(len(small)):
            groups.setdefault(root(i), []).append(i)
        for g in groups.values():
            if len(g) >= MARK_MIN:
                xs = [boxes[i] for i in g]
                add(f"MARKING (engraved text) X {f((min(x.xmin for x in xs) - lo[0]) / k)}-"
                    f"{f((max(x.xmax for x in xs) - lo[0]) / k)} Y {f((min(x.ymin for x in xs) - lo[1]) / k)}-"
                    f"{f((max(x.ymax for x in xs) - lo[1]) / k)}", d0, d1)
            else:
                for i in g:
                    add(("NOTCH " if touches(small[i]) else "POCKET ")
                        + _wire_text(small[i].outerWire(), lo, k, f), d0, d1)

    # Every row says what to remove and between which depths (2026-11-15: MTC_BOX's four feet were
    # four "OUTSIDE" rows; the planner cut around them through the whole part). Outside outlines
    # that share a depth range are ONE row: removing outside one foot alone would remove the others.
    rows, n = [], 0
    outside: dict[str, list[str]] = {}
    for text in order:
        spans = sorted(found[text])
        merged = [spans[0]]
        for s in spans[1:]:
            if abs(s[0] - merged[-1][1]) < 1e-6 * max(1.0, s[0]):
                merged[-1][1] = s[1]
            else:
                merged.append(s)
        depth = " AND ".join(f"{f(x)} TO {f(y)}" for x, y in merged)
        if text.startswith("PART OUTLINE TAPERED"):
            n += 1
            rows.append(f"P{n} STEP, TAPERED, DEPTH {depth}: REMOVE ALL MATERIAL OUTSIDE AN OUTLINE THAT CHANGES "
                        f"LINEARLY WITH DEPTH: {text[len('PART OUTLINE TAPERED '):]}")
            continue
        if text.startswith("PART OUTLINE"):
            outside.setdefault(depth, []).append(text[len("PART OUTLINE "):])
            continue
        n += 1
        if " TAPERED " in text[:16]:
            kind, _, rest = text.partition(" TAPERED ")
            rows.append(f"P{n} {kind}, TAPERED, DEPTH {depth}: REMOVE INSIDE AN OUTLINE THAT CHANGES LINEARLY "
                        f"WITH DEPTH: {rest}")
            continue
        kind, _, rest = text.partition(" ")
        if kind == "MARKING":
            rows.append(f"P{n} MARKING  DEPTH {depth}  {rest}")
            continue
        outline, _, islands = rest.partition(" ; ")
        what = ("POCKET: REMOVE INSIDE THIS OUTLINE" if kind == "POCKET"
                else "NOTCH (OPEN TO THE EDGE): REMOVE INSIDE THIS OUTLINE")
        keep = "".join(f" ; LEAVE {x}" for x in islands.split(" ; ") if x) if islands else ""
        rows.append(f"P{n} {what}, DEPTH {depth} ONLY: {outline}{keep}")
    for depth, outlines in outside.items():
        n += 1
        parts = " ; ".join(f"[{i}] {o}" for i, o in enumerate(outlines, start=1))
        rows.append(f"P{n} STEP: REMOVE ALL MATERIAL OUTSIDE {'THIS OUTLINE' if len(outlines) == 1 else 'THESE ' + str(len(outlines)) + ' OUTLINES'}, "
                    f"DEPTH {depth} ONLY: {parts}")
    return rows


def chart_with_outlines(shape, metric: bool) -> str:
    """The chart: holes as rows, everything else as level outlines (level_rows)."""
    k = 1.0 if metric else 25.4
    rows, stock = feature_rows(shape, k)
    text = chart_text([r for r in rows if r.kind == "HOLE"], stock, metric)
    lines = ["OUTLINES ARE CLOSED, IN ORDER: FROM x,y > NEXT POINT (STRAIGHT) > ARC Rr C cx,cy TO x,y.",
             "EACH ROW REMOVES MATERIAL ONLY BETWEEN ITS DEPTHS. LEAVE = MATERIAL KEPT INSIDE A POCKET.",
             "STEP = THE PART'S OWN OUTLINE(S) AT THOSE DEPTHS; EVERYTHING OUTSIDE THEM IS REMOVED."]
    import textwrap
    for row in level_rows(shape, k, metric):
        lines += textwrap.wrap(row, WRAP, subsequent_indent="    ", break_on_hyphens=False)
    out = text + "\n" + "\n".join(lines)
    if len(out) > MAX_CHART_CHARS:
        out = out[:MAX_CHART_CHARS].rsplit("\n", 1)[0] + "\n(CHART TRUNCATED)"
    return out
