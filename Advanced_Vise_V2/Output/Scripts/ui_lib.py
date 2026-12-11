import time, win32api, win32con, win32gui
from PIL import ImageGrab
from s0_window import find_window
def origin():
    l,t,r,b = win32gui.GetWindowRect(find_window()); return l,t
def click(x, y, right=False, double=False, rel=True):
    ox, oy = origin() if rel else (0,0)
    win32api.SetCursorPos((ox+x, oy+y)); time.sleep(0.15)
    dn, up = (win32con.MOUSEEVENTF_RIGHTDOWN, win32con.MOUSEEVENTF_RIGHTUP) if right else (win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP)
    for _ in range(2 if double else 1):
        win32api.mouse_event(dn,0,0,0,0); time.sleep(0.05); win32api.mouse_event(up,0,0,0,0); time.sleep(0.08)
    time.sleep(0.5)
def key(vk, n=1):
    for _ in range(n):
        win32api.keybd_event(vk,0,0,0); time.sleep(0.03); win32api.keybd_event(vk,0,win32con.KEYEVENTF_KEYUP,0); time.sleep(0.05)
def shot(path, full=False):
    l,t,r,b = win32gui.GetWindowRect(find_window())
    img = ImageGrab.grab(bbox=(l-300 if full else l,t,r+ (300 if full else 0),b), all_screens=True); img.save(path); return img
import win32clipboard
def paste_text(s):
    win32clipboard.OpenClipboard(); win32clipboard.EmptyClipboard(); win32clipboard.SetClipboardText(s, win32clipboard.CF_UNICODETEXT); win32clipboard.CloseClipboard()
    win32api.keybd_event(0x11,0,0,0); key(0x56); win32api.keybd_event(0x11,0,win32con.KEYEVENTF_KEYUP,0); time.sleep(0.2)
