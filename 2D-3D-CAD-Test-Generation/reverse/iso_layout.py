"""Scale and sheet-utilisation analysis (Subproject 01, phase 03): is the scale the worker chose the largest one that fits?

Re-runs the project's own deterministic planner (reverse.planner.layout_at_scale: it already reserves the title block, notes zone and a
45 mm dimension gap per view, then places views by the declared projection method) over a candidate scale ladder and reports:

* the scale actually used and whether it was chosen from the model (``basis``) or fixed by a reference drawing (replication keeps the
  source's scale on purpose, so a small utilisation there is not a defect);
* the largest PREFERRED-series scale that fits (ISO 5455 ratios) and the largest scale of any ratio that fits (informational);
* utilisation at each, so the cost of staying with the current scale is a measured number, not an opinion.

It never edits the drawing: an applied rescale would change the native views, which is the SolidWorks worker's job (feature-flagged,
see docs/solidflow-upgrades/iso-3d-to-2d/FINAL_REPORT.md). Pure geometry; no SolidWorks, no API.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from reverse import planner as P
from reverse.iso_review import in_recommended_series

FINE_LADDER = [(n, 1) for n in (20, 10, 8, 5, 4, 3, 2)] + [(3, 2), (1, 1)] + [(1, d) for d in (2, 3, 4, 5, 8, 10, 16, 20, 50)]


def _utilisation(rects: dict, regions: dict) -> float:
    usable, title = regions["usable"], regions["title_block"]
    free = usable.w * usable.h - max(0.0, min(usable.x1, title.x1) - max(usable.x0, title.x0)) * max(0.0, min(usable.y1, title.y1) - max(usable.y0, title.y0))
    used = sum(r.w * r.h for k, r in rects.items() if k in ("front", "top", "right"))
    return used / free if free > 0 else 0.0


def analyse(plan: dict, inventory: dict) -> dict:
    """plan = drawing_plan.json, inventory = inventory.json. Returns the scale analysis dict (JSON-serialisable)."""
    size = inventory.get("size_m")
    if not size or len(size) != 3 or plan.get("sheet_size") not in P.SHEETS:
        return {"status": "blocked", "reason": "model size or sheet size not recorded"}
    ext = P.extents(tuple(size))
    front = plan.get("front_view") or P.choose_front(ext, {})
    regions = P.sheet_regions(plan["sheet_size"])
    proj = plan.get("projection") or "third"
    cur = plan.get("scale") or {}
    cur_s = (cur.get("num") or 1) / (cur.get("den") or 1)
    ref_fixed = bool((plan.get("reference_layout") or {}).get("applied")) or cur.get("basis") == "explicit"

    def at(s: float):
        lay = P.layout_at_scale(front, ext, s, proj, regions, dq=P.dq_layout_on() and not ref_fixed)
        return None if lay is None else {"ratio": s, "utilisation": round(_utilisation(lay["rects"], regions), 4)}

    fits_all = [(n, d, r) for n, d in FINE_LADDER if (r := at(n / d))]
    best_any = max(fits_all, key=lambda t: t[2]["ratio"], default=None)
    pref = [t for t in fits_all if in_recommended_series(t[0], t[1])]
    best_pref = max(pref, key=lambda t: t[2]["ratio"], default=None)
    here = at(cur_s)
    verdict = ("reference scale preserved (replication mode keeps the source's scale)" if ref_fixed else
               "largest preferred scale that fits" if best_pref and abs(best_pref[2]["ratio"] - cur_s) < 1e-9 else
               "a larger preferred scale fits" if best_pref and best_pref[2]["ratio"] > cur_s + 1e-9 else "no preferred scale fits better")
    return {"status": "ok", "front": front, "projection": proj, "current": {"scale": f"{cur.get('num')}:{cur.get('den')}", **(here or {"ratio": cur_s, "utilisation": None})},
            "reference_scale_fixed": ref_fixed,
            "largest_preferred": None if not best_pref else {"scale": f"{best_pref[0]}:{best_pref[1]}", **best_pref[2]},
            "largest_any_ratio": None if not best_any else {"scale": f"{best_any[0]}:{best_any[1]}", **best_any[2]},
            "verdict": verdict,
            "note": "Utilisation = orthographic view area / usable area minus the title block, at the planner's own spacing. Informational: the planner's rule is the largest standard scale that fits without collisions."}


def analyse_dir(stage_dir: Path) -> dict:
    d = Path(stage_dir)
    try:
        plan = json.loads((d / "drawing_plan.json").read_text(encoding="utf-8"))
        inv = json.loads((d / "inventory.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return {"status": "blocked", "reason": f"{type(e).__name__}: {e}"}
    return analyse(plan, inv)
