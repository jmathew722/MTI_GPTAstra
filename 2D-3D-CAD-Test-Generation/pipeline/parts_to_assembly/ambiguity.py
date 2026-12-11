"""Silent-choice detector (v16.1 design plan, item 1).

After the solve, report hole patterns where the inputs do not decide WHICH equivalent holes receive fasteners: a part with a pattern of >= 3 bores of one radius on
parallel axes in which only some bores are used by a coaxial boss of another part. The pose is never changed; the finding is an explicit, logged assumption.
Reads only the solved scene (geometry + poses); never the reference.
"""
from __future__ import annotations

import numpy as np

AXIS_TOL = 0.15      # mm, coaxial distance
PAR_TOL = 0.999      # |cos| of the angle between parallel axes
R_TOL = 0.05         # mm, equal radius


def _line_dist(p, a, q):
    d = q - p
    return float(np.linalg.norm(d - np.dot(d, a) * a))


def detect_choices(scene, occs: dict) -> list[dict]:
    out: list[dict] = []
    ids = list(scene.T)
    for occ in ids:
        bores = [c for c in scene.cyls(occ) if c.get("bore")]
        groups: list[list[dict]] = []
        for c in bores:
            for g in groups:
                g0 = g[0]
                if abs(float(np.dot(g0["axis"], c["axis"]))) >= PAR_TOL and abs(g0["r"] - c["r"]) <= R_TOL:
                    g.append(c); break
            else:
                groups.append([c])
        for g in groups:
            if len(g) < 3:
                continue
            used = 0
            for c in g:
                for other in ids:
                    if other == occ:
                        continue
                    if any((not b.get("bore")) and abs(float(np.dot(c["axis"], b["axis"]))) >= PAR_TOL and b["r"] <= c["r"] + R_TOL
                           and _line_dist(c["pt"], c["axis"], b["pt"]) <= AXIS_TOL for b in scene.cyls(other)):
                        used += 1; break
            if 0 < used < len(g):
                out.append({"assumption": f"{occs[occ]['name']} ({occ}): {len(g)} equivalent holes of diameter {2 * g[0]['r']:.2f} mm, {used} used by fasteners; "
                                          f"which holes receive them is not stated by the drawing or BOM, so this choice (and the part's clocking) is an assumption",
                            "kind": "hole_subset", "occ": occ, "holes": len(g), "used": used})
    return out
