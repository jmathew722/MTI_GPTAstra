"""Stage 3: native assembly, component by component, with real mates (no Fix except the base, no rigid groups, no transforms to hide a failed mate).
Every mate is proven by READ-BACK of the solved poses (axis coincidence / signed plane offset), never by the API return value."""
from vise_common import *
import math, shutil, time

TOL_MM, TOL_DEG = 0.01, 0.01
MT = {"coincident": 0, "concentric": 1, "distance": 5}


class Builder:
    def __init__(self, record: bool):
        import vise_common as vc
        from pipeline.assembly import transforms as T
        from pipeline.solidworks_builder import com_doubles
        self.vc, self.T, self.com_doubles = vc, T, com_doubles
        self.app, self.sw, self.typed = sw_connect()
        self.mu = self.typed(self.sw.GetMathUtility(), "IMathUtility")
        self.plan = load(QA / "mate_plan.json")
        self.inv = load(QA / "inventory.json")["parts"]
        self.recs = {n: {tuple(map(self._h, fsig(f))): f for f in p["faces"]} for n, p in self.inv.items()}
        self.W = np.array(self.plan["design_to_world"])
        self.record = record
        self.rec = None
        self.comps: dict = {}
        self.sigcache: dict = {}
        self.mate_log: list = []
        self.steps: list = []
        self.status_rows: dict = {}

    @staticmethod
    def _h(v):
        return tuple(v) if isinstance(v, list) else v

    # ---------------------------------------------------------------- SolidWorks helpers
    def pose_w(self, part: str):
        td = np.array(self.plan["poses_design_mm"][part])
        return self.T.Pose(self.W @ td, self.W.copy())

    # NOTE (measured live, SolidWorks 2025 SP5, IMathPoint.MultiplyTransform): SolidWorks applies the TRANSPOSE of a row-major 3x3, i.e. ArrayData[0:9] holds the
    # rotation by COLUMNS. pipeline.assembly.transforms assumes row-major, which is only invisible for symmetric rotations (identity, half turns). It is not
    # modified here; this script converts explicitly.
    def tf(self, pose):
        arr = list(pose.R.T.reshape(9)) + [float(v) / 1000.0 for v in pose.position] + [1.0, 0.0, 0.0, 0.0]
        return self.mu.CreateTransform(self.com_doubles(*arr))

    def read_pose(self, tc):
        a = list(self.typed(tc.Transform2, "IMathTransform").ArrayData)
        return self.T.Pose(np.array(a[9:12], float) * 1000.0, np.array(a[:9], float).reshape(3, 3).T)

    def faces_of(self, part: str):
        if part not in self.sigcache:
            body = self.typed(self.comps[part].GetBody(), "IBody2")
            fl = body.GetFaces() or ()
            recs = face_records(body, self.typed)
            self.sigcache[part] = {tuple(map(self._h, fsig(r))): f for r, f in zip(recs, fl)}
        return self.sigcache[part]

    def find_face(self, part: str, sg: list):
        key = tuple(map(self._h, sg))
        d = self.faces_of(part)
        if key not in d:
            raise RuntimeError(f"{part}: face {sg} not found on the component")
        return d[key]

    def frec(self, part: str, sg: list):
        return self.recs[part][tuple(map(self._h, sg))]

    def shot(self, name: str) -> str:
        p = SHOT / f"{name}.png"
        self.ext.SaveAs3(str(p), 0, 1, None, None, 0, 0)
        return str(p.relative_to(HERE)) if p.is_file() else ""

    def view_iso(self, hold: float = 0.0):
        self.mdoc.ShowNamedView2("*Isometric", 7)
        self.mdoc.ViewZoomtofit2()
        self.mdoc.GraphicsRedraw2()
        if hold:
            time.sleep(hold)

    # ---------------------------------------------------------------- checks of a mate by read-back
    def world_geom(self, part: str, sg: list):
        r = self.frec(part, sg)
        pose = self.read_pose(self.comps[part])
        if r["kind"] == "cyl":
            return {"kind": "cyl", "o": pose.apply_point(np.array(r["origin_mm"])), "d": pose.apply_dir(np.array(r["axis"]))}
        return {"kind": "plane", "p": pose.apply_point(np.array(r["point_mm"])), "n": pose.apply_dir(np.array(r["outward"]))}

    def check_mate(self, part: str, m: dict) -> dict:
        a, b = self.world_geom(part, m["p"]), self.world_geom(m["q_part"], m["q"])
        if m["type"] == "concentric":
            d = b["d"] / np.linalg.norm(b["d"])
            lat = float(np.linalg.norm((a["o"] - b["o"]) - np.dot(a["o"] - b["o"], d) * d))
            ang = math.degrees(math.acos(min(1.0, abs(float(np.dot(a["d"], d))))))
            return {"axis_offset_mm": lat, "axis_angle_deg": ang, "ok": lat <= TOL_MM and ang <= TOL_DEG}
        sgn = float(np.dot(b["n"], a["p"] - b["p"]))
        dot = float(np.dot(a["n"], b["n"]))
        rel = "anti_aligned" if dot < 0 else "aligned"
        ok = abs(sgn - m["expected_signed_offset_mm"]) <= TOL_MM and abs(abs(dot) - 1) < 1e-6 and rel == m["align"]
        return {"signed_offset_mm": sgn, "expected_mm": m["expected_signed_offset_mm"], "relation": rel, "expected_relation": m["align"], "ok": ok}

    def status(self, tc) -> dict:
        try:
            raw = [int(x) for x in tc.GetRemainingDOFs()]
        except Exception:      # noqa: BLE001
            raw = None
        return {"constrained_status": int(tc.GetConstrainedStatus()), "remaining_dofs_raw": raw, "fixed": bool(tc.IsFixed())}

    def add_mate(self, part: str, m: dict, idx: int) -> bool:
        qn = m["q_part"]
        if m["type"] == "concentric":
            attempts = [(2, False), (0, False), (1, False)]
        else:
            first = 1 if m["align"] == "anti_aligned" else 0
            attempts = [(first, False), (1 - first, False)]
        for align, _ in attempts:
            self.mdoc.ClearSelection2(True)
            self.typed(self.find_face(part, m["p"]), "IEntity").Select4(False, None)
            self.typed(self.find_face(qn, m["q"]), "IEntity").Select4(True, None)
            dist_m = abs(float(m.get("distance_mm", 0.0))) / 1000.0
            lock = bool(m.get("lock_rotation", False))
            out = self.asm.AddMate5(MT[m["type"]], align, False, dist_m, dist_m, dist_m, 1.0, 1.0, 0.0, 0.0, 0.0, False, lock, 0)
            mate, err = (out if isinstance(out, tuple) else (out, None))
            self.mdoc.ClearSelection2(True)
            rec = {"part": part, "mate_index": idx, "type": m["type"], "q_part": qn, "intent": m.get("why") or ("coaxial, rotation locked" if m["type"] == "concentric" else ""),
                   "p_face": m["p"], "q_face": m["q"], "align_enum": align, "lock_rotation": lock, "api_error": err, "api_added": mate is not None and err in (None, 1)}
            if not rec["api_added"]:
                rec["note"] = f"AddMate5 error {err} (swAddMateError_e: 1 = no error)"
                self.mate_log.append(rec)
                continue
            self.mdoc.EditRebuild3()
            chk = self.check_mate(part, m)
            if not chk["ok"] and m["type"] == "distance":          # SolidWorks' distance sign is never assumed: flip in place and read back again
                try:
                    tm = self.typed(mate, "IMate2")
                    tm.Flipped = not bool(tm.Flipped)
                    self.mdoc.EditRebuild3()
                    c2 = self.check_mate(part, m)
                    if c2["ok"]:
                        chk, rec["flipped"] = c2, True
                except Exception as e:      # noqa: BLE001
                    rec["flip_error"] = f"{type(e).__name__}: {e}"
            rec["readback"], rec["ok"] = chk, bool(chk["ok"])
            rec["status_after"] = self.status(self.comps[part])
            self.mate_log.append(rec)
            if chk["ok"]:
                return True
            self.mdoc.EditUndo2(1)                                   # this alignment did not give the planned geometry: undo it and try the other
            self.mdoc.EditRebuild3()
        return False

    # ---------------------------------------------------------------- build
    def close_leftovers(self):
        """Close this task's own leftover documents (earlier test assemblies) so names cannot collide; anything else the user has open is left alone."""
        for d in list(self.app.GetDocuments or ()):
            try:
                t, p = str(d.GetTitle), str(d.GetPathName)
                if t.startswith(("Precision_Vise", "Assem")) or str(HERE).lower() in p.lower() and p.lower().endswith(".sldasm"):
                    self.app.CloseDoc(t)
            except Exception:      # noqa: BLE001
                pass

    def open_parts(self):
        self.close_leftovers()
        for n in self.plan["order"]:
            r = self.sw.OpenDoc6(str(PARTS / f"{n}.SLDPRT"), 1, 1, "", 0, 0)
            if (r[0] if isinstance(r, tuple) else r) is None:
                raise RuntimeError(f"{n}.SLDPRT would not open")

    def new_assembly(self):
        import win32con, win32gui
        from s0_window import find_window
        hw = find_window()
        if hw:
            win32gui.ShowWindow(hw, win32con.SW_MAXIMIZE)
        self.app.Visible = True
        doc = self.app.NewDocument(self.app.GetUserPreferenceStringValue(9), 0, 0, 0)
        if doc is None:
            raise RuntimeError("NewDocument returned nothing for the assembly template")
        self.asm, self.mdoc = self.typed(doc, "IAssemblyDoc"), self.typed(doc, "IModelDoc2")
        self.ext = self.typed(self.mdoc.Extension, "IModelDocExtension")
        self.view_iso(1.0)

    def start_recording(self):
        import vise_common as vc
        from pipeline import obs_recorder as obs
        orig = obs.remux_mp4
        OBSD = OUT / "OBS"
        OBSD.mkdir(parents=True, exist_ok=True)

        def keep_mkv(src, dst):                                     # the recorder deletes the raw mkv after a good remux: keep it as the original
            try:
                shutil.copy2(src, OBSD / "assembly.mkv")
            except Exception as e:      # noqa: BLE001
                event("recording", f"could not keep the original mkv: {e}")
            return orig(src, dst)
        obs.remux_mp4 = keep_mkv
        self.rec = obs.ObsRecorder(OBSD, part="Precision_Vise", run_id="vise-run", sw_app=self.app, total_features=24)
        ok = self.rec.start()
        man = self.rec.read_manifest()
        info = {"started": ok, "status": man.get("status"), "code": man.get("code"), "reason": man.get("reason")}
        if ok:
            st = self.rec._c.request("GetRecordStatus")
            info["outputActive"] = bool(st.get("outputActive"))
            info["window"] = self.rec._window_str
            vc.REC_OBJ = self.rec
            event("recording", f"OBS recording active={info['outputActive']} (SolidWorks window only, pid {self.rec._pid})")
        else:
            event("recording", "OBS FAILED to start: " + str(man.get("reason")))
        self.rec_start = info
        time.sleep(1.5)
        return ok

    def insert_all(self, limit=None):
        order = self.plan["order"][:limit] if limit else self.plan["order"]
        for k, n in enumerate(order):
            t0 = time.time()
            target = self.pose_w(n)
            event("insert", f"{n}: inserting component {k + 1} of {len(self.plan['order'])}")
            obj = self.asm.AddComponent5(str(PARTS / f"{n}.SLDPRT"), 0, "", False, "", 0.0, 0.0, 0.0)
            if obj is None:
                raise RuntimeError(f"AddComponent5 refused {n}")
            tc = self.typed(obj, "IComponent2")
            self.comps[n] = tc
            if k == 0:
                tc.Transform2 = self.tf(target)                    # the base: datum aligned to the assembly datum (design Z -> SolidWorks Y up)
                self.mdoc.ClearSelection2(True)
                tc.Select4(False, None, False)
                if not tc.IsFixed():
                    self.asm.FixComponent()
                self.mdoc.ClearSelection2(True)
                self.mdoc.ViewZoomtofit2()
                time.sleep(1.5)
                st = self.status(tc)
                self.steps.append({"part": n, "name": str(tc.Name2), "fixed": st["fixed"], "status": st, "screenshot": self.shot("step_00_" + n), "seconds": round(time.time() - t0, 2)})
                event("fixed", f"{n}: the only fixed component (IsFixed={st['fixed']})")
                continue
            if tc.IsFixed():
                self.mdoc.ClearSelection2(True)
                tc.Select4(False, None, False)
                self.asm.UnfixComponent()
                self.mdoc.ClearSelection2(True)
            # visibly separated pose (design frame: back, beside and above), then a short approach preview ending 25 mm above the final place
            def at(off_d):
                p = self.T.Pose(target.position + self.W @ np.array(off_d), target.R.copy())
                return self.tf(p)
            tc.Transform2 = at((0.0, -110.0, 60.0))
            self.mdoc.EditRebuild3()
            self.mdoc.ViewZoomtofit2()
            time.sleep(1.3)
            event("approach", f"{n}: separated pose visible; approaching the axis")
            for s in range(1, 7):
                f = s / 6
                tc.Transform2 = at((0.0, -110.0 * (1 - f), 60.0 - 35.0 * f))
                self.mdoc.GraphicsRedraw2()
                time.sleep(0.12)
            self.mdoc.ViewZoomtofit2()
            time.sleep(0.8)
            ok_all = True
            for i, m in enumerate(self.plan["mates"][n]):
                good = self.add_mate(n, m, i)
                event("mate", f"{n}: {m['type']} with {m['q_part']} ({m.get('why') or 'rotation locked'}) -> {'verified' if good else 'FAILED'}")
                ok_all &= good
                if not good:
                    break
            self.mdoc.EditRebuild3()
            self.mdoc.ViewZoomtofit2()                              # zoom to fit after every insertion
            if (k + 1) % 2 == 0:
                self.view_iso()                                     # isometric after every two insertions
            time.sleep(1.5)
            pr = self.read_pose(tc)
            tp = self.pose_w(n)
            dpos = float(np.linalg.norm(pr.position - tp.position))
            dang = math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(pr.R @ tp.R.T) - 1) / 2))))
            st = self.status(tc)
            self.steps.append({"part": n, "name": str(tc.Name2), "mates_ok": ok_all, "pose_error_mm": dpos, "pose_error_deg": dang, "status": st,
                               "screenshot": self.shot(f"step_{k:02d}_{n}"), "seconds": round(time.time() - t0, 2)})
            event("step", f"{n}: pose error {dpos:.5f} mm / {dang:.4f} deg; constrained status {st['constrained_status']} (3 = fully constrained)")
            if not ok_all:
                raise RuntimeError(f"{n}: a mate could not be applied with the planned geometry")
        self.mdoc.ClearSelection2(True)
        self.mdoc.EditRebuild3()

    def final_view(self, hold: float = 5.0):
        mv = self.typed(self.mdoc.ActiveView, "IModelView")
        mv.DisplayMode = 5                                           # swViewDisplayMode_ShadedWithEdges (swconst)
        self.view_iso()
        self.mdoc.GraphicsRedraw2()
        time.sleep(1.0)
        event("view", f"shaded with edges isometric, zoom to fit; holding {hold:.0f} s")
        time.sleep(hold)

    def save(self):
        p = OUT / "Precision_Vise.SLDASM"
        err = self.mdoc.SaveAs3(str(p), 0, 1)
        event("save", f"saved {p.name} (SaveAs3 {err}) exists={p.is_file()}")
        return p


if __name__ == "__main__":
    import sys
    b = Builder(record=False)
    b.open_parts()
    b.new_assembly()
    b.insert_all(limit=int(sys.argv[1]) if len(sys.argv) > 1 else None)
    b.final_view(hold=1)
    b.save()
    dump(QA / "mate_log_test.json", {"mates": b.mate_log, "steps": b.steps})
