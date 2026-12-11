"""Assembly run orchestration: import -> plan -> validate -> analyze -> components -> build -> verify -> publish.

Same lifecycle and storage rules as the weldment orchestrator (states queued / running / needs_input / completed / completed_with_warnings / failed / cancelled; a revision is
never rewritten once terminal; corrections create the next revision; manifest paths are relative and every artifact has a sha256) but its own run type and store.
The analysis (validation, mate solver, degrees of freedom, BOM, reference interference) never needs CAD, so it is available on any machine and for the mock worker; native
generation is a worker step and is never a dependency of the analysis, nor of drawing generation.
"""
from __future__ import annotations

import json
import threading
import time
import traceback
import zipfile
from pathlib import Path
from typing import Callable, Optional

from pipeline.assembly import bom as B
from pipeline.assembly import interference as I
from pipeline.assembly import solver as S
from pipeline.assembly import validate as V
from pipeline.assembly import verify as VF
from pipeline.assembly.base import Cancelled, Worker, WorkerContext, WorkerError, WorkerResult
from pipeline.assembly.schema import AssemblyIR, load_ir
from pipeline.assembly.store import STAGE_ORDER, AssemblyRunStore
from pipeline.weldments.store import RevisionSealed, StoreError, now, sha256_file

STORE_STAGES = set(STAGE_ORDER)
WORKER_STAGE_MAP = {"components": "components", "build": "build", "assemble": "build", "mates": "build", "native_save": "build", "verify_native": None}


def default_workers(lease_root: Path) -> dict[str, Callable[[], Worker]]:
    from pipeline.assembly.worker_mock import MockAssemblyWorker
    from pipeline.assembly.worker_solidworks import SolidWorksAssemblyWorker
    return {"mock": MockAssemblyWorker, "solidworks": lambda: SolidWorksAssemblyWorker(lease_root)}


