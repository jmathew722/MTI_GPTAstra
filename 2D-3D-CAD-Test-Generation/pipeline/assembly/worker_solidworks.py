"""SolidWorks assembly worker (Windows + SOLIDWORKS 2025; ``win32com`` imported lazily).

Per run: build/collect component files -> new assembly -> insert instances (explicit initial pose) -> ground the fixed ones -> add mates (entities found by GEOMETRIC SIGNATURE,
never by face index or feature name) -> rebuild -> read back poses / constrained status / remaining DOF -> interference -> save -> REOPEN the saved assembly and verify it
(components, mates, BOM) -> STL from the reopened document.

Rules this worker follows (CLAUDE.md hard rules + SHARED_CONTRACT): every native call result is read back, a mate the solver refused is recorded and never retried blindly, a
component is never silently replaced, the source files are copied into the run workspace (the originals are never touched), and nothing here decides "fully constrained":
the independent solver does (``pipeline.assembly.solver``), and the native status is reported next to it.

Confirmed on SOLIDWORKS 2025 SP5 (33.5.0) by live probes, 2026-12-10 (docs/assembly/RESEARCH_LOG.md):
* ``AddComponent5(X, Y, Z)`` puts the component's BOUNDING-BOX CENTRE at (X, Y, Z), so the initial pose is always set explicitly with ``IComponent2.Transform2``.
* ``IMathTransform.ArrayData`` holds the 9 rotation values in row-major order, then the translation in meters, then the scale.
* ``IAssemblyDoc.AddMate5`` through the typed interface returns ``(IMate2, error)``; error 1 = ``swAddMateError_NoError``.
* ``IComponent2.GetConstrainedStatus`` returns swConstrainedStatus_e (2 under, 3 fully, 4 over). ``GetRemainingDOFs()`` returns a 13-tuple whose first element is NOT a
  count (it read 2 for a grounded block and for a pin with one remaining spin), so the raw tuple is stored and never interpreted; the DOF count comes from the solver.
* A cylindrical face's ``CylinderParams`` are [origin xyz, axis xyz, radius]; a planar face's ``PlaneParams`` are [normal xyz, point xyz] (meters, assembly frame).
"""
from __future__ import annotations

import hashlib
import math
import shutil
import time
from pathlib import Path
from typing import Optional

import numpy as np

from pipeline.assembly import interference as I
from pipeline.assembly import parts as P
from pipeline.assembly import solver as S
from pipeline.assembly import transforms as T
from pipeline.assembly.base import Cancelled, WorkerContext, WorkerError, WorkerResult
from pipeline.assembly.schema import AssemblyIR, ComponentDef, Instance, Mate

MATE_TYPE = {"coincident": 0, "concentric": 1, "perpendicular": 2, "parallel": 3, "distance": 5, "angle": 6}     # swMateType_e
MATE_ALIGN = {"aligned": 0, "anti_aligned": 1, "closest": 2}                                                  # swMateAlign_e
CONSTRAINED = {1: "unknown", 2: "under_constrained", 3: "fully_constrained", 4: "over_constrained", 5: "no_solution", 6: "invalid_solution", 7: "autosolve_off"}
POS_TOL_MM = 0.05
ROT_TOL = 1e-3
MATCH_POS_MM = 0.05
MATE_TOL = 1e-3          # mm: a native mate whose residual against the independent solver exceeds this is reported as a mismatch


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _active_available() -> tuple[bool, str]:
    """SolidWorks is registered in the running object table (the default instance, or the one named by SOLIDFLOW_SW_PID). No call goes into the process here."""
    import os
    try:
        import pythoncom
        pythoncom.CoInitialize()
        rot = pythoncom.GetRunningObjectTable()
        bind = pythoncom.CreateBindCtx(0)
        names = [m.GetDisplayName(bind, None) for m in rot.EnumRunning()]
    except Exception as e:      # noqa: BLE001
        return False, f"cannot read the running object table ({type(e).__name__})"
    pid = os.environ.get("SOLIDFLOW_SW_PID", "").strip()
    if pid.isdigit():
        return (f"SolidWorks_PID_{pid}" in names, "" if f"SolidWorks_PID_{pid}" in names else f"no SolidWorks instance with pid {pid} is running")
    ok = any(n.startswith("SolidWorks_PID_") for n in names)
    return ok, "" if ok else "SolidWorks is not running"


