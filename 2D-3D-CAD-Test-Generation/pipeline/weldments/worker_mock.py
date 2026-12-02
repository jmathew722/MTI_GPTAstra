"""MOCK worker: deterministic fixtures, no SolidWorks, no native CAD.

It exists so the orchestrator, API and UI can be exercised on any machine. It is labelled mock
everywhere (``worker.kind = "mock"``, a warning on every run) and it can never satisfy a native
gate: it produces per-member preview meshes and ONE union preview mesh (an unverified model of the
IR, kind ``stl`` with ``final: false``), and no SLDPRT / SLDASM, so native checks stay ``unknown``.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from pipeline.weldments import mesh, reference as ref
from pipeline.weldments.base import WorkerContext, WorkerError, WorkerResult


class MockWorker:
    kind = "mock"

    def available(self) -> tuple[bool, str]:
        return (ref.available(), "" if ref.available() else "CadQuery is not installed")

    def run(self, ctx: WorkerContext) -> WorkerResult:
        if not ref.available():
            raise WorkerError("members", "the mock worker needs CadQuery")
        ir = ctx.ir
        res = WorkerResult(kind="mock")
        res.warnings.append("MOCK worker: no native CAD was produced. The native save / reopen / STL-from-native gates are "
                            "PENDING; the preview mesh is an unverified model of the IR, not the final STL.")
        ctx.on_stage("members", "running", "building member geometry (mock)")
        members = ref.build_all(ir)
        all_tri = []
        for k, ins in enumerate(ir.instances, 1):
            ctx.check_cancel()
            rm = members[ins.instance_id]
            if rm.solid is None:
                res.members[ins.instance_id] = {"built": False, "note": rm.error}
                ctx.on_member(ins.instance_id, "failed", rm.error)
                continue
            tri = ref.tessellate(rm.solid)
            rel = f"members/{ins.instance_id}.stl"
            mesh.write_binary_stl(ctx.rev_dir / rel, tri, header=f"MOCK preview {ins.instance_id}")
            res.previews[ins.instance_id] = rel
            all_tri.append(tri)
            res.members[ins.instance_id] = {"built": True, "volume": rm.volume, "extent": rm.length, "length": rm.length,
                                            "note": "mock reference solid", "preview": rel}
            ctx.on_member(ins.instance_id, "built", f"{ins.member_id} {rm.length:.3f} {ir.units} (mock preview)")
        ctx.on_stage("members", "passed", f"{len(all_tri)} member preview(s)")
        ctx.on_stage("assemble", "running", "positioning members (mock)")
        if all_tri:
            tri = np.concatenate(all_tri)
            rel = "mesh/preview_model.stl"
            mesh.write_binary_stl(ctx.rev_dir / rel, tri, header="MOCK union preview - not native")
            s = mesh.stats(tri)
            res.stl = {"path": rel, "sha256": "", "native_sha256": "", "units": ir.units, "stats": s.to_dict(),
                       "mock": True, "note": "unverified preview of the IR (mock worker)"}
            res.notes.append("preview mesh written in IR units")
        ctx.on_stage("assemble", "passed", "assembled (mock)")
        ctx.on_stage("native_save", "skipped", "mock worker: no native document")
        return res
