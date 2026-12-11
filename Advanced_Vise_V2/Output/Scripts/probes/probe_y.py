from vise_common import *
app, sw, typed = sw_connect()
d = sw.GetFirstDocument()
while d is not None:
    md = typed(d,"IModelDoc2"); print("doc", md.GetTitle(), md.GetPathName()); d = md.GetNext()
doc = sw.ActiveDoc; asm = typed(doc,"IAssemblyDoc"); print("active", typed(doc,"IModelDoc2").GetTitle())
for c in asm.GetComponents(True):
    t = typed(c,"IComponent2"); 
    if "Assem" in str(t.Name2) or "^" in str(t.Name2): print(t.Name2, t.GetPathName(), t.IsVirtual, t.GetConstrainedStatus(), t.IsFixed())
