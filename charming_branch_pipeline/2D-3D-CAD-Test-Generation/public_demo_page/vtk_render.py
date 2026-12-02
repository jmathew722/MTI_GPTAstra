"""High-resolution offscreen render of a STEP model (VTK): shaded faces plus dark feature edges,
isometric view from the part's top-front-right. For zooming in on the demo page.

    python -I vtk_render.py <model.step> <out.png> [--px 2400]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def render(step: Path, out: Path, px: int = 2400, tol: float = 0.02) -> None:
    import cadquery as cq
    import vtk

    shape = cq.importers.importStep(str(step)).val()
    verts, tris = shape.tessellate(tol, 0.1)
    pts = vtk.vtkPoints()
    for p in verts:
        pts.InsertNextPoint(p.x, p.y, p.z)
    cells = vtk.vtkCellArray()
    for a, b, c in tris:
        t = vtk.vtkTriangle()
        t.GetPointIds().SetId(0, a); t.GetPointIds().SetId(1, b); t.GetPointIds().SetId(2, c)
        cells.InsertNextCell(t)
    poly = vtk.vtkPolyData()
    poly.SetPoints(pts)
    poly.SetPolys(cells)
    clean = vtk.vtkCleanPolyData(); clean.SetInputData(poly); clean.SetTolerance(1e-6)
    normals = vtk.vtkPolyDataNormals(); normals.SetInputConnection(clean.GetOutputPort())
    normals.SetFeatureAngle(30); normals.SplittingOn(); normals.ConsistencyOn()

    body = vtk.vtkPolyDataMapper(); body.SetInputConnection(normals.GetOutputPort())
    body_actor = vtk.vtkActor(); body_actor.SetMapper(body)
    pr = body_actor.GetProperty()
    pr.SetColor(0.70, 0.74, 0.80); pr.SetAmbient(0.25); pr.SetDiffuse(0.7); pr.SetSpecular(0.15)
    pr.SetSpecularPower(20)

    edges = vtk.vtkFeatureEdges(); edges.SetInputConnection(clean.GetOutputPort())
    edges.SetFeatureAngle(30); edges.BoundaryEdgesOn(); edges.FeatureEdgesOn()
    edges.ManifoldEdgesOff(); edges.NonManifoldEdgesOff(); edges.ColoringOff()
    em = vtk.vtkPolyDataMapper(); em.SetInputConnection(edges.GetOutputPort())
    em.SetResolveCoincidentTopologyToPolygonOffset()
    edge_actor = vtk.vtkActor(); edge_actor.SetMapper(em)
    edge_actor.GetProperty().SetColor(0.10, 0.12, 0.16); edge_actor.GetProperty().SetLineWidth(1.6)

    ren = vtk.vtkRenderer(); ren.SetBackground(1, 1, 1)
    ren.AddActor(body_actor); ren.AddActor(edge_actor)
    bb = shape.BoundingBox()
    c = ((bb.xmin + bb.xmax) / 2, (bb.ymin + bb.ymax) / 2, (bb.zmin + bb.zmax) / 2)
    cam = ren.GetActiveCamera()
    cam.SetFocalPoint(*c)
    d = 3 * bb.DiagonalLength
    cam.SetPosition(c[0] + 0.55 * d, c[1] - 0.75 * d, c[2] + 0.6 * d)   # top-front-right, Z up
    cam.SetViewUp(0, 0, 1)
    cam.ParallelProjectionOn()
    ren.ResetCamera()
    cam.Zoom(1.25)
    win = vtk.vtkRenderWindow(); win.SetOffScreenRendering(1); win.AddRenderer(ren)
    win.SetSize(px, int(px * 0.62)); win.SetMultiSamples(8)
    win.Render()
    grab = vtk.vtkWindowToImageFilter(); grab.SetInput(win); grab.SetScale(1); grab.ReadFrontBufferOff()
    grab.Update()
    out.parent.mkdir(parents=True, exist_ok=True)
    w = vtk.vtkPNGWriter(); w.SetFileName(str(out)); w.SetInputConnection(grab.GetOutputPort()); w.Write()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--px", type=int, default=2400)
    a = ap.parse_args()
    render(a.step, a.out, a.px)
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
