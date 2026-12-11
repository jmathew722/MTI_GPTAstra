from vise_common import *
app, sw, typed = sw_connect()
doc = app.GetOpenDocumentByName(str(OUT / "Precision_Vise.SLDASM"))
mdoc = typed(doc, "IModelDoc2"); asm = typed(doc, "IAssemblyDoc")
sm = mdoc.SelectionManager
for t in ("EXPLVIEWS","EXPLVIEW"):
    mdoc.ClearSelection2(True)
    ok = mdoc.Extension.SelectByID2("Exploded View1", t,0,0,0,False,0,None,0)
    print(t, ok, sm.GetSelectedObjectCount2(-1))
    if ok:
        o = sm.GetSelectedObject6(1,-1); print("obj", o, "type", sm.GetSelectedObjectType3(1,-1))
        try:
            ft = typed(o,"IFeature"); print(ft.Name, ft.GetTypeName2())
            ft.Name = "Automatic_Service_Exploded"; print("renamed", ft.Name)
        except Exception as e: print("feat err", e)
        break
print("names", asm.GetExplodedViewNames2("Default"))
