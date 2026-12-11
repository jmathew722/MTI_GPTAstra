from ui_lib import *
click(243,514); time.sleep(0.5)
win32api.keybd_event(0x11,0,0,0); key(0x41); win32api.keybd_event(0x11,0,win32con.KEYEVENTF_KEYUP,0)
paste_text("Automatic_Service_Exploded"); key(0x0D); time.sleep(1.0)
shot("C:/Users/joeka/AppData/Local/Temp/claude/s/181692577167/scratchpad/ui6.png")
from vise_common import *
app, sw, typed = sw_connect()
doc = app.GetOpenDocumentByName(str(OUT / "Precision_Vise.SLDASM"))
print(typed(doc,"IAssemblyDoc").GetExplodedViewNames2("Default"))