class AssemblyOrchestrator:
    def __init__(self, store: AssemblyRunStore, workers: dict[str, Callable[[], Worker]] | None = None, lease_root: Path | None = None,
                 allowed_roots: list | None = None):
        self.store = store
        self.workers = workers or default_workers(lease_root or store.root)
        self.allowed_roots = [Path(r).resolve() for r in (allowed_roots or [])]
        self._threads: dict[tuple[str, int], threading.Thread] = {}

    # ----------------------------------------------------------------- create
    def create(self, *, ir: AssemblyIR | dict, name: str = "assembly_ir.json", worker: str = "auto", options: dict | None = None) -> tuple[str, int]:
        ir_obj = ir if isinstance(ir, AssemblyIR) else load_ir(ir)
        opts = {"export_stl": True, "interference": True, **(options or {})}
        kind = self.resolve_worker(worker)
        data = ir_obj.model_dump_json(indent=2).encode("utf-8")
        run_id, rev = self.store.create_run(None, name, kind, opts, source_bytes=data)
        self.put_ir(run_id, rev, ir_obj, source="supplied")
        self.store.emit(run_id, rev, stage="import", status="queued", state="queued", message="run created")
        return run_id, rev

    def resolve_worker(self, requested: str) -> str:
        if requested in ("mock", "solidworks"):
            return requested
        if "solidworks" in self.workers and self.workers["solidworks"]().available()[0]:
            return "solidworks"
        return "mock"

    def put_ir(self, run_id: str, rev: int, ir: AssemblyIR, source: str = "") -> None:
        p = self.store.rev_dir(run_id, rev) / "ir" / "assembly_ir.json"
        p.write_text(ir.model_dump_json(indent=2), encoding="utf-8")
        self.store.register(run_id, rev, "ir", "ir/assembly_ir.json", producer=source or "ir", id="ir")
        self.store.update(run_id, rev, units="mm", member_count=len(ir.instances))

    # ------------------------------------------------------------------- run
    def start_async(self, run_id: str, rev: int) -> threading.Thread:
        t = threading.Thread(target=self.execute, args=(run_id, rev), name=f"asm-{run_id}-{rev}", daemon=True)
        self._threads[(run_id, rev)] = t
        t.start()
        return t

    def cancel(self, run_id: str, rev: int) -> str:
        man = self.store.manifest(run_id, rev)
        if man.get("sealed"):
            return man["state"]
        self.store.request_cancel(run_id, rev)
        if man["state"] in ("queued", "needs_input") and (run_id, rev) not in self._threads:
            return self._finish(run_id, rev, "cancelled", message="cancelled before it started")
        self.store.emit(run_id, rev, stage="", status="cancel_requested", message="cancel requested")
        return man["state"]

    def _known_files(self, ir: AssemblyIR) -> set[str]:
        out = set()
        for c in ir.components:
            if c.source_kind == "part" and c.path:
                try:
                    rp = Path(c.path).resolve(strict=True)
                except OSError:
                    continue
                if any(r == rp or r in rp.parents for r in self.allowed_roots) and rp.suffix.lower() in (".sldprt", ".sldasm"):
                    out.add(c.path)
        return out

    def execute(self, run_id: str, rev: int) -> str:
        st = self.store
        man = st.manifest(run_id, rev)
        if man.get("sealed"):
            raise StoreError(f"{run_id} rev {rev} is sealed ({man['state']}); create a revision instead")
        t0 = time.monotonic()
        st.update(run_id, rev, state="running", started_at=now(), error=None)
        st.emit(run_id, rev, status="running", state="running", message="run started")

        def check_cancel():
            if st.cancel_requested(run_id, rev):
                raise Cancelled()

        def stage(sid: str, status: str, msg: str = ""):
            if sid in STORE_STAGES:
                st.set_stage(run_id, rev, sid, status)
            st.update(run_id, rev, elapsed_s=round(time.monotonic() - t0, 2))
            m = st.manifest(run_id, rev)
            st.emit(run_id, rev, stage=sid, status=status, message=msg, progress={"done": sum(1 for s in m["stages"] if s["status"] in ("passed", "skipped")), "total": len(m["stages"])})

        cur = "import"
        try:
            rd = st.rev_dir(run_id, rev)
            check_cancel()
            bad = st.verify_artifacts(run_id, rev)
            if bad:
                raise WorkerError("import", f"registered artifact(s) changed on disk: {', '.join(bad)}")
            stage("import", "passed", f"{man['source_name']}, sha256 {man['source_sha256'][:12]}")
            # ---- plan
            cur = "ir"
            ir = load_ir(json.loads((rd / "ir" / "assembly_ir.json").read_text(encoding="utf-8")))
            stage("ir", "passed", f"{len(ir.components)} component(s), {len(ir.instances)} instance(s), {len(ir.mates)} mate(s)")
            # ---- validate
            cur = "validate"
            check_cancel()
            findings = V.validate(ir, known_files=self._known_files(ir) if self.allowed_roots else None)
            blocking = V.blocking(findings)
            fdump = [f.as_dict() for f in findings]
            (rd / "validation").mkdir(parents=True, exist_ok=True)
            (rd / "validation" / "findings.json").write_text(json.dumps(fdump, indent=2), encoding="utf-8")
            st.register(run_id, rev, "validation_findings", "validation/findings.json", producer="validate", id="findings")
            if blocking:
                needs = [{"field_path": f.entity or f.code, "question": f"{f.code}: {f.message}", "evidence": {}} for f in blocking]
                st.update(run_id, rev, needs_input=needs)
                stage("validate", "blocked", f"{len(blocking)} blocking finding(s)")
                st.update(run_id, rev, state="needs_input")
                st.emit(run_id, rev, stage="validate", status="needs_input", state="needs_input", message=f"{len(blocking)} blocking finding(s); the run is paused, nothing was guessed")
                return "needs_input"
            st.update(run_id, rev, needs_input=[], warnings=[f"{f.code}: {f.message}" for f in findings if f.severity == "warning"])
            stage("validate", "passed", f"{len(findings)} finding(s), none blocking")
            # ---- analyze (no CAD)
            cur = "analyze"
            check_cancel()
            stage("analyze", "running", "solving mates and analyzing degrees of freedom")
            sol = S.solve(ir)
            rows = B.bom(ir)
            ref_int = None
            if I.available()[0] and any(c.fixture_solid for c in ir.components):
                ref_int = I.check(ir, sol.poses)
            analysis = {"solve": sol.as_dict(), "bom": rows, "interference_reference": [r.as_dict() for r in ref_int] if ref_int is not None else None,
                        "interference_unintended": [r.as_dict() for r in I.unintended(ref_int)] if ref_int is not None else None}
            (rd / "validation" / "analysis.json").write_text(json.dumps(analysis, indent=2, default=str), encoding="utf-8")
            (rd / "bom" / "bom.json").write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
            (rd / "bom" / "bom.csv").write_text(B.to_csv(rows), encoding="utf-8")
            st.register(run_id, rev, "analysis", "validation/analysis.json", producer="analyze", id="analysis")
            st.register(run_id, rev, "bom_json", "bom/bom.json", producer="analyze", id="bom_json")
            st.register(run_id, rev, "bom_csv", "bom/bom.csv", producer="analyze", id="bom_csv")
            stage("analyze", "passed", f"{sol.dof_total} DOF left, {len(sol.conflicts)} conflicting and {len(sol.redundant)} redundant mate(s)")
            # ---- worker
            check_cancel()
            kind = man["worker"]["kind"]
            wf = self.workers.get(kind)
            if wf is None:
                raise WorkerError("build", f"no {kind} worker is configured")
            worker = wf()
            ok, why = worker.available()
            if not ok:
                raise WorkerError("build", f"the {kind} worker is unavailable: {why}")
            item_state: dict = {}
            sfile = rd / "logs" / "items.json"
            sfile.parent.mkdir(parents=True, exist_ok=True)

            def on_item(iid: str, status: str, msg: str = ""):
                item_state[iid] = {"status": status, "note": msg}
                sfile.write_text(json.dumps(item_state, indent=2), encoding="utf-8")
                st.emit(run_id, rev, stage="build", status=status, member_id=iid, message=msg, progress={"done": len(item_state), "total": len(ir.instances) + len(ir.mates)})

            def worker_stage(s: str, status: str, msg: str = ""):
                target = WORKER_STAGE_MAP.get(s, s)
                if target is None:
                    st.emit(run_id, rev, stage="verify", status="info", message=msg)
                elif s in ("assemble", "mates", "native_save"):
                    st.emit(run_id, rev, stage="build", status="info", message=f"{s}: {msg}")
                else:
                    stage(target, status, msg)

            options = dict(man.get("options") or {})
            options["withhold_mates"] = list(sol.conflicts)
            ctx = WorkerContext(ir=ir, rev_dir=rd, options=options, check_cancel=check_cancel, on_stage=worker_stage, on_item=on_item,
                                log=lambda m: st.emit(run_id, rev, stage="build", status="info", message=m), allowed_roots=list(self.allowed_roots))
            stage("components", "running", f"{kind} worker")
            res = worker.run(ctx)
            (rd / "logs" / "worker_result.json").write_text(json.dumps(res.__dict__, indent=2, default=str), encoding="utf-8")
            for s in ("components", "build"):
                cs = next(x["status"] for x in st.manifest(run_id, rev)["stages"] if x["id"] == s)
                if cs in ("pending", "running"):
                    stage(s, "passed" if cs == "running" else "skipped", "")
            check_cancel()
            # ---- verify
            cur = "verify"
            stage("verify", "running", "comparing the native assembly with the independent analysis")
            checks = VF.build_checks(ir, sol, ref_int, res, list(sol.conflicts))
            summary = VF.evaluate(checks, force_provisional=(res.kind == "mock"))
            state, reasons = VF.final_state(summary, checks)
            val = {"rubric_version": summary["rubric_version"], "summary": summary, "checks": [c.to_dict() for c in checks], "state": state, "reasons": reasons, "worker": kind,
                   "created_at": now()}
            (rd / "validation" / "validation_report.json").write_text(json.dumps(val, indent=2, default=str), encoding="utf-8")
            st.register(run_id, rev, "validation_report", "validation/validation_report.json", producer="verify", id="validation_report")
            stage("verify", "failed" if state == "failed" else "passed", "; ".join(reasons[:4]) or "all checks passed")
            # ---- publish
            cur = "publish"
            check_cancel()
            stage("publish", "running", "publishing artifacts")
            self._publish(ir, res, rd, run_id, rev, state)
            warnings = list(res.warnings) + list(ir.warnings) + ([f"{c.id}: {c.status}" for c in checks if c.status in ("fail", "unknown") and c.severity != "info"][:12])
            st.update(run_id, rev, validation={"summary": summary, "checks": [c.to_dict() for c in checks]}, score=summary["score"], warnings=warnings,
                      elapsed_s=round(time.monotonic() - t0, 2), native=res.native and {k: res.native.get(k) for k in ("type", "reopened", "components", "mates", "sha256", "path")},
                      error=({"stage": "verify", "message": "; ".join(reasons[:4])} if state == "failed" else None))
            stage("publish", "passed" if state != "failed" else "blocked", f"state {state}")
            return self._finish(run_id, rev, state, message="; ".join(reasons[:3]) or "published")
        except Cancelled:
            return self._finish(run_id, rev, "cancelled", message="cancelled by request")
        except WorkerError as e:
            return self._fail(run_id, rev, e.stage, str(e))
        except Exception as e:      # noqa: BLE001
            (st.rev_dir(run_id, rev) / "logs").mkdir(parents=True, exist_ok=True)
            (st.rev_dir(run_id, rev) / "logs" / "traceback.txt").write_text(traceback.format_exc(), encoding="utf-8")
            return self._fail(run_id, rev, cur, f"{type(e).__name__}: {e}")

    # ---------------------------------------------------------------- publish
    def _publish(self, ir: AssemblyIR, res: WorkerResult, rd: Path, run_id: str, rev: int, state: str) -> None:
        st = self.store
        if (rd / "logs" / "items.json").is_file():
            st.register(run_id, rev, "log", "logs/items.json", producer="build", id="items")
        if (rd / "logs" / "worker_result.json").is_file():
            st.register(run_id, rev, "log", "logs/worker_result.json", producer="build", id="worker_result")
        ddir = rd / "drawing"
        for f in sorted(ddir.glob("*.SLDDRW")) if ddir.is_dir() else []:
            st.register(run_id, rev, "drawing", f"drawing/{f.name}", producer="build", id="drawing", meta={"note": "optional overview drawing, PRELIMINARY / FOR REVIEW"})
        for f in sorted(ddir.glob("*.pdf")) if ddir.is_dir() else []:
            st.register(run_id, rev, "drawing_pdf", f"drawing/{f.name}", producer="build", id="drawing_pdf", meta={"note": "exported from the reopened drawing"})
        rdir = rd / "recording"
        if (rdir / "solidworks_recording.mp4").is_file():
            st.register(run_id, rev, "recording", "recording/solidworks_recording.mp4", producer="build", id="recording",
                        meta={"status": (res.recording or {}).get("status"), "note": "OBS capture of the SolidWorks window during the build"})
            if (rdir / "solidworks_recording_poster.jpg").is_file():
                st.register(run_id, rev, "image", "recording/solidworks_recording_poster.jpg", producer="build", id="recording_poster")
        if (rdir / "solidworks_recording.json").is_file():
            st.register(run_id, rev, "log", "recording/solidworks_recording.json", producer="build", id="recording_manifest")
        if res.native and state != "failed":
            n = res.native
            st.register(run_id, rev, "native", n["path"], producer="build", final=bool(n.get("reopened")), id="native",
                        meta={"type": n["type"], "sha256": n["sha256"], "components": n.get("components"), "mates": n.get("mates"), "reopened": n.get("reopened")})
            pkg = self._package(ir, res, rd)
            if pkg:
                st.register(run_id, rev, "native_package", pkg, producer="build", final=True, id="native_package", meta={"note": "SLDASM + component files + BOM + report"})
        elif res.native:
            st.register(run_id, rev, "native", res.native["path"], producer="build", final=False, id="native", meta={"note": "failed verification: not a final artifact"})
        if res.stl and (rd / res.stl["path"]).is_file():
            if res.stl.get("mock"):
                st.register(run_id, rev, "stl", res.stl["path"], producer="build", final=False, preview=True, id="preview_model", meta={"mock": True, "note": res.stl.get("note", "")})
            else:
                verified = state != "failed" and res.native is not None and res.stl.get("native_sha256") == res.native.get("sha256")
                st.register(run_id, rev, "stl", res.stl["path"], producer="build", final=verified, id="stl", meta={"native_sha256": res.stl.get("native_sha256")})

    def _package(self, ir: AssemblyIR, res: WorkerResult, rd: Path) -> Optional[str]:
        """The dependency bundle: the SLDASM, every component file it references, the BOM and the report, so the assembly opens on a clean workspace."""
        try:
            out = rd / "native" / f"{ir.assembly_id}_package.zip"
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
                z.write(rd / res.native["path"], Path(res.native["path"]).name)
                for cid, info in res.components.items():
                    p = Path(info.get("path", ""))
                    if p.is_file():
                        z.write(p, f"components/{p.name}")
                for rel in ("bom/bom.csv", "bom/bom.json", "validation/validation_report.json", "validation/analysis.json"):
                    if (rd / rel).is_file():
                        z.write(rd / rel, rel)
            return str(out.relative_to(rd)).replace("\\", "/")
        except Exception:      # noqa: BLE001
            return None

    # ------------------------------------------------------------- finish helpers
    def _fail(self, run_id: str, rev: int, stage_id: str, msg: str) -> str:
        st = self.store
        try:
            st.set_stage(run_id, rev, stage_id if stage_id in STORE_STAGES else "build", "failed")
        except StoreError:
            pass
        st.update(run_id, rev, error={"stage": stage_id, "message": msg[:500]})
        return self._finish(run_id, rev, "failed", message=f"{stage_id}: {msg}")

    def _finish(self, run_id: str, rev: int, state: str, message: str = "") -> str:
        st = self.store
        st.seal(run_id, rev, state)
        st.emit(run_id, rev, status=state, state=state, message=message or state)
        self._threads.pop((run_id, rev), None)
        return state

    def retry(self, run_id: str, rev: int) -> int:
        man = self.store.manifest(run_id, rev)
        if man["state"] not in ("failed", "cancelled"):
            raise StoreError(f"only a failed or cancelled revision can be retried (this one is {man['state']})")
        new = self.store.new_revision(run_id, rev, reason=f"retry of revision {rev} ({man['state']})", copy=("input", "ir"))
        self.store.emit(run_id, new, status="queued", state="queued", message=f"retry of revision {rev}")
        return new

    # ----------------------------------------------------------- corrections
    def correct(self, run_id: str, base_rev: int, patches: list[dict]) -> int:
        """Apply JSON-path patches to the base revision's IR and create the next revision (the base is never rewritten). Raises ValueError when a patch is invalid."""
        st = self.store
        revs = st.revisions(run_id)
        if base_rev not in revs:
            raise StoreError(f"no revision {base_rev}")
        if base_rev != revs[-1]:
            raise StoreError(f"revision {base_rev} is stale; the latest is {revs[-1]}")
        base_ir = json.loads((st.rev_dir(run_id, base_rev) / "ir" / "assembly_ir.json").read_text(encoding="utf-8"))
        data = apply_patches(base_ir, patches)
        ir = load_ir(data)                                           # an invalid result is rejected before anything is created
        new = st.new_revision(run_id, base_rev, copy=("input", "ir"), reason="correction")
        self.put_ir(run_id, new, ir, source="correction")
        st.update(run_id, new, overrides=[{"path": p["path"], "new": p.get("new"), "rationale": p.get("rationale", ""), "from_revision": base_rev} for p in patches])
        if st.manifest(run_id, base_rev)["state"] == "needs_input":
            st.supersede(run_id, base_rev, new)
        st.emit(run_id, new, status="queued", state="queued", message=f"correction of revision {base_rev} ({len(patches)} change(s))")
        return new


