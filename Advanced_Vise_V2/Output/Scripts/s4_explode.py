"""Native automatic exploded view (SolidWorks 2025, API 33.5): view 'Automatic_Service_Exploded', steps from QA/explode_plan.json."""
from __future__ import annotations
import time, math
import numpy as np
from vise_common import *
from ui_lib import click, key, paste_text, shot as ui_shot
import win32api, win32con
from s0_window import find_window as vc_find
VIEW = "Automatic_Service_Exploded"; TOL_MM = 0.01
def _pos(typed, c):
    a = list(typed(c.Transform2, "IMathTransform").ArrayData); return np.array(a[9:12]) * 1000.0, np.array(a[:9]).reshape(3, 3).T
def world_dir(a, s):
    v = np.zeros(3); v[a] = s; w = M_DW() @ v; i = int(np.argmax(abs(w))); return i, bool(w[i] < 0), w
def guard(asm, typed, where):
    bad = [str(typed(c, "IComponent2").Name2) for c in asm.GetComponents(True) if "^" in str(typed(c, "IComponent2").Name2)]
    if bad: raise RuntimeError(f"unexpected virtual component after {where}: {bad}")
def tree_node(cfg_tab=True):
    """Open ConfigurationManager, expand Default; the exploded-view row is the 3rd row (y=320)."""
    click(101, 197) if cfg_tab else None
    time.sleep(0.6)
def ctx(label, dy, wait=0.8, shotname=None):
    click(170, 320, right=True); time.sleep(wait)
    if shotname: ui_shot(str(SHOT / f"{shotname}.png"), full=True)
    click(170 + 60, 320 + dy); time.sleep(wait)
def row_has_text(y=320):
    import numpy as _np
    from ui_lib import origin
    from PIL import ImageGrab
    ox, oy = origin(); im = _np.array(ImageGrab.grab(bbox=(ox + 90, oy + y - 8, ox + 260, oy + y + 8), all_screens=True).convert("L"))
    return int((im < 140).sum())
def cm_active():
    import numpy as _np
    from ui_lib import origin
    from PIL import ImageGrab
    ox, oy = origin(); im = _np.array(ImageGrab.grab(bbox=(ox + 60, oy + 917, ox + 250, oy + 934), all_screens=True).convert("L"))
    return int((im < 120).sum())
def expand_view_node():
    """Activate the ConfigurationManager tab (position depends on the pane layout; the 'Display States' bar proves it) and make the 3rd row visible."""
    for x in (101, 134, 69, 166):
        click(x, 197); time.sleep(0.8)
        if cm_active() > 60: break
    for x in (33, 65):
        if row_has_text() > 25: return True
        click(x, 296); time.sleep(0.6)
    return row_has_text() > 25
