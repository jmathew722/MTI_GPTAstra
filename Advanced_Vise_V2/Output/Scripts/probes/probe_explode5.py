from vise_common import *
app, sw, typed = sw_connect()
doc = app.GetOpenDocumentByName(str(OUT / "Precision_Vise.SLDASM"))
mdoc = typed(doc, "IModelDoc2"); asm = typed(doc, "IAssemblyDoc")
cfg = typed(mdoc.GetConfigurationByName("Default"), "IConfiguration")
# rename attempts
for how in ("FeatureByName","ext"):
    try:
        if how=="FeatureByName":
            f = mdoc.FeatureByName("Exploded View1"); print("FeatureByName", f)
        else:
            ok = mdoc.Extension.SelectByID2("Exploded View1","EXPLODEDVIEW",0,0,0,False,0,None,0); print("select ext", ok)
            sel = mdoc.SelectionManager.GetSelectedObject6(1,-1); print("sel obj", sel)
            f = sel
        if f is not None:
            ft = typed(f,"IFeature"); print("type", ft.GetTypeName2(), "name", ft.Name)
            ft.Name = "Automatic_Service_Exploded"; print("renamed ->", ft.Name)
            break
    except Exception as e: print(how,"err",e)
print("names", asm.GetExplodedViewNames2("Default"))