# ------------------------------------------------------------------ patches
def _tokens(path: str) -> list[tuple[str, Optional[str]]]:
    out = []
    for part in path.split("."):
        if "[" in part and part.endswith("]"):
            k, _, rest = part.partition("[")
            out.append((k, rest[:-1]))
        else:
            out.append((part, None))
    return out


def apply_patches(data: dict, patches: list[dict]) -> dict:
    """``path`` like ``instances[pin].pose.position`` or ``mates[M2].offset_mm`` (list elements are selected by their ``id``). Unknown paths raise ValueError."""
    import copy
    d = copy.deepcopy(data)
    for p in patches:
        path = str(p.get("path", ""))
        if not path:
            raise ValueError("a patch needs a path")
        node = d
        toks = _tokens(path)
        for n, (key, sel) in enumerate(toks):
            last = n == len(toks) - 1
            if not isinstance(node, dict) or key not in node:
                raise ValueError(f"unknown path {path!r} (at {key!r})")
            if sel is not None:
                seq = node[key]
                if not isinstance(seq, list):
                    raise ValueError(f"{key} is not a list")
                hit = next((x for x in seq if isinstance(x, dict) and x.get("id") == sel), None)
                if hit is None:
                    raise ValueError(f"no element with id {sel!r} in {key}")
                if last:
                    raise ValueError("patch a field of the element, not the element itself")
                node = hit
            elif last:
                node[key] = p.get("new")
            else:
                node = node[key]
    return d
