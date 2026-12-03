"""v9 live acceptance driver (3D -> 2D fidelity). Same cases as v8_accept; evidence lands in outputs/solidflow_upgrade/<run_id>/ (repo root, generated, not source).

    python tools/v9_accept.py --run-id 2026-12-02_fidelity block cbore p116 ring multipage
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import v8_accept as v8  # noqa: E402
from tools.v7_env import REPO  # noqa: E402


# D05: a reference that belongs to a DIFFERENT part (A001651E's drawing for A001151E's model) must not produce a verified drawing
v8.CASES["wrongref"] = {"part": v8.FO / "A001151E" / "115C_ir.SLDPRT", "pdf": v8.SP / "A001651E.PDF"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", nargs="*")
    ap.add_argument("--run-id", default="fidelity")
    ap.add_argument("--work", default=str(Path(os.environ.get("TEMP", ".")) / "v9_work"))
    ap.add_argument("--cache", default=str(REPO / "outputs" / "solidflow_upgrade" / "_extraction_cache"))
    ap.add_argument("--no-sections", action="store_true")
    ap.add_argument("--mode", default=None, help="layout mode: reference_exact | manufacturing_optimized (default: by reference)")
    a = ap.parse_args(argv)
    import shutil
    v8.EVID = REPO / "outputs" / "solidflow_upgrade" / a.run_id / "drawings"
    cache = Path(a.cache)
    cache.mkdir(parents=True, exist_ok=True)
    if not any(cache.iterdir()):                                          # first use: seed from the saved v8 extractions (a hit costs no API call)
        old = REPO / "docs" / "solidflow-upgrades" / "v8-evidence" / "_cache"
        if old.is_dir():
            shutil.copytree(old, cache, dirs_exist_ok=True)
    opts = {"sections": not a.no_sections}
    if a.mode:
        opts["layout_mode"] = a.mode
    names = [n for n in a.scenario if n in v8.CASES]
    if not names:
        print(list(v8.CASES))
        return 0
    for n in names:                                    # one job per case so evidence folders are per case
        summ = v8.run_cases([n], n, Path(a.work) / n, cache, opts)
        src = Path(a.work) / n / "data" / "reference" / "extractions"      # keep fresh extractions so a rerun makes no paid call
        if src.is_dir():
            shutil.copytree(src, cache, dirs_exist_ok=True)
        for p in summ["parts"]:
            rep = p.get("replication") or {}
            print(n, p["part"], p["state"], rep.get("status"), "-", rep.get("reason"))
        print("  budget", summ["budget_before"], "->", summ["budget_after"], "| inputs unchanged:", summ["inputs_unchanged"], "| wall", summ["wall_s"], flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
