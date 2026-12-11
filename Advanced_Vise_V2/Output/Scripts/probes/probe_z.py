from vise_common import *
from ui_lib import *
app, sw, typed = sw_connect()
from pathlib import Path
p = OUT/"Precision_Vise.SLDASM"
sw.CloseDoc(str(p)); time.sleep(1)
for t in ("Assem22^Precision_Vise",):
    try: sw.CloseDoc(t)
    except Exception as e: print(e)
r = sw.OpenDoc6(str(p), 2, 0, "", 0, 0); sw.ActivateDoc2(p.name, False, 0)
asm = typed(sw.ActiveDoc,"IAssemblyDoc")
names = [str(typed(c,"IComponent2").Name2) for c in asm.GetComponents(True)]
print(len(names), [n for n in names if "^" in n or "Assem" in n])
print(asm.GetExplodedViewNames2("Default"))
