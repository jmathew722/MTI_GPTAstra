"""Weldment orchestrator: stages, gates, state machine, events, cancellation, publication.

States:  queued -> running -> needs_input | failed | cancelled | completed | completed_with_warnings
         needs_input -> (a correction creates the NEXT revision; the paused one is sealed as history)

Stages (weights in store.STAGES): import, extract, ir, members, assemble, native_save, verify, publish.
Progress is the weight of passed/skipped stages: monotonic within a revision and never 1.0 before
publication. ETA is unknown (None) unless a stage finished before; this module never invents one.

A run never reports success because a worker returned: success needs the verification gates
(scoring.final_state) and an atomic publication (manifest sealed last).
"""
from __future__ import annotations

import csv
import io
import json
import threading
import time
import traceback
from pathlib import Path
from typing import Callable, Optional

from pipeline.weldments import reference as ref
from pipeline.weldments import scoring
from pipeline.weldments.base import Cancelled, Worker, WorkerContext, WorkerError, WorkerResult
from pipeline.weldments.schema import Unknown, WeldmentIR, load_ir
from pipeline.weldments.store import RunStore, StoreError, now

STAGE_ORDER = [s[0] for s in __import__("pipeline.weldments.store", fromlist=["STAGES"]).STAGES]


class Orchestrator:
    def __init__(self, store: RunStore, workers: dict[str, Callable[[], Worker]] | None = None,
                 extractor: Callable[..., tuple] | None = None, lease_root: Path | None = None):
        self.store = store
        self.workers = workers or default_workers(lease_root or store.root)
        self.extractor = extractor              # (source_path, out_dir) -> (WeldmentIR, info); None = extract.extract_weldment_ir
        self._threads: dict[tuple[str, int], threading.Thread] = {}

    # ----------------------------------------------------------------- create
    def create(self, *, source_path: Path | None = None, source_bytes: bytes | None = None, name: str = "drawing.pdf",
               worker: str = "auto", options: dict | None = None, ir: WeldmentIR | dict | None = None) -> tuple[str, int]:
        opts = {"export_stl": True, "export_cut_list": True, "native_mode": "auto", **(options or {})}
        kind = self.resolve_worker(worker)
        run_id, rev = self.store.create_run(source_path, name, kind, opts, source_bytes)
        man = self.store.manifest(run_id, rev)
        pages = 0
        try:
            from pipeline.weldments.extract import pdf_pages
            pages = pdf_pages(self.store.rev_dir(run_id, rev) / "input" / man["source_name"])
        except Exception:      # noqa: BLE001
            pass
        self.store.update(run_id, rev, pages=pages)
        if ir is not None:
            self.put_ir(run_id, rev, ir if isinstance(ir, WeldmentIR) else load_ir(ir), source="supplied")
        self.store.emit(run_id, rev, stage="import", status="queued", state="queued", message="run created")
        return run_id, rev

    def resolve_worker(self, requested: str) -> str:
        if requested in ("mock", "solidworks"):
            return requested
        if "solidworks" in self.workers and self.workers["solidworks"]().available()[0]:
            return "solidworks"
        return "mock"

    def put_ir(self, run_id: str, rev: int, ir: WeldmentIR, source: str = "") -> None:
        p = self.store.rev_dir(run_id, rev) / "ir" / "weldment_ir.json"
        p.write_text(ir.model_dump_json(indent=2), encoding="utf-8")
        self.store.register(run_id, rev, "ir", "ir/weldment_ir.json", producer=source or "ir", id="ir")
        self.store.update(run_id, rev, units=ir.units, member_count=len(ir.instances))

    # ------------------------------------------------------------------- run
    def start_async(self, run_id: str, rev: int, from_stage: str = "import") -> threading.Thread:
        t = threading.Thread(target=self.execute, args=(run_id, rev, from_stage), name=f"weld-{run_id}-{rev}", daemon=True)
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

    def execute(self, run_id: str, rev: int, from_stage: str = "import") -> str:
        st = self.store
        man = st.manifest(run_id, rev)
        if man.get("sealed"):
            raise StoreError(f"{run_id} rev {rev} is sealed ({man['state']}); create a revision instead")
        t0 = time.monotonic()
        started = now()
        st.update(run_id, rev, state="running", started_at=started, error=None)
        st.emit(run_id, rev, status="running", state="running", message="run started")

        def check_cancel():
            if st.cancel_requested(run_id, rev):
                raise Cancelled()

        def stage(sid: str, status: str, msg: str = ""):
            st.set_stage(run_id, rev, sid, status)
            st.update(run_id, rev, elapsed_s=round(time.monotonic() - t0, 2))
            m = st.manifest(run_id, rev)
            st.emit(run_id, rev, stage=sid, status=status, message=msg,
                    progress={"done": sum(1 for s in m["stages"] if s["status"] in ("passed", "skipped")), "total": len(m["stages"])})

        skip_to = STAGE_ORDER.index(from_stage) if from_stage in STAGE_ORDER else 0
        cur = "import"
        spent = 0.0
        try:
            rd = st.rev_dir(run_id, rev)
            man = st.manifest(run_id, rev)
            # ---- import
            cur = "import"
            check_cancel()
            bad = st.verify_artifacts(run_id, rev)
            if bad:
                raise WorkerError("import", f"registered artifact(s) changed on disk: {', '.join(bad)}")
            stage("import", "passed", f"{man['source_name']} ({man.get('pages') or '?'} page(s)), sha256 {man['source_sha256'][:12]}")
            # ---- extract
            cur = "extract"
            check_cancel()
            ir_path = rd / "ir" / "weldment_ir.json"
            if ir_path.is_file() and skip_to >= 0:
                stage("extract", "skipped", "a weldment plan was supplied (no drawing extraction, no API cost)")
                spent = 0.0
            else:
                stage("extract", "running", "reading the drawing")
                from pipeline import budget
                spent0 = budget.spent_usd()
                fn = self.extractor
                if fn is None:
                    from pipeline.weldments.extract import extract_weldment_ir as fn
                src_file = rd / "input" / man["source_name"]
                ir0, info = fn(src_file, rd / "extraction")
                spent = round(budget.spent_usd() - spent0, 4)
                self.put_ir(run_id, rev, ir0, source="extract")
                for f in sorted((rd / "extraction").glob("*.json")):
                    st.register(run_id, rev, "extraction", f"extraction/{f.name}", producer="extract", id=f"extraction-{f.stem}")
                st.update(run_id, rev, cost={"actual_usd": spent, "estimated_usd": None, "rate_date": _rate_date()})
                stage("extract", "passed", f"{len(ir0.instances)} member instance(s) read; cost ${spent:.4f}")
            if spent == 0.0:
                st.update(run_id, rev, cost={"actual_usd": 0.0, "estimated_usd": None, "rate_date": _rate_date()})
            # ---- ir + specification gate
            cur = "ir"
            check_cancel()
            ir = load_ir(json.loads(ir_path.read_text(encoding="utf-8")))
            unsupported = ir.unsupported_profiles()
            gate = ir.spec_gate()
            for mid in unsupported:
                gate.append(Unknown(field_path=f"members[{mid}].profile",
                                    question=(f"Member {mid}'s profile has no reference cross-section or bundled library file in "
                                              f"this build (supported: {_supported()}). Choose a supported profile.")))
            if gate:
                st.update(run_id, rev, needs_input=[u.model_dump(mode="json") for u in _dedupe(gate)])
                stage("ir", "blocked", f"{len(gate)} required specification(s) missing")
                st.update(run_id, rev, state="needs_input")
                st.emit(run_id, rev, stage="ir", status="needs_input", state="needs_input",
                        message=f"{len(gate)} required specification(s) missing; the run is paused, nothing was guessed")
                return "needs_input"
            st.update(run_id, rev, needs_input=[], units=ir.units, member_count=len(ir.instances))
            # ---- trim plan: members are built at their FINISHED extents (butt / t / cope ends trimmed back to the through member); the IR stays the centerline record
            from pipeline.weldments import paths as _paths, profiles as _profiles, trim as _trim
            _secs = _trim._sections(ir)
            path_rep = _paths.analyze_paths(ir, supports=_trim._supports(ir, _secs))
            plans = _trim.plan_trims(ir, path_rep)
            built_ir = _trim.effective_ir(ir, plans)
            unsupported_native = _trim.native_unsupported(plans)
            density = (man.get("options") or {}).get("density_kg_m3")
            indep = _trim.cut_list(ir, plans, float(density) if density else None, "run option" if density else "")
            (rd / "cut_list").mkdir(parents=True, exist_ok=True)
            (rd / "cut_list" / "trim_plan.json").write_text(json.dumps({"convention": _trim.CONVENTION, "paths": path_rep.as_dict(), "members": {k: v.as_dict() for k, v in plans.items()},
                                                                         "native_unsupported": unsupported_native, "built_layout_differs": built_ir.model_dump_json() != ir.model_dump_json()},
                                                                        indent=2, default=str), encoding="utf-8")
            (rd / "cut_list" / "cut_list_independent.csv").write_text(_trim.cut_list_csv(indep), encoding="utf-8")
            st.register(run_id, rev, "trim_plan", "cut_list/trim_plan.json", producer="ir", id="trim_plan")
            st.register(run_id, rev, "cut_list_csv", "cut_list/cut_list_independent.csv", producer="ir", id="cut_list_independent")
            ir_record = ir
            ir = built_ir
            stage("ir", "passed", f"{len(ir.members)} member(s), {len(ir.instances)} instance(s), {len(ir.joints)} joint(s); {sum(1 for p in plans.values() for e in p.ends if e.trim)} trimmed end(s)")
            # ---- worker: members / assemble / native_save
            check_cancel()
            kind = man["worker"]["kind"]
            wf = self.workers.get(kind)
            if wf is None:
                raise WorkerError("members", f"no {kind} worker is configured")
            worker = wf()
            ok, why = worker.available()
            if not ok:
                raise WorkerError("members", f"the {kind} worker is unavailable: {why}")
            mstate = rd / "members" / "state.json"
            member_state: dict = {}
            if not (from_stage == "verify" and man.get("reused_from")):
                mstate.write_text("{}", encoding="utf-8")

            def on_member(iid: str, status: str, msg: str = ""):
                member_state[iid] = {"status": status, "note": msg}
                mstate.write_text(json.dumps(member_state, indent=2), encoding="utf-8")
                done = sum(1 for v in member_state.values() if v["status"] in ("built", "failed", "mismatch"))
                st.emit(run_id, rev, stage="members", status=status, member_id=iid, message=msg,
                        progress={"done": done, "total": len(ir.instances)})

            ctx = WorkerContext(ir=ir, rev_dir=rd, options=man.get("options") or {}, check_cancel=check_cancel,
                                on_stage=lambda s, status, msg="": stage(s, status, msg), on_member=on_member,
                                log=lambda m: st.emit(run_id, rev, stage="members", status="info", message=m), plans=plans)
            saved = rd / "logs" / "worker_result.json"
            if from_stage == "verify" and saved.is_file() and man.get("reused_from"):
                res = WorkerResult(**json.loads(saved.read_text(encoding="utf-8")))     # dependency-safe reuse (corrections.py)
                member_state.update(json.loads((rd / "members" / "state.json").read_text(encoding="utf-8")) if (rd / "members" / "state.json").is_file() else {})
                for s in ("members", "assemble", "native_save"):
                    stage(s, "skipped", f"reused from revision {man['reused_from']} (the change does not touch the geometry)")
            else:
                stage("members", "running", f"{kind} worker")
                res = worker.run(ctx)
                saved.write_text(json.dumps(res.__dict__, indent=2, default=str), encoding="utf-8")
            check_cancel()
            for s in ("members", "assemble", "native_save"):                       # a worker that skipped a stage still closes it
                cur_status = next(x["status"] for x in st.manifest(run_id, rev)["stages"] if x["id"] == s)
                if cur_status in ("pending", "running"):
                    stage(s, "passed" if cur_status == "running" else "skipped", "")
            # ---- verify
            cur = "verify"
            stage("verify", "running", "checking members, placement, joints, cut list, native model and STL")
            checks, summary, state, reasons = self._verify(ir, res, rd, ir_record, plans)
            if unsupported_native and any((m or {}).get('corner_native') for m in res.members.values()):
                res.notes.append('mitered ends built natively (corner-treated Structural Member group)')
                unsupported_native = []
            if unsupported_native:
                from pipeline.weldments.scoring import Check
                checks.append(Check("TRIM-native-miter", "trim", "mitered ends", "mitered ends built", "; ".join(unsupported_native[:6]), ir.units or "", None, "", "fail", "major",
                                    "the plan asks for mitered ends; this release builds them square natively (the independent cut list still states the miter)"))
                summary = scoring.evaluate(checks, force_provisional=(res.kind == "mock"))
                state, reasons = scoring.final_state(summary, checks)
            val = {"rubric_version": summary["rubric_version"], "summary": summary, "checks": [c.to_dict() for c in checks],
                   "state": state, "reasons": reasons, "worker": kind, "created_at": now()}
            (rd / "validation" / "validation_report.json").write_text(json.dumps(val, indent=2, default=str), encoding="utf-8")
            st.register(run_id, rev, "validation_report", "validation/validation_report.json", producer="verify", id="validation_report")
            stage("verify", "failed" if state == "failed" else "passed", "; ".join(reasons[:4]) or "all checks passed")
            # ---- publish (atomic: registered first, sealed last)
            cur = "publish"
            check_cancel()
            stage("publish", "running", "publishing artifacts")
            self._publish(ir, res, rd, run_id, rev, state, summary, member_state)
            if (man.get("options") or {}).get("native_mode") == "assembly":
                res.warnings.append("native_mode 'assembly' was requested: this build produces a multibody SLDPRT only (no SLDASM / component mates)")
            warnings = list(res.warnings) + list(ir.warnings) + ([f"{c.id}: {c.status}" for c in checks
                                                                 if c.status in ("fail", "unknown") and c.severity != "info"][:12])
            st.update(run_id, rev, validation={"summary": summary, "checks": [c.to_dict() for c in checks]},
                      score=summary["score"], warnings=warnings, elapsed_s=round(time.monotonic() - t0, 2),
                      native=res.native and {k: res.native.get(k) for k in ("type", "reopened", "bodies", "sha256", "path")},
                      error=({"stage": "verify", "message": "; ".join(reasons[:4])} if state == "failed" else None))
            stage("publish", "passed" if state != "failed" else "blocked", f"state {state}")
            return self._finish(run_id, rev, state, message="; ".join(reasons[:3]) or "published")
        except Cancelled:
            return self._finish(run_id, rev, "cancelled", message="cancelled by request")
        except WorkerError as e:
            return self._fail(run_id, rev, e.stage, str(e))
        except Exception as e:      # noqa: BLE001
            msg = f"{type(e).__name__}: {e}"
            (st.rev_dir(run_id, rev) / "logs" / "traceback.txt").write_text(traceback.format_exc(), encoding="utf-8")
            from pipeline.budget import BudgetExceeded
            if isinstance(e, BudgetExceeded):
                msg = f"stopped by the API cost limit ({e})"
            return self._fail(run_id, rev, cur, msg)

    # ---------------------------------------------------------------- helpers
    def _verify(self, ir, res: WorkerResult, rd: Path, record_ir=None, plans=None):
        members = ref.build_all(ir) if ref.available() else {}
        corner = None
        if plans and any((m or {}).get("corner_native") for m in res.members.values()):
            try:
                from pipeline.weldments import trim as _trim
                corner = {}
                _trim.reference_lengths(record_ir or ir, plans, keep=corner)
            except Exception:      # noqa: BLE001 - falls back to the square reference solids
                corner = None
        checks = scoring.build_checks(ir, res, members, corner)
        summary = scoring.evaluate(checks, force_provisional=(res.kind == "mock"))   # a mock run never earns a definitive total
        state, reasons = scoring.final_state(summary, checks)
        return checks, summary, state, reasons

    def _publish(self, ir, res: WorkerResult, rd: Path, run_id: str, rev: int, state: str, summary: dict, member_state: dict):
        st = self.store
        # per-member previews (preview, never final)
        for iid, rel in res.previews.items():
            st.register(run_id, rev, "member_preview", rel, producer="members", preview=True, id=f"member-{iid}")
        if (rd / "members" / "state.json").is_file():
            st.register(run_id, rev, "log", "members/state.json", producer="members", id="members-state")
        # cut list (grouped expected + native rows)
        groups = cut_list_groups(ir, res)
        (rd / "cut_list" / "cut_list.json").write_text(json.dumps({"units": ir.units, "groups": groups,
                                                                    "native_rows": res.cut_list}, indent=2), encoding="utf-8")
        (rd / "cut_list" / "cut_list.csv").write_text(cut_list_csv(groups, ir.units), encoding="utf-8")
        st.register(run_id, rev, "cut_list_json", "cut_list/cut_list.json", producer="verify", id="cut_list_json")
        st.register(run_id, rev, "cut_list_csv", "cut_list/cut_list.csv", producer="verify", id="cut_list_csv")
        if res.native and state != "failed":
            n = res.native
            st.register(run_id, rev, "native", n["path"], producer="native_save", final=True, id="native",
                        meta={"type": n["type"], "sha256": n["sha256"], "bodies": n["bodies"], "reopened": n["reopened"]})
        elif res.native:
            st.register(run_id, rev, "native", res.native["path"], producer="native_save", final=False, id="native",
                        meta={"note": "failed verification: not a final artifact"})
        if res.stl and (rd / res.stl["path"]).is_file():
            verified = (state != "failed" and not res.stl.get("mock") and res.native is not None
                        and res.stl.get("native_sha256") == res.native.get("sha256"))
            if res.stl.get("mock"):
                st.register(run_id, rev, "stl", res.stl["path"], producer="assemble", final=False, preview=True, id="preview_model",
                            meta={"mock": True, "note": res.stl.get("note", "")})
            else:
                st.register(run_id, rev, "stl", res.stl["path"], producer="native_save", final=verified, id="stl",
                            meta={"units": res.stl.get("units"), "native_sha256": res.stl.get("native_sha256")})
                if (rd / "mesh" / "model.stl.json").is_file():
                    st.register(run_id, rev, "log", "mesh/model.stl.json", producer="native_save", id="stl-info")
                if (rd / "mesh" / "model.material.json").is_file():
                    st.register(run_id, rev, "log", "mesh/model.material.json", producer="native_save", id="material-sidecar")
                if res.material:
                    (rd / "validation").mkdir(parents=True, exist_ok=True)
                    (rd / "validation" / "material.json").write_text(json.dumps(res.material, indent=2, default=str), encoding="utf-8")
                    st.register(run_id, rev, "log", "validation/material.json", producer="native_save", id="material-readback")
        ev = st.events_path(run_id, rev)
        if ev.is_file():
            pass

    def _fail(self, run_id: str, rev: int, stage_id: str, msg: str) -> str:
        st = self.store
        try:
            st.set_stage(run_id, rev, stage_id if stage_id in STAGE_ORDER else "members", "failed")
        except StoreError:
            pass
        st.update(run_id, rev, error={"stage": stage_id, "message": msg[:500]})
        return self._finish(run_id, rev, "failed", message=f"{stage_id}: {msg}")

    def _finish(self, run_id: str, rev: int, state: str, message: str = "") -> str:
        st = self.store
        man = st.manifest(run_id, rev)
        if man.get("started_at"):
            st.update(run_id, rev, elapsed_s=round(max(man.get("elapsed_s", 0), 0), 2))
        st.seal(run_id, rev, state)
        st.emit(run_id, rev, status=state, state=state, message=message or state)
        self._threads.pop((run_id, rev), None)
        return state

    # ------------------------------------------------------------------ retry
    def retry(self, run_id: str, rev: int) -> int:
        man = self.store.manifest(run_id, rev)
        if man["state"] not in ("failed", "cancelled"):
            raise StoreError(f"only a failed or cancelled revision can be retried (this one is {man['state']})")
        new = self.store.new_revision(run_id, rev, reason=f"retry of revision {rev} ({man['state']})")
        self.store.emit(run_id, new, status="queued", state="queued", message=f"retry of revision {rev}")
        return new


