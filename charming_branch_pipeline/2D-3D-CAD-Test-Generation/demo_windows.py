"""Screen layout for recorded demos (Windows only): SolidWorks on the left, narration on the right.

SolidWorks shows each document in its own top-level window, so the window that holds the part a
demo just made is found by its title once the part exists, then moved to the left and brought to
the front (2026-11-29: an earlier arrangement left the empty main window on top).
"""
from __future__ import annotations

import time


def top_windows() -> dict[int, str]:
    import win32gui
    found: dict[int, str] = {}

    def add(h, _):
        if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h):
            found[h] = win32gui.GetWindowText(h)
    win32gui.EnumWindows(add, None)
    return found


def _screen() -> tuple[int, int]:
    import win32api
    return win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1)


def to_front(hwnd: int) -> None:
    import win32api
    import win32con
    import win32gui
    win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)   # a process that just sent input may set the foreground
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass
    win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)


def place(hwnd: int, left: float, share: float) -> None:
    """Restore ``hwnd`` and give it ``share`` of the screen width, starting at ``left`` (fractions)."""
    import win32con
    import win32gui
    w, h = _screen()
    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    win32gui.MoveWindow(hwnd, int(w * left), 0, int(w * share), h - 48, True)


def front_document(doc_title: str, share: float = 0.6) -> bool:
    """The SolidWorks window showing ``doc_title``: left ``share`` of the screen, in front."""
    stem = doc_title.rsplit(".", 1)[0].upper()
    for hwnd, title in top_windows().items():
        t = title.upper()
        if "SOLIDWORKS" in t and stem and stem in t:
            place(hwnd, 0.0, share)
            to_front(hwnd)
            return True
    return False


VIEWER = r"""
import sys, tkinter as tk
from PIL import Image, ImageTk
png, x, y, w, h = sys.argv[1], *map(int, sys.argv[2:6])
root = tk.Tk(); root.title("Drawing"); root.geometry(f"{w}x{h}+{x}+{y}"); root.configure(bg="white")
img = Image.open(png); img.thumbnail((w, h))
ph = ImageTk.PhotoImage(img); tk.Label(root, image=ph, bg="white").pack(expand=True)
root.mainloop()
"""


def show_image_window(src, left: float = 0.0, share: float = 0.6):
    """The drawing in a plain window for a recording: the first page rendered to PNG and shown by a
    small tkinter viewer. Never a browser: the default viewer showed the user's own browser, and an
    Edge app window with a fresh profile still signed in and showed the account's email
    (2026-11-30; both takes deleted). Returns the process (terminate it when done)."""
    import subprocess
    import sys
    import tempfile
    from pathlib import Path
    src = Path(src)
    png = src
    if src.suffix.lower() == ".pdf":
        import pymupdf
        page = pymupdf.open(str(src))[0]
        z = 2400 / max(page.rect.width, page.rect.height)   # large sheets: fit, never "overly large" (E038)
        png = Path(tempfile.mkdtemp(prefix="demo_drawing_")) / "drawing.png"
        page.get_pixmap(matrix=pymupdf.Matrix(z, z)).save(str(png))
    w, h = _screen()
    return subprocess.Popen([sys.executable, "-c", VIEWER, str(png), str(int(w * left)), "0",
                             str(int(w * share)), str(h - 80)])


def dock_new_window(before: dict[int, str], share: float = 0.4, wait: float = 15.0) -> bool:
    """Move the first new non-SolidWorks top-level window (the narration console) to the right."""
    end = time.time() + wait
    while time.time() < end:
        new = [k for k, t in top_windows().items() if k not in before and "SOLIDWORKS" not in t.upper()]
        if new:
            place(new[0], 1.0 - share, share)
            return True
        time.sleep(0.3)
    return False
