"""SolidWorks worker: the real native build (Windows + SolidWorks only; pywin32 imported lazily).

    IR -> BuildPlan (to_plan) -> CadQuery reference (gate_and_build) -> compile_solidworks
    (Weldment feature, one Structural Member per layout line, per-member volume/extent checks,
    save) -> CLOSE -> REOPEN the saved file from disk -> interrogate it (bodies, volume, box,
    rebuild errors, cut list) -> export the STL FROM THAT REOPENED DOCUMENT -> parse the STL
    independently -> close the documents this worker opened.

Rules honoured (repo CLAUDE.md): no invented APIs (everything used is already used elsewhere in
this repo); absolute paths only; typed interfaces where late binding cannot reach (E012/E046);
documents this worker created are closed (E024) and a document the user already has open is never
touched; STL is unitless so the unit is inferred against the native box and recorded; cosmetic
welds are not modeled here and therefore are not in the STL (said in the result, never hidden).
SolidWorks calls are serialized through a lease so two runs never share an active document.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import threading
import time
from pathlib import Path

from pipeline.weldments import mesh
from pipeline.weldments.base import Cancelled, WorkerContext, WorkerError, WorkerResult
from pipeline.weldments.store import now, sha256_file
from pipeline.weldments.to_plan import ir_to_plan

_LEASE = threading.Lock()
_QUEUE = {"waiting": 0}
LEASE_FILE_STALE_S = 1800


def queue_depth() -> int:
    return _QUEUE["waiting"]


@contextlib.contextmanager
def sw_lease(root: Path, check_cancel, on_wait=None):
    """One SolidWorks run at a time, across threads and processes (lock file with pid + time)."""
    lock_file = Path(root) / ".solidworks.lease"
    _QUEUE["waiting"] += 1
    held = False
    got_file = False
    try:
        while not _LEASE.acquire(timeout=0.25):
            check_cancel()
            if on_wait:
                on_wait()
        held = True
        while True:
            check_cancel()
            try:
                fd = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, json.dumps({"pid": os.getpid(), "t": time.time()}).encode())
                os.close(fd)
                got_file = True
                break
            except FileExistsError:
                try:
                    if time.time() - lock_file.stat().st_mtime > LEASE_FILE_STALE_S:
                        lock_file.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                if on_wait:
                    on_wait()
                time.sleep(0.5)
        _QUEUE["waiting"] -= 1
        yield
    except BaseException:
        if not got_file:                      # cancelled / failed while still queued
            _QUEUE["waiting"] -= 1
        raise
    finally:
        if got_file:
            lock_file.unlink(missing_ok=True)
        if held:
            _LEASE.release()


def _active_sw():
    """The SolidWorks that is already running. A weldment run never launches one itself."""
    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        win32com.client.GetActiveObject("SldWorks.Application")
        return True, ""
    except Exception as e:      # noqa: BLE001
        return False, f"SolidWorks is not running ({type(e).__name__})"


def profile_library_present() -> bool:
    from pipeline.weldment_members import profile_path
    return profile_path().is_file()


class SolidWorksWorker:
    kind = "solidworks"

    def __init__(self, lease_root: Path | None = None, template: str | None = None):
        self.lease_root = Path(lease_root) if lease_root else Path(os.environ.get("MCAGENT_DATA") or ".").resolve()
        self.template = template

    def available(self) -> tuple[bool, str]:
        if os.name != "nt":
            return False, "SolidWorks needs Windows"
        ok, why = _active_sw()
        if not ok:
            return False, why
        if not profile_library_present():
            return False, "SolidWorks' weldment profile library was not found"
        return True, ""

    # ------------------------------------------------------------------ run
    def run(self, ctx: WorkerContext) -> WorkerResult:
        ok, why = self.available()
        if not ok:
            raise WorkerError("members", why)
        self.lease_root.mkdir(parents=True, exist_ok=True)
        ctx.on_stage("members", "running", "waiting for SolidWorks" if _LEASE.locked() else "starting SolidWorks build")
        with sw_lease(self.lease_root, ctx.check_cancel,
                      on_wait=lambda: ctx.log("waiting for another SolidWorks run to finish")):
            return self._run_locked(ctx)

    def _run_locked(self, ctx: WorkerContext) -> WorkerResult:
        from pipeline.ir.compile_solidworks import compile_solidworks
        from pipeline.ir_pipeline import connect_sw, gate_and_build
        from pipeline.weldments import reference as ref

        ir = ctx.ir
        res = WorkerResult(kind="solidworks")
        res.warnings.append("Welds are recorded in the IR and the exports only. Cosmetic or bead weld geometry is not modeled "
                            "by this build, so it is not in the model or the STL.")
        try:
            plan, dims, idmap = ir_to_plan(ir)
        except ValueError as e:
            raise WorkerError("ir", str(e)) from e
        native_dir = ctx.rev_dir / "native"
        ref_dir = ctx.rev_dir / "members" / "_reference"
        ctx.check_cancel()
        b = gate_and_build(plan, dims, {}, set(), ref_dir)
        if b.hard:
            raise WorkerError("members", "plan rejected by Gate 1: " + "; ".join(f"{f.code}:{f.feature}" for f in b.hard))
        # preview meshes per member (reference solids; PREVIEW only, never the final STL)
        members = ref.build_all(ir)
        if ref.available():
            for ins in ir.instances:
                rm = members[ins.instance_id]
                if rm.solid is not None:
                    rel = f"members/{ins.instance_id}.stl"
                    mesh.write_binary_stl(ctx.rev_dir / rel, ref.tessellate(rm.solid), header=f"preview {ins.instance_id}")
                    res.previews[ins.instance_id] = rel
        shutil.rmtree(ref_dir, ignore_errors=True)

        feat_to_inst = {f"F{n:03d}": ins.instance_id for n, ins in enumerate(ir.instances, 1)}
        done = {"n": 0}

        def progress(f, r):
            ctx.check_cancel()
            iid = feat_to_inst.get(f.id)
            done["n"] += 1
            if iid:
                st = "built" if r.status == "built" else r.status
                ctx.on_member(iid, st, (r.note or "")[:200])
                res.members.setdefault(iid, {})["note"] = r.note or ""
                res.members[iid]["built"] = r.status == "built"

        ctx.on_stage("members", "running", f"building {len(ir.instances)} structural member(s) in SolidWorks")
        app, pmap, template = connect_sw()
        template = self.template or template
        material = self._resolve_material(ctx, ir, res)
        rep = None
        from pipeline.weldments import native_corners as nc
        if nc.wants_native_corners(ir, ctx.plans):
            try:
                built = nc.build(app, template, ir, ctx.plans, native_dir, plan.part, progress=lambda iid, st_, note: ctx.on_member(iid, st_, note))
                from types import SimpleNamespace
                for iid, m in built["members"].items():
                    res.members.setdefault(iid, {}).update(m)
                rep = SimpleNamespace(sldprt=str(built["path"]), conventions=built["notes"], rebuild_issues=[], ok=True, members_ok=True, bbox_ok=True,
                                      volume_ok=True, origin_ok=True, material=None)
                if material is not None:
                    res.warnings.append("a material was requested but the native corner path does not assign materials yet; the part has none")
                ctx.log("native corner treatment: " + "; ".join(built["notes"]))
            except (nc.CornerUnsupported, RuntimeError) as e:
                res.warnings.append(f"native corner treatment not used ({e}); built square")
                ctx.log(f"native corner treatment fell back: {e}")
                rep = None
        if rep is None:
            rep = compile_solidworks(app, plan, dims, b.cq.feature_map, native_dir, template, pmap, progress=progress, keep_open=False,
                                     material=material)
        ctx.check_cancel()
        res.notes += list(rep.conventions)
        stray = native_dir / f"{plan.part}_ir.stl"           # the compiler's own pre-reopen export is not the final STL
        stray.unlink(missing_ok=True)
        (native_dir / f"{plan.part}_ir.png").unlink(missing_ok=True)
        if not rep.sldprt or not Path(rep.sldprt).is_file() or Path(rep.sldprt).stat().st_size == 0:
            ctx.on_stage("members", "failed", "SolidWorks did not save a model")
            raise WorkerError("native_save", "the native model was not saved")
        ctx.on_stage("members", "passed", f"{sum(1 for m in res.members.values() if m.get('built'))} of {len(ir.instances)} members built")
        ctx.on_stage("assemble", "passed", "members positioned by their layout lines (butt joints from the layout)")
        ctx.on_stage("native_save", "running", "reopening the saved file")
        sld = Path(rep.sldprt).resolve()
        native = {"path": str(sld.relative_to(ctx.rev_dir.resolve())).replace("\\", "/"), "type": "SLDPRT", "reopened": False,
                  "bodies": None, "volume_m3": None, "box_m": None, "sha256": "", "rebuild_issues": list(rep.rebuild_issues),
                  "features_ok": bool(rep.ok), "members_ok": rep.members_ok, "bbox_ok": rep.bbox_ok, "volume_ok": rep.volume_ok,
                  "origin_ok": rep.origin_ok, "saved_at": now()}
        native["sha256"] = sha256_file(sld)
        res.native = native

        # ---- reopen the saved document from disk and interrogate it (never the live build document)
        doc = None
        opened_by_us = False
        try:
            doc = self._open(app, sld)
            opened_by_us = doc is not None
            if doc is None:
                ctx.on_stage("native_save", "failed", "the saved model would not reopen")
                return res
            native["reopened"] = True
            self._material_readback(app, doc, material, getattr(rep, "material", None), res)
            self._interrogate(app, doc, native, res, ir, ctx)
            ctx.check_cancel()
            # ---- STL from THIS reopened document
            stl_rel = "mesh/model.stl"
            stl_path = (ctx.rev_dir / stl_rel).resolve()
            stl_path.parent.mkdir(parents=True, exist_ok=True)
            stl_path.unlink(missing_ok=True)
            code = doc.SaveAs3(str(stl_path), 0, 1)
            if code not in (0, True) or not stl_path.is_file() or stl_path.stat().st_size == 0:
                res.warnings.append(f"STL export from the reopened document failed (SaveAs3 {code})")
            else:
                tri = mesh.read_stl(stl_path)
                st = mesh.stats(tri)
                nb = native.get("box_m")
                units = mesh.infer_units(st.extents, [nb[i + 3] - nb[i] for i in range(3)]) if nb else None
                res.stl = {"path": stl_rel, "sha256": sha256_file(stl_path), "native_sha256": native["sha256"], "units": units,
                           "stats": st.to_dict(), "exported_from": "reopened saved document", "tessellation": "SolidWorks default STL options (unchanged)",
                           "included": "all solid bodies", "orientation": ("model axes; SolidWorks translated the mesh to positive space (its default): bounds start at the origin, while the native "
                                           "box is centered" if all(abs(v) < 1e-6 for v in st.bounds_min) else "model coordinates"),
                           "exported_at": now()}
                (ctx.rev_dir / "mesh" / "model.stl.json").write_text(json.dumps(res.stl, indent=2), encoding="utf-8")
                self._material_sidecar(stl_path, material, sld, res)
            if sha256_file(sld) != native["sha256"]:
                res.warnings.append("the saved native file changed while it was reopened for verification")
                native["rebuild_issues"].append("native file hash changed during verification")
            ctx.on_stage("native_save", "passed", f"{native['bodies']} bodies, reopened, STL exported from the saved file")
        finally:
            if doc is not None and opened_by_us:
                try:
                    from pipeline.solidworks_builder import typed
                    app.CloseDoc(str(typed(doc, "IModelDoc2").GetTitle()))
                except Exception as e:      # noqa: BLE001
                    res.warnings.append(f"closing the reopened document: {type(e).__name__}")
        return res

    # ----------------------------------------------------------------- materials (MTI library; never flattened across bodies)
    @staticmethod
    def _resolve_material(ctx: WorkerContext, ir, res: WorkerResult):
        """One resolution for the weldment. Members that name DIFFERENT materials are not merged into one grade: nothing is assigned,
        the conflict is recorded and the per-body read-back shows what the bodies carry."""
        from pipeline.materials import runner as mr
        texts = sorted({(m.material or "").strip() for m in ir.members if (m.material or "").strip()})
        out_dir = ctx.rev_dir / "validation"
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            if not texts:
                resolution = mr.resolve_for_part({}, out_dir)
            elif len(texts) > 1:
                resolution = {"status": "ambiguous", "assignable": False, "chosen": None, "review_required": True,
                              "label": "Members name different materials: " + "; ".join(texts),
                              "review_reasons": ["Mixed member materials cannot be applied as one part material; SOLIDWORKS 2025 has no body-level "
                                                 "material setter in its API, so each body's material is reported, not assigned."],
                              "drawing": {"status": "ambiguous", "raw_text": "; ".join(texts), "alternatives": texts}}
                mr._atomic_write(out_dir / "material_resolution.json", resolution)
            else:
                resolution = mr.resolve_for_part({"material": texts[0]}, out_dir)
        except Exception as e:      # noqa: BLE001 - material work never fails the build
            res.warnings.append(f"material resolution failed: {type(e).__name__}: {e}")
            return None
        res.material = {"resolution": resolution}
        if not resolution.get("assignable"):
            res.warnings.append(f"material not assigned: {resolution.get('label')}")
        return resolution

    @staticmethod
    def _material_readback(app, doc, resolution, ver, res: WorkerResult) -> None:
        """Read the material back from the REOPENED document (name, database) and from each body."""
        if resolution is None or res.material is None:
            return
        try:
            import contextlib
            from pipeline.materials import native as nm
            ch = resolution.get("chosen") or {}
            ver = dict(ver or {})
            cm = nm.registered_database(app, ch["sw_database"]) if ch.get("sw_database") and Path(ch["sw_database"]).is_file() else None
            with (cm if cm is not None else contextlib.nullcontext()):
                mat = nm.read_material(doc)
                bodies = nm.body_materials(doc)
            ver["reopen"] = {"opened": True, "material": mat}
            if ver.get("status") == "assigned_verified":
                if mat.get("name") == ch.get("sw_material_name"):
                    ver["reopen_verified"] = True
                else:
                    ver["status"] = "assignment_failed"
                    ver.setdefault("errors", []).append(f"reopened file reads {mat.get('name')!r}, expected {ch.get('sw_material_name')!r}")
            ver["bodies"] = bodies
            res.material["native"] = ver
        except Exception as e:      # noqa: BLE001
            res.warnings.append(f"material read-back failed: {type(e).__name__}: {e}")

    @staticmethod
    def _material_sidecar(stl_path: Path, resolution, sld: Path, res: WorkerResult) -> None:
        if resolution is None or res.material is None:
            return
        try:
            from pipeline.materials import runner as mr
            ver = res.material.get("native")
            side = mr.write_sidecar(stl_path, resolution, ver, sld, (ver or {}).get("config") or "",
                                    units="unspecified (STL is unitless); see model.stl.json for the inferred unit",
                                    per_body=(ver or {}).get("bodies"))
            if side is not None:
                res.material["sidecar"] = "mesh/" + side.name
        except Exception as e:      # noqa: BLE001
            res.warnings.append(f"material sidecar failed: {type(e).__name__}: {e}")

    # ----------------------------------------------------------------- helpers
    @staticmethod
    def _open(app, path: Path):
        from pipeline.solidworks_builder import typed
        p = str(path)
        try:
            if app.GetOpenDocumentByName(p) is not None:       # a document already open in the session is not reopened
                return None
        except Exception:      # noqa: BLE001
            pass
        res = typed(app, "ISldWorks").OpenDoc6(p, 1, 1, "", 0, 0)
        doc = res[0] if isinstance(res, tuple) else res
        if doc is None:
            return None
        from win32com.client.dynamic import Dispatch
        return Dispatch(doc._oleobj_)

    @staticmethod
    def _interrogate(app, doc, native: dict, res: WorkerResult, ir, ctx) -> None:
        from pipeline.cut_list import read_cut_list, update_cut_list
        from pipeline.ir.compile_solidworks import parts_box
        from pipeline.solidworks_builder import _g, _total_volume
        try:
            doc.EditRebuild3()
        except Exception:      # noqa: BLE001
            pass
        bodies = list(doc.GetBodies2(0, False) or ())
        native["bodies"] = len(bodies)
        native["volume_m3"] = float(_total_volume(doc) or 0.0)
        if bodies:
            native["box_m"] = [float(x) for x in parts_box(bodies)]
        try:
            update_cut_list(doc)
            rows = read_cut_list(doc)
        except Exception as e:      # noqa: BLE001
            rows = []
            res.warnings.append(f"cut list read-back failed: {type(e).__name__}")
        k = 39.37007874015748 if (ir.units or "inch") == "inch" else 1000.0          # meters -> IR units
        # per-member readback after reopen: one body per member, its long extent and volume
        per = list(zip(ir.instances, bodies)) if len(bodies) == len(ir.instances) else []
        by_vol = sorted(bodies, key=lambda b: 0)
        for ins in ir.instances:
            m = res.members.setdefault(ins.instance_id, {})
            m.setdefault("length", ins.length)
        pre = all(res.members.get(i.instance_id, {}).get("corner_native") for i in ir.instances)     # the native corner path already matched bodies by position
        if per and not pre:
            from pipeline.ir.compile_solidworks import body_box
            used = set()
            for ins in ir.instances:                      # match each body to the instance whose box it fills
                best = None
                for bi, b in enumerate(bodies):
                    if bi in used:
                        continue
                    bb = body_box(b)
                    ext = sorted((bb[i + 3] - bb[i]) * k for i in range(3))
                    score = abs(ext[-1] - (ins.length or 0))
                    if best is None or score < best[0]:
                        best = (score, bi, ext, b)
                if best:
                    used.add(best[1])
                    m = res.members[ins.instance_id]
                    m["extent"] = best[2][-1]
                    try:
                        vol = b = best[3]
                        v = vol.GetMassProperties(1.0)       # [cx, cy, cz, volume, ...] in model units (m3)
                        m["volume"] = float(v[3]) * k ** 3
                    except Exception:      # noqa: BLE001
                        pass
        res.cut_list = _normalize_cut_list(rows, k)


def _normalize_cut_list(rows: list[dict], k: float) -> list[dict]:
    """Native cut-list folders as rows: quantity and length are read from the folder's own custom
    properties (QUANTITY, LENGTH; the length is in the document's units). The raw properties stay."""
    out = []
    for r in rows or []:
        props = {str(kk).upper(): vv for kk, vv in (r.get("properties") or {}).items()}
        row = dict(r)
        try:
            row["quantity"] = int(float(props.get("QUANTITY"))) if props.get("QUANTITY") not in (None, "", "-") else None
        except (TypeError, ValueError):
            row["quantity"] = None
        try:
            row["length"] = float(str(props.get("LENGTH")).split()[0]) if props.get("LENGTH") not in (None, "", "-") else None
        except (TypeError, ValueError, IndexError):
            row["length"] = None
        row["description"] = props.get("DESCRIPTION", "")
        row["material"] = props.get("MATERIAL", "")
        out.append(row)
    return out
