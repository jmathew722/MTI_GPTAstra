from vise_common import *
app, sw, typed = sw_connect()
doc = app.GetOpenDocumentByName(str(OUT / "Precision_Vise.SLDASM"))
mdoc = typed(doc, "IModelDoc2"); asm = typed(doc,"IAssemblyDoc")
sm = mdoc.SelectionManager
try:
    cm = typed(mdoc.ConfigurationManager,"IConfigurationManager")
    print([m for m in dir(cm) if not m.startswith("_")][:60])
except Exception as e: print(e)
mdoc.ClearSelection2(True)
print("count after clear", sm.GetSelectedObjectCount2(-1))
names = ["Exploded View1","Exploded View1<Default>","Exploded View1@Default","Default/Exploded View1"]
types = ["EXPLVIEWS","EXPLODEDVIEW","EXPLVIEW",""]
for n in names:
    for t in types:
        mdoc.ClearSelection2(True)
        ok = mdoc.Extension.SelectByID2(n,t,0,0,0,False,0,None,0)
        if ok: print("OK", n, t, sm.GetSelectedObjectType3(1,-1)); raise SystemExit
print("none worked")
