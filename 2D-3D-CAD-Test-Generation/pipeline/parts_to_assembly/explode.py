"""Generic native exploded view ``Automatic_Service_Exploded`` (ported from Advanced_Vise_V2 s4_explode_plan / s4_explode, no benchmark names).

``plan_explode`` is a geometry-derived plan in the DESIGN frame: iterative disassembly (a round removes every component that can translate to infinity along
one axis without a swept-path collision), dependency order from the mate graph, direction preference from the mate DOF, travel = projected envelope + clearance,
layered inner -> outer, then re-validated step by step. ``run_explode`` builds it natively (AddExplodeStep2 with components selected via Select4 / Mark 1,
the default 'Chain1' step deleted, explode lines via InsertExplodeLineSketch, rename + Animate through the ConfigurationManager UI), proves every step by
READ-BACK of component transforms, and proves persistence + a still fully defined collapsed assembly after save + reopen.
"""
from __future__ import annotations

import itertools
import time
import traceback
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from .contract import EventLog, read_json, write_json_atomic
from .sw_worker import ASM_REL, M_DW, TOL_DEG, TOL_MM, Native, Ui, design_to_world, pose_error, world_to_design

VIEW = "Automatic_Service_Exploded"
CLEAR = 10.0
STEP_MM = 1.5
VOLTOL = 1e-3


# ------------------------------------------------------------------------------------------------------------------------------ planner (no COM)
def load_posed_shapes(plan: dict, files: dict, occs: dict) -> dict:
    """occ -> OpenCascade shape at its design pose (STEP solid of its part, moved by the 4x4 design pose)."""
    import cadquery as cq
    cache: dict = {}
    out = {}
    for occ in plan["order"]:
        pid = occs[occ]["part_id"]
        if pid not in cache:
            cache[pid] = cq.importers.importStep(str(files[pid])).val()
        T = np.asarray(plan["poses_design"][occ], float)
        pl = cq.Plane(origin=tuple(float(v) for v in T[:3, 3]), xDir=tuple(float(v) for v in T[:3, 0]), normal=tuple(float(v) for v in T[:3, 2]))
        out[occ] = cache[pid].moved(cq.Location(pl))              # rigid placement (rotation columns = local axes)
    return out


def mate_axes(plan: dict, faces_by_id: dict) -> tuple[dict, dict]:
    """(preferred axis index per occ in the design frame, dependency graph occ -> sorted [occs it is located by])."""
    base = plan["base"]
    pref: dict = {}
    depends: dict = {}
    by_occ: dict = {}
    for m in plan.get("mates", []):
        by_occ.setdefault(m["occ"], []).append(m)
    for occ in plan["order"]:
        if occ == base:
            continue
        R = np.asarray(plan["poses_design"][occ], float)[:3, :3]
        ax = None
        for m in by_occ.get(occ, []):
            if m["type"] == "concentric":
                f = faces_by_id.get(m["b_face"])
                if f and f["kind"] == "cylinder":
                    v = R @ np.asarray(f["axis"], float)
                    ax = int(np.argmax(np.abs(v)))
                    break
        if ax is None:
            for m in by_occ.get(occ, []):
                f = faces_by_id.get(m["b_face"])
                if m["type"] == "coincident" and f and f["kind"] == "plane":
                    ax = int(np.argmax(np.abs(R @ np.asarray(f["outward"], float))))
                    break
        pref[occ] = ax
        depends[occ] = sorted({m["with"] for m in by_occ.get(occ, [])} - {base})
    return pref, depends