class SolidWorksAssemblyWorker:
    kind = "solidworks"

    def __init__(self, lease_root: Path | None = None):
        import os
        self.lease_root = Path(lease_root) if lease_root else Path(os.environ.get("MCAGENT_DATA") or ".").resolve()

    def available(self) -> tuple[bool, str]:
        import os
        if os.name != "nt":
            return False, "SolidWorks needs Windows"
        return _active_available()

    def run(self, ctx: WorkerContext) -> WorkerResult:
        ok, why = self.available()
        if not ok:
            raise WorkerError("build", why)
        from pipeline.weldments.worker_solidworks import sw_lease
        self.lease_root.mkdir(parents=True, exist_ok=True)
        ctx.on_stage("build", "running", "waiting for SolidWorks")
        with sw_lease(self.lease_root, ctx.check_cancel, on_wait=lambda: ctx.log("waiting for another SolidWorks run to finish")):
            b = _Build(ctx)
            rec = self._start_recording(ctx, b) if (ctx.options.get("record") or __import__("os").environ.get("SOLIDFLOW_ASM_RECORD") == "1") else None
            outcome, err = "completed", ""
            try:
                res = b.run()
            except BaseException as e:      # noqa: BLE001 - re-raised after the recording is closed
                outcome, err = "failed", f"{type(e).__name__}: {e}"
                if rec is not None:
                    rec.stop(outcome=outcome, error=err)
                raise
            if ctx.options.get("export_drawing") and res.native and res.native.get("reopened"):
                try:
                    from pipeline.assembly import drawing_export as DX
                    ctx.on_stage("build", "running", "exporting the assembly drawing (optional)")
                    res.drawing = DX.export_assembly_drawing(b.app, Path(ctx.rev_dir) / res.native["path"], Path(ctx.rev_dir) / "drawing")
                except Exception as e:      # noqa: BLE001 - the optional drawing never fails the assembly
                    res.drawing = {"error": f"{type(e).__name__}: {e}"}
                    ctx.log("assembly drawing export failed: " + res.drawing["error"])
            if rec is not None:
                res.recording = rec.finish_build()
                ctx.on_stage("build", "running", f"recording {res.recording.get('status')}")
            return res

    @staticmethod
    def _start_recording(ctx: WorkerContext, b: "_Build"):
        """OBS records the ONE SolidWorks window during the build (the existing recorder: window identity validated, first-frame check, read-back verified).
        A recorder that cannot start is reported in the result, never a fake video, and never fails the build."""
        try:
            from pipeline.obs_recorder import ObsRecorder
            rec = ObsRecorder(Path(ctx.rev_dir) / "recording", part=ctx.ir.assembly_id, run_id=Path(ctx.rev_dir).parent.name, sw_app=b.app,
                              total_features=len([m for m in ctx.ir.mates if m.type != "fixed"]))
            ok = rec.start()
            if not ok:
                ctx.log("recording did not start: " + str(rec.read_manifest().get("reason") or rec.read_manifest().get("code")))
            inner = ctx.on_item
            ctx.on_item = lambda i, st, msg="": (inner(i, st, msg), rec.mark(i, (msg or "")[:60], "ok" if st == "passed" else st))[0]
            return rec
        except Exception as e:      # noqa: BLE001
            ctx.log(f"recording unavailable: {type(e).__name__}: {e}")
            return None


