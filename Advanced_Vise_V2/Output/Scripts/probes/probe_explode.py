import sys
from vise_common import *
app, sw, typed = sw_connect()
doc = app.GetOpenDocumentByName(str(OUT / "Precision_Vise.SLDASM"))
mdoc = typed(doc, "IModelDoc2"); asm = typed(doc, "IAssemblyDoc")
cfgname = str(typed(mdoc.ConfigurationManager, "IConfigurationManager").ActiveConfiguration.Name)
cfg = typed(mdoc.GetConfigurationByName(cfgname), "IConfiguration")
print("config", cfgname, "existing exploded views:", asm.GetExplodedViewNames2(cfgname))
ok = asm.CreateExplodedView()
print("CreateExplodedView ->", ok)
print("names after:", asm.GetExplodedViewNames2(cfgname), "count", asm.GetExplodedViewCount2(cfgname))
comps = {str(typed(c, "IComponent2").Name2): typed(c, "IComponent2") for c in asm.GetComponents(True)}
print(list(comps)[:5])
tc = comps["21_Support_fastener-1"]
mdoc.ClearSelection2(True)
tc.Select4(False, None, False)
before = list(typed(tc.Transform2, "IMathTransform").ArrayData)[9:12]
out = cfg.AddExplodeStep2(0.05, 1, False, 0.0, 0, False, False, False, 0)
print("AddExplodeStep2 ->", out)
st = out[0] if isinstance(out, tuple) else out
print("steps:", cfg.GetNumberOfExplodeSteps())
if st is not None:
    es = typed(st, "IExplodeStep")
    print("components:", es.GetNumOfComponents(), [str(typed(c, "IComponent2").Name2) for c in es.GetComponents() or ()])
    print("direction:", es.GetExplodeDirection(0))
    xf = es.GetComponentXform()
    print("xform:", xf and typed(xf, "IMathTransform").ArrayData)
print("is exploded:", mdoc.IsExploded())
after = list(typed(tc.Transform2, "IMathTransform").ArrayData)[9:12]
print("comp transform2 before/after (m):", before, after)
