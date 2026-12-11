from vise_common import *
app, sw, typed = sw_connect()
doc = app.GetOpenDocumentByName(str(OUT / "Precision_Vise.SLDASM"))
mdoc = typed(doc, "IModelDoc2")
fm = typed(mdoc.FeatureManager,"IFeatureManager")
def walk(it, d=0, maxd=4):
    while it is not None:
        t = typed(it,"ITreeControlItem")
        print("  "*d, repr(t.Text), t.ObjectType)
        if d < maxd and ("xplod" in str(t.Text) or d<1): 
            walk(t.GetFirstChild(), d+1, maxd)
        it = t.GetNext()
for pane in (0,1,2,3):
    try:
        r = fm.GetFeatureTreeRootItem2(pane); print("pane", pane, r)
        if r is not None: walk(typed(r,"ITreeControlItem").GetFirstChild(), 1, 3)
    except Exception as e: print(pane, "err", e)
