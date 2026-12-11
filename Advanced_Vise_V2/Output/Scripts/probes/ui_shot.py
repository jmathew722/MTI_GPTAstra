import sys, win32gui
from PIL import ImageGrab
from s0_window import find_window
hwnd = find_window()
l,t,r,b = win32gui.GetWindowRect(hwnd)
print("rect", l,t,r,b)
try: win32gui.SetForegroundWindow(hwnd)
except Exception as e: print("fg fail", e)
import time; time.sleep(1)
img = ImageGrab.grab(bbox=(l,t,r,b), all_screens=True)
img.save(sys.argv[1]); print(img.size)
