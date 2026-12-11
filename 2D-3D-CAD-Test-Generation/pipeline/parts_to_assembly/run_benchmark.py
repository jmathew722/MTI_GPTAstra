"""Run one packaged benchmark level end to end (parts folder + drawing + BOM -> native assembly) into <benchmark>/Output.

    python -m pipeline.parts_to_assembly.run_benchmark --level 3 [--no-record] [--no-explode] [--no-llm]

Reads ONLY Input_Parts, Assembly_Drawing and BOM. Evaluator_Only is never touched here (see score.py, a separate final stage)."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from . import contract as C
from .engine import run_job

ROOT = Path(__file__).resolve().parents[3] / "SolidFlow_Assembly_Tests" / "Benchmarks"


def preflight(bench: Path) -> dict:
    r = subprocess.run([sys.executable, str(bench.parents[1] / "Scripts" / "preflight.py"), str(bench)], capture_output=True, text=True, encoding="utf-8")
    return {"returncode": r.returncode, "stdout": r.stdout[-1500:], "stderr": r.stderr[-500:]}


def write_report(out: Path, res: dict, req: dict) -> None:
    g = res.get("gates") or {}
    fd = res.get("full_definition") or {}
    lines = [f"# Parts to Assembly: Level {req['level']} run report", "",
             f"- State: **{res.get('state')}**  (elapsed {res.get('elapsed_ms', 0) / 1000:.1f} s, API cost ${float((res.get('run_cost') or {}).get('usd') or 0):.4f})",
             f"- Instances: {len(res.get('instances') or [])}; fixed: {fd.get('fixed_components')}; not fully constrained: {fd.get('not_fully_constrained')}",
             f"- Mate errors: {res.get('mate_errors')}; unintended interference pairs: {res.get('interference_count')}",
             f"- Gates: {json.dumps(g)}", f"- Exploded view: {json.dumps(res.get('exploded_view'), default=str)[:400]}",
             f"- Recording: {json.dumps(res.get('recording'), default=str)[:400]}", f"- Assumptions: {res.get('assumptions')}", f"- Corrections: {len(res.get('corrections') or [])}",
             f"- Warnings: {res.get('warnings')}", "", "Synthetic CC0 benchmark data (SolidFlow_Assembly_Tests). Not a manufacturing release; simplified hardware.",
             "Scoring against the evaluator reference is a separate stage (score.py) and is not part of this report."]
    (out / "QA").mkdir(parents=True, exist_ok=True)
    (out / "QA" / "final_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--level", type=int, required=True, choices=(3, 4))
    ap.add_argument("--no-record", action="store_true")
    ap.add_argument("--no-explode", action="store_true")
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    bench = ROOT / f"Level_{a.level}"
    out = Path(a.out) if a.out else bench / "Output"
    out.mkdir(parents=True, exist_ok=True)
    old = [p for p in out.iterdir() if p.name != "_previous_runs"]
    if old:                                   # never overwrite or delete an earlier run: move it aside under a timestamp
        import shutil
        dst = out / "_previous_runs" / time.strftime("%Y%m%d_%H%M%S")
        dst.mkdir(parents=True, exist_ok=True)
        for p in old:
            shutil.move(str(p), str(dst / p.name))
    (out / "Logs").mkdir(exist_ok=True)
    pf = preflight(bench)
    C.write_json_atomic(out / "Logs" / "preflight.json", pf)
    req = {"level": a.level, "parts_dir": str(bench / "Input_Parts"), "drawing_pdf": str(bench / "Assembly_Drawing" / "Assembly.pdf"), "bom_csv": str(bench / "BOM" / "components.csv"),
           "recording": not a.no_record, "exploded": not a.no_explode, "use_llm": not a.no_llm, "worker": "solidworks", "options": {"accept_documented_assumptions": True},
           "dataset": "packaged synthetic CC0 benchmark (SolidFlow_Assembly_Tests)"}
    C.write_json_atomic(out / "job.json", {"request": req, "state": "RUNNING", "created": C.now_iso()})
    ev = C.EventLog(out, on_event=lambda e: print(f"[{e['elapsed_ms'] / 1000:7.1f}s] {e['stage']:9s} {e['status']:8s} {e['message']}", flush=True))
    t0 = time.time()
    res = run_job(out, req, ev)
    write_report(out, res, req)
    C.write_json_atomic(out / "job.json", {"request": req, "state": res.get("state"), "created": C.now_iso()})
    print(json.dumps({k: res.get(k) for k in ("state", "gates", "interference_count", "assumptions", "run_cost", "elapsed_ms", "error")}, indent=2, default=str))
    print("TOTAL", round(time.time() - t0, 1), "s")
    return 0 if res.get("state") == "VERIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