def plan_explode(shapes: dict, order: list[str], base: str, pref: dict, depends: dict, clear: float = CLEAR, step: float = STEP_MM, progress=None) -> dict:
    """Geometry-derived explode plan. Raises RuntimeError when no component can be removed. All values in the design frame (mm)."""
    bb = {n: shapes[n].BoundingBox() for n in order}

    def box(n, off=(0, 0, 0)):
        b = bb[n]
        return (b.xmin + off[0], b.xmax + off[0], b.ymin + off[1], b.ymax + off[1], b.zmin + off[2], b.zmax + off[2])

    def overlap(a, b, tol=1e-6):
        return a[0] < b[1] - tol and b[0] < a[1] - tol and a[2] < b[3] - tol and b[2] < a[3] - tol and a[4] < b[5] - tol and b[4] < a[5] - tol

    def hit(na, off, nb, offb):
        if not overlap(box(na, off), box(nb, offb)):
            return False
        A = shapes[na].translate(_V(*off)) if any(off) else shapes[na]
        B = shapes[nb].translate(_V(*offb)) if any(offb) else shapes[nb]
        try:
            return A.intersect(B).Volume() > VOLTOL
        except Exception:      # noqa: BLE001
            return True

    allb = [min(bb[n].xmin for n in order), max(bb[n].xmax for n in order), min(bb[n].ymin for n in order), max(bb[n].ymax for n in order),
            min(bb[n].zmin for n in order), max(bb[n].zmax for n in order)]
    centre = [(allb[0] + allb[1]) / 2, (allb[2] + allb[3]) / 2, (allb[4] + allb[5]) / 2]
    DIRS = [(a, s) for a in range(3) for s in (1, -1)]

    def vec(a, s, t):
        v = [0.0, 0.0, 0.0]
        v[a] = s * t
        return tuple(v)

    state = {n: (0.0, 0.0, 0.0) for n in order}

    def exit_distance(c, a, s, others):
        """None if the straight sweep of c along (a, s) hits any other component; else the travel at which c's envelope has cleared every component
        whose projection overlaps it."""
        perp = [i for i in range(3) if i != a]
        cb0 = box(c)
        ahead = [box(o) for o in others if all(cb0[2 * i] <= box(o)[2 * i + 1] + 1e-6 and box(o)[2 * i] <= cb0[2 * i + 1] + 1e-6 for i in perp)]
        env = 0.0
        for ob in ahead:
            reach = (ob[2 * a + 1] - cb0[2 * a]) if s > 0 else (cb0[2 * a + 1] - ob[2 * a])
            env = max(env, reach)
        T = max(env, 0.0) + 1.0
        t = 0.0
        while t < T:
            t = min(T, t + step)
            off = vec(a, s, t)
            for o in others:
                if overlap(box(c, off), box(o)) and hit(c, off, o, (0, 0, 0)):
                    return None
        return max(env, 0.0)

    dependents = {n: sorted(o for o in order if o != base and n in depends.get(o, [])) for n in order}
    remaining = list(order)
    rounds: list = []
    round_why: list = []
    if base in remaining:
        remaining.remove(base)
        remaining.insert(0, base)
    while len(remaining) > 1:
        free = []
        leaf = [c for c in remaining[1:] if not any(d in remaining for d in dependents.get(c, []))]
        for pool, why in ((leaf, "leaf: every component located by it is already removed"), (remaining[1:], "fallback: dependency order blocked, geometry decides")):
            for c in pool:
                others = [o for o in remaining if o != c]
                cands = []
                for (a, s) in DIRS:
                    d = exit_distance(c, a, s, others)
                    if d is not None:
                        cands.append((a, s, d))
                if not cands:
                    continue

                def cost(x, c=c):
                    a, s, d = x
                    outward = (bb[c].center.toTuple()[a] - centre[a]) * s >= 0
                    return (0 if pref.get(c) == a else 1, d, 0 if outward else 1)
                free.append((c,) + min(cands, key=cost) + (why,))
            if free:
                break
        if not free:
            raise RuntimeError("no component is removable: " + ",".join(remaining))
        rounds.append([f[:4] for f in free])
        round_why.append({f[0]: f[4] for f in free})
        for f in free:
            remaining.remove(f[0])
        if progress:
            progress(f"explode round {len(rounds)}: {[f[0] for f in free]}")
    # layered distances, innermost (last removed) first
    dist: dict = {}
    dirs: dict = {}
    for r in reversed(range(len(rounds))):
        for (c, a, s, d0) in rounds[r]:
            t = d0 + clear
            inner = [o for rr in range(r + 1, len(rounds)) for (o, *_x) in rounds[rr]]
            while True:
                off = vec(a, s, t)
                ok = True
                for o in inner:
                    ofo = vec(dirs[o][0], dirs[o][1], dist[o])
                    ob, cb = box(o, ofo), box(c, off)
                    perp = [i for i in range(3) if i != a]
                    if all(cb[2 * i] < ob[2 * i + 1] and ob[2 * i] < cb[2 * i + 1] for i in perp):
                        ahead_of = (bb[c].center.toTuple()[a] - bb[o].center.toTuple()[a]) * s > 0
                        gap = (cb[2 * a] - ob[2 * a + 1]) if s > 0 else (ob[2 * a] - cb[2 * a + 1])
                        if ahead_of and gap < clear - 1e-9:
                            ok = False
                            break
                        if not ahead_of and hit(c, off, o, ofo):
                            ok = False
                            break
                    elif hit(c, off, o, ofo):
                        ok = False
                        break
                if ok:
                    break
                t += 1.0
            dist[c], dirs[c] = round(t, 1), (a, s)
    steps = []
    for r, free in enumerate(rounds):
        g: dict = {}
        for (c, a, s, d0) in free:
            g.setdefault((a, s), []).append(c)
        for (a, s), comps in sorted(g.items()):
            for dd in sorted({dist[c] for c in comps}):
                steps.append({"round": r, "axis": "XYZ"[a], "axis_index_design": a, "sign": s, "distance_mm": dd, "components": [c for c in comps if dist[c] == dd]})
    # re-validation: each step's sweep against the CURRENT state, then final pairwise
    st = {n: (0.0, 0.0, 0.0) for n in order}
    viol = []
    for i, stp in enumerate(steps):
        a, s, dd = stp["axis_index_design"], stp["sign"], stp["distance_mm"]
        for c in stp["components"]:
            t = 0.0
            while t < dd:
                t = min(dd, t + step)
                off = vec(a, s, t)
                for o in order:
                    if o == c or o in stp["components"]:
                        continue
                    if overlap(box(c, off), box(o, st[o])) and hit(c, off, o, st[o]):
                        viol.append({"step": i, "part": c, "hits": o, "at_mm": t})
        for c in stp["components"]:
            st[c] = vec(a, s, dd)
    end_pairs = [(p, q) for p, q in itertools.combinations(order, 2) if overlap(box(p, st[p]), box(q, st[q])) and hit(p, st[p], q, st[q])]
    return {"clearance_mm": clear, "sweep_step_mm": step, "base_stationary": base, "preferred_axis_from_mates": {k: (None if v is None else "XYZ"[v]) for k, v in pref.items()},
            "rounds": [[{"part": c, "axis": "XYZ"[a], "sign": s, "free_exit_mm": round(d0, 2), "why": round_why[i][c]} for (c, a, s, d0) in fr] for i, fr in enumerate(rounds)],
            "depends_on": depends, "steps": steps, "final_offsets_design_mm": {k: list(v) for k, v in st.items()}, "components_exploded": sorted(dist),
            "all_components_covered": sorted(dist) == sorted(o for o in order if o != base), "swept_path_collisions": viol, "endpoint_intersections": [list(p) for p in end_pairs],
            "design_to_world": M_DW.tolist()}


