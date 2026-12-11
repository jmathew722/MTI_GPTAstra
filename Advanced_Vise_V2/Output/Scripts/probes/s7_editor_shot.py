from vise_common import *
import s4_explode as X
from ui_lib import click, shot, key
app, sw, typed = sw_connect()
doc = sw.ActiveDoc; mdoc = typed(doc,"IModelDoc2"); asm = typed(doc,"IAssemblyDoc"); cfg = typed(mdoc.GetConfigurationByName("Default"),"IConfiguration")
n0 = cfg.GetNumberOfExplodeSteps(); names0 = asm.GetExplodedViewNames2("Default")
print("before", mdoc.GetTitle(), n0, names0)
X.expand_view_node()
click(170,320,right=True); time.sleep(0.9); click(170+60, 320+119); time.sleep(3.0)     # Edit Feature -> native Explode PropertyManager (step editor)
shot(str(SHOT/"explode_step_editor.png"), full=True)
key(0x1B); time.sleep(1.5)
print("after", cfg.GetNumberOfExplodeSteps(), asm.GetExplodedViewNames2("Default"), "modified:", mdoc.GetSaveFlag())
