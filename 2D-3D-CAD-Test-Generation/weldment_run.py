"""Run the weldment pipeline from the command line (same orchestrator the UI uses).

    python weldment_run.py --fixture frame --worker mock --out output/weld_runs
    python weldment_run.py --from-ir path/to/weldment_ir.json --worker solidworks --out output/weld_runs
    python weldment_run.py --drawing data/inputs/drawing_pdfs/SB18956.pdf --worker solidworks --out output/weld_runs   # PAID extraction

``--from-ir`` / ``--fixture`` read a hand-authored plan and make NO API call. ``--drawing`` extracts
with the configured model (budget-guarded; the run stops with exit 9 at the cap). A run that pauses
for a missing specification exits 3 and prints the questions; fix them with ``--correct``.

Exit codes: 0 completed, 1 completed with warnings, 2 failed, 3 needs input, 4 cancelled, 9 budget cap.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("PYTHONUTF8", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent))

EXIT = {"completed": 0, "completed_with_warnings": 1, "failed": 2, "needs_input": 3, "cancelled": 4}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--drawing", type=Path, help="a weldment drawing (PDF/PNG); extraction is PAID")
    src.add_argument("--from-ir", type=Path, help="a hand-authored Weldment IR JSON (no API cost)")
    src.add_argument("--fixture", choices=["frame", "incomplete", "wrong_count"], help="a built-in fixture IR (no API cost)")
    ap.add_argument("--worker", choices=["auto", "mock", "solidworks"], default="auto")
    ap.add_argument("--out", type=Path, default=Path("output/weld_runs"), help="store root (runs go under <out>/weldments/)")
    ap.add_argument("--correct", metavar="RUN_ID[:REV]", help="apply --patch JSON file to a run's revision and re-run")
    ap.add_argument("--patch", type=Path, help="JSON list of patches for --correct")
    ap.add_argument("--json", action="store_true", help="print the final snapshot as JSON")
    a = ap.parse_args(argv)

    from pipeline.weldments import corrections, fixtures
    from pipeline.weldments.orchestrator import Orchestrator
    from pipeline.weldments.schema import load_ir
    from pipeline.weldments.snapshot import snapshot
    from pipeline.weldments.store import RunStore

    store = RunStore(a.out)
    orch = Orchestrator(store)
    try:
        if a.correct:
            run_id, _, rev = a.correct.partition(":")
            base = int(rev) if rev else store.revisions(run_id)[-1]
            res = corrections.correct(store, run_id, base, json.loads(a.patch.read_text(encoding="utf-8")))
            run_id, rev = run_id, res["revision"]
            state = orch.execute(run_id, rev, from_stage=res["from_stage"])
        else:
            if a.fixture:
                ir = {"frame": fixtures.frame_ir, "incomplete": fixtures.incomplete_ir, "wrong_count": fixtures.wrong_count_ir}[a.fixture]()
                run_id, rev = orch.create(source_bytes=f"fixture:{a.fixture}".encode(), name=f"fixture-{a.fixture}.json",
                                          worker=a.worker, ir=ir)
            elif a.from_ir:
                run_id, rev = orch.create(source_bytes=a.from_ir.read_bytes(), name=a.from_ir.name, worker=a.worker,
                                          ir=load_ir(json.loads(a.from_ir.read_text(encoding="utf-8"))))
            elif a.drawing:
                run_id, rev = orch.create(source_path=a.drawing, name=a.drawing.name, worker=a.worker)
            else:
                ap.error("give --drawing, --from-ir, --fixture or --correct")
            state = orch.execute(run_id, rev)
    except Exception as e:      # noqa: BLE001
        from pipeline.budget import BudgetExceeded
        if isinstance(e, BudgetExceeded):
            print(f"stopped by the API cost limit: {e}", file=sys.stderr)
            return 9
        raise
    snap = snapshot(store, run_id, rev)
    if a.json:
        print(json.dumps(snap, indent=2, default=str))
    else:
        print(f"{run_id} rev {rev}: {state}  (worker {snap['worker']['kind']}, {snap['elapsed_s']}s, cost {snap['cost'] and snap['cost']['actual_usd']})")
        for s in snap["stages"]:
            print(f"  {s['status']:8s} {s['label']}")
        v = snap["validation"]
        print(f"  score {v['score']} (provisional {v['provisional_score']}), coverage {v['coverage']}, critical failed {v['critical_failed']}")
        for u in snap["needs_input"]:
            print(f"  NEEDS INPUT {u['field_path']}: {u['question']}")
        if snap["error"]:
            print(f"  ERROR {snap['error']}")
        for art in snap["artifacts"]:
            if art["final"]:
                print(f"  FINAL {art['kind']}: {store.artifact(run_id, rev, art['id'])[1]}")
    return EXIT.get(state, 2)


if __name__ == "__main__":
    raise SystemExit(main())
