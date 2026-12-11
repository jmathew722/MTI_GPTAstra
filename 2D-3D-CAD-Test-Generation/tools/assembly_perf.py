"""Measured performance of the Assembly / Weldments features (no SolidWorks, no API cost): solver scaling, analysis and API latency, weldment path / trim analysis.

    python tools/assembly_perf.py --out ../docs/assembly/evidence/perf_backend.json

Numbers are wall-clock on the machine that runs it and are recorded with that machine's description. The UI and the live SolidWorks timings are measured elsewhere
(``FINAL_UI/tests/e2e/helpers/ui_perf.js`` and ``tools/assembly_live.py``) and merged into docs/assembly/PERFORMANCE_REPORT.md.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("PYTHONUTF8", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _stats(xs: list[float]) -> dict:
    xs = sorted(xs)
    p = lambda q: xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]      # noqa: E731
    return {"n": len(xs), "min_ms": round(xs[0] * 1000, 2), "p50_ms": round(statistics.median(xs) * 1000, 2), "p95_ms": round(p(0.95) * 1000, 2), "max_ms": round(xs[-1] * 1000, 2)}


def tile(ir, k: int):
    """k copies of an assembly side by side (ids prefixed, each copy shifted 500 mm in x): the structure stays valid, the size scales."""
    d = ir.model_dump(mode="json")
    base = json.loads(json.dumps(d))
    d["instances"], d["mates"] = [], []
    for n in range(k):
        for i in base["instances"]:
            j = json.loads(json.dumps(i))
            j["id"] = f"t{n}_{i['id']}"
            j["pose"]["position"][0] += 500.0 * n
            d["instances"].append(j)
        for m in base["mates"]:
            j = json.loads(json.dumps(m))
            j["id"] = f"t{n}_{m['id']}"
            j["a"]["instance"] = f"t{n}_{m['a']['instance']}"
            if j.get("b"):
                j["b"]["instance"] = f"t{n}_{m['b']['instance']}"
            d["mates"].append(j)
    from pipeline.assembly.schema import AssemblyIR
    return AssemblyIR.model_validate(d)


def solver_scaling() -> list[dict]:
    from pipeline.assembly import fixtures
    from pipeline.assembly.solver import solve
    base = fixtures.get("bolted_plate")["ir"]
    from pipeline.assembly.schema import AssemblyIR
    base = AssemblyIR.model_validate(base) if isinstance(base, dict) else base
    rows = []
    for k in (1, 2, 5, 10, 20):
        ir = tile(base, k)
        ts = []
        for _ in range(3 if k >= 10 else 5):
            t0 = time.perf_counter()
            r = solve(ir)
            ts.append(time.perf_counter() - t0)
        rows.append({"instances": len(ir.instances), "mates": len(ir.mates), "converged": bool(r.converged), "dof_total": r.dof_total, **_stats(ts)})
        print(f"solver {len(ir.instances):4d} instances {len(ir.mates):4d} mates  p50 {rows[-1]['p50_ms']} ms  converged={r.converged}", flush=True)
    return rows


def api_latency() -> dict:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "FINAL_UI" / "server"))
    os.environ["MCAGENT_DATA"] = tempfile.mkdtemp(prefix="asm_perf_")
    os.environ["MCAGENT_ASSEMBLY"] = "1"
    os.environ.setdefault("MCAGENT_REPO", str(Path(__file__).resolve().parents[1]))
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import app as appmod
    import assembly_api
    from pipeline.assembly import fixtures
    from pipeline.weldments import fixtures as wfx
    api = FastAPI()
    assembly_api.install(api, appmod)
    c = TestClient(api)
    out: dict = {}

    def timed(label, fn, n):
        xs = []
        for _ in range(n):
            t0 = time.perf_counter()
            r = fn()
            xs.append(time.perf_counter() - t0)
            assert r.status_code == 200, (label, r.status_code, r.text[:200])
        out[label] = _stats(xs)
        print(f"api {label:34s} p50 {out[label]['p50_ms']} ms p95 {out[label]['p95_ms']} ms", flush=True)

    ir = json.loads(json.dumps(fixtures.get("bolted_plate")["ir"] if isinstance(fixtures.get("bolted_plate")["ir"], dict) else fixtures.get("bolted_plate")["ir"].model_dump(mode="json")))
    timed("GET /api/assemblies/capability", lambda: c.get("/api/assemblies/capability"), 30)
    timed("GET /api/assemblies/fixtures", lambda: c.get("/api/assemblies/fixtures"), 30)
    timed("POST analyze (bolted_plate, 10 inst)", lambda: c.post("/api/assemblies/analyze", json={"ir": ir}), 20)
    wir = json.loads(wfx.t_junction_ir().model_dump_json())
    timed("POST weldments/analyze (T-junction)", lambda: c.post("/api/weldments/analyze", json={"ir": wir}), 20)
    timed("POST weldments/analyze + reference", lambda: c.post("/api/weldments/analyze", json={"ir": wir, "reference_check": True}), 10)
    timed("GET weldments/profiles", lambda: c.get("/api/weldments/profiles"), 30)
    # a whole mock run: create -> terminal
    xs = []
    for _ in range(8):
        t0 = time.perf_counter()
        r = c.post("/api/assemblies/runs", json={"fixture": "bolted_plate", "worker": "mock"})
        assert r.status_code == 200, r.text
        rid = r.json()["run_id"]
        while True:
            s = c.get(f"/api/assemblies/runs/{rid}").json()
            if s["state"] in ("completed", "completed_with_warnings", "failed", "needs_input"):
                break
            time.sleep(0.02)
        xs.append(time.perf_counter() - t0)
    out["mock run end-to-end (bolted_plate)"] = _stats(xs)
    print("api mock run end-to-end p50", out["mock run end-to-end (bolted_plate)"]["p50_ms"], "ms", flush=True)
    return out


def weld_analysis() -> dict:
    from pipeline.weldments import fixtures as FX, paths as P, trim as TR
    out = {}
    for name in ("t_junction", "miter_frame", "frame"):
        ir = FX.V15[name]() if name in FX.V15 else FX.frame_ir()
        xs = []
        for _ in range(20):
            t0 = time.perf_counter()
            rep = P.analyze_paths(ir, supports=TR._supports(ir, TR._sections(ir)))
            plans = TR.plan_trims(ir, rep)
            TR.cut_list(ir, plans)
            xs.append(time.perf_counter() - t0)
        out[f"{name} ({len(ir.instances)} members): paths + trim + cut list"] = _stats(xs)
        xs = []
        for _ in range(3):
            t0 = time.perf_counter()
            TR.reference_lengths(ir, plans)
            xs.append(time.perf_counter() - t0)
        out[f"{name}: independent reference solids"] = _stats(xs)
    for k, v in out.items():
        print(f"weld {k:60s} p50 {v['p50_ms']} ms", flush=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    res = {"machine": {"platform": platform.platform(), "python": platform.python_version(), "processor": platform.processor(), "cpus": os.cpu_count()},
           "solver_scaling": solver_scaling(), "api_latency": api_latency(), "weldment_analysis": weld_analysis()}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(res, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
