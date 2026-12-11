def find_window():
    import win32gui
    hw = []
    win32gui.EnumWindows(lambda h, _: hw.append(h) if win32gui.IsWindowVisible(h) and "SOLIDWORKS" in win32gui.GetWindowText(h).upper() else None, None)
    return max(hw, key=lambda x: (lambda r: (r[2] - r[0]) * (r[3] - r[1]))(win32gui.GetWindowRect(x))) if hw else None