def explode_phase(b, hold=5.0):
    typed, asm, mdoc = b.typed, b.asm, b.mdoc
    plan = load(QA / "explode_plan.json"); log = {"view": VIEW, "steps": [], "installed": str(b.sw.RevisionNumber)}
    cfgname = str(typed(mdoc.ConfigurationManager, "IConfigurationManager").ActiveConfiguration.Name)
    cfg = typed(mdoc.GetConfigurationByName(cfgname), "IConfiguration")
    comps = {str(typed(c, "IComponent2").Name2): typed(c, "IComponent2") for c in asm.GetComponents(True)}
    key_of = {n: n + "-1" for n in plan["base_stationary"].split() }  # placeholder
    cm = {k.rsplit("-", 1)[0]: v for k, v in comps.items()}
    before = {n: _pos(typed, c) for n, c in cm.items()}
    assert not mdoc.IsExploded()
    event("explode", "creating native exploded view (IAssemblyDoc.CreateExplodedView)")
    ok = asm.CreateExplodedView(); log["create_ok"] = bool(ok)
    names = asm.GetExplodedViewNames2(cfgname); default_name = names[-1]
    # CreateExplodedView adds a default automatic step ('Chain1') that moves EVERY component, base included; it is the tool's own default and is removed so only planned steps remain
    pre_steps = []
    for k in range(cfg.GetNumberOfExplodeSteps()):
        pre_steps.append(str(typed(cfg.GetExplodeStep(k), "IExplodeStep").Name))
    for nm in pre_steps: event("explode", f"deleting default step {nm}: {cfg.DeleteExplodeStep(nm)}")
    log["default_steps_removed"] = pre_steps; assert cfg.GetNumberOfExplodeSteps() == 0
    mdoc.GraphicsRedraw2(); time.sleep(0.5)
    now = {n: _pos(typed, c)[0] for n, c in cm.items()}
    assert max(float(np.linalg.norm(now[n] - before[n][0])) for n in cm) < TOL_MM, "components not at collapsed positions after removing the default step"
    sm = mdoc.SelectionManager; expected = {n: before[n][0].copy() for n in cm}
    for i, st in enumerate(plan["steps"]):
        a, s, d = st["axis_index_design"], st["sign"], st["distance_mm"]
        di, rev, w = world_dir(a, s)
        mdoc.ClearSelection2(True)
        for k, n in enumerate(st["components"]):
            sd = sm.CreateSelectData; sd.Mark = 1
            assert cm[n].Select4(k > 0, sd, False), f"select {n}"
        auto = len(st["components"]) > 1
        r = cfg.AddExplodeStep2(d / 1000.0, di, rev, 0.0, 0, False, False, auto, 0)
        err = r[1] if isinstance(r, tuple) else None
        row = {"index": i, "round": st["round"], "design_axis": "XYZ"[a], "design_sign": s, "world_axis_index": di, "reverse": rev, "distance_mm": d,
               "components": st["components"], "auto_space_flag": auto, "api_error": err, "created": err == 0}
        for n in st["components"]: expected[n] = expected[n] + w * d
        mdoc.GraphicsRedraw2(); mdoc.ViewZoomtofit2(); time.sleep(1.2)
        dev = {}
        for n in cm:
            p, R = _pos(typed, cm[n]); dev[n] = float(np.linalg.norm(p - expected[n]))
        row["max_position_error_mm"] = max(dev.values()); row["rotation_changed"] = any(float(np.abs(_pos(typed, cm[n])[1] - before[n][1]).max()) > 1e-6 for n in cm)
        row["readback_ok"] = row["created"] and row["max_position_error_mm"] <= TOL_MM and not row["rotation_changed"]
        es = typed(cfg.GetExplodeStep(cfg.GetNumberOfExplodeSteps() - 1), "IExplodeStep"); row["step_name"] = str(es.Name); row["step_components"] = int(es.GetNumOfComponents())
        log["steps"].append(row); event("explode", f"step {i}: {st['components']} {'XYZ'[a]}{'+' if s>0 else '-'} {d} mm -> err {err}, max pos err {row['max_position_error_mm']:.4f} mm")
        if i % 3 == 2: b.view_iso()
    log["step_count"] = cfg.GetNumberOfExplodeSteps(); exploded = {n: _pos(typed, cm[n])[0].tolist() for n in cm}
    # --- name the view natively (no API exists: use the ConfigurationManager 'Rename tree item' command)
    event("explode", f"renaming '{default_name}' -> '{VIEW}' via the ConfigurationManager")
    mdoc.ClearSelection2(True)
    event("explode", f"configuration tree row visible: {expand_view_node()}")
    import win32gui
    def edits():
        r = []
        def cb(h, _):
            if win32gui.IsWindowVisible(h) and win32gui.GetClassName(h) == "Edit": r.append(h)
        win32gui.EnumChildWindows(vc_find(), cb, None); return r
    log["rename_attempts"] = []
    for attempt in range(3):
        if VIEW in (asm.GetExplodedViewNames2(cfgname) or ()): break
        n0 = len(edits()); click(170, 320, right=True); time.sleep(0.8); click(170 + 60, 320 + 219); time.sleep(0.8)
        n1 = len(edits()); log["rename_attempts"].append({"edit_boxes_before": n0, "edit_boxes_after": n1})
        if n1 > n0 or n1 > 0:
            paste_text(VIEW); key(0x0D); time.sleep(1.0)
        else:
            key(0x1B); time.sleep(0.5)
    guard(asm, typed, "after rename")
    log["names_after_rename"] = list(asm.GetExplodedViewNames2(cfgname) or ())
    log["renamed_ok"] = VIEW in log["names_after_rename"]
    # --- native explode lines in the exploded view's 3D explode sketch
    asm.ShowExploded2(True, VIEW if log["renamed_ok"] else default_name)
    mdoc.ClearSelection2(True)
    sk = typed(mdoc.SketchManager, "ISketchManager"); lines = 0
    okl = sk.InsertExplodeLineSketch(); log["explode_sketch_opened"] = bool(okl)
    if okl:
        for n in cm:
            p0, p1 = before[n][0] / 1000.0, np.array(exploded[n]) / 1000.0
            if np.linalg.norm(p1 - p0) > 1e-6:
                if sk.CreateLine(*p0, *p1) is not None: lines += 1
        sk.InsertSketch(True)
    log["explode_lines"] = lines; event("explode", f"native explode-line sketch: {lines} lines")
    # --- display
    typed(mdoc.ActiveView, "IModelView").DisplayMode = 5
    b.view_iso(); time.sleep(0.5); mdoc.GraphicsRedraw2()
    # tree view for the screenshot
    expand_view_node(); mdoc.ClearSelection2(True)
    log["screens"] = {"exploded_isometric": b.shot("exploded_isometric")}
    ui_shot(str(SHOT / "exploded_tree.png")); log["screens"]["exploded_tree"] = "Screenshots/exploded_tree.png"
    event("explode", f"final exploded isometric, holding {hold:.0f} s"); time.sleep(hold)
    log["exploded_positions_mm"] = exploded; log["collapsed_positions_mm"] = {n: before[n][0].tolist() for n in cm}
    log["before_rot"] = {n: before[n][1].tolist() for n in cm}
    return log, before

def animate(b, log):
    """Native 'Animate collapse' / 'Animate explode' from the ConfigurationManager context menu (no API exists for them)."""
    typed, asm, mdoc = b.typed, b.asm, b.mdoc
    res = {}
    for label, nm in (("Animate collapse", "anim_collapse_menu"), ("Animate explode", "anim_explode_menu")):
        mdoc.ClearSelection2(True)
        expand_view_node()
        click(170, 320, right=True); time.sleep(0.9)
        ui_shot(str(SHOT / f"{nm}.png"), full=True)
        expl_before = bool(mdoc.IsExploded())
        # menu items: [Collapse|Explode] at +15, [Animate collapse|Animate explode] at +40
        click(170 + 60, 320 + 40); event("animate", f"clicked '{label}' (view exploded before: {expl_before})")
        t0 = time.time(); time.sleep(4.0)
        ui_shot(str(SHOT / f"{nm}_playing.png"), full=True)
        time.sleep(8.0)                                           # let the native animation finish
        res[label] = {"exploded_before": expl_before, "exploded_after": bool(mdoc.IsExploded()), "seconds_observed": round(time.time() - t0, 1)}
        click(375, 20); time.sleep(0.8)                         # close the Animation Controller
        guard(asm, typed, label)
    log["animation"] = res
    return res
