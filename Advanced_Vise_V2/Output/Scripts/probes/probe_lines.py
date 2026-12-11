from vise_common import *
app, sw, typed = sw_connect()
doc = app.GetOpenDocumentByName(str(OUT / "Precision_Vise.SLDASM"))
mdoc = typed(doc, "IModelDoc2"); asm = typed(doc, "IAssemblyDoc")
cfg = typed(mdoc.GetConfigurationByName("Default"), "IConfiguration")
sm = mdoc.SelectionManager
comps = {str(typed(c,"IComponent2").Name2): typed(c,"IComponent2") for c in asm.GetComponents(True)}
def step(names, dist, di, rev, auto=False):
    mdoc.ClearSelection2(True)
    for i, n in enumerate(names):
        sd = sm.CreateSelectData; sd.Mark = 1
        comps[n].Select4(i > 0, sd, False)
    return cfg.AddExplodeStep2(dist/1000.0, di, rev, 0.0, 0, False, False, auto, 0)
print("view names:", asm.GetExplodedViewNames2("Default"), "steps", cfg.GetNumberOfExplodeSteps())
r = step(["21_Support_fastener-1","22_Support_fastener-1","23_Support_fastener-1","24_Support_fastener-1"], 60, 1, False, True); print("multi autospace ->", r, cfg.GetNumberOfExplodeSteps())
for n in ("21_Support_fastener-1","24_Support_fastener-1"):
    print(n, list(typed(comps[n].Transform2,"IMathTransform").ArrayData)[9:12])
asm.ShowExploded2(True, "Automatic_Service_Exploded")
mdoc.ClearSelection2(True)
sk = typed(mdoc.SketchManager, "ISketchManager")
try:
    r = sk.InsertExplodeLineSketch(); print("InsertExplodeLineSketch ->", r)
except Exception as e: print("explode line err", e)
f = mdoc.FirstFeature(); out=[]
while f is not None:
    ft = typed(f,"IFeature"); out.append((str(ft.Name), str(ft.GetTypeName2()))); f = ft.GetNextFeature()
print([o for o in out if "xpl" in o[0] or "xpl" in o[1] or "3D" in o[1] or "Sketch" in o[1]])
