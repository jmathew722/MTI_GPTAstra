"""Deterministic B-rep descriptors of a single solid (OpenCascade via CadQuery). Stage 4 of the Parts -> Assembly pipeline.

Everything here is derived from the STEP solid alone. Coordinates are millimetres in the part's own frame. No transform from the source file is
assumed to be an assembly placement (the source origin is arbitrary)."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any

import numpy as np

PLANE_TOL = 1e-4


def _vec(v) -> list[float]:
    return [float(v.x), float(v.y), float(v.z)]


def load_solid(path: Path):
    import cadquery as cq
    shape = cq.importers.importStep(str(path)).val()
    solids = shape.Solids()
    return shape, solids


def _surface_point(f):
    return f.positionAt(0.5, 0.5)


def describe(path: Path, part_id: str) -> dict[str, Any]:
    import cadquery as cq
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Cone, GeomAbs_Sphere, GeomAbs_Torus
    shape, solids = load_solid(path)
    solid = solids[0] if solids else shape
    bb = solid.BoundingBox()
    centre = np.array([(bb.xmin + bb.xmax) / 2, (bb.ymin + bb.ymax) / 2, (bb.zmin + bb.zmax) / 2])
    faces: list[dict] = []
    for i, f in enumerate(solid.Faces()):
        ad = BRepAdaptor_Surface(f.wrapped)
        t = ad.GetType()
        fb = f.BoundingBox()
        rec: dict[str, Any] = {"id": f"{part_id}.F{i:03d}", "area_mm2": float(f.Area()), "box_mm": [fb.xmin, fb.ymin, fb.zmin, fb.xmax, fb.ymax, fb.zmax],
                               "centre_mm": _vec(f.Center())}
        if t == GeomAbs_Plane:
            pl = ad.Plane(); n = pl.Axis().Direction(); p = pl.Location()
            nv = np.array([n.X(), n.Y(), n.Z()])
            # outward normal of the face (accounts for face orientation)
            sp = _surface_point(f); outward = np.array(_vec(f.normalAt(sp)))
            rec.update(kind="plane", normal=nv.tolist(), outward=outward.tolist(), point_mm=[p.X(), p.Y(), p.Z()],
                       offset_mm=float(np.dot(outward, np.array(_vec(f.Center())))))
        elif t == GeomAbs_Cylinder:
            cyl = ad.Cylinder(); ax = cyl.Axis(); o = ax.Location(); d = ax.Direction()
            axis = np.array([d.X(), d.Y(), d.Z()]); origin = np.array([o.X(), o.Y(), o.Z()])
            # bore (material outside the cylinder) <=> face normal points toward the axis
            sp = _surface_point(f); c = np.array(_vec(sp)); nrm = np.array(_vec(f.normalAt(sp)))
            radial = c - origin - np.dot(c - origin, axis) * axis
            bore = bool(np.dot(nrm, radial) < 0)
            pts = [np.array([x, y, z]) for x in (fb.xmin, fb.xmax) for y in (fb.ymin, fb.ymax) for z in (fb.zmin, fb.zmax)]
            ts = [float(np.dot(p - origin, axis)) for p in pts]
            # axial extent from the actual face (vertices) rather than the box corners
            vt = [float(np.dot(np.array([v.X, v.Y, v.Z]) - origin, axis)) for v in f.Vertices()] or ts
            # canonical point on the axis nearest to the part centre keeps the axis identity stable
            rec.update(kind="cylinder", axis=axis.tolist(), origin_mm=origin.tolist(), radius_mm=float(cyl.Radius()), bore=bore,
                       t_min_mm=min(vt), t_max_mm=max(vt), length_mm=float(max(vt) - min(vt)))
        elif t == GeomAbs_Cone:
            rec["kind"] = "cone"
        elif t == GeomAbs_Sphere:
            rec["kind"] = "sphere"
        elif t == GeomAbs_Torus:
            rec["kind"] = "torus"
        else:
            rec["kind"] = "other"
        faces.append(rec)
    d = {"part_id": part_id, "file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "units": "mm", "solid_count": len(solids),
         "volume_mm3": float(solid.Volume()), "bbox_mm": [bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax], "centre_mm": centre.tolist(),
         "size_mm": [bb.xlen, bb.ylen, bb.zlen], "faces": faces}
    d["features"] = features(d)
    d["fingerprint"] = fingerprint(d)
    return d


def _axis_key(a: np.ndarray) -> tuple:
    a = np.asarray(a, float)
    i = int(np.argmax(np.abs(a)))
    if a[i] < 0: a = -a
    return tuple(np.round(a, 4))


def features(d: dict) -> dict:
    """Group faces into functional features: cylinder families (same axis line + radius), planes by normal, hex/polygon rings, hole patterns."""
    cyls = [f for f in d["faces"] if f["kind"] == "cylinder"]
    fam: dict[tuple, dict] = {}
    for f in cyls:
        a = np.array(f["axis"]); o = np.array(f["origin_mm"])
        o_perp = o - np.dot(o, a) * a                         # point on the axis line closest to the origin
        key = (_axis_key(a), round(float(f["radius_mm"]), 3), bool(f["bore"]), tuple(np.round(o_perp * (1 if np.dot(a, _axis_key(a)) >= 0 else 1), 2)))
        fam.setdefault(key, {"axis": list(_axis_key(a)), "radius_mm": float(f["radius_mm"]), "bore": bool(f["bore"]), "axis_point_mm": o_perp.tolist(), "faces": [], "t": [], })
        g = fam[key]; g["faces"].append(f["id"])
        sgn = 1 if np.dot(a, np.array(g["axis"])) >= 0 else -1
        for t in (f["t_min_mm"], f["t_max_mm"]):
            g["t"].append(sgn * (t - np.dot(o_perp - o, a) * 0) + 0.0)
    cylinders = []
    for k, g in fam.items():
        ax = np.array(g["axis"]); p = np.array(g["axis_point_mm"])
        # axial coordinate along the canonical axis: project the face points
        ts = []
        for fid in g["faces"]:
            f = next(x for x in cyls if x["id"] == fid)
            o = np.array(f["origin_mm"]); a = np.array(f["axis"]); s = 1 if np.dot(a, ax) >= 0 else -1
            for t in (f["t_min_mm"], f["t_max_mm"]):
                ts.append(float(np.dot(o + a * t, ax)))
        cylinders.append({"axis": g["axis"], "axis_point_mm": g["axis_point_mm"], "radius_mm": g["radius_mm"], "bore": g["bore"], "faces": g["faces"],
                          "t_min_mm": min(ts), "t_max_mm": max(ts), "length_mm": max(ts) - min(ts)})
    planes = [f for f in d["faces"] if f["kind"] == "plane"]
    return {"cylinders": sorted(cylinders, key=lambda c: (c["axis"], c["bore"], c["radius_mm"])), "planes": planes, "n_planar": len(planes), "n_cylindrical": len(cyls)}


def fingerprint(d: dict) -> dict:
    """Orientation-independent signature used for BOM mapping and symmetry classes."""
    # rotation-invariant only: the bounding box of a randomly rotated part is NOT a property of the part
    return {"volume_mm3": round(d["volume_mm3"], 0), "n_faces": len(d["faces"]),
            "cylinders": sorted([(round(round(c["radius_mm"] / 0.05) * 0.05, 2), bool(c["bore"]), round(round(c["length_mm"] / 0.05) * 0.05, 2)) for c in d["features"]["cylinders"]]),
            "n_planar": d["features"]["n_planar"]}
