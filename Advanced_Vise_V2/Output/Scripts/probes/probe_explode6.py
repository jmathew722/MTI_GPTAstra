from vise_common import *
app, sw, typed = sw_connect()
doc = app.GetOpenDocumentByName(str(OUT / "Precision_Vise.SLDASM"))
mdoc = typed(doc, "IModelDoc2"); asm = typed(doc, "IAssemblyDoc")
f = mdoc.FirstFeature()
while f is not None:
    ft = typed(f,"IFeature"); tn=str(ft.GetTypeName2()); 
    if "xpl" in tn or "xpl" in str(ft.Name) or "Config" in tn: print(ft.Name, tn)
    f = ft.GetNextFeature()
# via selection types
for t in ("EXPLODEDVIEW","EXPLVIEW","EXPLODE","EXPLODEVIEW","CONFIGURATION"):
    print(t, mdoc.Extension.SelectByID2("Exploded View1", t,0,0,0,False,0,None,0))
