"""Run assembly fixtures through the real orchestrator + SolidWorks worker and write an evidence summary (Windows + SOLIDWORKS only; no API cost).

    set SOLIDFLOW_SW_PID=<pid>            (optional: pick a SolidWorks instance)
    python tools/assembly_live.py --out ../outputs/assembly_live concentric_pin offset_bracket ...
    python tools/assembly_live.py --out ../outputs/assembly_live --all

Writes ``<out>/summary.json`` and ``<out>/summary.md``: per fixture the final state, the failed / unknown checks, and the native-vs-independent comparison.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("PYTHONUTF8", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("fixtures", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--out", type=Path, default=Path("output/assembly_live"))
    ap.add_argument("--worker", default="solidworks", choices=["solidworks", "mock"])
    ap.add_argument("--drawing", action="store_true", help="also export the optional assembly drawing (isometric + BOM table), verified by read-back")
    ap.add_argument("--record", action="store_true", help="record the SolidWorks window with OBS during each build (option `record`)")
    a = ap.parse_args(argv)

    from pipeline.assembly import fixtures
    from pipeline.assembly.orchestrator import AssemblyOrchestrator
    from pipeline.assembly.store import AssemblyRunStore

    names = list(fixtures.FIXTURES) if a.all or not a.fixtures else a.fixtures
    store = AssemblyRunStore(a.out)
    orch = AssemblyOrchestrator(store, lease_root=a.out)
    rows = []
    for name in names:
        t0 = time.time()
        fx = fixtures.get(name)
        run_id, rev = orch.create(ir=fx["ir"], worker=a.worker, options={k: True for k, on in (("record", a.record), ("export_drawing", a.drawing)) if on} or None)
        state = orch.execute(run_id, rev)
        man = store.manifest(run_id, rev)
        rd = store.rev_dir(run_id, rev)
        val = json.loads((rd / "validation" / "validation_report.json").read_text(encoding="utf-8")) if (rd / "validation" / "validation_report.json").is_file() else {}
        checks = val.get("checks", [])
        row = {"fixture": name, "run_id": run_id, "revision": rev, "state": state, "worker": man["worker"]["kind"], "seconds": round(time.time() - t0, 1),
               "score": man.get("score"), "summary": val.get("summary"),
               "failed": [{"id": c["id"], "expected": c["expected"], "observed": c["observed"], "evidence": c["evidence"]} for c in checks if c["status"] == "fail"],
               "unknown": [c["id"] for c in checks if c["status"] == "unknown"],
               "passed": sum(1 for c in checks if c["status"] == "pass"), "needs_input": man.get("needs_input"), "native": man.get("native"), "error": man.get("error"),
               "expect": fx.get("expect")}
        rows.append(row)
        print(f"{name:18s} {state:24s} passed {row['passed']:3d} failed {len(row['failed'])} unknown {len(row['unknown'])}  {row['seconds']}s", flush=True)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "summary.json").write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
    md = ["# Assembly live run summary", "", f"Worker: {a.worker}. Each row is one fixture through the full orchestrator.", "",
          "| Fixture | State | Checks passed | Failed | Unknown | Native components / mates | Seconds |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        n = r["native"] or {}
        md.append(f"| {r['fixture']} | {r['state']} | {r['passed']} | {len(r['failed'])} | {len(r['unknown'])} | {n.get('components', '-')} / {n.get('mates', '-')} | {r['seconds']} |")
    for r in rows:
        if r["failed"]:
            md += ["", f"### {r['fixture']}: failed checks"] + [f"- `{f['id']}`: expected {f['expected']}, observed {f['observed']}. {f['evidence']}" for f in r["failed"]]
    (a.out / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return 0 if all(r["state"] in ("completed", "completed_with_warnings", "needs_input") for r in rows) else 2


if __name__ == "__main__":
    raise SystemExit(main())
