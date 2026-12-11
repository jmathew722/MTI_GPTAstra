from ui_lib import *
from vise_common import *
app, sw, typed = sw_connect()
doc = app.GetOpenDocumentByName(str(OUT / "Precision_Vise.SLDASM")); typed(doc,"IModelDoc2").ClearSelection2(True)
click(148,320, right=True); time.sleep(0.8)
shot("C:/Users/joeka/AppData/Local/Temp/claude/s/181692577167/scratchpad/ui5.png", full=True)
