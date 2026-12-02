"""Staged planning: a skeleton (members only), then machining per zone (one zone per view tile),
then the cohesion validator joins them into one BuildPlan.

Why: on SB18956 one unresolved "backbone" tube made the planner leave all 102 features
unresolved. Here a member that can't be placed is a question on its own; its neighbours are
still placed from the drawing's datums, and machining is planned per view, so one bad view
costs one zone, not the part. Every stage is saved, so a re-run resumes where it stopped.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from pipeline.ir.model import BuildPlan, Prism, Revolve

ZONE_BLOCK = 1000   # zone k numbers its features F{k}001.. (F1001 for zone 1)

SKELETON = """STAGED PLANNING - STAGE 1 OF 2: THE SKELETON.
Plan ONLY the bodies (members) of this part. If the drawing has a parts list / rough-size table,
set "weldment": true and list every row in "members". Give each member body ONE add feature
(prism, tube profile for rectangular/square tube, or revolve) naming its "member", at its FINISHED
size and position. No holes, no cuts, no patterns of holes, no edge treatments: machining is
planned later, view by view.
PLACE EVERY MEMBER FROM THE DRAWING'S OWN DATUMS AND DIMENSIONS (overall sizes, datum faces,
centerlines, chain dimensions). Never make a member's position depend on another member that you
leave unresolved. If one member really can't be placed, mark only THAT feature "unresolved"
with its question, and still place every other member."""

ZONE = """STAGED PLANNING - STAGE 2 OF 2: MACHINING FOR ZONE {k} ({label}).
The skeleton below is FIXED: do not repeat, move or change it, and do not add bodies.
Plan ONLY the machining (holes, cuts, slots, pockets, patterns, chamfers/fillets) that is shown
and dimensioned in the image labelled "zone {k}". Reference skeleton features by their ids.
Number your features F{start} and up (F{start}, F{next}, ...). Machining shown in another view
belongs to that view's zone: skip it here unless this view is the one that dimensions it.
Return a plan whose "features" contains ONLY your new machining features (same part and frame).
SKELETON (fixed): {skeleton}"""


@dataclass
class ZoneResult:
    k: int
    label: str
    plan: Optional[BuildPlan] = None
    error: str = ""
    attempts: int = 0


@dataclass
class StagedResult:
    skeleton: Optional[BuildPlan]
    zones: list[ZoneResult] = field(default_factory=list)
    plan: Optional[BuildPlan] = None
    report: dict = field(default_factory=dict)
    attempts: int = 0
    error: str = ""


def skeleton_only(plan: BuildPlan) -> tuple[BuildPlan, list[str]]:
    """Keep the bodies; anything else the skeleton stage returned is dropped (and reported)."""
    keep, dropped = [], []
    for f in plan.features:
        if isinstance(f, (Prism, Revolve)) and f.op == "add":
            keep.append(f)
        else:
            dropped.append(f"{f.id} ({f.kind}): machining belongs to a zone")
    return plan.model_copy(update={"features": keep}), dropped


def skeleton_summary(plan: BuildPlan) -> str:
    return json.dumps({"weldment": plan.weldment, "members": [m.model_dump(mode="json") for m in plan.members],
                       "features": [f.model_dump(mode="json", include={"id", "kind", "member", "on", "offset",
                                                                       "profile", "depth", "status", "outer"})
                                    for f in plan.features]}, separators=(",", ":"))


def _load(path: Path) -> Optional[dict]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def staged_plan(planner: Any, drawing, full_image: tuple[str, str], tile_images: list[tuple[int, str, str]],
                dims: dict[str, float], refs: frozenset[str], out_dir: Path,
                zone_tiles: Optional[dict[int, set[int]]] = None,
                id_tile: Optional[dict[str, int]] = None) -> StagedResult:
    """tile_images: [(k, label, base64 png)] for the VIEW tiles (not the title block)."""
    from pipeline.staged.cohesion import validate
    out_dir.mkdir(parents=True, exist_ok=True)
    res = StagedResult(None)

    sk_path = out_dir / "skeleton.json"
    saved = _load(sk_path)
    if saved:
        res.skeleton = BuildPlan.model_validate(saved["plan"])
    else:
        pr = planner.plan(drawing, [full_image], dims, refs, instruction=SKELETON)
        res.attempts += pr.attempts
        if pr.plan is None:
            res.error = f"skeleton: {pr.error}"
            return res
        res.skeleton, dropped = skeleton_only(pr.plan)
        sk_path.write_text(json.dumps({"plan": res.skeleton.model_dump(mode="json"), "dropped": dropped},
                                      indent=2), encoding="utf-8")

    summary = skeleton_summary(res.skeleton)
    for k, label, b64 in tile_images:
        z_path = out_dir / f"zone_{k:02d}.json"
        saved = _load(z_path)
        if saved:
            zr = ZoneResult(k, label, BuildPlan.model_validate(saved["plan"]) if saved.get("plan") else None,
                            saved.get("error", ""))
        else:
            start = k * ZONE_BLOCK + 1
            text = ZONE.format(k=k, label=label, start=f"{start:03d}", next=f"{start + 1:03d}", skeleton=summary)
            pr = planner.plan(zone_drawing(drawing, (zone_tiles or {}).get(k, {k}), res.skeleton, id_tile),
                              [full_image, (f"zone {k}: {label}", b64)], dims, refs,
                              instruction=text, base=res.skeleton)
            res.attempts += pr.attempts
            zr = ZoneResult(k, label, pr.plan, pr.error, pr.attempts)
            z_path.write_text(json.dumps({"plan": pr.plan.model_dump(mode="json") if pr.plan else None,
                                          "error": pr.error}, indent=2), encoding="utf-8")
        res.zones.append(zr)

    res.plan, res.report = validate(res.skeleton, res.zones, dims, refs)
    (out_dir / "cohesion_report.json").write_text(json.dumps(res.report, indent=2), encoding="utf-8")
    if res.report.get("verdict") == "incoherent":
        res.error = "incoherent: " + "; ".join(res.report.get("blocking", []))[:300]
    return res


_TILE_TAG = re.compile(r"^\[tile (\d+)")


def zone_drawing(drawing, tiles: set[int], skeleton: BuildPlan, id_tile: Optional[dict[str, int]] = None):
    """The DrawingData one zone needs: the dimensions, hole callouts, features read and warnings
    from its own tile(s), untagged ones, and the skeleton's dimensions. Every zone used to get all
    of them (NIST MTC_BOX: ~49k characters in each of 7 zone calls, most of it other tiles'
    warnings and features; 2026-11-16). ``id_tile``: {merged id: tile} (extract.id_tiles); items it
    doesn't know are kept. Values are unchanged; Gate 1 still checks against the full table."""
    if drawing is None:
        return None
    from pipeline.ir.model import plan_dim_ids
    keep_ids = plan_dim_ids(skeleton)
    id_tile = id_tile or {}

    def mine(item_id: str, text: str = "") -> bool:
        m = _TILE_TAG.match(text or "")
        t = int(m.group(1)) if m else id_tile.get(item_id)
        return t is None or t in tiles
    return drawing.model_copy(update={
        "dimensions": [d for d in drawing.dimensions if d.id in keep_ids or mine(d.id, d.notes)],
        "hole_callouts": [h for h in drawing.hole_callouts if mine(h.id)],
        "features": [f for f in drawing.features if mine(f.id)],
        "warnings": [w for w in drawing.warnings if mine("", w)]})
