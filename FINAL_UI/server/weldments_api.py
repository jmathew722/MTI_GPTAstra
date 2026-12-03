"""Weldments API (contract v1: docs/weldments/API.md).

Mounted by ``app.py`` through :func:`install`, behind ``MCAGENT_WELDMENTS`` (default on; ``0`` adds no
route and changes nothing else). Weldment runs live in their own store (``<DATA>/weldments/<run>/rev-NNN``)
and their own state; nothing here ever reads a part run, and nothing falls back to one. Clients send ids
only; every file served is an artifact registered in the revision's manifest (path-checked).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

_CACHE: dict[str, Any] = {}
TERMINAL = ("completed", "completed_with_warnings", "failed", "cancelled")


class RunRequest(BaseModel):
    session: Optional[str] = None
    part: Optional[str] = None
    source_id: Optional[str] = None
    worker: str = Field(default="auto", pattern="^(auto|mock|solidworks)$")
    ir: Optional[dict] = None
    options: dict = Field(default_factory=dict)


class CorrectionRequest(BaseModel):
    base_revision: int
    patches: list[dict]


def enabled() -> bool:
    return os.environ.get("MCAGENT_WELDMENTS", "1").strip().lower() not in ("0", "false", "off", "no")


def _wmod():
    """The pipeline's weldments package (the pipeline repo is external: it is put on sys.path first)."""
    return __import__("pipeline.weldments.orchestrator", fromlist=["Orchestrator"])