# ====================================================================================================== the build
class _Build:
    def __init__(self, ctx: WorkerContext):
        from pipeline.solidworks_builder import connect_to_solidworks, typed, com_doubles
        self.ctx = ctx
        self.typed, self.com_doubles = typed, com_doubles
        self.app = connect_to_solidworks()
        self.sw = typed(self.app, "ISldWorks")
        self.mu = typed(self.sw.GetMathUtility(), "IMathUtility")
        self.res = WorkerResult(kind="solidworks")
        self.work = Path(ctx.rev_dir) / "native"
        (self.work / "components").mkdir(parents=True, exist_ok=True)
        self.comp_files: dict[str, Path] = {}
        self.sub_names: dict[str, dict[str, str]] = {}      # subassembly id -> {instance id: native component name}
        self.doc = None

    # ---------------------------------------------------------------- top level
    def run(self) -> WorkerResult:
        try:
            return self._run()
        finally:
            self._close_workspace_docs()

    def _close_workspace_docs(self) -> None:
        """Close every document this run left open (anything under the run workspace). Documents the user opened elsewhere are never touched."""
        try:
            work = str(self.work.resolve()).lower()
            docs = self.sw.GetDocuments() or ()
            for d in list(docs):
                try:
                    td = self.typed(d, "IModelDoc2")
                    if str(td.GetPathName()).lower().startswith(work):
                        self.app.CloseDoc(td.GetTitle())
                except Exception:      # noqa: BLE001
                    continue
        except Exception:      # noqa: BLE001
            pass

    def _run(self) -> WorkerResult:
        ir, ctx = self.ctx.ir, self.ctx
        t0 = time.time()
        ctx.on_stage("components", "running", "preparing component files")
        asm_path = self._build_assembly(ir, "main", root=True)
        ctx.on_stage("components", "passed", f"{len(self.comp_files)} component file(s)")
        ctx.check_cancel()
        ctx.on_stage("verify_native", "running", "reopening the saved assembly")
        self._verify_reopened(asm_path, ir)
        self.res.notes.append(f"native build took {time.time() - t0:.1f} s")
        return self.res

    # ---------------------------------------------------------------- component files
    def _component_file(self, c: ComponentDef, ir: AssemblyIR) -> Path:
        if c.id in self.comp_files:
            return self.comp_files[c.id]
        info = {"id": c.id, "built": False, "note": ""}
        if c.source_kind == "assembly":
            sid = c.subassembly or c.id
            sub = self._root_ir.subassemblies[sid]
            path = self._build_assembly(sub, sid)            # a subassembly is built (and read back) as its own file first
            info.update(built=True, note="built as a subassembly file")
        elif c.source_kind == "generated":
            g = c.generate or {}
            path = self.work / "components" / f"{c.id}.SLDPRT"
            if g.get("primitive"):
                r = P.build_primitive(self.app, g, path, c.id)
                info.update(built=True, volume_mm3=r["volume_mm3"], box_mm=r["box_mm"], note="fixture primitive built natively; frame and volume verified")
            else:
                raise WorkerError("components", f"component {c.id}: a generated component needs a 'primitive' (plan-based generation is not available in this build)")
        else:
            src = self._resolve_source(c)
            path = self.work / "components" / f"{c.id}{src.suffix}"
            shutil.copy2(src, path)                       # the original is never touched
            if c.sha256 and sha256_file(path) != c.sha256:
                raise WorkerError("components", f"component {c.id}: the file's sha256 does not match the IR ({sha256_file(path)[:12]} vs {c.sha256[:12]})")
            info.update(note=f"copied from {src.name}")
        info["path"] = str(path)
        info["sha256"] = sha256_file(path)
        self.res.components[c.id] = info
        self.comp_files[c.id] = path
        return path

    def _resolve_source(self, c: ComponentDef) -> Path:
        p = Path(c.path)
        try:
            rp = p.resolve(strict=True)
        except OSError as e:
            raise WorkerError("components", f"component {c.id}: file {c.path!r} not found") from e
        roots = [Path(r).resolve() for r in (self.ctx.allowed_roots or [])]
        if not roots or not any(r == rp or r in rp.parents for r in roots):
            raise WorkerError("components", f"component {c.id}: {c.path!r} is outside the allowed folders")
        if rp.suffix.lower() not in (".sldprt", ".sldasm"):
            raise WorkerError("components", f"component {c.id}: unsupported file type {rp.suffix}")
        return rp

    # ---------------------------------------------------------------- the assembly
    @property
    def _root_ir(self) -> AssemblyIR:
        return self.ctx.ir

    def _build_assembly(self, ir: AssemblyIR, tag: str, root: bool = False) -> Path:
        ctx = self.ctx
        inst_rec: dict = {}
        mate_rec: list = []
        comps = {c.id: c for c in ir.components}
        files = {cid: self._component_file(c, ir) for cid, c in comps.items() if any(i.component == cid for i in ir.instances)}
        sol = S.solve(ir)
        asm_path = (self.work / f"{ir.assembly_id}.SLDASM").resolve()
        asm_path.unlink(missing_ok=True)
        ctx.on_stage("assemble", "running", f"inserting {len(ir.instances)} instance(s) into {ir.assembly_id}")
        doc = self.app.NewDocument(self.app.GetUserPreferenceStringValue(9), 0, 0, 0)
        if doc is None:
            raise WorkerError("assemble", "NewDocument returned nothing for the assembly template")
        asm = self.typed(doc, "IAssemblyDoc")
        mdoc = self.typed(doc, "IModelDoc2")
        self.doc = doc
        try:
            for cid, f in files.items():                         # components must be open for AddComponent5 to find them
                self.sw.OpenDoc6(str(f), 2 if f.suffix.lower() == ".sldasm" else 1, 1, "", 0, 0)
            comp_obj: dict[str, object] = {}
            for inst in ir.instances:
                ctx.check_cancel()
                c = comps[inst.component]
                cfg = inst.config or c.config or ""
                obj = asm.AddComponent5(str(files[inst.component]), 0, "", False, cfg, 0.0, 0.0, 0.0)
                if obj is None:
                    raise WorkerError("assemble", f"AddComponent5 refused {inst.component} for instance {inst.id}")
                tc = self.typed(obj, "IComponent2")
                self._set_pose(tc, T.Pose(inst.pose.position, inst.pose.rotation))
                comp_obj[inst.id] = tc
                inst_rec[inst.id] = {"native_name": str(tc.Name2), "component": inst.component, "config": cfg}
                ctx.on_item(inst.id, "passed", f"inserted as {tc.Name2}")
            mdoc.ClearSelection2(True)
            fixed = {i.id for i in ir.instances if i.fixed} | {m.a.instance for m in ir.mates if m.type == "fixed"}
            for inst in ir.instances:                            # explicit grounding: the first component is auto-fixed by SolidWorks, so every instance is set deliberately
                tc = comp_obj[inst.id]
                mdoc.ClearSelection2(True)
                tc.Select4(False, None, False)
                want_fixed = inst.id in fixed
                if want_fixed and not tc.IsFixed():
                    asm.FixComponent()
                elif not want_fixed and tc.IsFixed():
                    asm.UnfixComponent()
                mdoc.ClearSelection2(True)
            ctx.on_stage("assemble", "passed", "instances placed")
            ctx.on_stage("mates", "running", f"adding {len([m for m in ir.mates if m.type != 'fixed'])} mate(s)")
            withheld = set(ctx.options.get("withhold_mates") or []) if root else set()
            for m in sorted([m for m in ir.mates if m.type != "fixed" and m.b is not None], key=lambda m: (m.priority, m.id)):
                ctx.check_cancel()
                if m.id in withheld:
                    mate_rec.append({"id": m.id, "type": m.type, "status": "withheld", "error": None, "entities": [],
                                     "note": "not added: the independent solver proved it conflicts with earlier mates"})
                    ctx.on_item(m.id, "skipped", "withheld (conflicts with earlier mates)")
                    continue
                self._add_mate(asm, mdoc, ir, m, comp_obj, sol, mate_rec)
            mdoc.EditRebuild3()
            ctx.on_stage("mates", "passed" if all(x["status"] in ("added", "withheld") for x in mate_rec) else "failed",
                         f"{sum(1 for x in mate_rec if x['status'] == 'added')} of {len(mate_rec)} mate(s) added")
            self._read_back(ir, comp_obj, sol, inst_rec)
            intf = self._interference(asm)
            if root:
                self.res.instances, self.res.mates, self.res.interference = inst_rec, mate_rec, intf
                self.res.constraint = {"solver": sol.as_dict(), "assembly_status": {k: v.get("native_status") for k, v in inst_rec.items()}}
            else:
                self.res.constraint.setdefault("subassemblies", {})[tag] = {"instances": inst_rec, "mates": mate_rec, "interference": intf}
                self.sub_names[tag] = {i: str(v.get("native_name")) for i, v in inst_rec.items()}
            doc.ViewZoomtofit2() if hasattr(doc, "ViewZoomtofit2") else None
            err = doc.SaveAs3(str(asm_path), 0, 1)
            if not asm_path.is_file():
                raise WorkerError("native_save", f"SaveAs3 did not write {asm_path} (result {err})")
            return asm_path
        finally:
            try:
                self.app.CloseDoc(self.typed(doc, "IModelDoc2").GetTitle())
            except Exception:      # noqa: BLE001
                pass
            for cid, f in files.items():
                try:
                    self.app.CloseDoc(f.name)
                except Exception:      # noqa: BLE001
                    pass

    # ---------------------------------------------------------------- poses
    def _pose_to_transform(self, pose: T.Pose):
        return self.mu.CreateTransform(self.com_doubles(*T.pose_to_sw_array(pose)))

    def _set_pose(self, tc, pose: T.Pose) -> None:
        tc.Transform2 = self._pose_to_transform(pose)

    def _get_pose(self, tc) -> T.Pose:
        arr = list(self.typed(tc.Transform2, "IMathTransform").ArrayData)
        return T.pose_from_sw_array(arr)

    # ---------------------------------------------------------------- reference -> native entity (by geometric signature)
    def _total(self, tc) -> "T.Pose":
        return T.pose_from_sw_array(list(self.typed(tc.GetTotalTransform(True), "IMathTransform").ArrayData))

    def _faces(self, tc, only_child: Optional[str] = None):
        """Faces of a component in the component's OWN frame: [(face, ...)] for planes and cylinders. A part reports its faces in the part frame already (measured live: they do not
        follow Transform2). An ASSEMBLY component has no body of its own: the faces of its children are collected and brought into the sub-assembly's frame with the children's
        total transforms (inverse(total(component)) x total(child))."""
        out = {"cyl": [], "plane": []}

        def add(face_owner, to_local: Optional["T.Pose"]):
            body = face_owner.GetBody()
            if body is None:
                return False
            b = self.typed(body, "IBody2")
            for f in b.GetFaces() or ():
                tf = self.typed(f, "IFace2")
                surf = self.typed(tf.GetSurface(), "ISurface")
                if surf.IsCylinder():
                    p = [float(x) for x in surf.CylinderParams]
                    o, a_ = np.array(p[0:3]) * 1000.0, np.array(p[3:6])
                    if to_local is not None:
                        o, a_ = to_local.apply_point(o), to_local.apply_dir(a_)
                    out["cyl"].append((tf, o, a_, p[6] * 1000.0))
                elif surf.IsPlane():
                    p = [float(x) for x in surf.PlaneParams]
                    n_, pt = np.array(p[0:3]), np.array(p[3:6]) * 1000.0
                    if to_local is not None:
                        n_, pt = to_local.apply_dir(n_), to_local.apply_point(pt)
                    out["plane"].append((tf, n_, pt))
            return True

        if add(tc, None):
            return out
        top = self._total(tc)
        inv = top.inverse()

        def walk(parent):
            for ch in parent.GetChildren() or ():
                tch = self.typed(ch, "IComponent2")
                if tch.GetBody() is not None:
                    nm = str(tch.Name2)
                    if only_child is None or nm == only_child or nm.endswith("/" + only_child):
                        add(tch, inv.compose(self._total(tch)))
                else:
                    walk(tch)
        walk(tc)
        return out

    def _resolve_entity(self, tc, inst: Instance, comp: ComponentDef, ref_id: str):
        """The native face matching reference ``ref_id``, or (None, reason). The face geometry SOLIDWORKS reports is in the PART's own frame (measured live: it does not
        follow ``Transform2``), the reference geometry in the IR is in the same local frame, so the match needs no pose. Planes match by normal (either sign) and offset;
        cylinders by axis (either sign), perpendicular axis distance and radius. Ambiguity (two faces match) is an error, never a guess."""
        r = comp.ref(ref_id)
        if r is None:
            return None, f"component {comp.id} has no reference {ref_id!r}"
        if r.kind == "point":
            return None, "point references are not supported by the native worker in this build"
        p_l, d_l = np.asarray(r.point, dtype=float), np.asarray(r.direction, dtype=float)
        child = (r.native or {}).get("child")
        child_name = None
        if child:
            child_name = (self.sub_names.get(comp.subassembly or comp.id) or {}).get(child)
            if child_name is None:
                return None, f"reference {ref_id!r} names child instance {child!r} but subassembly {comp.subassembly or comp.id!r} has no such instance"
        faces = self._faces(tc, child_name)
        hits = []
        if r.kind == "plane":
            for f, n, p in faces["plane"]:
                if abs(abs(float(n @ d_l)) - 1.0) < 1e-6 and abs(float((p - p_l) @ d_l)) < MATCH_POS_MM:
                    hits.append(f)
        else:
            radius = float((r.native or {}).get("radius_mm") or 0.0)
            for f, o, a, rad in faces["cyl"]:
                if abs(abs(float(a @ d_l)) - 1.0) > 1e-6:
                    continue
                dv = o - p_l
                perp = dv - float(dv @ d_l) * d_l
                if float(np.linalg.norm(perp)) < MATCH_POS_MM and (not radius or abs(rad - radius) < MATCH_POS_MM):
                    hits.append(f)
        if len(hits) == 1:
            return hits[0], ""
        if not hits:
            return None, f"no native face matches reference {ref_id!r} of {inst.id} (a {r.kind} in the part's frame)"
        return None, f"{len(hits)} native faces match reference {ref_id!r} of {inst.id}: ambiguous, not guessed"

    # ---------------------------------------------------------------- mates
    def _add_mate(self, asm, mdoc, ir: AssemblyIR, m: Mate, comp_obj: dict, sol: "S.SolveResult", mate_rec: list) -> None:
        ctx = self.ctx
        rec = {"id": m.id, "type": m.type, "status": "pending", "error": None, "note": "", "entities": []}
        mate_rec.append(rec)
        comps = {c.id: c for c in ir.components}
        insts = {i.id: i for i in ir.instances}
        ents = []
        for end in (m.a, m.b):
            inst = insts[end.instance]
            ent, why = self._resolve_entity(comp_obj[end.instance], inst, comps[inst.component], end.ref)
            if ent is None:
                rec.update(status="skipped", note=why)
                ctx.on_item(m.id, "failed", why)
                return
            ents.append(ent)
        ka = comps[insts[m.a.instance].component].ref(m.a.ref).kind
        kb = comps[insts[m.b.instance].component].ref(m.b.ref).kind
        mtype = m.type
        offset_mm = float(m.offset_mm or 0.0)
        if mtype == "coincident" and ka == "axis" and kb == "axis":
            mtype = "concentric"
        if mtype == "coincident" and offset_mm != 0.0:
            mtype = "distance"
        if mtype == "coincident" and "point" in (ka, kb):
            rec.update(status="skipped", note="point-based mates are not supported by the native worker in this build")
            ctx.on_item(m.id, "failed", rec["note"])
            return
        code = MATE_TYPE[mtype]
        align = MATE_ALIGN[m.align]
        dist_m = offset_mm / 1000.0
        rec["entities"] = [m.a.instance + "." + m.a.ref, m.b.instance + "." + m.b.ref]

        def attempt(flip: bool):
            mdoc.ClearSelection2(True)
            for k, e in enumerate(ents):
                self.typed(e, "IEntity").Select4(k > 0, None)
            out = asm.AddMate5(code, align, flip, abs(dist_m), abs(dist_m), abs(dist_m), 1.0, 1.0,
                               float(m.angle_rad or 0.0), float(m.angle_rad or 0.0), float(m.angle_rad or 0.0), bool(m.for_positioning_only), False, 0)
            mate, err = (out if isinstance(out, tuple) else (out, None))
            mdoc.ClearSelection2(True)
            mdoc.EditRebuild3()
            return mate, err

        def residual() -> float:
            poses = {i: self._get_pose(c) for i, c in comp_obj.items()}
            return S.mate_residual_norm(ir, m, poses)

        mate, err = attempt(False)
        rec["error"] = err
        if mate is None or err not in (None, 1):
            rec.update(status="failed", note=f"AddMate5 error {err} (1 = no error; 5 = over-defined; 3 = incorrect alignment; 4 = incorrect selections)")
            ctx.on_item(m.id, "failed", rec["note"])
            return
        rec["status"] = "added"
        rec["flipped"] = False
        res0 = residual()
        rec["residual_mm"] = res0
        # SOLIDWORKS' distance sign convention is not assumed: the mate is checked against the independent solver's residual at the native poses. A distance mate that
        # would hold with the opposite sign is flipped IN PLACE (documented IMate2.Flipped), re-checked, and anything that still does not hold is reported as a mismatch.
        if res0 > MATE_TOL and mtype == "distance" and offset_mm != 0.0:
            try:
                tm = self.typed(mate, "IMate2")
                tm.Flipped = not bool(tm.Flipped)
                mdoc.EditRebuild3()
                res1 = residual()
                if res1 <= MATE_TOL:
                    rec.update(flipped=True, residual_mm=res1)
                else:
                    tm.Flipped = not bool(tm.Flipped)                 # restore the original sense: neither sign holds
                    mdoc.EditRebuild3()
                    rec.update(note=f"the native mate does not hold with either distance sign (residuals {res0:.4g} / {res1:.4g} mm)")
            except Exception as e:      # noqa: BLE001
                rec.update(note=f"the distance sign could not be flipped ({type(e).__name__}: {e})")
        if rec["residual_mm"] > MATE_TOL:
            rec["status"] = "mismatch"
            rec["note"] = rec["note"] or f"the native mate leaves a residual of {rec['residual_mm']:.4g} mm against the independent solver"
            ctx.on_item(m.id, "failed", rec["note"])
        else:
            ctx.on_item(m.id, "passed", f"{mtype} mate added" + (" (distance sign flipped)" if rec["flipped"] else ""))

    # ---------------------------------------------------------------- read back
    def _read_back(self, ir: AssemblyIR, comp_obj: dict, sol: "S.SolveResult", inst_rec: dict) -> None:
        ctx = self.ctx
        for inst in ir.instances:
            tc = comp_obj[inst.id]
            rec = inst_rec[inst.id]
            pose = self._get_pose(tc)
            pred = sol.poses[inst.id]
            dpos = float(np.linalg.norm(pose.position - pred.position))
            drot = float(np.linalg.norm(T.log_rotvec(pose.R @ pred.R.T)))
            status = CONSTRAINED.get(int(tc.GetConstrainedStatus()), "unknown")
            try:
                raw = [x for x in tc.GetRemainingDOFs()]
            except Exception:      # noqa: BLE001
                raw = None
            rec.update(pose_native=pose.as_dict(), pose_predicted=pred.as_dict(), delta_mm=dpos, delta_rad=drot, native_status=status, remaining_dofs_raw=raw,
                       fixed_native=bool(tc.IsFixed()))
            sdof = sol.instances[inst.id]
            rec["solver_dof"], rec["solver_status"] = sdof.dof, sdof.status

    def _interference(self, asm) -> dict:
        try:
            mgr = self.typed(asm.InterferenceDetectionManager, "IInterferenceDetectionMgr")
            for prop, val in (("TreatCoincidenceAsInterference", False), ("IncludeMultibodyPartInterferences", False), ("ShowIgnoredInterferences", False)):
                try:
                    setattr(mgr, prop, val)
                except Exception:      # noqa: BLE001
                    pass
            n = int(mgr.GetInterferenceCount())
            pairs = []
            ints = mgr.GetInterferences() or ()
            for it in ints:
                ti = self.typed(it, "IInterference")
                comps = [self.typed(c, "IComponent2").Name2 for c in (ti.Components or ())]
                pairs.append({"components": comps, "volume_mm3": float(ti.Volume) * 1e9})
            return {"count": n, "pairs": pairs, "method": "IInterferenceDetectionMgr (native)"}
        except Exception as e:      # noqa: BLE001 - recorded as unavailable, never as 'no interference'
            self.res.warnings.append(f"native interference check failed: {type(e).__name__}: {e}")
            return {"count": None, "pairs": [], "method": "native check failed", "error": f"{type(e).__name__}: {e}"}

    def _close_stale_twins(self, asm_path: Path) -> bool:
        """Close open documents with this assembly's name that came from ANOTHER run's native folder (this tool's own leftovers; a user's document is never touched)."""
        closed = False
        try:
            for d in list(self.sw.GetDocuments() or ()):
                td = self.typed(d, "IModelDoc2")
                title, path = str(td.GetTitle()), str(td.GetPathName())
                if path and Path(path) != asm_path and "native" in Path(path).parts and "assemblies" in Path(path).parts \
                        and Path(path).stem.upper() == asm_path.stem.upper():
                    self.app.CloseDoc(title)
                    closed = True
        except Exception as e:      # noqa: BLE001
            self.res.warnings.append(f"could not close stale twin documents: {type(e).__name__}: {e}")
        return closed

    # ---------------------------------------------------------------- reopen + verify
    def _verify_reopened(self, asm_path: Path, ir: AssemblyIR) -> None:
        ctx = self.ctx
        r = self.sw.OpenDoc6(str(asm_path), 2, 1, "", 0, 0)
        doc = r[0] if isinstance(r, tuple) else r
        if doc is None and self._close_stale_twins(asm_path):      # SolidWorks refuses a second document of the same name
            r = self.sw.OpenDoc6(str(asm_path), 2, 1, "", 0, 0)
            doc = r[0] if isinstance(r, tuple) else r
        info = {"path": str(asm_path.relative_to(ctx.rev_dir)) if ctx.rev_dir in asm_path.parents else str(asm_path), "type": "SLDASM", "reopened": doc is not None,
                "sha256": sha256_file(asm_path), "size": asm_path.stat().st_size}
        if doc is None:
            self.res.native = info
            raise WorkerError("verify_native", "the saved assembly could not be reopened")
        try:
            asm = self.typed(doc, "IAssemblyDoc")
            comps = [self.typed(c, "IComponent2") for c in (asm.GetComponents(True) or ())]
            info["components"] = len(comps)
            names = []
            bom: dict[str, dict] = {}
            for tc in comps:
                path = str(tc.GetPathName())
                stem = Path(path).stem
                key = next((cid for cid, f in self.comp_files.items() if f.stem == stem), stem)
                b = bom.setdefault(key, {"component": key, "name": stem, "quantity": 0})
                b["quantity"] += 1
                names.append(str(tc.Name2))
            self.res.bom_native = list(bom.values())
            info["mates"] = self._count_mates(doc)
            self._stl(doc, info)
        finally:
            try:
                self.app.CloseDoc(self.typed(doc, "IModelDoc2").GetTitle())
            except Exception:      # noqa: BLE001
                pass
        self.res.native = info

    def _count_mates(self, doc) -> int:
        n = 0
        feat = self.typed(doc, "IModelDoc2").FirstFeature()
        while feat is not None:
            tf = self.typed(feat, "IFeature")
            if str(tf.GetTypeName2()) == "MateGroup":
                sub = tf.GetFirstSubFeature()
                while sub is not None:
                    ts = self.typed(sub, "IFeature")
                    n += 1
                    sub = ts.GetNextSubFeature()
            feat = tf.GetNextFeature()
        return n

    def _stl(self, doc, info: dict) -> None:
        """STL of the REOPENED assembly (SolidWorks' default STL options, unchanged). The document is activated first: an STL export saves the active document."""
        stl = (Path(self.ctx.rev_dir) / "mesh" / "model.stl").resolve()
        stl.parent.mkdir(parents=True, exist_ok=True)
        stl.unlink(missing_ok=True)
        try:
            td = self.typed(doc, "IModelDoc2")
            try:
                self.sw.ActivateDoc3(td.GetTitle(), False, 0, 0)
            except Exception:      # noqa: BLE001
                pass
            # An STL export of an assembly writes one file per component unless "save all components of an assembly in a single file" (swSTLComponentsIntoOneFile = 72)
            # is on; the preference is the user's, so it is set for this export and RESTORED afterwards. Assembly coordinates are kept (swSTLDontTranslateToPositive = 71).
            saved = {}
            for tog, want in ((72, True), (71, True)):
                try:
                    saved[tog] = bool(self.sw.GetUserPreferenceToggle(tog))
                    self.sw.SetUserPreferenceToggle(tog, want)
                except Exception:      # noqa: BLE001
                    pass
            try:
                code = td.SaveAs3(str(stl), 0, 1)
            finally:
                for tog, old in saved.items():
                    try:
                        self.sw.SetUserPreferenceToggle(tog, old)
                    except Exception:      # noqa: BLE001
                        pass
            for _ in range(20):                       # the file can land a moment after the call returns
                if stl.is_file() and stl.stat().st_size > 0:
                    break
                time.sleep(0.15)
            if stl.is_file() and stl.stat().st_size > 0:
                self.res.stl = {"path": "mesh/model.stl", "sha256": sha256_file(stl), "native_sha256": info["sha256"], "exported_from": "reopened saved assembly",
                                "size": stl.stat().st_size}
            else:
                self.res.warnings.append(f"STL export from the reopened assembly failed (SaveAs3 {code}; expected {stl})")
        except Exception as e:      # noqa: BLE001
            self.res.warnings.append(f"STL export raised {type(e).__name__}: {e}")
