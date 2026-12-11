"""Run a weldment fixture through the real orchestrator on a live SolidWorks (no API cost). Usage: python tools/weld_live.py --out <dir> miter_frame t_junction ..."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline.weldments import fixtures as FX
from pipeline.weldments.orchestrator import Orchestrator
from pipeline.weldments.store import RunStore


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("names", nargs="+")
    a = ap.parse_args()
    store = RunStore(Path(a.out))
    rows = []
    for n in a.names:
        ir = FX.V15[n]() if n in getattr(FX, "V15", {}) else getattr(FX, n + "_ir")()
        orch = Orchestrator(store)
        t0 = time.time()
        run, rev = orch.create(source_bytes=ir.model_dump_json().encode(), name=n + ".json", worker="solidworks", ir=ir)
        state = orch.execute(run, rev)
        man = store.manifest(run, rev)
        checks = man.get("validation", {}).get("checks", [])
        bad = [c["id"] for c in checks if c["status"] == "fail"]
        rows.append({"fixture": n, "state": state, "run": run, "passed": sum(c["status"] == "pass" for c in checks), "failed": bad,
                     "unknown": sum(c["status"] == "unknown" for c in checks), "seconds": round(time.time() - t0, 1)})
        print(n, state, rows[-1]["passed"], "failed:", bad, rows[-1]["seconds"], "s", flush=True)
    (Path(a.out) / "summary.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
