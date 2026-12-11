from vise_common import *
app, sw, typed = sw_connect()
doc = app.GetOpenDocumentByName(str(OUT / "Precision_Vise.SLDASM"))
mdoc = typed(doc, "IModelDoc2"); asm = typed(doc, "IAssemblyDoc")
sk = typed(mdoc.SketchManager, "ISketchManager")
print("active sketch:", sk.ActiveSketch)
c = typed(next(c for c in asm.GetComponents(True) if str(typed(c,"IComponent2").Name2)=="21_Support_fastener-1"), "IComponent2")
p = list(typed(c.Transform2,"IMathTransform").ArrayData)[9:12]; print("exploded pos", p)
seg = sk.CreateLine(p[0], p[1]-0.06, p[2], p[0], p[1], p[2]); print("line ->", seg)
print("segments", sk.ActiveSketch.GetSketchSegments() if sk.ActiveSketch else None)
sk.InsertSketch(True)
print("exited; active:", sk.ActiveSketch)
f = mdoc.FirstFeature(); names=[]
while f is not None:
    ft = typed(f,"IFeature"); names.append((str(ft.Name), str(ft.GetTypeName2()))); f = ft.GetNextFeature()
print(names[-6:])
