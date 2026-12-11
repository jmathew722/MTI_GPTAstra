from vise_common import *
app, sw, typed = sw_connect()
doc = app.GetOpenDocumentByName(str(OUT / "Precision_Vise.SLDASM"))
mdoc = typed(doc, "IModelDoc2"); asm = typed(doc, "IAssemblyDoc")
cfg = typed(mdoc.GetConfigurationByName("Default"), "IConfiguration")
for nm in ("Explode Step1","Chain1"):
    print("delete", nm, cfg.DeleteExplodeStep(nm))
print("steps", cfg.GetNumberOfExplodeSteps())
comps = {str(typed(c,"IComponent2").Name2): typed(c,"IComponent2") for c in asm.GetComponents(True)}
tc = comps["21_Support_fastener-1"]
print("t exploded-state", mdoc.IsExploded(), list(typed(tc.Transform2,"IMathTransform").ArrayData)[9:12])
asm.ShowExploded2(False,"Exploded View1")
print("t collapsed", list(typed(tc.Transform2,"IMathTransform").ArrayData)[9:12])
# now delete the view fully? try a fresh create
print("names", asm.GetExplodedViewNames2("Default"))
