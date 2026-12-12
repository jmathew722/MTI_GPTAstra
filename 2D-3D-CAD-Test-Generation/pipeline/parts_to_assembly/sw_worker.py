"""Native SolidWorks half of Parts -> Assembly: STEP -> SLDPRT, real mates one component at a time, read-back verification, save / reopen / Pack and Go.

Inputs are the files plan_stage wrote in ``<plan_dir>`` (``QA/inventory.json``, ``QA/bom_mapping.json``, ``QA/mate_plan.json``, ``QA/inputs_manifest.json``).
Everything proven here is proven by READ-BACK (solved component transforms, ``GetConstrainedStatus``, mate-feature error codes, interference manager),
never by an API return value (hard rules 1-2 and the Advanced_Vise_V2 scripts this generalises).

SolidWorks facts measured live (2025 SP5): ``IMathTransform.ArrayData[0:9]`` stores the rotation BY COLUMNS (write ``R.T.reshape(9)``; read
``a[:9].reshape(3,3).T``); ``pipeline.assembly.transforms`` is NOT used for this. ``swFullyConstrained`` == 3. Win32 / COM imports are lazy so the pure
helpers import and test on any OS.
"""
from __future__ import annotations

import csv
import math
import shutil
import time
import traceback
import zipfile
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np

from .contract import EventLog, read_json, sha256_file, write_json_atomic

TOL_MM, TOL_DEG = 0.01, 0.01
# design frame (Z up) -> SolidWorks world (Y up); a proper rotation, never a mirror
M_DW = np.array([[1.0, 0, 0], [0, 0, 1.0], [0, -1.0, 0]])
CONSTR = {1: "unknown", 2: "underconstrained", 3: "fully constrained", 4: "overconstrained", 5: "no solution", 6: "invalid", 7: "autosolve off"}
MATE_TYPE = {"coincident": 0, "concentric": 1}
ALIGN_ENUM = {"aligned": 0, "anti": 1, "closest": 2}      # swMateAlign_e
ASM_REL = "Assembly/Parts_to_Assembly.SLDASM"


class Cancelled(RuntimeError):
    pass


# ------------------------------------------------------------------------------------------------------------------------------ pure helpers (no COM)
def design_to_world(T_design) -> tuple[np.ndarray, np.ndarray]:
    """4x4 design-frame pose (mm) -> (R_world, t_world_mm) in the SolidWorks frame (rigid, det +1)."""
    T = np.asarray(T_design, float)
    return M_DW @ T[:3, :3], M_DW @ T[:3, 3]


def world_to_design(R_w, t_w) -> np.ndarray:
    T = np.eye(4)
    T[:3, :3] = M_DW.T @ np.asarray(R_w, float)
    T[:3, 3] = M_DW.T @ np.asarray(t_w, float)
    return T


def transform_array(R, t_mm) -> list[float]:
    """The 16 doubles of an ``IMathTransform`` (rotation by COLUMNS, translation in metres, scale 1)."""
    R = np.asarray(R, float)
    return [float(v) for v in R.T.reshape(9)] + [float(v) / 1000.0 for v in np.asarray(t_mm, float)] + [1.0, 0.0, 0.0, 0.0]


def pose_from_array(a) -> tuple[np.ndarray, np.ndarray]:
    a = [float(x) for x in a]
    return np.array(a[:9]).reshape(3, 3).T, np.array(a[9:12]) * 1000.0


def pose_error(R1, t1, R2, t2) -> tuple[float, float]:
    """(position error mm, rotation error deg) between two poses."""
    dp = float(np.linalg.norm(np.asarray(t1, float) - np.asarray(t2, float)))
    c = (float(np.trace(np.asarray(R1, float) @ np.asarray(R2, float).T)) - 1.0) / 2.0
    return dp, math.degrees(math.acos(max(-1.0, min(1.0, c))))


def _unit(v):
    v = np.asarray(v, float)
    n = float(np.linalg.norm(v))
    return v / n if n > 0 else v


def face_world(face: dict, R, t) -> dict:
    """A part-frame face record (inventory format) in the world, for a component posed (R, t_mm)."""
    R = np.asarray(R, float)
    t = np.asarray(t, float)
    if face["kind"] == "cylinder":
        return {"kind": "cylinder", "o": R @ np.asarray(face["origin_mm"], float) + t, "d": _unit(R @ np.asarray(face["axis"], float))}
    return {"kind": "plane", "p": R @ np.asarray(face["point_mm"], float) + t, "n": _unit(R @ np.asarray(face["outward"], float))}


def check_mate_geometry(mate: dict, fa: dict, fb: dict) -> dict:
    """Does the solved geometry satisfy the planned mate? ``fa`` = world face of ``with`` (a_face), ``fb`` = world face of ``occ`` (b_face)."""
    if mate["type"] == "concentric":
        d = fa["d"]
        diff = fb["o"] - fa["o"]
        lat = float(np.linalg.norm(diff - np.dot(diff, d) * d))
        ang = math.degrees(math.acos(min(1.0, abs(float(np.dot(fb["d"], d))))))
        return {"axis_offset_mm": lat, "axis_angle_deg": ang, "ok": lat <= TOL_MM and ang <= TOL_DEG}
    off = float(np.dot(fa["n"], fb["p"] - fa["p"]))
    dot = float(np.dot(fa["n"], fb["n"]))
    rel = "anti" if dot < 0 else "aligned"
    want = mate.get("align")
    ok = abs(off) <= TOL_MM and abs(abs(dot) - 1.0) < 1e-6 and (want in (None, rel))
    return {"signed_offset_mm": off, "relation": rel, "expected_relation": want, "ok": ok}


def match_faces(inv_faces: list[dict], sw_faces: list[dict], tol_centre_mm: float = 1.5) -> dict:
    """Map inventory face ids ('P001.F004', CadQuery order) to SolidWorks body faces GEOMETRICALLY (kind, area, bounding-box centre, plane outward normal,
    cylinder radius + axis + bore). Never by face index. Returns {"map": {face_id: sw_index}, "unmatched": [...], "ambiguous": [...], "max_centre_mm": x}.
    ``sw_faces`` are records from ``face_records`` (same fields as the inventory, plus ``index``)."""
    from scipy.optimize import linear_sum_assignment

    def centre(r):
        b = r["box_mm"]
        return np.array([(b[0] + b[3]) / 2, (b[1] + b[4]) / 2, (b[2] + b[5]) / 2])

    BIG = 1e6
    res = {"map": {}, "unmatched": [], "ambiguous": [], "max_centre_mm": 0.0}
    for kind in ("plane", "cylinder"):
        inv = [f for f in inv_faces if f["kind"] == kind]
        sw = [f for f in sw_faces if f["kind"] == kind]
        if not inv:
            continue
        C = np.full((len(inv), max(len(sw), 1)), BIG)
        for i, f in enumerate(inv):
            for j, g in enumerate(sw):
                if abs(f["area_mm2"] - g["area_mm2"]) > 1e-3 * max(f["area_mm2"], 1e-9) + 1e-6:
                    continue
                if kind == "plane":
                    if float(np.dot(_unit(f["outward"]), _unit(g["outward"]))) < 0.9999:
                        continue
                else:
                    if abs(f["radius_mm"] - g["radius_mm"]) > 1e-4 or bool(f["bore"]) != bool(g["bore"]):
                        continue
                    if abs(float(np.dot(_unit(f["axis"]), _unit(g["axis"])))) < 0.9999:
                        continue
                C[i, j] = float(np.linalg.norm(centre(f) - centre(g)))
        if not sw:
            res["unmatched"] += [f["id"] for f in inv]
            continue
        ri, cj = linear_sum_assignment(C)
        got = set()
        for i, j in zip(ri, cj):
            if C[i, j] >= BIG:
                continue
            fid = inv[i]["id"]
            got.add(fid)
            res["map"][fid] = int(sw[j]["index"])
            res["max_centre_mm"] = max(res["max_centre_mm"], float(C[i, j]))
            if C[i, j] > tol_centre_mm:
                res.setdefault("loose", []).append(fid)       # matched on kind/area/orientation; the bbox centre is looser than expected
            near = sorted(C[i])[:2]
            if len(near) > 1 and near[1] < BIG and near[1] - near[0] < 1e-6:
                res["ambiguous"].append(fid)
        res["unmatched"] += [f["id"] for f in inv if f["id"] not in got]
    return res


