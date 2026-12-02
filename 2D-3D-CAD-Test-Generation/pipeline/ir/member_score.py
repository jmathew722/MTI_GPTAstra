"""Per-member scoring of a weldment: each of our bodies matched to one of MTI's bodies.

A weldment is built one body per member (SB18966, SB18461). One IoU of the fused part
(``mti_score.py``) says how much of the shape overlaps, not WHICH member is missing, too big
or misplaced. Here:

1. Alignment: the whole part, exactly as ``score.iou`` aligns it (fused solids, best of the
   signed axis permutations, centred by bounding box). The same transform is applied to our
   individual bodies, so a member's position error is measured in MTI's frame.
2. Matching: one-to-one, minimum total cost (Hungarian, ``scipy.optimize.linear_sum_assignment``)
   over every (ours, MTI's) pair. Cost = size error (max relative error of the sorted bounding-box
   extents) + |ln volume ratio| + position error / part diagonal. Size and volume decide WHICH
   kind of member it is; position breaks ties between identical members (two side plates).
   A pair is accepted only if size error <= ``SIZE_TOL`` and the volume ratio is within
   ``VOL_RATIO``; otherwise both bodies stay unmatched.
3. Report per member: matched (size error, volume ratio, position error in mm), missing (an MTI
   body nothing of ours matches) or extra (our body that matches nothing of MTI's).

A secondary diagnostic like ``mti_score.py``: the score is ``bench.score``. Pure CadQuery, $0,
no SolidWorks. CLI::

    python -m pipeline.ir.member_score --out <output dir> SB18966 SB18461 [--json FILE]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Optional

import cadquery as cq

SIZE_TOL = 0.25            # max relative extent error for a pair to count as the same member
VOL_RATIO = (0.5, 2.0)     # accepted volume ratio (ours / MTI's) for a match
INCH_MM3 = 25.4 ** 3


def body_stats(s: cq.Shape) -> dict[str, Any]:
    bb = s.BoundingBox()
    return {"volume": s.Volume(), "size": sorted((bb.xlen, bb.ylen, bb.zlen)),
            "center": ((bb.xmin + bb.xmax) / 2, (bb.ymin + bb.ymax) / 2, (bb.zmin + bb.zmax) / 2)}


def size_error(a: list[float], b: list[float]) -> float:
    """Max relative error of the sorted extents (orientation-free)."""
    return max(abs(x - y) / max(y, 1e-9) for x, y in zip(sorted(a), sorted(b)))


def _diag(stats: list[dict]) -> float:
    if not stats:
        return 1.0
    lo = [min(s["center"][i] - s["size"][2] / 2 for s in stats) for i in range(3)]
    hi = [max(s["center"][i] + s["size"][2] / 2 for s in stats) for i in range(3)]
    return max(math.dist(lo, hi), 1e-9)


def match_members(ours: list[cq.Shape], theirs: list[cq.Shape], labels: Optional[list[str]] = None,
                  their_labels: Optional[list[str]] = None) -> dict[str, Any]:
    """Match ALREADY ALIGNED bodies one to one (see module doc). Pure; returns
    {"rows": [...], "matched", "missing", "extra", "volume_ratio_total"}."""
    from scipy.optimize import linear_sum_assignment
    sa, sb = [body_stats(s) for s in ours], [body_stats(s) for s in theirs]
    labels = labels or [f"ours#{i + 1}" for i in range(len(sa))]
    their_labels = their_labels or [f"mti#{j + 1}" for j in range(len(sb))]
    diag = _diag(sb)
    rows: list[dict[str, Any]] = []
    pairs: list[tuple[int, int]] = []
    if sa and sb:
        big = 1e6
        cost = [[0.0] * len(sb) for _ in sa]
        for i, a in enumerate(sa):
            for j, b in enumerate(sb):
                se = size_error(a["size"], b["size"])
                vr = a["volume"] / max(b["volume"], 1e-12)
                ok = se <= SIZE_TOL and VOL_RATIO[0] <= vr <= VOL_RATIO[1]
                cost[i][j] = (se + abs(math.log(max(vr, 1e-12))) + math.dist(a["center"], b["center"]) / diag
                              + (0 if ok else big))
        r, c = linear_sum_assignment(cost)
        pairs = [(i, j) for i, j in zip(r, c) if cost[i][j] < 1e6]
    used_a, used_b = {i for i, _ in pairs}, {j for _, j in pairs}
    for i, j in sorted(pairs, key=lambda p: p[1]):
        a, b = sa[i], sb[j]
        rows.append({"status": "matched", "ours": labels[i], "mti": their_labels[j],
                     "size_error": round(size_error(a["size"], b["size"]), 4),
                     "volume_ratio": round(a["volume"] / b["volume"], 4),
                     "position_error_mm": round(math.dist(a["center"], b["center"]), 2),
                     "ours_size_mm": [round(x, 2) for x in a["size"]],
                     "mti_size_mm": [round(x, 2) for x in b["size"]]})
    for j, b in enumerate(sb):
        if j not in used_b:
            rows.append({"status": "missing", "ours": "", "mti": their_labels[j],
                         "mti_size_mm": [round(x, 2) for x in b["size"]], "mti_volume_mm3": round(b["volume"], 1)})
    for i, a in enumerate(sa):
        if i not in used_a:
            rows.append({"status": "extra", "ours": labels[i], "mti": "",
                         "ours_size_mm": [round(x, 2) for x in a["size"]], "ours_volume_mm3": round(a["volume"], 1)})
    va, vb = sum(s["volume"] for s in sa), sum(s["volume"] for s in sb)
    return {"rows": rows, "matched": len(pairs), "missing": len(sb) - len(used_b), "extra": len(sa) - len(used_a),
            "bodies_ours": len(sa), "bodies_mti": len(sb),
            "volume_ratio_total": round(va / vb, 4) if vb else None}


def score_members(ours: cq.Shape, theirs: cq.Shape, labels: Optional[list[str]] = None) -> dict[str, Any]:
    """Align our multi-body shape to MTI's as the whole-part IoU does, then match the bodies.
    ``labels``: one name per solid of ``ours`` (e.g. the plan's member letters)."""
    from pipeline.ir.score import aligned, iou, one_solid
    a_solids, b_solids = ours.Solids(), theirs.Solids()
    whole, key = iou(one_solid(ours), one_solid(theirs))
    if key is not None:
        # the compound of our bodies has the fused part's bounding box, so the same key places it
        moved = aligned(cq.Compound.makeCompound(a_solids), one_solid(theirs), key)
        a_solids = moved.Solids()
    out = match_members(a_solids, b_solids, labels)
    out.update(iou=round(whole, 4), alignment=list(key) if key else None)
    return out


def member_labels(part_dir: Path, solids: list[cq.Shape]) -> Optional[list[str]]:
    """Names for our bodies from the reference build's feature map (weldment bodies: feature id,
    member, volume): each solid takes the body of nearest volume. None if there's no map."""
    fm_path = part_dir / "feature_map.json"
    if not fm_path.exists():
        return None
    fm = json.loads(fm_path.read_text(encoding="utf-8"))
    bodies = (fm.get("weldment") or {}).get("bodies") or []
    if not bodies:
        return None
    scale = INCH_MM3 if fm.get("units") == "inch" else 1.0
    left = list(bodies)
    out = []
    for s in solids:
        if not left:
            out.append("?")
            continue
        b = min(left, key=lambda x: abs(x["volume"] * scale - s.Volume()))
        left.remove(b)
        out.append(f"{b['member']} ({b['fid']})")
    return out


def plan_member_bodies(part_dir: Path) -> Optional[tuple[list[cq.Shape], list[str], list[str]]]:
    """Our member bodies rebuilt from the saved plan.json with the CadQuery reference compiler, in
    mm, one solid per member, after machining, with the plan's defaults applied as ir_pipeline
    does: (solids, labels "member (fid)", open members). reference.step can't be used per member:
    it is ONE solid where members touch (SB18966: A and D came back as one L-shaped solid), and an
    older export may be in inches (SB18461). None when the folder has no weldment plan."""
    plan_p = part_dir / "plan.json"
    if not plan_p.exists():
        return None
    from pipeline.ir.compile_cadquery import build
    from pipeline.ir.defaults import apply_defaults, nominal_fractions
    from pipeline.ir.model import BuildPlan
    saved = json.loads(plan_p.read_text(encoding="utf-8"))
    plan, dims = BuildPlan.model_validate(saved["plan"]), dict(saved.get("dims", {}))
    if not plan.weldment:
        return None
    raw_p = part_dir / f"{part_dir.name}_extraction.json"
    raw = json.loads(raw_p.read_text(encoding="utf-8")) if raw_p.exists() else None
    plan, _ = apply_defaults(plan, dims)
    dims, _ = nominal_fractions(plan, dims, raw)
    m = build(plan, dims, strict=False).model
    bodies = getattr(m, "member_bodies", {}) or {}
    open_members = sorted({f.member for f in plan.features
                           if getattr(f, "member", "") and f.status != "planned"})
    return ([bodies[fid] for fid in bodies], [f"{m.member_of.get(fid, '?')} ({fid})" for fid in bodies],
            open_members)


def score_part_dir(part_dir: Path) -> dict[str, Any]:
    """Our bodies (rebuilt from plan.json; reference.step's solids if there is no weldment plan)
    vs MTI's ground_truth.step bodies, in one part folder. Read-only."""
    part_dir = Path(part_dir)
    gt_p = part_dir / "ground_truth.step"
    if not gt_p.exists():
        return {"part": part_dir.name, "error": "missing ground_truth.step"}
    theirs = cq.importers.importStep(str(gt_p)).val()
    built = plan_member_bodies(part_dir)
    if built:
        solids, labels, open_members = built
        ours, source = cq.Compound.makeCompound(solids), "plan.json (CadQuery reference, per member)"
    else:
        ours_p = part_dir / "reference.step"
        if not ours_p.exists():
            return {"part": part_dir.name, "error": "missing plan.json and reference.step"}
        ours, source, open_members = cq.importers.importStep(str(ours_p)).val(), "reference.step", []
        labels = member_labels(part_dir, ours.Solids())
    # A plan whose frame says mm while its numbers are inches (SB18461's saved plan) builds 25.4x
    # too small and scores 0 everywhere. Flag it, and score the rescaled bodies so the members
    # can still be compared; the flag says the plan's units are wrong.
    rescaled = None
    big_o, big_t = max(body_stats(ours)["size"]), max(body_stats(theirs)["size"])
    if abs(big_o * 25.4 / big_t - 1) <= 0.3 and abs(big_o / big_t - 1) > 0.3:
        ours, rescaled = ours.scale(25.4), 25.4
    out = {"part": part_dir.name, "ours_from": source, **score_members(ours, theirs, labels)}
    if rescaled:
        out["units_rescaled"] = rescaled
        out["units_warning"] = ("our bodies are 25.4x smaller than MTI's: the plan's units look wrong "
                                "(inch numbers in a mm frame); scored after rescaling by 25.4")
    if open_members:   # members the plan left open explain MTI bodies we have no match for
        out["plan_open_members"] = open_members
    return out


def format_table(res: dict[str, Any]) -> str:
    if "error" in res:
        return f"{res['part']}: {res['error']}"
    lines = [f"{res['part']}: ours {res['bodies_ours']} bodies, MTI {res['bodies_mti']}; matched {res['matched']}, "
             f"missing {res['missing']}, extra {res['extra']}; whole-part IoU {res['iou']}, "
             f"total volume ratio {res['volume_ratio_total']}"
             + (f"; plan's open members {res['plan_open_members']}" if res.get("plan_open_members") else "")
             + (f"\n  WARNING: {res['units_warning']}" if res.get("units_warning") else ""),
             f"  {'status':8} {'ours':12} {'mti':7} {'size err':>8} {'vol ratio':>9} {'pos err mm':>10}  "
             f"ours size mm / MTI size mm"]
    for r in res["rows"]:
        lines.append(f"  {r['status']:8} {r['ours'] or '-':12} {r['mti'] or '-':7} "
                     f"{r.get('size_error', ''):>8} {r.get('volume_ratio', ''):>9} {r.get('position_error_mm', ''):>10}  "
                     f"{r.get('ours_size_mm', '-')} / {r.get('mti_size_mm', '-')}")
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Per-member weldment scoring: our reference.step bodies vs "
                                             "MTI's ground_truth.step bodies (diagnostic, not the score).")
    ap.add_argument("parts", nargs="+")
    ap.add_argument("--out", type=Path, required=True, help="output dir holding <part>/ folders (read only)")
    ap.add_argument("--json", type=Path, help="write the results here (never into the part folders)")
    args = ap.parse_args(argv)
    results = []
    for part in args.parts:
        res = score_part_dir(args.out / part)
        results.append(res)
        print(format_table(res), flush=True)
    if args.json:
        args.json.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
