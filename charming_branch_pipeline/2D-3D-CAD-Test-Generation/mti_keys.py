#!/usr/bin/env python3
"""Answer keys for MTI audit parts, so `bench.score` (smcanuff's scorer) can score them.

`bench.prep` builds keys only for the benchmark manifest's parts, inside MTI_BENCH_DATA. The
audit parts (CLAUDE.md, "MTI test files") live in <out>/<part>/ instead, with MTI's model as
ground_truth.step and the DWG in source/. This runs the same steps as `bench.prep dxf / keys /
check` with the same functions, for those parts:

  1. DWG -> drawing.dxf (ODA File Converter, ODA_CONVERTER)
  2. ground_truth.step -> key (bench.keygen.from_step)
  3. cross-check against the DXF, link tolerances, auto-sign when no flag is open
     (bench.crosscheck.check / link / sign_auto)

    python mti_keys.py --out <output dir> --keys <keys dir> A05003E SB18966 ...
    python -m bench.score <output dir> --keys-dir <keys dir> --parts A05003E SB18966 ...

A key with open flags is written unsigned: bench.score skips it until a person resolves the
flags and signs it (`bench.crosscheck.sign_human`, as `bench.prep signoff` does). A key a
person already signed is never overwritten unless --force. Parts whose drawing is a PDF (no
DWG) can't be cross-checked, so they get no key. Never commit the keys dir (MTI data).
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path


def build_key(part: str, out: Path, keys: Path, units: str = "inch", force: bool = False) -> str:
    from bench import crosscheck, dxfread, keygen, oda
    from bench.features import Key

    src = out / part / "source"
    gt = out / part / "ground_truth.step"
    if not gt.is_file():
        return "no ground_truth.step (run mti_groundtruth.py)"
    dwgs = sorted(p for p in src.glob("*") if p.suffix.lower() == ".dwg") if src.is_dir() else []
    if not dwgs:
        return "no DWG drawing: can't cross-check, no key"
    d = keys / part
    d.mkdir(parents=True, exist_ok=True)
    path = d / "key.json"
    old = Key.load(path) if path.is_file() else None
    if old and (old.signoff or {}).get("kind") == "human" and not force:
        return "kept: signed by a person (--force rebuilds it)"
    shutil.copyfile(gt, d / "reference.step")
    dxf = d / "drawing.dxf"
    if force or not dxf.is_file():
        oda.convert(dwgs[0], dxf)          # the first sheet by name, as mti_batch uses
    key = keygen.from_step(d / "reference.step", units=units, part=part)
    drawing = dxfread.read(dxf)
    key.flags = crosscheck.check(key, drawing)
    kept = {(f.kind, f.detail, f.feature): f.resolution for f in (old.flags if old else []) if f.resolution}
    for f in key.flags:
        f.resolution = kept.get((f.kind, f.detail, f.feature))
    key.signoff = None
    crosscheck.link(key, drawing)
    crosscheck.sign_auto(key, "bench.crosscheck via mti_keys")
    key.save(path)
    return (f"{len(key.features)} features, {len(key.flags)} flag(s), {len(key.open_flags())} open, "
            f"{'auto-signed' if key.signed else 'NEEDS A PERSON'}")


def accept(part: str, keys: Path, by: str) -> str:
    """Resolve every open flag by the drawing-is-ground-truth policy and sign the key as `by`
    (the same resolution text and sign-off as `bench.prep accept`). Only on a person's say-so."""
    import datetime as dt
    from bench import crosscheck
    from bench.features import Key
    from bench.prep import drawing_wins_resolution

    path = keys / part / "key.json"
    if not path.is_file():
        return "no key.json: build it first"
    key = Key.load(path)
    if (key.signoff or {}).get("kind") == "human":
        return f"already signed by {key.signoff.get('by')}"
    today = dt.date.today().isoformat()
    n = 0
    for f in key.open_flags():
        f.resolution = drawing_wins_resolution(f.kind, f.detail, by, today)
        n += 1
    crosscheck.sign_human(key, by)
    key.save(path)
    return f"{n} flag(s) resolved by policy, signed by {by}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("parts", nargs="+")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--keys", type=Path, required=True)
    ap.add_argument("--units", default="inch")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--accept-by", metavar="NAME",
                    help="sign the given parts' keys by the drawing-is-ground-truth policy instead of building")
    args = ap.parse_args()
    rows = {}
    for part in args.parts:
        try:
            rows[part] = (accept(part, args.keys, args.accept_by) if args.accept_by
                          else build_key(part, args.out, args.keys, args.units, args.force))
        except Exception as e:      # one bad part must not stop the rest
            rows[part] = f"ERROR {type(e).__name__}: {e}"
        print(f"{part:10s} {rows[part]}", flush=True)
    if not args.accept_by:
        (args.keys / "mti_keys_summary.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return 1 if any(v.startswith("ERROR") for v in rows.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
