from vise_common import *
app, sw, typed = sw_connect()
doc = app.GetOpenDocumentByName(str(OUT / "Precision_Vise.SLDASM"))
mdoc = typed(doc, "IModelDoc2"); asm = typed(doc, "IAssemblyDoc")
cfg = typed(mdoc.GetConfigurationByName("Default"), "IConfiguration")
n = cfg.GetNumberOfExplodeSteps(); print("steps", n)
comps = {str(typed(c,"IComponent2").Name2): typed(c,"IComponent2") for c in asm.GetComponents(True)}
for i in range(n):
    es = typed(cfg.GetExplodeStep(i), "IExplodeStep")
    cs = es.GetComponents()
    print(i, "name", getattr(es,"Name",None), "ncomp", es.GetNumOfComponents(), "dist", getattr(es,"ExplodeDistance",None), "dir", getattr(es,"ExplodeDirection",None), [str(typed(c,"IComponent2").Name2) for c in (cs or ())])
tc = comps["21_Support_fastener-1"]
print("t(m)", list(typed(tc.Transform2,"IMathTransform").ArrayData)[9:12])
print("shown exploded:", mdoc.IsExploded())
asm.ShowExploded2(False, "Exploded View1"); print("collapsed t", list(typed(tc.Transform2,"IMathTransform").ArrayData)[9:12])
asm.ShowExploded2(True, "Exploded View1"); print("exploded t", list(typed(tc.Transform2,"IMathTransform").ArrayData)[9:12])