def _V(x, y, z):
    import cadquery as cq
    return cq.Vector(x, y, z)


def world_dir(axis_design: int, sign: int):
    """(SolidWorks world axis index, reverse flag, world vector) of a design-frame direction."""
    v = np.zeros(3)
    v[axis_design] = sign
    w = M_DW @ v
    i = int(np.argmax(np.abs(w)))
    return i, bool(w[i] < 0), w


def exploded_transforms(plan: dict, steps: list[dict]) -> dict:
    """Expected exploded design-frame 4x4 per occurrence from the plan (design offsets applied to the planned poses)."""
    off = {o: np.zeros(3) for o in plan["order"]}
    for st in steps:
        v = np.zeros(3)
        v[st["axis_index_design"]] = st["sign"] * st["distance_mm"]
        for c in st["components"]:
            off[c] = off[c] + v
    out = {}
    for o in plan["order"]:
        T = np.array(plan["poses_design"][o], float)
        T[:3, 3] += off[o]
        out[o] = T.tolist()
    return out


# ------------------------------------------------------------------------------------------------------------------------------ native explode
class Exploder:
    def __init__(self, n: Native, ui: Optional[Ui] = None):
        self.n, self.ui = n, ui or n.ui
        self.log: dict = {"view": VIEW, "steps": []}

    # ---- ConfigurationManager UI helpers (pixel positions are relative to the SolidWorks window of the default layout; every use is confirmed by read-back)
    def _dark_pixels(self, box):
        from PIL import ImageGrab
        ox, oy = self.ui.origin()
        im = np.array(ImageGrab.grab(bbox=(ox + box[0], oy + box[1], ox + box[2], oy + box[3]), all_screens=True).convert("L"))
        return int((im < 140).sum())

    def expand_view_node(self) -> bool:
        for x in (101, 134, 69, 166):
            self.ui.click(x, 197)
            time.sleep(0.8)
            if self._dark_pixels((60, 909, 250, 926)) > 60:
                break
        for x in (33, 65):
            if self._dark_pixels((90, 312, 260, 328)) > 25:
                return True
            self.ui.click(x, 296)
            time.sleep(0.6)
        return self._dark_pixels((90, 312, 260, 328)) > 25

    def rename_view(self, default_name: str, cfgname: str) -> bool:
        import win32gui
        n = self.n
        n.mdoc.ClearSelection2(True)
        self.log["tree_row_visible"] = self.expand_view_node()

        def edits():
            r = []

            def cb(h, _):
                if win32gui.IsWindowVisible(h) and win32gui.GetClassName(h) == "Edit":
                    r.append(h)
            win32gui.EnumChildWindows(self.ui.hwnd(), cb, None)
            return r
        self.log["rename_attempts"] = []
        for _ in range(3):
            if VIEW in (n.asm.GetExplodedViewNames2(cfgname) or ()):
                break
            n0 = len(edits())
            self.ui.click(170, 320, right=True)
            time.sleep(0.8)
            self.ui.click(230, 539)                      # 'Rename tree item' in the context menu (320 + 219)
            time.sleep(0.8)
            n1 = len(edits())
            self.log["rename_attempts"].append({"edit_boxes_before": n0, "edit_boxes_after": n1})
            if n1 > 0:
                self.ui.paste_text(VIEW)
                self.ui.key(0x0D)
                time.sleep(1.0)
            else:
                self.ui.key(0x1B)
                time.sleep(0.5)
        names = list(n.asm.GetExplodedViewNames2(cfgname) or ())
        self.log["names_after_rename"] = names
        return VIEW in names

    @staticmethod
    def _viewport(img):
        a = np.array(img.convert("L"))
        h, w = a.shape
        return a[int(0.2 * h):int(0.95 * h), int(0.3 * w):int(0.95 * w)]          # the graphics area (the animation also shows in the viewport, not only in Transform2)

    def animate(self) -> dict:
        n = self.n
        res = {}
        for label, nm in (("Animate collapse", "anim_collapse_menu"), ("Animate explode", "anim_explode_menu")):
            try:
                n.mdoc.ClearSelection2(True)
                self.expand_view_node()
                self.ui.click(170, 320, right=True)
                time.sleep(0.9)
                self.ui.shot(str(n.shots / f"{nm}.png"), full=True)
                before = bool(n.mdoc.IsExploded())
                p0 = {o: n.read_pose(c)[1] for o, c in n.comps.items()}
                img0 = self._viewport(self.ui.shot(str(n.shots / f"{nm}_before.png")))
                self.ui.click(230, 360)                  # [Animate collapse|Animate explode] sits 40 px under the row
                t0 = time.time()
                time.sleep(4.0)
                self.ui.shot(str(n.shots / f"{nm}_playing.png"), full=True)
                img1 = self._viewport(self.ui.shot(str(n.shots / f"{nm}_playing_window.png")))
                time.sleep(8.0)
                p1 = {o: n.read_pose(c)[1] for o, c in n.comps.items()}
                changed = float((np.abs(img1.astype(int) - img0.astype(int)) > 30).mean()) if img0.shape == img1.shape else 0.0
                moved = max(float(np.linalg.norm(p1[o] - p0[o])) for o in p0)           # the components really travelled (IsExploded is unreliable while the controller is open)
                res[label] = {"exploded_before": before, "exploded_after": bool(n.mdoc.IsExploded()), "seconds_observed": round(time.time() - t0, 1),
                              "max_component_travel_mm": moved, "viewport_changed_fraction": changed,
                              "state_changed": bool(moved > 1.0 or before != bool(n.mdoc.IsExploded()) or changed > 0.01)}
                self.ui.click(375, 20)                   # close the Animation Controller
                time.sleep(0.8)
            except Exception as e:      # noqa: BLE001
                res[label] = {"error": f"{type(e).__name__}: {e}", "state_changed": False}
        return res

    def build(self, plan: dict, eplan: dict, comps: dict, cfgname: str) -> dict:
        """Create the native exploded view with one native step per planned step. Returns the exploded world positions (mm) by occ."""
        n = self.n
        typed, asm, mdoc = n.typed, n.asm, n.mdoc
        cfg = typed(mdoc.GetConfigurationByName(cfgname), "IConfiguration")
        before = {o: n.read_pose(c) for o, c in comps.items()}
        assert not mdoc.IsExploded()
        self.log["create_ok"] = bool(asm.CreateExplodedView())
        default_name = list(asm.GetExplodedViewNames2(cfgname))[-1]
        pre = [str(typed(cfg.GetExplodeStep(k), "IExplodeStep").Name) for k in range(cfg.GetNumberOfExplodeSteps())]
        # CreateExplodedView adds a default automatic step ('Chain1') that moves EVERY component, base included: delete it so only the planned steps remain
        for nm in pre:
            cfg.DeleteExplodeStep(nm)
        self.log["default_steps_removed"] = pre
        mdoc.GraphicsRedraw2()
        time.sleep(0.5)
        now = {o: n.read_pose(c)[1] for o, c in comps.items()}
        if max(float(np.linalg.norm(now[o] - before[o][1])) for o in comps) >= TOL_MM or cfg.GetNumberOfExplodeSteps() != 0:
            raise RuntimeError("components not at collapsed positions after removing the default step")
        sm = mdoc.SelectionManager
        expected = {o: before[o][1].copy() for o in comps}
        for i, st in enumerate(eplan["steps"]):
            n.check_cancel()
            a, s, d = st["axis_index_design"], st["sign"], st["distance_mm"]
            di, rev, w = world_dir(a, s)
            mdoc.ClearSelection2(True)
            for k, o in enumerate(st["components"]):
                sd = sm.CreateSelectData
                sd.Mark = 1
                if not comps[o].Select4(k > 0, sd, False):
                    raise RuntimeError(f"could not select {o} for explode step {i}")
            auto = len(st["components"]) > 1
            r = cfg.AddExplodeStep2(d / 1000.0, di, rev, 0.0, 0, False, False, auto, 0)
            err = r[1] if isinstance(r, tuple) else None
            row = {"index": i, "round": st["round"], "design_axis": "XYZ"[a], "design_sign": s, "world_axis_index": di, "reverse": rev, "distance_mm": d,
                   "components": st["components"], "auto_space_flag": auto, "api_error": err, "created": err in (0, None)}
            for o in st["components"]:
                expected[o] = expected[o] + w * d
            mdoc.GraphicsRedraw2()
            mdoc.ViewZoomtofit2()
            time.sleep(1.2)
            cur = {o: n.read_pose(comps[o]) for o in comps}
            row["max_position_error_mm"] = max(float(np.linalg.norm(cur[o][1] - expected[o])) for o in comps)
            if auto and row["max_position_error_mm"] > TOL_MM:
                # Auto-space re-spaced this group away from the swept-path-checked plan (members share one stacking level): this group is not
                # eligible. Remove the step natively and redo it as a plain step at the planned distance; the rejection is logged.
                bad = typed(cfg.GetExplodeStep(cfg.GetNumberOfExplodeSteps() - 1), "IExplodeStep")
                row["auto_space_rejected"] = {"error_mm": row["max_position_error_mm"], "removed_step": str(bad.Name)}
                cfg.DeleteExplodeStep(str(bad.Name))
                mdoc.GraphicsRedraw2()
                time.sleep(0.5)
                mdoc.ClearSelection2(True)
                for k, o in enumerate(st["components"]):
                    sd = sm.CreateSelectData
                    sd.Mark = 1
                    if not comps[o].Select4(k > 0, sd, False):
                        raise RuntimeError(f"could not reselect {o} for explode step {i}")
                auto = False
                r = cfg.AddExplodeStep2(d / 1000.0, di, rev, 0.0, 0, False, False, False, 0)
                err = r[1] if isinstance(r, tuple) else None
                row.update(auto_space_flag=False, api_error=err, created=err in (0, None))
                mdoc.GraphicsRedraw2()
                time.sleep(1.2)
                cur = {o: n.read_pose(comps[o]) for o in comps}
                row["max_position_error_mm"] = max(float(np.linalg.norm(cur[o][1] - expected[o])) for o in comps)
            row["rotation_changed"] = any(pose_error(cur[o][0], cur[o][1], before[o][0], cur[o][1])[1] > TOL_DEG for o in comps)
            row["readback_ok"] = bool(row["created"] and row["max_position_error_mm"] <= TOL_MM and not row["rotation_changed"])
            es = typed(cfg.GetExplodeStep(cfg.GetNumberOfExplodeSteps() - 1), "IExplodeStep")
            row["step_name"], row["step_components"] = str(es.Name), int(es.GetNumOfComponents())
            self.log["steps"].append(row)
            n.say("running", f"explode step {i}: {st['components']} {'XYZ'[a]}{'+' if s > 0 else '-'}{d} mm -> err {err}, max position error {row['max_position_error_mm']:.4f} mm", 0.3 + 0.3 * (i + 1) / len(eplan["steps"]), stage="explode")
            if i % 3 == 2:
                n.view_iso()
        self.log["step_count"] = int(cfg.GetNumberOfExplodeSteps())
        exploded = {o: n.read_pose(comps[o]) for o in comps}
        self.log["renamed_ok"] = self.rename_view(default_name, cfgname)
        name = VIEW if self.log["renamed_ok"] else default_name
        self.log["view_name_in_file"] = name
        asm.ShowExploded2(True, name)
        mdoc.ClearSelection2(True)
        sk = typed(mdoc.SketchManager, "ISketchManager")
        lines = 0
        self.log["explode_sketch_opened"] = bool(sk.InsertExplodeLineSketch())
        if self.log["explode_sketch_opened"]:
            for o in comps:
                p0, p1 = before[o][1] / 1000.0, exploded[o][1] / 1000.0
                if np.linalg.norm(p1 - p0) > 1e-6 and sk.CreateLine(*p0, *p1) is not None:
                    lines += 1
            sk.InsertSketch(True)
        self.log["explode_lines"] = lines
        typed(mdoc.ActiveView, "IModelView").DisplayMode = 5
        n.view_iso(0.5)
        mdoc.GraphicsRedraw2()
        self.expand_view_node()
        mdoc.ClearSelection2(True)
        self.log["screens"] = {"exploded_isometric": n.shot("exploded_isometric")}
        try:
            self.ui.shot(str(n.shots / "exploded_tree.png"))
            self.log["screens"]["exploded_tree"] = "Screenshots/exploded_tree.png"
        except Exception:      # noqa: BLE001
            pass
        time.sleep(5.0)
        return {"before": before, "exploded": exploded, "view_name": name}