def face_records(body, typed) -> list[dict]:
    """Inventory-format records for the faces of a SolidWorks body (mm, part frame)."""
    out = []
    for i, f in enumerate(body.GetFaces() or ()):
        tf = typed(f, "IFace2")
        s = typed(tf.GetSurface(), "ISurface")
        sense = bool(tf.FaceInSurfaceSense())
        rec = {"index": i, "area_mm2": float(tf.GetArea()) * 1e6, "box_mm": [float(v) * 1000.0 for v in tf.GetBox()]}
        if s.IsCylinder():
            p = [float(x) for x in s.CylinderParams]
            rec.update(kind="cylinder", origin_mm=[v * 1000 for v in p[0:3]], axis=p[3:6], radius_mm=p[6] * 1000.0, bore=sense)
        elif s.IsPlane():
            p = [float(x) for x in s.PlaneParams]
            n = np.array(p[0:3])
            rec.update(kind="plane", normal=p[0:3], point_mm=[v * 1000 for v in p[3:6]], outward=(-n if sense else n).tolist())
        else:
            rec.update(kind="other")
        out.append(rec)
    return out


def separated_offset_design(T_design, centre_design, span_mm: float) -> np.ndarray:
    """A visibly separated start offset (design frame, mm): away from the assembly centre in the horizontal plane and above, scaled to the assembly size."""
    c = np.asarray(T_design, float)[:3, 3]
    v = c - np.asarray(centre_design, float)
    v[2] = 0.0
    h = _unit(v) if np.linalg.norm(v) > 1e-6 else np.array([0.0, -1.0, 0.0])
    s = max(30.0, 0.35 * float(span_mm))
    return h * s + np.array([0.0, 0.0, 0.6 * s])


def expected_mate_count(plan: dict) -> int:
    return len(plan.get("mates") or [])


def assemble_gates(v: dict) -> dict:
    """Honest pass/fail per gate from the measured evidence dict ``v`` (see ``Native.run``)."""
    def chk(label):
        c = v.get(label) or {}
        return bool(c.get("pass"))
    g = {
        "parts_imported": bool(v.get("parts_import") and all(p.get("ok") for p in v["parts_import"].values())),
        "mates_applied_and_verified": False,      # set by Native.finish from the mate log
        "pose_matches_plan": bool(v.get("max_pose_error") is not None and v["max_pose_error"]["position_mm"] <= TOL_MM and v["max_pose_error"]["rotation_deg"] <= TOL_DEG),
        "full_definition_after_build": chk("after_build"),
        "full_definition_after_reopen": chk("after_reopen"),
        "only_base_fixed": bool((v.get("after_reopen") or {}).get("fixed_components") == [v.get("base_component")]),
        "no_interference": bool(v.get("interference_ok")),
        "saved": bool(v.get("saved")),
        "pack_and_go": bool((v.get("pack_and_go") or {}).get("pass")),
        "recording": (None if (not v.get("recording_requested") or v.get("recording_pending")) else bool((v.get("recording") or {}).get("verified"))),
    }
    return g


# ------------------------------------------------------------------------------------------------------------------------------ UI helpers (Windows)
class Ui:
    """Mouse / clipboard automation of the SolidWorks window; best effort, always wrapped by callers. Imports win32 lazily."""

    def __init__(self, hwnd_finder: Optional[Callable[[], Any]] = None):
        self._finder = hwnd_finder

    def hwnd(self):
        if self._finder:
            return self._finder()
        import win32gui
        hw = []
        win32gui.EnumWindows(lambda h, _: hw.append(h) if win32gui.IsWindowVisible(h) and "SOLIDWORKS" in win32gui.GetWindowText(h).upper() else None, None)
        return max(hw, key=lambda x: (lambda r: (r[2] - r[0]) * (r[3] - r[1]))(win32gui.GetWindowRect(x))) if hw else None

    def origin(self):
        import win32gui
        l, t, _r, _b = win32gui.GetWindowRect(self.hwnd())
        return l, t

    def click(self, x, y, right=False, double=False):
        import win32api, win32con
        ox, oy = self.origin()
        win32api.SetCursorPos((ox + x, oy + y))
        time.sleep(0.15)
        dn, up = (win32con.MOUSEEVENTF_RIGHTDOWN, win32con.MOUSEEVENTF_RIGHTUP) if right else (win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP)
        for _ in range(2 if double else 1):
            win32api.mouse_event(dn, 0, 0, 0, 0)
            time.sleep(0.05)
            win32api.mouse_event(up, 0, 0, 0, 0)
            time.sleep(0.08)
        time.sleep(0.5)

    def key(self, vk, n=1):
        import win32api, win32con
        for _ in range(n):
            win32api.keybd_event(vk, 0, 0, 0)
            time.sleep(0.03)
            win32api.keybd_event(vk, 0, win32con.KEYEVENTF_KEYUP, 0)
            time.sleep(0.05)

    def paste_text(self, s: str):
        import win32api, win32clipboard, win32con
        win32clipboard.OpenClipboard()
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(s, win32clipboard.CF_UNICODETEXT)
        win32clipboard.CloseClipboard()
        win32api.keybd_event(0x11, 0, 0, 0)
        self.key(0x56)
        win32api.keybd_event(0x11, 0, win32con.KEYEVENTF_KEYUP, 0)
        time.sleep(0.2)

    def shot(self, path: str, full: bool = False):
        import win32gui
        from PIL import ImageGrab
        l, t, r, b = win32gui.GetWindowRect(self.hwnd())
        img = ImageGrab.grab(bbox=(l - 300 if full else l, t, r + (300 if full else 0), b), all_screens=True)
        img.save(path)
        return img


# ------------------------------------------------------------------------------------------------------------------------------ native session
_REC: dict = {"rec": None}      # an OBS recorder kept alive across run_native -> run_explode (finish_recording stops it)


