from vise_common import *
app, sw, typed = sw_connect()
doc = app.GetOpenDocumentByName(str(OUT / "Precision_Vise.SLDASM"))
mdoc = typed(doc, "IModelDoc2"); asm = typed(doc, "IAssemblyDoc")
cfgname="Default"
cfg = typed(mdoc.GetConfigurationByName(cfgname), "IConfiguration")
print("steps now", cfg.GetNumberOfExplodeSteps(), "exploded", mdoc.IsExploded())
comps = {str(typed(c,"IComponent2").Name2): typed(c,"IComponent2") for c in asm.GetComponents(True)}
tc = comps["21_Support_fastener-1"]
sm = mdoc.SelectionManager
for mark in (0, 1, -1):
    mdoc.ClearSelection2(True)
    r = tc.Select4(False, None, False)
    print("Select4 ->", r, "count", sm.GetSelectedObjectCount2(-1), "mark", sm.GetSelectedObjectMark(1))
    try:
        sd = typed(sm.CreateSelectData, "ISelectData"); sd.Mark = mark
        mdoc.ClearSelection2(True)
        r2 = tc.Select4(False, sd, False)
        print(" with SelectData mark", mark, "->", r2, "count", sm.GetSelectedObjectCount2(-1))
        out = cfg.AddExplodeStep2(0.05, 1, False, 0.0, 0, False, False, False, 0)
        print(" AddExplodeStep2 ->", out, "steps", cfg.GetNumberOfExplodeSteps())
        if out[0] is not None: break
    except Exception as e: print("err", e)