def run_explode(out_dir, ev: EventLog, cancel: Callable[[], bool] = lambda: False, plan_dir=None, **kw) -> dict:
    """Build + verify ``Automatic_Service_Exploded`` on the saved assembly of ``out_dir`` (written by ``sw_worker.run_native``).
    Writes QA/{explode_plan.json, explode_steps.json, explode_step_log.json, explode_verification.json, exploded_transforms.json}."""
    out = Path(out_dir)
    n = Native(out, plan_dir or out, ev, cancel, **kw)
    qa = out / "QA"
    ver: dict = {"view": VIEW, "blockers": []}
    gates: dict = {}
    t0 = time.time()
    xl = Exploder(n)
    try:
        cmap = read_json(qa / "component_map.json", None)
        if not cmap:
            raise RuntimeError("QA/component_map.json missing: run sw_worker.run_native first")
        n.comp_name = dict(cmap["components"])
        asm_path = out / cmap.get("assembly", ASM_REL)
        n.say("running", "Planning the explode from geometry (swept-path checked)", 0.05, stage="explode")
        files = (read_json(n.plan_dir / "QA" / "inputs_manifest.json", {}) or {}).get("files", {})
        shapes = load_posed_shapes(n.plan, files, n.occs)
        pref, depends = mate_axes(n.plan, n.faces_by_id)
        eplan = plan_explode(shapes, n.order, n.base, pref, depends, progress=lambda m: n.say("running", m, None, stage="explode"))
        write_json_atomic(qa / "explode_plan.json", eplan)
        write_json_atomic(qa / "explode_steps.json", {"view": VIEW, "steps": eplan["steps"], "expected_exploded_design_transforms_mm": exploded_transforms(n.plan, eplan["steps"])})
        gates["plan_covers_every_component"] = bool(eplan["all_components_covered"])
        gates["plan_no_swept_path_collision"] = not eplan["swept_path_collisions"]
        gates["plan_no_endpoint_intersection"] = not eplan["endpoint_intersections"]
        # ---- open the saved assembly (reuse an already open copy)
        n.connect_sw()
        title = asm_path.name
        doc = None
        try:
            doc = n.sw.GetOpenDocumentByName(str(asm_path))
        except Exception:      # noqa: BLE001
            doc = None
        if doc is None:
            r = n.sw.OpenDoc6(str(asm_path), 2, 0, "", 0, 0)
            doc = r[0] if isinstance(r, tuple) else r
        if doc is None:
            raise RuntimeError("assembly would not open")
        n.sw.ActivateDoc2(title, False, 0)
        n._bind(n.sw.ActiveDoc)
        n.rebind_components()
        comps = {o: n.comps[o] for o in n.order if o in n.comps}
        n.view_iso(1.0)
        n.say("running", "Baseline: collapsed assembly status (shown 5 s)", 0.1, stage="explode")
        base = n.check("explode_baseline")
        pre = {o: n.read_pose(c) for o, c in comps.items()}
        time.sleep(5.0)
        ver["baseline"] = {k: base[k] for k in ("pass", "mate_count", "not_fully_constrained", "fixed_components")}
        cfgname = str(n.typed(n.mdoc.ConfigurationManager, "IConfigurationManager").ActiveConfiguration.Name)
        res = xl.build(n.plan, eplan, comps, cfgname)
        gates["every_step_readback"] = bool(xl.log["steps"] and all(s["readback_ok"] for s in xl.log["steps"]) and len(xl.log["steps"]) == len(eplan["steps"]))
        gates["view_renamed"] = bool(xl.log["renamed_ok"])
        gates["explode_lines"] = xl.log["explode_lines"] > 0
        ex_design = {o: world_to_design(*res["exploded"][o]).tolist() for o in comps}
        write_json_atomic(qa / "exploded_transforms.json", {"units": "mm", "frame": "design (Z up), 4x4 row-major, column vectors", "view": VIEW, "source": "read back from SolidWorks while exploded",
                                                            "occurrences": ex_design, "base_stationary": n.base,
                                                            "design_to_world": M_DW.tolist()})
        xl.log["animation"] = xl.animate()
        gates["animation_native"] = bool(all(v.get("state_changed") for v in xl.log["animation"].values()))
        # ---- collapse + restoration
        n.asm.ShowExploded2(False, res["view_name"])
        n.view_iso(1.0)
        post = {o: n.read_pose(c) for o, c in comps.items()}
        dpos = max(pose_error(post[o][0], post[o][1], pre[o][0], pre[o][1])[0] for o in comps)
        drot = max(pose_error(post[o][0], post[o][1], pre[o][0], pre[o][1])[1] for o in comps)
        xl.log["collapse_check"] = {"max_position_diff_mm": dpos, "max_rotation_diff_deg": drot, "exploded_flag": bool(n.mdoc.IsExploded())}
        gates["collapsed_transforms_restored"] = bool(dpos <= TOL_MM and drot <= TOL_DEG and not n.mdoc.IsExploded())
        n.shot("collapsed_final")
        n.save()
        # ---- persistence after reopen
        n.reopen(asm_path)
        names = list(n.asm.GetExplodedViewNames2(cfgname) or ())
        cfg2 = n.typed(n.mdoc.GetConfigurationByName(cfgname), "IConfiguration")
        steps_after = int(cfg2.GetNumberOfExplodeSteps())
        chk = n.check("explode_after_reopen")
        n.asm.ShowExploded2(True, res["view_name"])
        time.sleep(2.0)
        explodes = bool(n.mdoc.IsExploded())
        ex2 = {o: world_to_design(*n.read_pose(c)).tolist() for o, c in n.comps.items() if o in comps}
        exp_plan = exploded_transforms(n.plan, eplan["steps"])
        e_err = max(float(np.linalg.norm(np.array(ex2[o])[:3, 3] - np.array(exp_plan[o])[:3, 3])) for o in ex2)
        n.asm.ShowExploded2(False, res["view_name"])
        n.view_iso(1.0)
        collapsed_again = not bool(n.mdoc.IsExploded())
        if explodes:   # the reopened exploded state is the authoritative export
            write_json_atomic(qa / "exploded_transforms.json", {"units": "mm", "frame": "design (Z up), 4x4 row-major, column vectors", "view": VIEW,
                                                                "source": "read back from the REOPENED saved assembly with the native view exploded", "occurrences": ex2,
                                                                "base_stationary": n.base, "design_to_world": M_DW.tolist(), "max_error_vs_plan_mm": e_err})
        ver["reopen"] = {"exploded_view_names": names, "persists": res["view_name"] in names, "steps_after_reopen": steps_after, "explodes_after_reopen": explodes,
                         "collapses_again": collapsed_again, "max_exploded_position_error_vs_plan_mm": e_err,
                         "collapsed_definition": {k: chk[k] for k in ("pass", "mate_count", "not_fully_constrained", "fixed_components")}}
        gates["persists_after_reopen"] = bool(res["view_name"] in names and steps_after == len(eplan["steps"]) and explodes and collapsed_again)
        gates["exploded_matches_plan_after_reopen"] = bool(e_err <= TOL_MM)
        gates["collapsed_fully_defined_after_reopen"] = bool(chk["pass"])
        n.final_view(hold=5.0)
        n.shot("collapsed_final")
        n.save()
        gates["screenshots"] = all((out / "Screenshots" / f).is_file() for f in ("exploded_isometric.png", "collapsed_final.png"))
    except Exception as e:      # noqa: BLE001
        ver["blockers"].append(f"{type(e).__name__}: {e}")
        ver["traceback"] = traceback.format_exc()
        n.say("failed", f"explode stopped: {type(e).__name__}: {e}", stage="explode")
    finally:
        write_json_atomic(qa / "explode_step_log.json", xl.log)
        try:
            if n.app is not None:
                n.close_own_docs()
        except Exception:      # noqa: BLE001
            pass
    # animation is reported but is not a build gate: the UI path can be unavailable on another layout (reported precisely, never faked)
    required = {k: v for k, v in gates.items() if k != "animation_native"}
    ok = bool(required) and all(required.values()) and not ver["blockers"]
    ver.update(ok=ok, gates=gates, seconds=round(time.time() - t0, 1), steps=len(xl.log.get("steps", [])), animation=xl.log.get("animation"),
               auto_space_used=any(s.get("auto_space_flag") for s in xl.log.get("steps", [])), collapse_check=xl.log.get("collapse_check"),
               exploded_view={"name": VIEW, "steps": len(xl.log.get("steps", [])), "persisted": gates.get("persists_after_reopen")})
    write_json_atomic(qa / "explode_verification.json", ver)
    n.say("done" if ok else "failed", f"native exploded view {'verified' if ok else 'NOT verified'}: {sum(1 for g in gates.values() if g)}/{len(gates)} gates", 1.0, stage="explode")
    return ver
