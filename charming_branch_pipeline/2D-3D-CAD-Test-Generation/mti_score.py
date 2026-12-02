#!/usr/bin/env python3
"""Secondary diagnostic (IoU vs MTI's model), not the score: our CadQuery reference
(``reference.step``) vs MTI's existing model (``ground_truth.step``, from mti_groundtruth.py).

The score is ``python -m bench.score <run dir>`` (feature level against signed answer keys, with
stage blame and the practices score; ir_run.py and mti_batch.py run it automatically). IoU is
unstable run to run, blind to small features and wrong on thin parts (spec 2026-11-09), so use
this only to look at a part's overall shape.

Aligned IoU (pipeline/ir/score.py: best of the 48 signed axis permutations, centered by
bounding box); for turned parts also the best IoU over rotations about the axis
(``iou_clocked``: clocking is an orientation choice, not a placement error); surface deviation in mm (max and mean; fairer than IoU on thin sheet parts),
plus volume and size ratios. No API cost, no SolidWorks.

    python mti_score.py --out <output dir> A00115E ...
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description="Secondary diagnostic: IoU of our reference.step vs MTI's model "
                                             "(ground_truth.step). Not the score: use python -m bench.score.")
    ap.add_argument("parts", nargs="+")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    import cadquery as cq
    from pipeline.ir.score import aligned, clocked, iou, load_one_solid, surface_deviation

    print("IoU vs MTI's model: a secondary diagnostic, not the score (use python -m bench.score)", flush=True)
    rows = []
    for part in args.parts:
        d = args.out / part
        ours, gt = d / "reference.step", d / "ground_truth.step"
        row = {"part": part}
        if not ours.exists() or not gt.exists():
            row["error"] = "missing " + ", ".join(p.name for p in (ours, gt) if not p.exists())
        else:
            a, b = load_one_solid(ours), load_one_solid(gt)   # weldments: one solid each
            va, vb = a.Volume(), b.Volume()
            sa = sorted((a.BoundingBox().xlen, a.BoundingBox().ylen, a.BoundingBox().zlen))
            sb = sorted((b.BoundingBox().xlen, b.BoundingBox().ylen, b.BoundingBox().zlen))
            value, key = iou(a, b)
            c = aligned(a, b, key) if key else None
            cv, ang, c = clocked(c, b, base=value) if c is not None else (value, 0.0, None)
            dev = surface_deviation(c, b) if c is not None else None
            row.update(iou=round(value, 4), iou_clocked=round(cv, 4), clock_deg=ang,
                       volume_ratio=round(va / vb, 4),
                       deviation_mm=({k: round(v, 3) for k, v in dev.items()} if dev else None),
                       size_ratio=[round(x / y, 4) for x, y in zip(sa, sb)],
                       ours_mm=[round(x, 2) for x in sa], mti_mm=[round(x, 2) for x in sb])
        rows.append(row)
        print(json.dumps(row), flush=True)
    (args.out / "mti_score.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
