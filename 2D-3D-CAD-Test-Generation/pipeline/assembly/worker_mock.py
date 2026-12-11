"""Labelled mock assembly worker: no CAD. It places the reference solids at the SOLVED poses and writes a preview STL. A mock run builds no native assembly, so every native check
stays ``unknown`` and the result can never be final or earn a definitive score (verify.py)."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from pipeline.assembly import interference as I
from pipeline.assembly import solver as S
from pipeline.assembly import transforms as T
from pipeline.assembly.base import WorkerContext, WorkerResult


class MockAssemblyWorker:
    kind = "mock"

    def available(self) -> tuple[bool, str]:
        return True, ""

    def run(self, ctx: WorkerContext) -> WorkerResult:
        res = WorkerResult(kind="mock")
        ir = ctx.ir
        ctx.on_stage("components", "passed", "mock worker: component files are not read")
        ctx.on_stage("build", "running", "mock worker: placing reference solids at the solved poses")
        sol = S.solve(ir)
        for inst in ir.instances:
            ctx.check_cancel()
            res.instances[inst.id] = {"component": inst.component, "native_name": None, "pose_predicted": sol.poses[inst.id].as_dict(), "solver_dof": sol.instances[inst.id].dof,
                                      "solver_status": sol.instances[inst.id].status}
            ctx.on_item(inst.id, "passed", "placed (mock)")
        for m in ir.mates:
            if m.type != "fixed":
                res.mates.append({"id": m.id, "type": m.type, "status": "mock", "note": "not built: mock worker"})
        res.constraint = {"solver": sol.as_dict()}
        ok, why = I.available()
        if ok:
            try:
                tris = []
                comps = {c.id: c for c in ir.components}
                for inst in ir.instances:
                    base = I.solid_of(comps[inst.component])
                    if base is None:
                        continue
                    placed = I._placed(base, sol.poses[inst.id])
                    verts, t = placed.tessellate(0.05, 0.2)
                    v = np.array([(p.x, p.y, p.z) for p in verts], dtype=np.float64)
                    if len(t):
                        tris.append(v[np.array(t, dtype=np.int64)])
                if tris:
                    from pipeline.weldments import mesh
                    out = Path(ctx.rev_dir) / "mesh" / "preview.stl"
                    out.parent.mkdir(parents=True, exist_ok=True)
                    mesh.write_binary_stl(out, np.concatenate(tris), header="SolidFlow assembly PREVIEW (mock, reference solids)")
                    res.stl = {"path": "mesh/preview.stl", "mock": True, "note": "reference solids at the solved poses; not a SolidWorks model", "units": "mm"}
            except Exception as e:      # noqa: BLE001
                res.warnings.append(f"preview mesh failed: {type(e).__name__}: {e}")
        ctx.on_stage("build", "passed", "mock worker finished")
        res.warnings.append("Mock worker: no SolidWorks assembly was built. The analysis (placement, degrees of freedom, BOM, reference interference) is real; the native checks are unknown.")
        return res