def make_router(app_module) -> APIRouter:
    r = APIRouter()
    project = Path(app_module.PROJECT_DIR)
    if str(project) not in sys.path:
        sys.path.insert(0, str(project))
    root = Path(os.environ.get("MCAGENT_WELD_STORE", "").strip() or app_module.DATA_DIR)

    def orch():
        if "orch" not in _CACHE:
            from pipeline.weldments.orchestrator import Orchestrator
            from pipeline.weldments.store import RunStore
            store = RunStore(root)
            _CACHE["orch"] = Orchestrator(store, lease_root=root)
        return _CACHE["orch"]

    def store():
        return orch().store

    def worker_status(kind: str) -> dict:
        key = f"worker-{kind}"
        hit = _CACHE.get(key)
        if hit and time.time() - hit[0] < 5:
            return hit[1]
        o = orch()
        info = {"kind": kind, "connected": False, "reason": "", "queue": 0}
        try:
            wf = o.workers.get(kind)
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
        from pipeline.weldments.store import RUN_ID
        if not RUN_ID.match(run_id or "") or not store().revisions(run_id):
            raise HTTPException(404, "no such weldment run")

    def pick_rev(run_id: str, revision: Optional[int]) -> int:
        get_run(run_id)
        revs = store().revisions(run_id)
        if revision is None:
            return revs[-1]
        if revision not in revs:
            raise HTTPException(404, f"no revision {revision}")
        return revision

    def source_file(session: str, part: str) -> tuple[Path, str]:
        sdir = app_module._session_dir(session)
        pname = app_module._sanitize(part)
        odir = sdir / app_module.ORIGINALS_DIRNAME
        for ext in (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"):
            c = odir / f"{pname}{ext}"
            if c.is_file():
                return c, c.name
        full = sdir / pname / app_module.OVERVIEW_FILENAME
        if full.is_file():
            return full, f"{pname}.jpg"
        raise HTTPException(400, "that part has no uploaded drawing; import a PDF or image first")

    # ------------------------------------------------------------ capability
    @r.get("/api/weldments/capability")
    def capability():
        sw = worker_status("solidworks")
        lib = False
        try:
            from pipeline.weldments.worker_solidworks import profile_library_present
            lib = profile_library_present() if os.name == "nt" else False
        except Exception:      # noqa: BLE001
            pass
        return {"solidworks": bool(sw["connected"]), "solidworks_reason": sw["reason"], "mock": True, "profile_library": lib,
                "flag": True, "contract": 1, "store_root": str(root)}

    # ------------------------------------------------------------------ runs
    @r.post("/api/weldments/runs")
    def create_run(req: RunRequest):
        from pipeline.weldments.schema import load_ir
        o = orch()
        worker = req.worker
        if worker == "solidworks":
            ok, why = (o.workers["solidworks"]().available())
            if not ok:
                raise HTTPException(409, f"SolidWorks is not available: {why}")
        ir = None
        if req.ir is not None:
            try:
                ir = load_ir(req.ir)
            except Exception as e:      # noqa: BLE001
                raise HTTPException(422, f"invalid weldment plan: {str(e)[:300]}")
        if req.session and req.part:
            path, name = source_file(req.session, req.part)
            run_id, rev = o.create(source_path=path, name=name, worker=worker, options=req.options, ir=ir)
        elif ir is not None:
            run_id, rev = o.create(source_bytes=json.dumps(req.ir, sort_keys=True).encode(), name=f"{ir.assembly_id}.json",
                                   worker=worker, options=req.options, ir=ir)
        else:
            raise HTTPException(400, "give {session, part} (an uploaded drawing) or a weldment plan in 'ir'")
        o.start_async(run_id, rev)
        return {"run_id": run_id, "revision": rev, "state": "queued"}

    @r.get("/api/weldments/runs")
    def list_runs():
        from pipeline.weldments.snapshot import summary_row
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

    @r.get("/api/weldments/runs/{run_id}")
    def run_status(run_id: str, revision: Optional[int] = None):
        from pipeline.weldments.snapshot import snapshot
        rev = pick_rev(run_id, revision)
        man = store().manifest(run_id, rev)
        return snapshot(store(), run_id, rev, worker_status(man["worker"]["kind"]))

    @r.get("/api/weldments/runs/{run_id}/events")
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
                if not evs and (man.get("sealed") or man["state"] in TERMINAL + ("needs_input",)) \
                        and man.get("sequence", 0) <= cursor:
                    return
                await asyncio.sleep(0.3)
                idle += 0.3
                if idle >= 15:
                    idle = 0.0
                    yield ": heartbeat\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @r.post("/api/weldments/runs/{run_id}/cancel")
    def cancel(run_id: str, revision: Optional[int] = None):
        rev = pick_rev(run_id, revision)
        return {"run_id": run_id, "revision": rev, "state": orch().cancel(run_id, rev)}

    @r.post("/api/weldments/runs/{run_id}/retry")
    def retry(run_id: str, revision: Optional[int] = None):
        from pipeline.weldments.store import StoreError
        rev = pick_rev(run_id, revision)
        try:
            new = orch().retry(run_id, rev)
        except StoreError as e:
            raise HTTPException(409, str(e))
        orch().start_async(run_id, new)
        return {"run_id": run_id, "revision": new, "state": "queued"}

    @r.post("/api/weldments/runs/{run_id}/corrections")
    def corrections(run_id: str, req: CorrectionRequest):
        from pipeline.weldments import corrections as corr
        from pipeline.weldments.store import StoreError
        get_run(run_id)
        try:
            res = corr.correct(store(), run_id, req.base_revision, req.patches)
        except corr.StaleRevision as e:
            return JSONResponse(status_code=409, content={"detail": str(e), "latest_revision": e.latest})
        except corr.PatchError as e:
            raise HTTPException(422, str(e))
        except StoreError as e:
            raise HTTPException(409, str(e))
        orch().start_async(run_id, res["revision"], res["from_stage"])
        return {"run_id": run_id, "revision": res["revision"], "state": "queued", "invalidated": res["invalidated"],
                "full_rebuild": res["full_rebuild"]}

    # ------------------------------------------------------------- artifacts
    @r.get("/api/weldments/runs/{run_id}/artifacts/{artifact_id}")
    def artifact(run_id: str, artifact_id: str, revision: Optional[int] = None):
        from pipeline.weldments.store import StoreError
        rev = pick_rev(run_id, revision)
        try:
            a, p = store().artifact(run_id, rev, artifact_id)
        except StoreError:
            raise HTTPException(404, "no such artifact in this revision")
        return FileResponse(p, filename=a["name"], headers={"X-Artifact-Sha256": a["sha256"]})

    @r.get("/api/weldments/runs/{run_id}/model.stl")
    def final_model(run_id: str, revision: Optional[int] = None, preview: int = 0):
        rev = pick_rev(run_id, revision)
        man = store().manifest(run_id, rev)
        fin = next((a for a in man["artifacts"] if a["kind"] == "stl" and a.get("final")), None)
        if fin is None and preview:
            fin = next((a for a in man["artifacts"] if a["id"] == "preview_model"), None)
        if fin is None:
            reason = {"mock": "the mock worker produces no verified model: the STL must come from a saved native revision",
                      }.get(man["worker"]["kind"]) if man["worker"]["kind"] == "mock" else None
            if man["state"] in ("queued", "running"):
                reason = "the run has not published a verified model yet"
            elif man["state"] == "needs_input":
                reason = "the run is paused for missing specifications"
            elif man["state"] in ("failed", "cancelled"):
                reason = f"the run {man['state']}; no verified model was published"
            raise HTTPException(404, reason or "no verified final STL for this revision")
        p = store().rev_dir(run_id, rev) / fin["path"]
        return FileResponse(p, media_type="model/stl", filename=fin["name"],
                            headers={"X-Artifact-Sha256": fin["sha256"], "X-Stl-Final": str(bool(fin.get("final"))).lower()})

    @r.get("/api/weldments/runs/{run_id}/members/{instance_id}.stl")
    def member_stl(run_id: str, instance_id: str, revision: Optional[int] = None):
        rev = pick_rev(run_id, revision)
        man = store().manifest(run_id, rev)
        a = next((a for a in man["artifacts"] if a["kind"] == "member_preview" and a["id"] == f"member-{instance_id}"), None)
        if a is None:
            raise HTTPException(404, "no preview mesh for that member in this revision")
        return FileResponse(store().rev_dir(run_id, rev) / a["path"], media_type="model/stl")

    @r.get("/api/weldments/runs/{run_id}/source/page/{n}.png")
    def source_page(run_id: str, n: int, revision: Optional[int] = None):
        from pipeline.weldments.extract import render_page
        from pipeline.weldments.store import StoreError
        rev = pick_rev(run_id, revision)
        man = store().manifest(run_id, rev)
        try:
            _, p = store().artifact(run_id, rev, "source")
        except StoreError:
            raise HTTPException(404, "no source drawing")
        if p.suffix.lower() not in (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"):
            raise HTTPException(404, "this run was started from a plan, not a drawing: there is no page to render")
        try:
            png = render_page(p, n)
        except IndexError:
            raise HTTPException(404, f"the drawing has no page {n}")
        except Exception as e:      # noqa: BLE001
            raise HTTPException(500, f"could not render the page ({type(e).__name__})")
        return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=300"})

    return r


def install(app, app_module) -> None:
    """Add the routes directly to ``app`` (same pattern as materials_api: tests that list app.routes keep working)."""
    if not enabled():
        return
    for route in make_router(app_module).routes:
        app.router.routes.append(route)