def _dedupe(items: list[Unknown]) -> list[Unknown]:
    seen: set[str] = set()
    return [u for u in items if not (u.field_path in seen or seen.add(u.field_path))]


def _supported() -> str:
    from pipeline.ir import sections
    return "; ".join(f"{k[1]} {k[2]}" for k in sections.SECTIONS)


def _rate_date() -> Optional[str]:
    try:
        from pipeline.budget import PRICING_PATH      # type: ignore
        d = json.loads(Path(PRICING_PATH).read_text(encoding="utf-8"))
        return d.get("as_of")
    except Exception:      # noqa: BLE001
        try:
            p = Path(__file__).resolve().parents[2] / "config" / "pricing.json"
            return json.loads(p.read_text(encoding="utf-8")).get("as_of")
        except Exception:      # noqa: BLE001
            return None


def default_workers(lease_root: Path) -> dict[str, Callable[[], Worker]]:
    from pipeline.weldments.worker_mock import MockWorker
    from pipeline.weldments.worker_solidworks import SolidWorksWorker
    return {"mock": MockWorker, "solidworks": lambda: SolidWorksWorker(lease_root=lease_root)}


# -------------------------------------------------------------------- cut list
def cut_list_groups(ir: WeldmentIR, res: WorkerResult) -> list[dict]:
    """Instances grouped by identical fabrication requirements (profile, size, material, finished
    length, end treatment), never merely by profile. Null stays null with a reason."""
    groups: dict[tuple, dict] = {}
    for ins in ir.instances:
        m = ir.member(ins.member_id)
        length = round(ins.length, 4) if ins.length is not None else None
        key = (m.profile.standard if m.profile else None, m.profile.shape if m.profile else None,
               m.profile.size if m.profile else None, m.material, length, m.end_treatment)
        g = groups.setdefault(key, {"id": f"C{len(groups) + 1}", "members": [], "member_ids": [], "description": m.description or
                                    (f"{m.profile.shape} {m.profile.size}" if m.profile else ""),
                                    "profile": (f"{m.profile.standard} / {m.profile.shape}" if m.profile else None),
                                    "size": m.profile.size if m.profile else None, "material": m.material or None,
                                    "quantity": 0, "raw_length": m.raw_length, "finished_length": length, "units": ir.units,
                                    "angles": m.end_treatment or None, "status": "expected",
                                    "reason": {} if (m.raw_length and m.material) else
                                    {k: "not stated on the drawing" for k, v in (("raw_length", m.raw_length), ("material", m.material)) if not v}})
        g["quantity"] += 1
        g["members"].append(ins.instance_id)
        if ins.member_id not in g["member_ids"]:
            g["member_ids"].append(ins.member_id)
    out = list(groups.values())
    native_total = sum(int(r.get("quantity") or 0) for r in res.cut_list) if res.cut_list else None
    if native_total is not None:
        ok = native_total == sum(g["quantity"] for g in out)
        for g in out:
            g["status"] = "verified" if ok else "mismatch"
    return out


def cut_list_csv(groups: list[dict], units: str) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["item", "description", "profile", "size", "material", "quantity", f"raw_length_{units}", f"finished_length_{units}",
                "angles", "members", "status"])
    for g in groups:
        w.writerow([g["id"], g["description"], g["profile"] or "", g["size"] or "", g["material"] or "", g["quantity"],
                    "" if g["raw_length"] is None else g["raw_length"], "" if g["finished_length"] is None else g["finished_length"],
                    g["angles"] or "", " ".join(g["members"]), g["status"]])
    return buf.getvalue()
