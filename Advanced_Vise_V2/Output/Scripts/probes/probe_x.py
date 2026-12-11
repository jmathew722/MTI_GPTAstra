from vise_common import *
import numpy as np
app, sw, typed = sw_connect()
doc = sw.ActiveDoc; mdoc = typed(doc,"IModelDoc2"); asm = typed(doc,"IAssemblyDoc")
print(mdoc.GetTitle(), asm.GetExplodedViewNames2("Default"))
cm = {str(typed(c,"IComponent2").Name2): typed(c,"IComponent2") for c in asm.GetComponents(True)}
asm.ShowExploded2(True, "Exploded View1")
for n in ("01_Base-1","21_Support_fastener-1","04_Guide_rod-1"):
    c = cm[n]
    for k in range(2):
        print(n, "T2", np.round(list(typed(c.Transform2,"IMathTransform").ArrayData),5))
    print(n, "specific(False)", np.round(list(typed(c.GetSpecificTransform(False),"IMathTransform").ArrayData)[9:12],5), "specific(True)", np.round(list(typed(c.GetSpecificTransform(True),"IMathTransform").ArrayData)[9:12],5))
asm.ShowExploded2(False, "Exploded View1")
