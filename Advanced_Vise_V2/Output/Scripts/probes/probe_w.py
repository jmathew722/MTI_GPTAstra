from vise_common import *
from ui_lib import *
from ui_lib import shot as ui_shot
import s4_explode as X
app, sw, typed = sw_connect()
doc = sw.ActiveDoc; mdoc = typed(doc,"IModelDoc2"); asm = typed(doc,"IAssemblyDoc")
def ncomp(): return [str(typed(c,"IComponent2").Name2) for c in asm.GetComponents(True) if "^" in str(typed(c,"IComponent2").Name2)]
# remove the virtual comp
for c in []:
    t = typed(c,"IComponent2")
    if "^" in str(t.Name2):
        mdoc.ClearSelection2(True); t.Select4(False, None, False); print("delete", mdoc.Extension.DeleteSelection2(0))
print("virtual now", ncomp())
ui_shot("C:/Users/joeka/AppData/Local/Temp/claude/s/181692577167/scratchpad/w0.png")
print("expand", X.expand_view_node(), ncomp()); ui_shot("C:/Users/joeka/AppData/Local/Temp/claude/s/181692577167/scratchpad/w1.png")
click(170,320,right=True); time.sleep(1); print("after rclick", ncomp()); ui_shot("C:/Users/joeka/AppData/Local/Temp/claude/s/181692577167/scratchpad/w2.png", full=True)