def sw_connect():
    import win32com.client as wc
    from pipeline.solidworks_builder import typed
    app = wc.GetActiveObject("SldWorks.Application")
    return app, typed(app, "ISldWorks"), typed


class Native:
    def __init__(self, out_dir: Path, plan_dir: Path, ev: EventLog, cancel: Callable[[], bool] = lambda: False, record: bool = False,
                 recordings_dir: Optional[Path] = None, connect: Callable = sw_connect, ui: Optional[Ui] = None):
        self.out, self.plan_dir = Path(out_dir), Path(plan_dir)
        self.qa, self.shots = self.out / "QA", self.out / "Screenshots"
        self.parts_dir, self.asm_path = self.out / "Native_Parts", self.out / ASM_REL
        self.ev, self.cancel, self.record = ev, cancel, record
        self.recordings_dir = Path(recordings_dir) if recordings_dir else self.out / "Recordings"
        self.connect, self.ui = connect, ui or Ui()
        pq = self.plan_dir / "QA"
        self.inv = read_json(pq / "inventory.json", {})["parts"]
        self.bom = read_json(pq / "bom_mapping.json", {})
        self.plan = read_json(pq / "mate_plan.json", {})
        self.manifest = read_json(pq / "inputs_manifest.json", {})
        self.order: list[str] = list(self.plan["order"])
        self.base: str = self.plan.get("base") or self.order[0]
        if self.order[0] != self.base:
            self.order = [self.base] + [o for o in self.order if o != self.base]
        self.occs: dict = self.plan.get("occurrences") or self.bom.get("occurrences", {})
        self.mates_by_occ: dict[str, list] = {}
        for m in self.plan.get("mates", []):
            self.mates_by_occ.setdefault(m["occ"], []).append(m)
        self.faces_by_id = {f["id"]: f for p in self.inv.values() for f in p["faces"]}
        self.comps: dict[str, Any] = {}               # occ -> IComponent2
        self.comp_name: dict[str, str] = {}
        self._facecache: dict[str, dict] = {}
        self.mate_log: list[dict] = []
        self.steps: list[dict] = []
        self.blockers: list[str] = []
        self.opened_titles: list[str] = []
        self.rec = None
        self.rec_start: dict = {}
        self.sw = self.app = self.typed = None
        self.asm = self.mdoc = self.ext = self.mu = None

    # ---------------------------------------------------------------- utilities
    def say(self, status: str, msg: str, p: Optional[float] = None, stage: str = "native"):
        self.ev.emit(stage, status, msg, p)

    def check_cancel(self):
        if self.cancel():
            raise Cancelled("cancelled")

    def _rel(self, p: Path) -> str:
        try:
            return str(Path(p).resolve().relative_to(self.out.resolve())).replace("\\", "/")
        except Exception:      # noqa: BLE001
            return str(p)

    def shot(self, name: str) -> str:
        self.shots.mkdir(parents=True, exist_ok=True)
        p = self.shots / f"{name}.png"
        try:
            self.ext.SaveAs3(str(p), 0, 1, None, None, 0, 0)
        except Exception as e:      # noqa: BLE001
            self.say("running", f"screenshot {name} failed: {type(e).__name__}")
        return self._rel(p) if p.is_file() else ""

    def view_iso(self, hold: float = 0.0):
        self.mdoc.ShowNamedView2("*Isometric", 7)
        self.mdoc.ViewZoomtofit2()
        self.mdoc.GraphicsRedraw2()
        if hold:
            time.sleep(hold)

    def tf(self, R, t_mm):
        from pipeline.solidworks_builder import com_doubles
        return self.mu.CreateTransform(com_doubles(*transform_array(R, t_mm)))

    def read_pose(self, tc) -> tuple[np.ndarray, np.ndarray]:
        return pose_from_array(list(self.typed(tc.Transform2, "IMathTransform").ArrayData))

    def planned_pose_world(self, occ: str):
        return design_to_world(self.plan["poses_design"][occ])

    # ---------------------------------------------------------------- 1. import
    def connect_sw(self):
        self.app, self.sw, self.typed = self.connect()
        self.mu = self.typed(self.sw.GetMathUtility(), "IMathUtility")
        try:
            import pythoncom
            pythoncom.CoInitialize()
        except Exception:      # noqa: BLE001
            pass

    def configure_import(self) -> dict:
        """Make STEP import deterministic: turn the user preference 3D Interconnect OFF for this build (read back), so imports are plain parts that save
        immediately. A fresh SolidWorks session defaults it ON and the linked import hung at SaveAs3 (and crashed SolidWorks in mfc140u.dll) on the first
        runs after a restart. The constant is looked up BY NAME in the installed type library (swMultiCAD_Enable3DInterconnect), never hard-coded; the
        user's previous value is restored in ``restore_import``."""
        info: dict = {"toggle": "swMultiCAD_Enable3DInterconnect"}
        self._ic = None
        try:
            from win32com.client import constants, gencache
            from pipeline import solidworks_builder as B
            B._ensure_constants_typelib(gencache)
            tog = int(getattr(constants, info["toggle"]))
            before = bool(self.sw.GetUserPreferenceToggle(tog))
            self.sw.SetUserPreferenceToggle(tog, False)
            after = bool(self.sw.GetUserPreferenceToggle(tog))
            self._ic = (tog, before)
            info.update(value=tog, before=before, after=after, ok=after is False)
        except Exception as e:      # noqa: BLE001 - reported, never silent; the import proceeds with whatever the session has
            info.update(ok=False, error=f"{type(e).__name__}: {e}")
        self.say("running", "STEP import setting: 3D Interconnect " + ("off (read back)" if info.get("ok") else "could not be set: " + str(info.get("error", "not off"))), None)
        return info

    def restore_import(self) -> Optional[bool]:
        """Put the user's 3D Interconnect preference back; True when read back equal to the original, None when nothing was changed."""
        ic = getattr(self, "_ic", None)
        if not ic or self.sw is None:
            return None
        try:
            self.sw.SetUserPreferenceToggle(ic[0], bool(ic[1]))
            return bool(self.sw.GetUserPreferenceToggle(ic[0])) == bool(ic[1])
        except Exception:      # noqa: BLE001
            return False

    def import_parts(self) -> dict:
        self.parts_dir.mkdir(parents=True, exist_ok=True)
        files = self.manifest.get("files") or {}
        res: dict = {}
        n = len(self.inv)
        for k, (pid, p) in enumerate(self.inv.items()):
            self.check_cancel()
            step = Path(files.get(pid) or p.get("file") or "")
            if not step.is_absolute() and files.get(pid) is None:
                step = Path(self.manifest.get("parts_dir", "")) / step
            sldprt = self.parts_dir / f"{pid}.SLDPRT"
            rec: dict = {"step": str(step), "sldprt": self._rel(sldprt), "expected_volume_mm3": p["volume_mm3"]}
            try:
                sldprt.unlink(missing_ok=True)
                self._close_by_name(pid)
                r = self.sw.LoadFile4(str(step), "", self.sw.GetImportFileData(str(step)), 0)
                doc = r[0] if isinstance(r, tuple) else r
                if doc is None:
                    raise RuntimeError("LoadFile4 returned nothing")
                d = self.typed(doc, "IModelDoc2")
                title = str(_val(d.GetTitle))
                d.SaveAs3(str(sldprt), 0, 1)
                self.sw.CloseDoc(str(_val(d.GetTitle)))
                r = self.sw.OpenDoc6(str(sldprt), 1, 1, "", 0, 0)
                doc = r[0] if isinstance(r, tuple) else r
                if doc is None:
                    raise RuntimeError("saved SLDPRT would not reopen")
                d = self.typed(doc, "IModelDoc2")
                self.opened_titles.append(str(_val(d.GetTitle)))
                bodies = self.typed(doc, "IPartDoc").GetBodies2(0, False) or ()
                mp = self.typed(self.typed(d.Extension, "IModelDocExtension").CreateMassProperty(), "IMassProperty")
                vol = float(mp.Volume) * 1e9
                rec.update(bodies=len(bodies), volume_mm3=vol, volume_rel_error=abs(vol - p["volume_mm3"]) / max(p["volume_mm3"], 1e-9), sha256=sha256_file(sldprt))
                body = self.typed(bodies[0], "IBody2")
                fm = match_faces(p["faces"], face_records(body, self.typed))
                rec["face_match"] = {"matched": len(fm["map"]), "faces": len(p["faces"]), "unmatched": fm["unmatched"], "ambiguous": fm["ambiguous"], "max_centre_mm": fm["max_centre_mm"]}
                rec["ok"] = len(bodies) == 1 and rec["volume_rel_error"] < 1e-3 and not [u for u in fm["unmatched"] if self.faces_by_id[u]["kind"] in ("plane", "cylinder")]
            except Exception as e:      # noqa: BLE001
                rec["ok"], rec["error"] = False, f"{type(e).__name__}: {e}"
            res[pid] = rec
            self.say("running", f"{pid}: bodies={rec.get('bodies')} volume={rec.get('volume_mm3', 0):.2f} mm3 ok={rec['ok']}", 0.05 + 0.1 * (k + 1) / n)
        return res

    def _close_by_name(self, name: str):
        for d0 in list(self.app.GetDocuments or ()):
            try:
                if str(_val(d0.GetTitle)).lower().startswith(name.lower()):
                    self.sw.CloseDoc(str(_val(d0.GetTitle)))
            except Exception:      # noqa: BLE001
                pass

    def close_own_docs(self):
        for d in list(self.app.GetDocuments or ()):
            try:
                t, pth = str(_val(d.GetTitle)), str(_val(d.GetPathName))
                if pth and str(self.out.resolve()).lower() in pth.lower():
                    self.sw.CloseDoc(t)
            except Exception:      # noqa: BLE001
                pass

    # ---------------------------------------------------------------- 2. new assembly + recording
    def new_assembly(self):
        try:
            import win32con, win32gui
            hw = self.ui.hwnd()
            if hw:
                win32gui.ShowWindow(hw, win32con.SW_MAXIMIZE)
        except Exception:      # noqa: BLE001
            pass
        self.app.Visible = True
        doc = self.app.NewDocument(self.app.GetUserPreferenceStringValue(9), 0, 0, 0)
        if doc is None:
            raise RuntimeError("NewDocument returned nothing for the assembly template")
        self._bind(doc)
        self.view_iso(1.0)

    def _bind(self, doc):
        self.asm, self.mdoc = self.typed(doc, "IAssemblyDoc"), self.typed(doc, "IModelDoc2")
        self.ext = self.typed(self.mdoc.Extension, "IModelDocExtension")

    def start_recording(self) -> bool:
        from pipeline import obs_recorder as obs
        obsd = self.recordings_dir / "_obs"
        obsd.mkdir(parents=True, exist_ok=True)
        orig = obs.remux_mp4

        def keep_mkv(src, dst):             # the recorder deletes the raw mkv after a good remux: keep it as the original
            try:
                shutil.copy2(src, obsd / "assembly.mkv")
            except Exception as e:      # noqa: BLE001
                self.say("running", f"could not keep the original mkv: {e}", stage="recording")
            return orig(src, dst)
        obs.remux_mp4 = keep_mkv
        self._obs_orig = orig
        self.rec = obs.ObsRecorder(obsd, part="Parts_to_Assembly", run_id=self.out.name, sw_app=self.app, total_features=len(self.order))
        ok = self.rec.start()
        man = self.rec.read_manifest()
        info = {"started": bool(ok), "status": man.get("status"), "code": man.get("code"), "reason": man.get("reason")}
        if ok:
            try:
                info["outputActive"] = bool(self.rec._c.request("GetRecordStatus").get("outputActive"))
            except Exception:      # noqa: BLE001
                info["outputActive"] = None
            _REC["rec"] = self
            self.say("running", f"OBS recording active={info['outputActive']} (SolidWorks window only)", stage="recording")
        else:
            self.say("running", "OBS did not start: " + str(man.get("reason")), stage="recording")
        self.rec_start = info
        time.sleep(1.5)
        return ok

    def stop_recording(self, outcome: str, error: str = "") -> dict:
        if self.rec is None:
            return {}
        man = self.rec.stop(outcome=outcome, error=error[:200])
        try:
            from pipeline import obs_recorder as obs
            obs.remux_mp4 = getattr(self, "_obs_orig", obs.remux_mp4)
        except Exception:      # noqa: BLE001
            pass
        obsd = self.recordings_dir / "_obs"
        out = {"status": man.get("status"), "code": man.get("code"), "reason": man.get("reason"), "probe": man.get("probe"), "started": self.rec_start}
        try:
            self.recordings_dir.mkdir(parents=True, exist_ok=True)
            mkv, mp4 = obsd / "assembly.mkv", obsd / (man.get("video") or "solidworks_recording.mp4")
            if mkv.is_file():
                shutil.copy2(mkv, self.recordings_dir / "assembly.mkv")
                out["mkv"] = self._rel(self.recordings_dir / "assembly.mkv")
            if mp4.is_file():
                shutil.copy2(mp4, self.recordings_dir / "assembly.mp4")
                out["mp4"] = self._rel(self.recordings_dir / "assembly.mp4")
                from pipeline import obs_recorder as obs
                out["ffprobe"] = obs.probe_video(self.recordings_dir / "assembly.mp4")      # independent read-back (OpenCV), not the recorder's word
        except Exception as e:      # noqa: BLE001
            out["copy_error"] = f"{type(e).__name__}: {e}"
        out["verified"] = bool(out.get("mp4") and (out.get("ffprobe") or {}).get("ok") and man.get("status") in ("ready", "partial"))
        _REC["rec"] = None
        self.rec = None
        return out

    # ---------------------------------------------------------------- face lookup on a component
    def faces_of(self, occ: str) -> dict:
        """face id -> IFace2 of this occurrence's component, matched geometrically against the inventory (cached; cleared after a failure)."""
        if occ not in self._facecache:
            pid = self.occs[occ]["part_id"]
            tc = self.comps[occ]
            body = self.typed(tc.GetBody(), "IBody2")
            fl = body.GetFaces() or ()
            recs = face_records(body, self.typed)
            inv_faces = self.inv[pid]["faces"]
            fm = match_faces(inv_faces, recs)
            if len(fm["map"]) < len([f for f in inv_faces if f["kind"] in ("plane", "cylinder")]) * 0.5 and recs:
                # component faces reported in the assembly frame: bring them back to the part frame with the inverse component pose and retry
                R, t = self.read_pose(tc)
                for r in recs:
                    if r["kind"] == "other":
                        continue
                    b = np.array(r["box_mm"], float)
                    lo, hi = R.T @ (b[:3] - t), R.T @ (b[3:] - t)
                    r["box_mm"] = list(np.minimum(lo, hi)) + list(np.maximum(lo, hi))
                    if r["kind"] == "plane":
                        r["outward"] = list(R.T @ np.array(r["outward"]))
                    else:
                        r["axis"] = list(R.T @ np.array(r["axis"]))
                fm = match_faces(inv_faces, recs)
            self._facecache[occ] = {fid: fl[idx] for fid, idx in fm["map"].items()}
        return self._facecache[occ]

    def find_face(self, occ: str, face_id: str):
        d = self.faces_of(occ)
        if face_id not in d:
            self._facecache.pop(occ, None)
            d = self.faces_of(occ)
        if face_id not in d:
            raise RuntimeError(f"{occ}: face {face_id} could not be matched geometrically on the component")
        return d[face_id]

    # ---------------------------------------------------------------- mates
    def status(self, tc) -> dict:
        st = 1
        try:
            st = int(tc.GetConstrainedStatus())
        except Exception:      # noqa: BLE001
            pass
        return {"constrained_status": st, "constrained_text": CONSTR.get(st, str(st)), "fixed": bool(tc.IsFixed())}

    def mate_readback(self, occ: str, m: dict) -> dict:
        fb = self.faces_by_id[m["b_face"]]
        fa = self.faces_by_id[m["a_face"]]
        Rb, tb = self.read_pose(self.comps[occ])
        Ra, ta = self.read_pose(self.comps[m["with"]])
        return check_mate_geometry(m, face_world(fa, Ra, ta), face_world(fb, Rb, tb))

    def add_mate(self, occ: str, m: dict, idx: int) -> bool:
        w = m["with"]
        if m["type"] == "concentric":
            aligns = ["closest", "aligned", "anti"]
        else:
            first = "anti" if m.get("align") == "anti" else "aligned"
            aligns = [first, "aligned" if first == "anti" else "anti"]
        for al in aligns:
            self.check_cancel()
            self.mdoc.ClearSelection2(True)
            ok1 = self.typed(self.find_face(occ, m["b_face"]), "IEntity").Select4(False, None)
            ok2 = self.typed(self.find_face(w, m["a_face"]), "IEntity").Select4(True, None)
            lock = bool(m.get("lock_rotation", False))
            out = self.asm.AddMate5(MATE_TYPE[m["type"]], ALIGN_ENUM[al], False, 0.0, 0.0, 0.0, 1.0, 1.0, 0.0, 0.0, 0.0, False, lock, 0)
            mate, err = (out if isinstance(out, tuple) else (out, None))
            self.mdoc.ClearSelection2(True)
            rec = {"occ": occ, "component": self.comp_name.get(occ), "with": w, "with_component": self.comp_name.get(w), "mate_index": idx, "type": m["type"],
                   "b_face": m["b_face"], "a_face": m["a_face"], "planned_align": m.get("align"), "align_tried": al, "lock_rotation": lock,
                   "intent": m.get("intent"), "selected": [bool(ok1), bool(ok2)], "api_error": err, "api_added": mate is not None and err in (None, 1),
                   "planned_dof_after": m.get("dof_after_independent_model")}
            if not rec["api_added"]:
                rec["note"] = f"AddMate5 error {err} (swAddMateError_e: 1 = no error)"
                self.mate_log.append(rec)
                continue
            self.mdoc.EditRebuild3()
            chk = self.mate_readback(occ, m)
            rec["readback"], rec["ok"] = chk, bool(chk["ok"])
            rec["status_after"] = self.status(self.comps[occ])
            self.mate_log.append(rec)
            if chk["ok"]:
                return True
            self.mdoc.EditUndo2(1)               # this alignment did not give the planned geometry: undo and try the other
            self.mdoc.EditRebuild3()
        return False

    # ---------------------------------------------------------------- build
    def open_parts(self):
        for pid in self.inv:
            r = self.sw.OpenDoc6(str(self.parts_dir / f"{pid}.SLDPRT"), 1, 1, "", 0, 0)
            doc = r[0] if isinstance(r, tuple) else r
            if doc is None:
                raise RuntimeError(f"{pid}.SLDPRT would not open")
            t = str(_val(self.typed(doc, "IModelDoc2").GetTitle))
            if t not in self.opened_titles:
                self.opened_titles.append(t)

    def insert_all(self):
        all_t = [np.array(self.plan["poses_design"][o], float)[:3, 3] for o in self.order]
        centre = np.mean(all_t, axis=0)
        span = float(np.max(np.ptp(np.array(all_t), axis=0))) if len(all_t) > 1 else 100.0
        n = len(self.order)
        for k, occ in enumerate(self.order):
            self.check_cancel()
            t0 = time.time()
            pid = self.occs[occ]["part_id"]
            Rw, tw = self.planned_pose_world(occ)
            self.say("running", f"{occ} ({self.occs[occ].get('name', pid)}): inserting component {k + 1} of {n}", 0.2 + 0.45 * k / n)
            obj = self.asm.AddComponent5(str(self.parts_dir / f"{pid}.SLDPRT"), 0, "", False, "", 0.0, 0.0, 0.0)
            if obj is None:
                raise RuntimeError(f"AddComponent5 refused {occ}")
            tc = self.typed(obj, "IComponent2")
            self.comps[occ] = tc
            self.comp_name[occ] = str(tc.Name2)
            if k == 0:
                tc.Transform2 = self.tf(Rw, tw)                   # the base: to its design pose in the SolidWorks frame (Z up -> Y up)
                self.mdoc.ClearSelection2(True)
                tc.Select4(False, None, False)
                if not tc.IsFixed():
                    self.asm.FixComponent()
                self.mdoc.ClearSelection2(True)
                self.mdoc.ViewZoomtofit2()
                time.sleep(1.5)
                st = self.status(tc)
                self.steps.append({"occ": occ, "component": self.comp_name[occ], "fixed": st["fixed"], "status": st, "screenshot": self.shot("step_00_" + _safe(occ))})
                self.say("running", f"{occ}: the only fixed component (IsFixed={st['fixed']})")
                continue
            if tc.IsFixed():
                self.mdoc.ClearSelection2(True)
                tc.Select4(False, None, False)
                self.asm.UnfixComponent()
                self.mdoc.ClearSelection2(True)
            off_w = M_DW @ separated_offset_design(self.plan["poses_design"][occ], centre, span)

            def at(f):          # f = 1 at the separated pose, 0 at the planned pose
                return self.tf(Rw, tw + off_w * f)
            tc.Transform2 = at(1.0)
            self.mdoc.EditRebuild3()
            self.mdoc.ViewZoomtofit2()
            time.sleep(1.2)
            for s in range(1, 6):
                tc.Transform2 = at(1.0 - 0.8 * s / 5)             # short approach preview, ending at 20 % of the offset
                self.mdoc.GraphicsRedraw2()
                time.sleep(0.12)
            self.mdoc.ViewZoomtofit2()
            time.sleep(0.6)
            ok_all = True
            for i, m in enumerate(self.mates_by_occ.get(occ, [])):
                good = self.add_mate(occ, m, i)
                self.say("running", f"{occ}: {m['type']} with {m['with']} ({m.get('intent')}) -> {'verified' if good else 'FAILED'}")
                ok_all &= good
                if not good:
                    break
            self.mdoc.EditRebuild3()
            self.mdoc.ViewZoomtofit2()                            # zoom to fit after every insertion
            if (k + 1) % 2 == 0:
                self.view_iso()                                   # isometric every two insertions
            time.sleep(1.2)
            Rr, tr = self.read_pose(tc)
            dp, da = pose_error(Rr, tr, Rw, tw)
            st = self.status(tc)
            self.steps.append({"occ": occ, "component": self.comp_name[occ], "mates_ok": ok_all, "pose_error_mm": dp, "pose_error_deg": da, "status": st,
                               "screenshot": self.shot(f"step_{k:02d}_{_safe(occ)}"), "seconds": round(time.time() - t0, 2)})
            self.say("running", f"{occ}: pose error {dp:.5f} mm / {da:.4f} deg; constrained status {st['constrained_status']} ({st['constrained_text']})")
            if not ok_all:
                raise RuntimeError(f"{occ}: a mate could not be applied with the planned geometry")
        self.mdoc.ClearSelection2(True)
        self.mdoc.EditRebuild3()

    # ---------------------------------------------------------------- verification
    def mate_features(self) -> list[dict]:
        out = []
        f = self.mdoc.FirstFeature()
        while f is not None:
            ft = self.typed(f, "IFeature")
            if str(ft.GetTypeName2()) == "MateGroup":
                s = ft.GetFirstSubFeature()
                while s is not None:
                    sf = self.typed(s, "IFeature")
                    ec = sf.GetErrorCode2()
                    out.append({"name": str(sf.Name), "type": str(sf.GetTypeName2()), "error_code": int(ec[0] if isinstance(ec, tuple) else ec), "suppressed": bool(sf.IsSuppressed())})
                    s = sf.GetNextSubFeature()
            f = ft.GetNextFeature()
        return out

    def component_rows(self) -> list[dict]:
        name_to_occ = {v: k for k, v in self.comp_name.items()}
        rows = []
        for c in self.asm.GetComponents(True) or ():
            tc = self.typed(c, "IComponent2")
            nm = str(tc.Name2)
            st = self.status(tc)
            rows.append({"component": nm, "occ": name_to_occ.get(nm), "fixed": st["fixed"], "suppressed": bool(tc.IsSuppressed()),
                         "constrained_status_enum": st["constrained_status"], "constrained_status": st["constrained_text"], "_tc": tc})
        return sorted(rows, key=lambda r: r["component"])

    def poses_now(self, rows) -> dict:
        return {r["occ"]: self.read_pose(r["_tc"]) for r in rows if r["occ"]}

    def check(self, label: str) -> dict:
        self.mdoc.ForceRebuild3(False)
        try:
            self.asm.ResolveAllLightweight()
        except Exception:      # noqa: BLE001
            pass
        mf = self.mate_features()
        rows = self.component_rows()
        bad = [m for m in mf if m["error_code"] != 0 or m["suppressed"]]
        nonbase = [r for r in rows if not r["fixed"]]
        base_comp = self.comp_name.get(self.base)
        poses = self.poses_now(rows)
        worst_p = worst_a = 0.0
        per = {}
        for occ, (R, t) in poses.items():
            Rw, tw = self.planned_pose_world(occ)
            dp, da = pose_error(R, t, Rw, tw)
            per[occ] = {"position_mm": dp, "rotation_deg": da}
            worst_p, worst_a = max(worst_p, dp), max(worst_a, da)
        res = {"label": label, "mate_count": len(mf), "expected_mates": expected_mate_count(self.plan), "mates_with_error_or_suppressed": bad,
               "component_count": len(rows), "expected_components": len(self.order), "fixed_components": [r["component"] for r in rows if r["fixed"]],
               "not_fully_constrained": [r["component"] for r in nonbase if r["constrained_status_enum"] != 3],
               "pose_error_vs_plan": {"max_position_mm": worst_p, "max_rotation_deg": worst_a, "per_occurrence": per},
               "mate_features": mf, "components": [{k: v for k, v in r.items() if k != "_tc"} for r in rows]}
        res["pass"] = bool(len(mf) == res["expected_mates"] and not bad and len(rows) == len(self.order) and res["fixed_components"] == [base_comp]
                           and not res["not_fully_constrained"] and worst_p <= TOL_MM and worst_a <= TOL_DEG)
        self.say("running", f"{label}: mates {len(mf)}/{res['expected_mates']}, bad {len(bad)}, fixed {res['fixed_components']}, not fully constrained "
                 f"{res['not_fully_constrained']}, pose error {worst_p:.5f} mm / {worst_a:.5f} deg -> {'PASS' if res['pass'] else 'FAIL'}", stage="verify")
        return res

    def interference(self, label: str) -> dict:
        self.mdoc.ClearSelection2(True)
        mgr = self.typed(self.asm.InterferenceDetectionManager, "IInterferenceDetectionMgr")
        mgr.TreatCoincidenceAsInterference = False
        mgr.TreatSubAssembliesAsComponents = True
        mgr.IncludeMultibodyPartInterferences = True
        mgr.MakeInterferingPartsTransparent = False
        mgr.ShowIgnoredInterferences = False
        mgr.UseTransform = False
        res = []
        for i in mgr.GetInterferences() or ():
            ii = self.typed(i, "IInterference")
            res.append({"volume_mm3": float(ii.Volume) * 1e9, "components": [str(self.typed(c, "IComponent2").Name2) for c in (ii.Components or ())]})
        n = int(mgr.GetInterferenceCount())
        mgr.Done()
        return {"label": label, "count_reported": n, "interferences": res, "treat_coincidence_as_interference": False}

    def show_tree_status(self, name: str):
        try:
            self.ui.click(22, 197)
            time.sleep(0.5)
            fm = self.typed(self.mdoc.FeatureManager, "IFeatureManager")
            r = self.typed(fm.GetFeatureTreeRootItem2(0), "ITreeControlItem")
            it = r.GetFirstChild()
            while it is not None:
                t = self.typed(it, "ITreeControlItem")
                if str(t.Text).strip() == "Mates":
                    t.Expanded = True
                it = t.GetNext()
            time.sleep(0.8)
            self.shots.mkdir(parents=True, exist_ok=True)
            self.ui.shot(str(self.shots / f"{name}.png"))
        except Exception as e:      # noqa: BLE001
            self.say("running", f"tree screenshot {name} skipped: {type(e).__name__}")

    def reopen(self, path: Path):
        self.sw.CloseDoc(str(path))
        time.sleep(1.2)
        r = self.sw.OpenDoc6(str(path), 2, 0, "", 0, 0)
        doc = r[0] if isinstance(r, tuple) else r
        if doc is None:
            raise RuntimeError(f"{path.name} would not reopen")
        try:
            self.sw.ActivateDoc2(path.name, False, 0)
        except Exception:      # noqa: BLE001
            pass
        self._bind(self.sw.ActiveDoc)
        self._facecache.clear()
        self.rebind_components()
        self.view_iso(1.0)

    def rebind_components(self):
        """After a reopen: the occ -> component map by the names recorded at build time (component names persist in the file)."""
        by_name = {str(self.typed(c, "IComponent2").Name2): self.typed(c, "IComponent2") for c in self.asm.GetComponents(True) or ()}
        for occ, nm in self.comp_name.items():
            if nm in by_name:
                self.comps[occ] = by_name[nm]

    def final_view(self, hold: float = 5.0):
        mv = self.typed(self.mdoc.ActiveView, "IModelView")
        mv.DisplayMode = 5                                         # swViewDisplayMode_ShadedWithEdges
        self.view_iso()
        self.mdoc.GraphicsRedraw2()
        time.sleep(1.0)
        self.say("running", f"shaded-with-edges isometric, zoom to fit; holding {hold:.0f} s")
        time.sleep(hold)

    def save(self) -> bool:
        self.asm_path.parent.mkdir(parents=True, exist_ok=True)
        self.mdoc.SaveAs3(str(self.asm_path), 0, 1)
        ok = self.asm_path.is_file() and self.asm_path.stat().st_size > 0
        self.say("running", f"saved {self.asm_path.name} exists={ok}")
        return ok

    # ---------------------------------------------------------------- pack and go
    def pack_and_go(self) -> dict:
        res: dict = {"method": None, "pass": False}
        dest = self.out / "PackAndGo"
        shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True, exist_ok=True)
        try:
            pag = self.typed(self.ext.GetPackAndGo(), "IPackAndGo")
            pag.IncludeDrawings = False
            pag.IncludeSimulationResults = False
            pag.IncludeToolboxComponents = False
            pag.FlattenToSingleFolder = True
            pag.SetSaveToName(True, str(dest))
            st = self.ext.SavePackAndGo(pag)
            res.update(method="IModelDocExtension.SavePackAndGo", api_status=[int(x) for x in (st if isinstance(st, (list, tuple)) else [st])])
        except Exception as e:      # noqa: BLE001
            res["api_error"] = f"{type(e).__name__}: {e}"
        asm_copy = dest / self.asm_path.name
        if not asm_copy.is_file():
            # IModelDocExtension.GetPackAndGo failed on this install ('Parameter not optional'): flat copy of the assembly + its parts, then re-point every
            # reference of the CLOSED copy at the copied part with ISldWorks.ReplaceReferencedDocument (the reopen check below proves the references moved).
            res["method"] = "flat copy + ISldWorks.ReplaceReferencedDocument (Pack and Go API unavailable)"
            shutil.copy2(self.asm_path, asm_copy)
            rep = {}
            for pid in self.inv:
                src = self.parts_dir / f"{pid}.SLDPRT"
                shutil.copy2(src, dest / src.name)
                try:
                    rep[pid] = bool(self.sw.ReplaceReferencedDocument(str(asm_copy), str(src), str(dest / src.name)))
                except Exception as e:      # noqa: BLE001
                    rep[pid] = f"{type(e).__name__}: {e}"
            res["reference_replacement"] = rep
        files = sorted(p for p in dest.iterdir() if p.is_file() and not p.name.startswith("~$"))
        zpath = self.out / "PackAndGo.zip"
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            for p in files:
                z.write(p, p.name)
        res.update(folder=self._rel(dest), zip=self._rel(zpath), files=[p.name for p in files], zip_sha256=sha256_file(zpath), assembly_copy=asm_copy.is_file(),
                   parts_copied=sum(1 for p in files if p.suffix.upper() == ".SLDPRT"), expected_parts=len(self.inv))
        return res

    def verify_pack_and_go(self, res: dict) -> dict:
        """Close the original, open the extracted copy, require every component to load FROM the copy, and repeat the definition checks."""
        asm_copy = (self.out / res["folder"]) / self.asm_path.name
        self.sw.CloseDoc(str(self.asm_path))
        time.sleep(1.2)
        for t in list(self.opened_titles):
            try:
                self.sw.CloseDoc(t)
            except Exception:      # noqa: BLE001
                pass
        r = self.sw.OpenDoc6(str(asm_copy), 2, 0, "", 0, 0)
        doc = r[0] if isinstance(r, tuple) else r
        if doc is None:
            res["pass"] = False
            res["reopen_error"] = "extracted copy would not open"
            return res
        self.sw.ActivateDoc2(asm_copy.name, False, 0)
        self._bind(self.sw.ActiveDoc)
        self._facecache.clear()
        self.rebind_components()
        paths = [str(_val(self.typed(c, "IComponent2").GetPathName)) for c in self.asm.GetComponents(True) or ()]
        inside = [p for p in paths if str(asm_copy.parent.resolve()).lower() in str(Path(p).resolve()).lower()]
        chk = self.check("after_pack_and_go_reopen")
        res.update(component_paths_in_copy=len(inside), components=len(paths), definition_check={k: chk[k] for k in ("pass", "mate_count", "not_fully_constrained", "fixed_components")})
        res["pass"] = bool(len(inside) == len(paths) and chk["pass"] and res.get("parts_copied", 0) >= res.get("expected_parts", 0))
        self.sw.CloseDoc(str(asm_copy))
        return res

    # ---------------------------------------------------------------- orchestration
    def run(self) -> dict:
        v: dict = {"recording_requested": bool(self.record), "blockers": self.blockers, "base": self.base}
        t_start = time.time()
        failed = False
        try:
            self.qa.mkdir(parents=True, exist_ok=True)
            self.say("running", "Connecting to SolidWorks and importing STEP solids", 0.02)
            self.connect_sw()
            v["solidworks_revision"] = str(self.sw.RevisionNumber())
            v["import_settings"] = self.configure_import()
            v["parts_import"] = self.import_parts()
            if not all(p.get("ok") for p in v["parts_import"].values()):
                raise RuntimeError("STEP import failed for: " + ", ".join(k for k, p in v["parts_import"].items() if not p.get("ok")))
            self.open_parts()
            self.new_assembly()
            if self.record:
                self.start_recording()
                v["recording_start"] = self.rec_start
                if not self.rec_start.get("started"):
                    raise RuntimeError("OBS recording did not start; stopping before the first insertion")
            self.insert_all()
            self.final_view(hold=5.0)
            v["saved"] = self.save()
            self.shot("assembled_isometric")
            self.show_tree_status("assembled_tree_status")
            self.say("running", "Full-definition verification (live)", 0.7, stage="verify")
            v["after_build"] = self.check("after_build")
            v["interference_after_build"] = self.interference("after_build")
            v["base_component"] = self.comp_name.get(self.base)
            self.component_map_dump()
            self.reopen(self.asm_path)
            v["after_reopen"] = self.check("after_reopen")
            v["interference_after_reopen"] = self.interference("after_reopen")
            self.show_tree_status("reopened_tree_status")
            self.final_view(hold=5.0)
            self.shot("final_isometric")
            self.write_status_csv(v["after_reopen"]["components"])
            self.say("running", "Pack and Go", 0.85, stage="verify")
            v["pack_and_go"] = self.pack_and_go()
        except Cancelled:
            failed = True
            self.blockers.append("cancelled")
        except Exception as e:      # noqa: BLE001
            failed = True
            self.blockers.append(f"{type(e).__name__}: {e}")
            v["traceback"] = traceback.format_exc()
            self.say("failed", f"native build stopped: {type(e).__name__}: {e}")
        finally:
            v["import_settings_restored"] = self.restore_import()
            v["interference_ok"] = bool(v.get("interference_after_build") and v.get("interference_after_reopen")
                                        and v["interference_after_build"]["count_reported"] == 0 and v["interference_after_reopen"]["count_reported"] == 0)
            if self.app is not None and self.mdoc is not None and v.get("pack_and_go") and v["pack_and_go"].get("folder"):
                try:
                    v["pack_and_go"] = self.verify_pack_and_go(v["pack_and_go"])
                except Exception as e:      # noqa: BLE001
                    v["pack_and_go"]["pass"] = False
                    v["pack_and_go"]["verify_error"] = f"{type(e).__name__}: {e}"
            keep = bool(self.rec and getattr(self, "keep_recording", False) and not failed)
            v["recording_pending"] = keep
            if self.rec is not None and not keep:
                v["recording"] = self.stop_recording("completed" if not failed else "failed", "; ".join(self.blockers))
            self.write_logs(v)
            try:
                if self.app is not None:
                    self.close_own_docs()
            except Exception:      # noqa: BLE001
                pass
        v["seconds"] = round(time.time() - t_start, 1)
        return self.finish(v, failed)

    def component_map_dump(self):
        write_json_atomic(self.qa / "component_map.json", {"base": self.base, "components": self.comp_name, "assembly": ASM_REL, "design_to_world": M_DW.tolist()})

    def write_status_csv(self, rows):
        by_occ = {}
        for m in self.mate_log:
            if m.get("ok"):
                by_occ.setdefault(m["occ"], []).append(f"{m['type']} {m['b_face']}~{m['a_face']} with {m['with']}")
        with open(self.qa / "component_status.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["component", "occurrence", "fixed", "constrained_status", "enum", "mates", "evidence"])
            for r in rows:
                w.writerow([r["component"], r["occ"], r["fixed"], r["constrained_status"], r["constrained_status_enum"], "; ".join(by_occ.get(r["occ"], [])),
                            "IComponent2.GetConstrainedStatus (swFullyConstrained=3) after ForceRebuild + reopen from disk; IsFixed only for the base"])

    def write_logs(self, v: dict):
        write_json_atomic(self.qa / "mate_log.json", {"mates": self.mate_log, "steps": self.steps, "convention": "b_face belongs to occ, a_face to with"})
        all_if = {k: v.get(k) for k in ("interference_after_build", "interference_after_reopen") if v.get(k)}
        write_json_atomic(self.qa / "interference_report.json", {"method": "SolidWorks InterferenceDetectionManager, TreatCoincidenceAsInterference=False, volumes in mm3",
                                                                 "checks": all_if, "no_unintended_interference": bool(v.get("interference_ok"))})
        self.component_map_dump() if self.comp_name else None

    def finish(self, v: dict, failed: bool) -> dict:
        # per-occurrence final-ok flags from the mate log (last attempt per mate index)
        final: dict = {}
        for m in self.mate_log:
            final[(m["occ"], m["mate_index"])] = bool(m.get("ok"))
        v["mate_log_final"] = [{"occ": o, "mate_index": i, "final_ok": ok} for (o, i), ok in final.items()]
        v["mate_log"] = self.mate_log
        planned = expected_mate_count(self.plan)
        v["mates_verified"] = sum(1 for x in v["mate_log_final"] if x["final_ok"])
        v["mates_planned"] = planned
        ar = v.get("after_reopen") or {}
        pe = ar.get("pose_error_vs_plan") or {}
        v["max_pose_error"] = {"position_mm": pe.get("max_position_mm", float("inf")), "rotation_deg": pe.get("max_rotation_deg", float("inf"))} if pe else None
        gates = assemble_gates(v)
        gates["mates_applied_and_verified"] = bool(planned and v["mates_verified"] == planned and not self.blockers)
        ok = all(g for g in gates.values() if g is not None) and not failed
        doc = {"ok": ok, "gates": gates, "blockers": self.blockers, "solidworks_revision": v.get("solidworks_revision"), "assembly": ASM_REL, "mates_planned": planned,
               "mates_verified": v["mates_verified"], "after_build": _slim(v.get("after_build")), "after_reopen": _slim(v.get("after_reopen")),
               "pack_and_go": v.get("pack_and_go"), "parts_import": v.get("parts_import"), "recording": v.get("recording"), "tolerances": {"mm": TOL_MM, "deg": TOL_DEG},
               "interference": {k: v.get(k) for k in ("interference_after_build", "interference_after_reopen")}, "seconds": v.get("seconds")}
        write_json_atomic(self.qa / "native_verification.json", doc)
        self.say("done" if ok else "failed", f"native build {'verified' if ok else 'NOT verified'}: gates {sum(1 for g in gates.values() if g)}/{sum(1 for g in gates.values() if g is not None)}", 1.0)
        return doc


def _val(x):
    """A COM getter exposed either as a property or as a bound method (gen_py differs per member)."""
    return x() if callable(x) else x


def _slim(c: Optional[dict]) -> Optional[dict]:
    return None if c is None else {k: val for k, val in c.items() if k not in ("components", "mate_features")}


def _safe(s: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in s)


def run_native(out_dir, plan_dir, ev: EventLog, cancel: Callable[[], bool] = lambda: False, record: bool = False, recordings_dir=None,
               keep_recording: bool = False, **kw) -> dict:
    """Build + verify the native assembly. Writes QA/{mate_log.json, component_status.csv, native_verification.json, interference_report.json, component_map.json}.
    ``keep_recording=True`` leaves the OBS recording running so ``run_explode`` is captured too; call ``finish_recording(out_dir, outcome)`` afterwards."""
    n = Native(out_dir, plan_dir, ev, cancel, record, recordings_dir, **kw)
    n.keep_recording = keep_recording
    res = n.run()
    return res


def finish_recording(outcome: str = "completed", error: str = "") -> dict:
    """Stop the recording kept alive by ``run_native(keep_recording=True)`` and return its verified summary."""
    n = _REC.get("rec")
    return n.stop_recording(outcome, error) if n is not None else {}
