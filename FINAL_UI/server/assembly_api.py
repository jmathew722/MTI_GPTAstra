"""Assembly API (contract v1: docs/assembly/API.md) and the weldment profile / layout-analysis routes.

Mounted by ``app.py`` through :func:`install`, behind ``MCAGENT_ASSEMBLY`` (default OFF until the release gates pass; ``1`` turns it on). Assembly runs live in their own store
(``<DATA>/assemblies/<run>/rev-NNN``); nothing here reads a part run or a weldment run. Clients send ids and plans only: component files are referenced by path and
must lie under an allowlisted root (``MCAGENT_ASSEMBLY_ROOTS``, ``;`` separated; default: the repository's ``data/inputs`` and ``FINAL_OUTPUTs``) and every file served is an
artifact registered in the revision's manifest (path-checked). Analysis (``/analyze``) needs no CAD and no API cost.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

_CACHE: dict[str, Any] = {}
TERMINAL = ("completed", "completed_with_warnings", "failed", "cancelled")


class AnalyzeRequest(BaseModel):
    ir: dict
    interference: bool = True


class RunRequest(BaseModel):
    ir: Optional[dict] = None
    fixture: Optional[str] = None
    worker: str = Field(default="auto", pattern="^(auto|mock|solidworks)$")
    options: dict = Field(default_factory=dict)


class CorrectionRequest(BaseModel):
    base_revision: int
    patches: list[dict]


class WeldAnalyzeRequest(BaseModel):
    ir: dict
    density_kg_m3: Optional[float] = Field(default=None, gt=0)
    reference_check: bool = False


def enabled() -> bool:
    return os.environ.get("MCAGENT_ASSEMBLY", "0").strip().lower() in ("1", "true", "on", "yes")


def _roots(app_module) -> list[Path]:
    env = os.environ.get("MCAGENT_ASSEMBLY_ROOTS", "").strip()
    if env:
        return [Path(p).resolve() for p in env.split(";") if p.strip()]
    repo = Path(app_module.PROJECT_DIR).resolve().parent
    return [p for p in (repo / "data" / "inputs", repo / "FINAL_OUTPUTs") if p.is_dir()]


def make_router(app_module) -> APIRouter:
    r = APIRouter()
    project = Path(app_module.PROJECT_DIR)
    if str(project) not in sys.path:
        sys.path.insert(0, str(project))
    root = Path(os.environ.get("MCAGENT_ASSEMBLY_STORE", "").strip() or app_module.DATA_DIR)

    def orch():
        if "orch" not in _CACHE:
            from pipeline.assembly.orchestrator import AssemblyOrchestrator
            from pipeline.assembly.store import AssemblyRunStore
            _CACHE["orch"] = AssemblyOrchestrator(AssemblyRunStore(root), lease_root=root, allowed_roots=_roots(app_module))
        return _CACHE["orch"]

    def store():
        return orch().store

    def worker_status(kind: str) -> dict:
        key = f"worker-{kind}"
        hit = _CACHE.get(key)
        if hit and time.time() - hit[0] < 5:
            return hit[1]
        info = {"kind": kind, "connected": False, "reason": "", "queue": 0}
        try:
            wf = orch().workers.get(kind)
            ok, why = wf().available() if wf else (False, "not configured")
            info["connected"], info["reason"] = bool(ok), why
            if kind == "solidworks":
                from pipeline.weldments.worker_solidworks import queue_depth
                info["queue"] = queue_depth()
        except Exception as e:      # noqa: BLE001
            info["reason"] = f"{type(e).__name__}"
        _CACHE[key] = (time.time(), info)
        return info

    def get_run(run_id: str):
        from pipeline.assembly.store import ASM_RUN_ID
        if not ASM_RUN_ID.match(run_id or "") or not store().revisions(run_id):
            raise HTTPException(404, "no such assembly run")

    def pick_rev(run_id: str, revision: Optional[int]) -> int:
        get_run(run_id)
        revs = store().revisions(run_id)
        if revision is None:
            return revs[-1]
        if revision not in revs:
            raise HTTPException(404, f"no revision {revision}")
        return revision

    # ------------------------------------------------------------ capability / fixtures / library
    @r.get("/api/assemblies/capability")
    def capability():
        sw = worker_status("solidworks")
        from pipeline.assembly import interference as I
        return {"solidworks": bool(sw["connected"]), "solidworks_reason": sw["reason"], "mock": True, "reference_interference": I.available()[0], "flag": True, "contract": 1,
                "mates": ["fixed", "coincident", "concentric", "parallel", "perpendicular", "distance", "angle"], "store_root": str(root),
                "roots": [str(p) for p in _roots(app_module)]}

    @r.get("/api/assemblies/fixtures")
    def fixtures_list():
        from pipeline.assembly import fixtures
        return [{"id": k, "description": fixtures.DESCRIPTIONS.get(k, ""), "expect": fixtures.get(k).get("expect")} for k in fixtures.FIXTURES]

    @r.get("/api/assemblies/fixtures/{name}")
    def fixture(name: str):
        from pipeline.assembly import fixtures
        if name not in fixtures.FIXTURES:
            raise HTTPException(404, "no such fixture")
        return fixtures.get(name)

    @r.get("/api/assemblies/library")
    def library(root_index: int = 0, sub: str = ""):
        """SLDPRT / SLDASM files under an allowlisted root (names and paths only; no content). ``sub`` is a relative folder inside the root."""
        roots = _roots(app_module)
        if not roots or root_index < 0 or root_index >= len(roots):
            raise HTTPException(404, "no such root")
        base = roots[root_index]
        target = (base / sub).resolve() if sub else base
        if base != target and base not in target.parents:
            raise HTTPException(400, "that folder is outside the allowed root")
        files = []
        if target.is_dir():
            for p in sorted(target.rglob("*")):
                if p.suffix.lower() in (".sldprt", ".sldasm") and not p.name.startswith("~$"):
                    files.append({"name": p.name, "path": str(p), "kind": "assembly" if p.suffix.lower() == ".sldasm" else "part", "size": p.stat().st_size})
                if len(files) >= 400:
                    break
        return {"root": str(base), "folder": str(target), "files": files, "truncated": len(files) >= 400}

    # ------------------------------------------------------------ analysis (no CAD)
    @r.post("/api/assemblies/analyze")
    def analyze(req: AnalyzeRequest):
        """Validation findings, mate solve, degrees of freedom, BOM and reference interference for a plan; instant, no CAD, no cost."""
        from pipeline.assembly import bom as B
        from pipeline.assembly import interference as I
        from pipeline.assembly import solver as S
        from pipeline.assembly import validate as V
        from pipeline.assembly.schema import load_ir
        try:
            ir = load_ir(req.ir)
        except Exception as e:      # noqa: BLE001
            raise HTTPException(422, f"invalid assembly plan: {str(e)[:400]}")
        findings = V.validate(ir)
        out: dict[str, Any] = {"findings": [f.as_dict() for f in findings], "blocking": any(f.severity == "error" for f in findings)}
        if out["blocking"]:
            return out
        sol = S.solve(ir)
        out["solve"] = sol.as_dict()
        out["bom"] = B.bom(ir)
        if req.interference and I.available()[0] and any(c.fixture_solid for c in ir.components):
            res = I.check(ir, sol.poses)
            out["interference_reference"] = [x.as_dict() for x in res]
            out["interference_unintended"] = [x.as_dict() for x in I.unintended(res)]
        return out

    # ------------------------------------------------------------------ runs
    @r.post("/api/assemblies/runs")
    def create_run(req: RunRequest):
        from pipeline.assembly.schema import load_ir
        o = orch()
        if req.worker == "solidworks":
            ok, why = o.workers["solidworks"]().available()
            if not ok:
                raise HTTPException(409, f"SolidWorks is not available: {why}")
        data = req.ir
        if data is None and req.fixture:
            from pipeline.assembly import fixtures
            if req.fixture not in fixtures.FIXTURES:
                raise HTTPException(404, "no such fixture")
            data = fixtures.get(req.fixture)["ir"]
        if data is None:
            raise HTTPException(400, "give an assembly plan in 'ir' or a 'fixture' name")
        try:
            ir = load_ir(data)
        except Exception as e:      # noqa: BLE001
            raise HTTPException(422, f"invalid assembly plan: {str(e)[:400]}")
        run_id, rev = o.create(ir=ir, name=f"{ir.assembly_id}.json", worker=req.worker, options=req.options)
        o.start_async(run_id, rev)
        return {"run_id": run_id, "revision": rev, "state": "queued"}

    @r.get("/api/assemblies/runs")
    def list_runs():
        from pipeline.assembly.snapshot import summary_row
        rows = []
        for rid in store().runs():
            try:
                row = summary_row(store(), rid)
            except Exception:      # noqa: BLE001
                row = None
            if row:
                rows.append(row)
        rows.sort(key=lambda x: x["created_at"], reverse=True)
        return rows

    @r.get("/api/assemblies/runs/{run_id}")
    def run_status(run_id: str, revision: Optional[int] = None):
        from pipeline.assembly.snapshot import snapshot
        rev = pick_rev(run_id, revision)
        man = store().manifest(run_id, rev)
        return snapshot(store(), run_id, rev, worker_status(man["worker"]["kind"]))

    @r.get("/api/assemblies/runs/{run_id}/events")
    async def run_events(run_id: str, request: Request, since: int = 0, revision: Optional[int] = None):
        rev = pick_rev(run_id, revision)
        last = request.headers.get("last-event-id")
        if last and last.isdigit():
            since = max(since, int(last))

        async def gen():
            cursor, idle = since, 0.0
            while True:
                if await request.is_disconnected():
                    return
                evs = store().events(run_id, rev, cursor)
                for ev in evs:
                    cursor = ev["seq"]
                    yield f"id: {ev['seq']}\ndata: {json.dumps(ev)}\n\n"
                    idle = 0.0
                man = store().manifest(run_id, rev)
                if not evs and (man.get("sealed") or man["state"] in TERMINAL + ("needs_input",)) and man.get("sequence", 0) <= cursor:
                    return
                await asyncio.sleep(0.3)
                idle += 0.3
                if idle >= 15:
                    idle = 0.0
                    yield ": heartbeat\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @r.post("/api/assemblies/runs/{run_id}/cancel")
    def cancel(run_id: str, revision: Optional[int] = None):
        rev = pick_rev(run_id, revision)
        return {"run_id": run_id, "revision": rev, "state": orch().cancel(run_id, rev)}

    @r.post("/api/assemblies/runs/{run_id}/retry")
    def retry(run_id: str, revision: Optional[int] = None):
        from pipeline.assembly.store import StoreError
        rev = pick_rev(run_id, revision)
        try:
            new = orch().retry(run_id, rev)
        except StoreError as e:
            raise HTTPException(409, str(e))
        orch().start_async(run_id, new)
        return {"run_id": run_id, "revision": new, "state": "queued"}

    @r.post("/api/assemblies/runs/{run_id}/corrections")
    def corrections(run_id: str, req: CorrectionRequest):
        from pipeline.assembly.store import StoreError
        get_run(run_id)
        try:
            new = orch().correct(run_id, req.base_revision, req.patches)
        except StoreError as e:
            latest = store().revisions(run_id)[-1]
            if "stale" in str(e):
                return JSONResponse(status_code=409, content={"detail": str(e), "latest_revision": latest})
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(422, str(e)[:400])
        except Exception as e:      # noqa: BLE001 - schema validation of the patched plan
            raise HTTPException(422, f"the corrected plan is invalid: {str(e)[:400]}")
        orch().start_async(run_id, new)
        return {"run_id": run_id, "revision": new, "state": "queued"}

    # ------------------------------------------------------------- artifacts
    @r.get("/api/assemblies/runs/{run_id}/artifacts/{artifact_id}")
    def artifact(run_id: str, artifact_id: str, revision: Optional[int] = None):
        from pipeline.assembly.store import StoreError
        rev = pick_rev(run_id, revision)
        try:
            a, p = store().artifact(run_id, rev, artifact_id)
        except StoreError:
            raise HTTPException(404, "no such artifact in this revision")
        return FileResponse(p, filename=a["name"], headers={"X-Artifact-Sha256": a["sha256"]})

    @r.get("/api/assemblies/runs/{run_id}/model.stl")
    def model(run_id: str, revision: Optional[int] = None, preview: int = 0):
        rev = pick_rev(run_id, revision)
        man = store().manifest(run_id, rev)
        fin = next((a for a in man["artifacts"] if a["kind"] == "stl" and a.get("final")), None)
        if fin is None and preview:
            fin = next((a for a in man["artifacts"] if a["id"] == "preview_model"), None)
        if fin is None:
            reason = "the mock worker produces no verified model: the STL must come from a saved native revision" if man["worker"]["kind"] == "mock" else None
            if man["state"] in ("queued", "running"):
                reason = "the run has not published a verified model yet"
            elif man["state"] == "needs_input":
                reason = "the run is paused: the plan has blocking findings"
            elif man["state"] in ("failed", "cancelled"):
                reason = f"the run {man['state']}; no verified model was published"
            raise HTTPException(404, reason or "no verified final STL for this revision")
        return FileResponse(store().rev_dir(run_id, rev) / fin["path"], media_type="model/stl", filename=fin["name"],
                            headers={"X-Artifact-Sha256": fin["sha256"], "X-Stl-Final": str(bool(fin.get("final"))).lower()})

    # ------------------------------------------------- weldment profiles / layout analysis (no CAD)
    @r.get("/api/weldments/profiles")
    def weld_profiles(units: str = "inch"):
        from pipeline.weldments import profiles
        if units not in ("inch", "mm"):
            raise HTTPException(400, "units must be inch or mm")
        return profiles.catalog_json(units)

    @r.post("/api/weldments/analyze")
    def weld_analyze(req: WeldAnalyzeRequest):
        """Path analysis, the trim plan and the independent cut list for a Weldment IR; no CAD, no cost."""
        from pipeline.weldments import paths, trim
        from pipeline.weldments.schema import load_ir
        try:
            ir = load_ir(req.ir)
        except Exception as e:      # noqa: BLE001
            raise HTTPException(422, f"invalid weldment plan: {str(e)[:400]}")
        gate = ir.spec_gate()
        secs = trim._sections(ir)
        rep = paths.analyze_paths(ir, supports=trim._supports(ir, secs))
        plans = trim.plan_trims(ir, rep)
        rows = trim.cut_list(ir, plans, req.density_kg_m3, "user value" if req.density_kg_m3 else "")
        out = {"needs_input": [u.model_dump(mode="json") for u in gate], "paths": rep.as_dict(), "trim": {k: v.as_dict() for k, v in plans.items()}, "cut_list": rows,
               "convention": trim.CONVENTION, "cut_list_csv": trim.cut_list_csv(rows) if rows else ""}
        if req.reference_check:
            try:
                out["reference"] = trim.reference_lengths(ir, plans)
            except Exception as e:      # noqa: BLE001
                out["reference"] = {"error": f"{type(e).__name__}: {e}"}
        return out

    return r


def install(app, app_module) -> None:
    """The weldment profile/analyze routes are read-only and always on; the assembly routes are added only when MCAGENT_ASSEMBLY=1."""
    router = make_router(app_module)
    for route in router.routes:
        path = getattr(route, "path", "")
        if path.startswith("/api/weldments/") or enabled():
            app.router.routes.append(route)
