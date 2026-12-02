"""Drawing -> native SolidWorks part through the Feature IR, for the dev set or named parts.

    python ir_run.py --split dev --solidworks                  # all 9 dev parts (bench/manifest.yaml)
    python ir_run.py --parts SB11033 135-A --solidworks
    python ir_run.py --parts SB11033                            # reference STEP only (any OS)

Saved extractions are reused at no cost (--reuse, default output/astra_2026-10-04); parts
without one are extracted with GPT-6 Astra. Planning is always fresh (GPT-6 Astra). Every
paid call goes through the $20 budget guard; a stop ends the run with exit code 9.

At the end, every part is scored against its signed answer key with bench.score (geometry, exact,
practices, stage blame -> <output>/scores.json, report.html). Keys come from MTI_BENCH_DATA
(--keys-dir overrides); a part without a key is "not scored (no key)". --no-score skips it.
Scoring never changes the run's exit code.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    from pipeline.budget import BudgetExceeded, cap_usd, spent_usd
    from pipeline.ir_pipeline import (BENCH_DRAWING, bench_part_specs, connect_sw, dev_parts, plan_check_lines,
                                      run_part)
    from pipeline.token_tracker import LEDGER_NAME, TokenTracker

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", default="dev")
    ap.add_argument("--parts", nargs="*", help="subset of the split's parts")
    ap.add_argument("--solidworks", action="store_true")
    ap.add_argument("--reuse-plans", action="store_true", help="rebuild from saved plan.json (no API call)")
    ap.add_argument("--output", type=Path, default=Path("output/ir_runs"))
    ap.add_argument("--reuse", type=Path, nargs="*",
                    default=[Path("output/astra_2026-10-04"), Path("output/ir_runs")])
    ap.add_argument("--no-score", action="store_true", help="skip bench.score at the end of the run")
    ap.add_argument("--keys-dir", type=Path, help="answer keys for bench.score (default: MTI_BENCH_DATA)")
    args = ap.parse_args()

    bench_specs, skipped = bench_part_specs(split=args.split)
    specs = dev_parts(split=args.split) + bench_specs
    if args.parts:
        specs = [s for s in specs if s.part in args.parts]
        skipped = [p for p in skipped if p in args.parts]
    if skipped:
        print(f"{len(skipped)} mti_bench part(s) in split {args.split} skipped: no {BENCH_DRAWING} under "
              f"MTI_BENCH_DATA ({', '.join(skipped)})")
    if not specs:
        print(f"No runnable parts in split {args.split}"
              + (f" matching --parts {args.parts}" if args.parts else "") + "; nothing written.",
              file=sys.stderr)
        return 2
    sw = connect_sw() if args.solidworks else (None, None, None)
    rows = []
    with TokenTracker(args.output / "usage" / LEDGER_NAME).activate():
        for spec in specs:
            print(f"=== {spec.part}")
            try:
                r = run_part(spec, args.output, args.reuse, *sw, reuse_plan=args.reuse_plans)
            except BudgetExceeded as e:
                print(f"\n*** STOPPED: {e}", file=sys.stderr)
                return 9
            rows.append(r.__dict__)
            print(json.dumps({k: r.__dict__[k] for k in ("part", "gate1", "planned", "sw_ok", "cost_usd", "error")}))
            for q in r.questions:
                print("   QUESTION", q[:160])
            for line in plan_check_lines(r):
                print(line)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "ir_run_summary.json").write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
    print(f"spent ${spent_usd():.2f} of ${cap_usd():.2f}")
    if not args.no_score:
        score_run(args.output, [r["part"] for r in rows], sw[0], args.keys_dir, sw_built=args.solidworks)
    return 0


def score_run(out: Path, parts: list, sw_app, keys_dir, sw_built: bool) -> None:
    """bench.score on the run's output, reusing its SolidWorks session. Never raises."""
    try:
        from bench.score import score_after_run
        score_after_run(out, parts, sw=sw_app if sw_built else None, keys_dir=keys_dir, sw_built=sw_built)
    except Exception as e:
        print(f"scoring failed (run results kept): {type(e).__name__}: {e}")


if __name__ == "__main__":
    sys.exit(main())
