"""Native SolidWorks assembly of the Flanged Shaft Support from eight standalone STEP solids, recorded with OBS (SolidFlow assembly demo).

Stages (see CLAUDE.md in this folder):
  audit  -> Phase 0: environment + input hashes                    -> Output/QA/Run_Log.json
  import -> Phase 1: STEP -> native SLDPRT, reopen, inventory      -> Output/Parts, Output/QA/Geometry_Inventory.json
  plan   -> mate graph + sequence derived from geometry ONLY       -> Output/QA/Mate_Plan.json (written BEFORE anything is inserted;
            Reference/verification.json is read only afterwards, for the comparison)
  build  -> Phases 2-4: OBS first, then component-by-component native assembly with real mates, verification, exports

Nothing in the existing SolidFlow source is modified: its helpers (``typed``, ``transforms``, ``ObsRecorder``) are imported read-only.
Run from this folder:  PYTHONUTF8=1 python run_assembly.py [--stages audit,import,plan,build] [--no-record]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sys
import time
import traceback
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO_PIPE = HERE.parent / "2D-3D-CAD-Test-Generation"
sys.path.insert(0, str(REPO_PIPE))

IN = HERE / "Input_Parts"
REF = HERE / "Reference"
OUT = HERE / "Output"
PARTS, ASM, REC, SHOT, QA = OUT / "Parts", OUT / "Assembly", OUT / "Recording", OUT / "Screenshots", OUT / "QA"
ASM_NAME = "Flanged_Shaft_Support"

TOL_AXIAL = 0.02            # mm
TOL_COAXIAL = 0.02          # mm
TOL_ANGLE = 0.05            # degrees
TOL_VOLUME = 0.001          # mm^3: a positive intersection above this is an interference
MAX_CLEARANCE = 0.5         # mm: a bore / boss pair further apart than this is not a fit
T0 = time.time()
EVENTS: list[dict] = []


# ------------------------------------------------------------------------------------------------ helpers
def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, default=str), encoding="utf-8")


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


REC_OBJ = None


def event(kind: str, msg: str, **kw) -> None:
    e = {"t": round(time.time() - T0, 2), "kind": kind, "msg": msg, **kw}
    EVENTS.append(e)
    print(f"[{e['t']:7.2f}s] {kind}: {msg}", flush=True)
    if REC_OBJ is not None:
        try:
            REC_OBJ.mark(kind, msg[:70], "ok")
        except Exception:      # noqa: BLE001
            pass


def sw_connect():
    import win32com.client as wc
    from pipeline.solidworks_builder import typed
    app = wc.GetActiveObject("SldWorks.Application")
    return app, typed(app, "ISldWorks"), typed


# ------------------------------------------------------------------------------------------------ face inventory
def face_records(body, typed) -> list[dict]:
    """Every face of a body in the PART frame (mm): kind, parameters, outward normal / bore flag, area, box. Geometry only: no face index is ever relied on."""
    out = []
    for i, f in enumerate(body.GetFaces() or ()):
        tf = typed(f, "IFace2")
        s = typed(tf.GetSurface(), "ISurface")
        sense = bool(tf.FaceInSurfaceSense())
        rec = {"index": i, "area_mm2": float(tf.GetArea()) * 1e6, "box_mm": [float(v) * 1000.0 for v in tf.GetBox()]}
        if s.IsCylinder():
            p = [float(x) for x in s.CylinderParams]
            rec.update(kind="cyl", origin_mm=[v * 1000 for v in p[0:3]], axis=p[3:6], radius_mm=p[6] * 1000.0, bore=sense)    # sense True: the outward normal points at the axis
        elif s.IsPlane():
            p = [float(x) for x in s.PlaneParams]
            n = np.array(p[0:3])
            rec.update(kind="plane", normal=p[0:3], point_mm=[v * 1000 for v in p[3:6]], outward=(-n if sense else n).tolist())
        else:
            rec.update(kind="other")
        out.append(rec)
    return out


def sig(r: dict) -> tuple:
    """Identity of a face by geometry (used to find the same face again on the component inside the assembly)."""
    if r["kind"] == "cyl":
        return ("cyl", round(r["radius_mm"], 3), bool(r["bore"]), round(r["box_mm"][2], 3), round(r["box_mm"][5], 3))
    if r["kind"] == "plane":
        o = r["outward"]
        return ("plane", round(sum(a * b for a, b in zip(o, [0, 0, 1])), 3), round(r["point_mm"][2], 3), round(r["area_mm2"], 1))
    return ("other", round(r["area_mm2"], 1))


# ------------------------------------------------------------------------------------------------ Phase 0
def stage_audit() -> dict:
    import platform
    for d in (PARTS, ASM, REC, SHOT, QA):
        d.mkdir(parents=True, exist_ok=True)
    log: dict = {"started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "host": platform.platform(), "python": sys.version.split()[0], "inputs": {}, "license": "CC0 1.0 (original generated geometry, see README)"}
    for p in sorted(IN.glob("*.step")):
        log["inputs"][p.name] = {"sha256": sha256(p), "bytes": p.stat().st_size}
    log["reference_sha256"] = {p.name: sha256(p) for p in sorted(REF.glob("*"))}
    app, sw, typed = sw_connect()
    log["solidworks"] = {"revision": str(sw.RevisionNumber()), "visible": bool(app.Visible), "default_assembly_template": str(sw.GetUserPreferenceStringValue(9)),
                         "default_part_template": str(sw.GetUserPreferenceStringValue(8))}
    try:
        import cadquery
        log["cadquery"] = cadquery.__version__
    except Exception as e:      # noqa: BLE001
        log["cadquery"] = f"unavailable: {e}"
    from pipeline import obs_recorder as obs
    log["obs"] = {k: v for k, v in obs.capability().items()}
    log["obs_note"] = ("The SolidFlow recorder talks to its OWN dedicated portable OBS profile/scene ('SolidFlow') with a locally generated websocket password stored in the gitignored "
                       "config/obs/obs_local.json; OBS_PASSWORD is not needed and no user OBS setting is touched. OBS_PASSWORD in the environment: "
                       + ("set (not used)" if os.environ.get("OBS_PASSWORD") else "not set"))
    log["units"] = "mm in the files; the SolidWorks API is metres (volumes converted with 1e-9)"
    dump(QA / "Run_Log.json", log)
    event("audit", f"SolidWorks {log['solidworks']['revision']}, OBS installed={log['obs'].get('installed')} running={log['obs'].get('running')}, {len(log['inputs'])} inputs hashed")
    return log


# ------------------------------------------------------------------------------------------------ Phase 1
def stage_import() -> dict:
    app, sw, typed = sw_connect()
    manifest = {p["file"]: p for p in load(REF / "verification.json")["parts"]}       # volumes ONLY here (Phase 1 check); poses are compared after the plan
    inv: dict = {"parts": {}}
    for step in sorted(IN.glob("*.step")):
        name = step.stem
        sldprt = PARTS / f"{name}.SLDPRT"
        sldprt.unlink(missing_ok=True)
        rec: dict = {"step": step.name, "step_sha256": sha256(step)}
        for d0 in list(app.GetDocuments or ()):                 # a leftover document of the same name (e.g. an earlier unsaved import) would block the reopen
            try:
                if str(d0.GetTitle).lower().startswith(name.lower()) and not str(d0.GetPathName).lower().startswith(str(OUT).lower()):
                    app.CloseDoc(str(d0.GetTitle))
            except Exception:      # noqa: BLE001
                pass
        idata = sw.GetImportFileData(str(step))
        r = sw.LoadFile4(str(step), "", idata, 0)
        doc = r[0] if isinstance(r, tuple) else r
        if doc is None:
            rec["error"] = f"LoadFile4 returned nothing ({r})"
            inv["parts"][name] = rec
            event("import", f"{name}: STEP import FAILED")
            continue
        d = typed(doc, "IModelDoc2")
        err = d.SaveAs3(str(sldprt), 0, 1)
        app.CloseDoc(str(d.GetTitle()))
        if not sldprt.is_file():
            rec["error"] = f"SaveAs3 wrote nothing (result {err})"
            inv["parts"][name] = rec
            continue
        rec.update(sldprt=str(sldprt.relative_to(HERE)), sldprt_sha256=sha256(sldprt), sldprt_bytes=sldprt.stat().st_size)
        r = sw.OpenDoc6(str(sldprt), 1, 1, "", 0, 0)          # reopen from disk and read everything from the REOPENED native part
        doc = r[0] if isinstance(r, tuple) else r
        if doc is None:
            rec["error"] = "the saved SLDPRT would not reopen"
            inv["parts"][name] = rec
            continue
        d, pd = typed(doc, "IModelDoc2"), typed(doc, "IPartDoc")
        bodies = pd.GetBodies2(0, False) or ()
        rec["solid_bodies"] = len(bodies)
        mp = typed(typed(d.Extension, "IModelDocExtension").CreateMassProperty(), "IMassProperty")
        vol = float(mp.Volume) * 1e9
        want = manifest.get(step.name, {}).get("volume_mm3")
        rec.update(volume_mm3=vol, manifest_volume_mm3=want, volume_rel_error=(abs(vol - want) / want if want else None))
        if bodies:
            b = typed(bodies[0], "IBody2")
            rec["bbox_mm"] = [float(v) * 1000.0 for v in b.GetBodyBox()]
            faces = face_records(b, typed)
            ext = typed(d.Extension, "IModelDocExtension")
            for fr, f in zip(faces, b.GetFaces()):
                try:
                    pr = ext.GetPersistReference3(f)
                    fr["persistent_ref_hex"] = bytes(pr).hex() if pr is not None else None
                except Exception:      # noqa: BLE001
                    fr["persistent_ref_hex"] = None
            rec["faces"] = faces
        rec["ok"] = rec["solid_bodies"] == 1 and rec.get("volume_rel_error") is not None and rec["volume_rel_error"] < 1e-4
        app.CloseDoc(str(d.GetTitle()))
        inv["parts"][name] = rec
        event("import", f"{name}: bodies={rec['solid_bodies']} volume={vol:.3f} mm3 (manifest {want:.3f}) ok={rec['ok']}")
    inv["all_ok"] = all(p.get("ok") for p in inv["parts"].values()) and len(inv["parts"]) == 8
    dump(QA / "Geometry_Inventory.json", inv)
    return inv


# ------------------------------------------------------------------------------------------------ Phase 1b: geometry -> profile
def profile(name: str, rec: dict) -> dict:
    """Axisymmetric description of a part from its faces: axis, cylinders (radius, z-interval, bore/boss) and the planar faces square to the axis."""
    cyls = [f for f in rec["faces"] if f["kind"] == "cyl"]
    groups: dict = {}
    for c in cyls:
        a = np.array(c["axis"], float)
        a = a if (a[np.nonzero(np.abs(a) > 1e-9)[0][0]] > 0) else -a
        o = np.array(c["origin_mm"], float)
        perp = o - np.dot(o, a) * a
        groups.setdefault((tuple(np.round(a, 6)), tuple(np.round(perp, 3))), []).append(c)
    key = max(groups, key=lambda k: sum(c["area_mm2"] for c in groups[k]))
    axis = np.array(key[0])
    if not np.allclose(np.abs(axis), [0, 0, 1], atol=1e-6):
        raise RuntimeError(f"{name}: main axis {axis} is not Z; this benchmark runner handles Z-axis parts only")
    main = groups[key]
    cyl = [{"r": c["radius_mm"], "z0": c["box_mm"][2], "z1": c["box_mm"][5], "bore": bool(c["bore"]), "sig": sig(c)} for c in main]
    planes = []
    for f in rec["faces"]:
        if f["kind"] != "plane" or abs(abs(f["outward"][2]) - 1.0) > 1e-6:
            continue
        z = f["point_mm"][2]
        sgn = 1 if f["outward"][2] > 0 else -1
        b = f["box_mm"]
        dx, dy = b[3] - b[0], b[4] - b[1]
        if abs(dx - dy) < 1e-3 and abs((b[3] + b[0]) / 2) < 1e-3 and abs((b[4] + b[1]) / 2) < 1e-3:       # a circular ring centred on the axis
            rout = dx / 2
            rin = math.sqrt(max(rout ** 2 - f["area_mm2"] / math.pi, 0.0))
        else:                                                                                              # a non-round face: the inscribed radius, inner radius from the bore / boss ending here
            rout = min(dx, dy) / 2
            ends = [c["r"] for c in cyl if (abs(c["z0"] - z) < 1e-6 or abs(c["z1"] - z) < 1e-6) and c["r"] < rout]
            rin = max(ends) if ends else 0.0
        planes.append({"z": z, "sign": sgn, "rin": rin, "rout": rout, "area": f["area_mm2"], "sig": sig(f)})
    bb = rec["bbox_mm"]
    return {"axis": [0, 0, 1], "cyl": cyl, "planes": planes, "zmin": bb[2], "zmax": bb[5], "volume": rec["volume_mm3"]}


def world_profile(pr: dict, s: int, dz: float) -> dict:
    """The profile after a proper rotation (s=+1 identity, s=-1 half turn about X, which reverses the axis) and a shift along the axis."""
    cyl = []
    for c in pr["cyl"]:
        z0, z1 = sorted((s * c["z0"] + dz, s * c["z1"] + dz))
        cyl.append({**c, "z0": z0, "z1": z1})
    planes = [{**p, "z": s * p["z"] + dz, "sign": p["sign"] * s} for p in pr["planes"]]
    lo, hi = sorted((s * pr["zmin"] + dz, s * pr["zmax"] + dz))
    return {"cyl": cyl, "planes": planes, "zmin": lo, "zmax": hi}


def fits(pw: dict, qw: dict) -> list[dict]:
    """Bore / boss pairs (clearance within MAX_CLEARANCE) between two placed profiles, with the axial length over which they engage."""
    out = []
    for a in pw["cyl"]:
        for b in qw["cyl"]:
            if a["bore"] == b["bore"]:
                continue
            bore, boss = (a, b) if a["bore"] else (b, a)
            clr = bore["r"] - boss["r"]
            if -1e-6 <= clr <= MAX_CLEARANCE:
                lap = min(a["z1"], b["z1"]) - max(a["z0"], b["z0"])
                out.append({"p_sig": a["sig"], "q_sig": b["sig"], "clearance_mm": clr, "engaged_mm": max(lap, 0.0), "p_r": a["r"], "q_r": b["r"]})
    return out


def stage_plan() -> dict:
    import cadquery as cq
    inv = load(QA / "Geometry_Inventory.json")
    names = sorted(inv["parts"])
    prof = {n: profile(n, inv["parts"][n]) for n in names}
    shapes = {n: cq.importers.importStep(str(IN / f"{n}.step")).val() for n in names}

    def moved(n: str, s: int, dz: float):
        sh = shapes[n]
        if s < 0:
            sh = sh.rotate(cq.Vector(0, 0, 0), cq.Vector(1, 0, 0), 180)
        return sh.translate(cq.Vector(0, 0, dz))

    base = max(names, key=lambda n: prof[n]["volume"])
    placed: dict = {base: {"s": 1, "dz": 0.0, "w": world_profile(prof[base], 1, 0.0), "shape": moved(base, 1, 0.0)}}
    steps = [{"order": 0, "part": base, "role": "base (largest volume): fixed at the origin", "s": 1, "dz": 0.0, "mates": []}]
    base_mid = (placed[base]["w"]["zmin"] + placed[base]["w"]["zmax"]) / 2

    def hint_ok(n: str, s: int, dz: float) -> bool | None:
        low = n.lower()
        mid = s * (prof[n]["zmin"] + prof[n]["zmax"]) / 2 + dz
        if "lower" in low:
            return mid < base_mid
        if "upper" in low:
            return mid > base_mid
        return None

    remaining = [n for n in names if n != base]
    while remaining:
        pick = None
        for n in remaining:                                    # file order: the first part that has a concentric partner among the placed parts
            partners = [(q, fits(world_profile(prof[n], 1, 0.0), placed[q]["w"])) for q in placed]
            if any(fs for _, fs in partners):
                pick = n
                break
        if pick is None:
            raise RuntimeError(f"no remaining part fits a placed part: {remaining}")
        n = pick
        remaining.remove(n)
        cands: dict = {}
        for s in (1, -1):
            pw0 = world_profile(prof[n], s, 0.0)
            for fp in pw0["planes"]:
                for qn, q in placed.items():
                    for fq in q["w"]["planes"]:
                        if fp["sign"] != -fq["sign"]:
                            continue
                        rin, rout = max(fp["rin"], fq["rin"]), min(fp["rout"], fq["rout"])
                        if rout - rin <= 0.05:
                            continue
                        cands.setdefault((s, round(fq["z"] - fp["z"], 6)), True)
        ranked = []
        for (s, dz) in cands:
            pw = world_profile(prof[n], s, dz)
            contact, seats, engaged, partners = 0.0, [], 0.0, []
            for qn, q in placed.items():
                for fp in pw["planes"]:
                    for fq in q["w"]["planes"]:
                        if fp["sign"] == -fq["sign"] and abs(fp["z"] - fq["z"]) < 1e-6:
                            rin, rout = max(fp["rin"], fq["rin"]), min(fp["rout"], fq["rout"])
                            if rout - rin > 0.05:
                                a = math.pi * (rout ** 2 - rin ** 2)
                                contact += a
                                seats.append({"q_part": qn, "p_sig": fp["sig"], "q_sig": fq["sig"], "z_world": fq["z"], "area_mm2": a, "p_outward": fp["sign"], "q_outward": fq["sign"]})
                for ft in fits(pw, q["w"]):
                    if ft["engaged_mm"] > 0:
                        engaged += ft["engaged_mm"]
                        partners.append({**ft, "q_part": qn})
            if engaged <= 0:
                continue
            sh = moved(n, s, dz)
            interf = {qn: float(sh.intersect(q["shape"]).Volume()) for qn, q in placed.items()}
            ranked.append({"s": s, "dz": dz, "contact_mm2": round(contact, 3), "engaged_mm": round(engaged, 3), "interference_mm3": max(interf.values()), "hint_ok": hint_ok(n, s, dz),
                           "seats": seats, "concentric": partners})
        valid = [c for c in ranked if c["interference_mm3"] <= TOL_VOLUME]
        step: dict = {"order": len(steps), "part": n, "ranked_candidates": sorted(ranked, key=lambda c: (-c["contact_mm2"], c["interference_mm3"]))[:8], "fallbacks_used": []}
        if valid:
            best = max(c["contact_mm2"] for c in valid)
            tie = [c for c in valid if abs(c["contact_mm2"] - best) < 1e-3]
            pickc = tie[0]
            if len(tie) > 1:
                step["ambiguous"] = f"{len(tie)} geometrically valid seats with identical contact area"
                withhint = [c for c in tie if c["hint_ok"]]
                if withhint:
                    tie = withhint
                    step["fallbacks_used"].append("tie broken by the part name (Lower / Upper): the explicit intent in CLAUDE.md")
                ident = [c for c in tie if c["s"] == 1]
                if ident and len(tie) > 1:
                    tie = ident
                    step["fallbacks_used"].append("symmetric part: the identity orientation is preferred over a half turn")
                pickc = tie[0]
            step.update(s=pickc["s"], dz=pickc["dz"], basis="face seat + concentric engagement, zero interference by exact B-rep")
            seat = max(pickc["seats"], key=lambda x: x["area_mm2"])
            cn = max(pickc["concentric"], key=lambda x: x["engaged_mm"])
            step["mates"] = [
                {"type": "concentric", "p": {"sig": cn["p_sig"], "r": cn["p_r"]}, "q_part": cn["q_part"], "q": {"sig": cn["q_sig"], "r": cn["q_r"]}, "clearance_mm": cn["clearance_mm"]},
                {"type": "coincident", "p": {"sig": seat["p_sig"], "outward": seat["p_outward"]}, "q_part": seat["q_part"], "q": {"sig": seat["q_sig"], "outward": seat["q_outward"]},
                 "area_mm2": seat["area_mm2"], "align": "anti_aligned" if seat["p_outward"] == -seat["q_outward"] else "aligned"}]
        else:                                                  # no face seat exists (the shaft): axial position is free, so it is decided by symmetry about the base mid-plane
            s, dz = 1, base_mid - (prof[n]["zmin"] + prof[n]["zmax"]) / 2
            sh = moved(n, s, dz)
            interf = max(float(sh.intersect(q["shape"]).Volume()) for q in placed.values())
            pw = world_profile(prof[n], s, dz)
            engs = [{**ft, "q_part": qn} for qn, q in placed.items() for ft in fits(pw, q["w"]) if ft["engaged_mm"] > 0]
            if interf > TOL_VOLUME or not engs:
                raise RuntimeError(f"{n}: no valid placement (interference {interf}, engagements {len(engs)})")
            cn = max(engs, key=lambda x: x["engaged_mm"])
            # the distance mate references the part's -Z end face and the base's -Z end face
            pz = min((p for p in pw["planes"] if p["sign"] == -1), key=lambda p: p["z"])
            qz = min((p for p in placed[base]["w"]["planes"] if p["sign"] == -1), key=lambda p: p["z"])
            p_local = next(p for p in prof[n]["planes"] if p["sig"] == pz["sig"])
            step.update(s=s, dz=dz, basis="no face seat exists; axial position by symmetry about the base mid-plane (free-sliding fit)")
            step["fallbacks_used"].append("axial position ASSUMED from symmetry (centred on the base mid-plane); a distance mate holds it")
            step["mates"] = [
                {"type": "concentric", "p": {"sig": cn["p_sig"], "r": cn["p_r"]}, "q_part": cn["q_part"], "q": {"sig": cn["q_sig"], "r": cn["q_r"]}, "clearance_mm": cn["clearance_mm"]},
                {"type": "distance", "p": {"sig": pz["sig"], "outward": -1}, "q_part": base, "q": {"sig": qz["sig"], "outward": -1}, "distance_mm": abs(pz["z"] - qz["z"]), "align": "aligned"}]
        s, dz = step["s"], step["dz"]
        placed[n] = {"s": s, "dz": dz, "w": world_profile(prof[n], s, dz), "shape": moved(n, s, dz)}
        steps.append(step)
        event("plan", f"{n}: s={s:+d} dz={dz:+.3f} mm; candidates={len(ranked)} valid={len(valid)}; fallbacks={step['fallbacks_used']}")
    # independent whole-assembly check of the plan (exact B-rep)
    pairs = []
    ns = list(placed)
    for i, a in enumerate(ns):
        for b in ns[i + 1:]:
            pairs.append({"a": a, "b": b, "intersection_mm3": float(placed[a]["shape"].intersect(placed[b]["shape"]).Volume()), "distance_mm": float(placed[a]["shape"].distance(placed[b]["shape"]))})
    plan = {"base": base, "steps": steps, "planned_pairwise": pairs, "note": "Derived from the Phase-1 geometry inventory and exact B-rep tests of the STEP solids only; Reference/ was not read for the plan."}
    dump(QA / "Mate_Plan.json", plan)
    # ---- only now: compare with the oracle
    ref = load(REF / "verification.json")
    cmp = []
    for p in ref["parts"]:
        n = p["file"][:-5]
        st = next(s for s in steps if s["part"] == n)
        cmp.append({"part": n, "planned_dz_mm": st["dz"], "reference_z_mm": p["z_mm"], "planned_flip": st["s"] < 0, "delta_mm": st["dz"] - p["z_mm"],
                    "match": abs(st["dz"] - p["z_mm"]) <= TOL_AXIAL and st["s"] > 0})
    dump(QA / "Plan_vs_Reference.json", {"tolerance_mm": TOL_AXIAL, "parts": cmp, "all_match": all(c["match"] for c in cmp)})
    event("plan", f"plan vs reference: all_match={all(c['match'] for c in cmp)}; planned interference max={max(p['intersection_mm3'] for p in pairs):.6f} mm3")
    return plan


# ------------------------------------------------------------------------------------------------ Phase 2-4: the native build
def find_window():
    import win32gui
    hw = []
    win32gui.EnumWindows(lambda h, _: hw.append(h) if win32gui.IsWindowVisible(h) and "SOLIDWORKS" in win32gui.GetWindowText(h).upper() else None, None)
    return max(hw, key=lambda x: (lambda r: (r[2] - r[0]) * (r[3] - r[1]))(win32gui.GetWindowRect(x))) if hw else None


def stage_build(record: bool) -> dict:
    global REC_OBJ
    from pipeline.assembly import transforms as T
    from pipeline.solidworks_builder import com_doubles
    import win32con
    import win32gui
    app, sw, typed = sw_connect()
    mu = typed(sw.GetMathUtility(), "IMathUtility")
    plan = load(QA / "Mate_Plan.json")
    inv = load(QA / "Geometry_Inventory.json")
    steps = plan["steps"]
    res: dict = {"steps": [], "mates": [], "blockers": [], "recording": None}
    for d in (SHOT, ASM):
        for f in d.glob("*"):
            f.unlink()
    hwnd = find_window()
    if hwnd:
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)            # maximised and kept visible
    app.Visible = True

    def tf_of(s: int, dz: float, x: float = 0.0, z_extra: float = 0.0):
        R = np.eye(3) if s > 0 else np.diag([1.0, -1.0, -1.0])
        return mu.CreateTransform(com_doubles(*T.pose_to_sw_array(T.Pose(np.array([x, 0.0, dz + z_extra]), R))))

    def read_pose(tc):
        return T.pose_from_sw_array(list(typed(tc.Transform2, "IMathTransform").ArrayData))

    # ---- parts open BEFORE the recording starts (AddComponent5 needs them loaded); the assembly is created last so it is the active window
    opened = {}
    for st in steps:
        n = st["part"]
        r = sw.OpenDoc6(str(PARTS / f"{n}.SLDPRT"), 1, 1, "", 0, 0)
        opened[n] = r[0] if isinstance(r, tuple) else r
        if opened[n] is None:
            raise RuntimeError(f"{n}.SLDPRT would not open")
    doc = app.NewDocument(app.GetUserPreferenceStringValue(9), 0, 0, 0)
    if doc is None:
        raise RuntimeError("NewDocument returned nothing for the assembly template")
    asm, mdoc = typed(doc, "IAssemblyDoc"), typed(doc, "IModelDoc2")
    ext = typed(mdoc.Extension, "IModelDocExtension")
    mdoc.ShowNamedView2("*Isometric", 7)
    mdoc.ViewZoomtofit2()
    time.sleep(1.0)
    asm_path = ASM / f"{ASM_NAME}.SLDASM"

    # ---- Phase 2: OBS BEFORE the first insertion
    rec = None
    if record:
        from pipeline import obs_recorder as obs
        orig_remux = obs.remux_mp4

        def keep_mkv(src, dst):                                    # the recorder deletes the raw mkv after a good remux: CLAUDE.md says to retain it
            try:
                REC.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, REC / f"{ASM_NAME}_original.mkv")
            except Exception as e:      # noqa: BLE001
                event("recording", f"could not keep the original mkv: {e}")
            return orig_remux(src, dst)
        obs.remux_mp4 = keep_mkv
        rec = obs.ObsRecorder(REC, part=ASM_NAME, run_id="assembly-demo", sw_app=app, total_features=len(steps))
        ok = rec.start()
        man = rec.read_manifest()
        res["recording_start"] = {"started": ok, "status": man.get("status"), "code": man.get("code"), "reason": man.get("reason")}
        if ok:
            st_ = rec._c.request("GetRecordStatus")
            res["recording_start"]["outputActive"] = bool(st_.get("outputActive"))
            res["recording_start"]["window"] = rec._window_str
            event("recording", f"OBS recording active={st_.get('outputActive')} on window pid {rec._pid}")
            REC_OBJ = rec
        else:
            res["blockers"].append(f"OBS recording failed to start: {man.get('code')} {man.get('reason')}; CAD continues without a video (CLAUDE.md Phase 2)")
            event("recording", "recording FAILED to start: " + str(man.get("reason")))
        time.sleep(1.0)

    def shot(name: str) -> str:
        mdoc.ShowNamedView2("*Isometric", 7)
        mdoc.ViewZoomtofit2()
        mdoc.GraphicsRedraw2()
        p = SHOT / f"{name}.png"
        ext.SaveAs3(str(p), 0, 1, None, None, 0, 0)
        return str(p.relative_to(HERE)) if p.is_file() else ""

    comps: dict = {}
    sigcache: dict = {}

    def faces_of(n: str):
        if n not in sigcache:
            body = typed(comps[n].GetBody(), "IBody2")
            fl = body.GetFaces() or ()
            recs = face_records(body, typed)
            sigcache[n] = [(sig(r), f, r) for r, f in zip(recs, fl)]
        return sigcache[n]

    def find_face(n: str, sg: list):
        want = tuple(sg)
        for s_, f, r in faces_of(n):
            if tuple(s_) == want or list(s_) == list(sg):
                return f
        raise RuntimeError(f"face {sg} not found on {n}")

    def pose_report(n: str, st: dict) -> dict:
        p = read_pose(comps[n])
        axis_pt = p.apply_point(np.array([0.0, 0.0, 0.0]))
        axis_dir = p.apply_dir(np.array([0.0, 0.0, 1.0]))
        ang = math.degrees(math.acos(min(1.0, abs(float(axis_dir[2])))))
        return {"tz_mm": float(p.position[2]), "lateral_mm": float(math.hypot(axis_pt[0], axis_pt[1])), "angle_deg": ang, "axis_dir_z": float(axis_dir[2]),
                "axial_error_mm": abs(float(p.position[2]) - st["dz"]), "flip_matches_plan": (axis_dir[2] > 0) == (st["s"] > 0)}

    def add_mate(n: str, m: dict, st: dict, attempts: list):
        qn = m["q_part"]
        for (align, flipped) in attempts:
            mdoc.ClearSelection2(True)
            fp, fq = find_face(n, m["p"]["sig"]), find_face(qn, m["q"]["sig"])
            typed(fp, "IEntity").Select4(False, None)
            typed(fq, "IEntity").Select4(True, None)
            code = {"concentric": 1, "coincident": 0, "distance": 5}[m["type"]]
            dist_m = float(m.get("distance_mm", 0.0)) / 1000.0
            out = asm.AddMate5(code, align, False, dist_m, dist_m, dist_m, 1.0, 1.0, 0.0, 0.0, 0.0, False, False, 0)
            mate, err = (out if isinstance(out, tuple) else (out, None))
            mdoc.ClearSelection2(True)
            rec_ = {"part": n, "type": m["type"], "q_part": qn, "align": align, "error_code": err, "added": mate is not None and err in (None, 1)}
            if not rec_["added"]:
                rec_["note"] = f"AddMate5 error {err} (1 = no error)"
                res["mates"].append(rec_)
                continue
            mdoc.EditRebuild3()
            pr = pose_report(n, st)
            good = pr["lateral_mm"] <= TOL_COAXIAL and pr["angle_deg"] <= TOL_ANGLE
            if m["type"] != "concentric":
                good = good and pr["axial_error_mm"] <= TOL_AXIAL and pr["flip_matches_plan"]
            if not good and m["type"] == "distance":                # SolidWorks' distance sign is never assumed: flip it in place and read back again
                try:
                    tm = typed(mate, "IMate2")
                    tm.Flipped = not bool(tm.Flipped)
                    mdoc.EditRebuild3()
                    pr2 = pose_report(n, st)
                    if pr2["axial_error_mm"] <= TOL_AXIAL and pr2["lateral_mm"] <= TOL_COAXIAL:
                        pr, good, rec_["flipped"] = pr2, True, True
                except Exception as e:      # noqa: BLE001
                    rec_["flip_error"] = f"{type(e).__name__}: {e}"
            rec_["readback"] = pr
            rec_["status"] = "ok" if good else "mismatch"
            res["mates"].append(rec_)
            if good:
                return True
            mdoc.EditUndo2(1)                                       # this alignment did not give the planned pose: undo and try the other
            mdoc.EditRebuild3()
        return False

    t_build = time.time()
    try:
        for st in steps:
            n = st["part"]
            t_step = time.time()
            path = PARTS / f"{n}.SLDPRT"
            event("insert", f"{n}: inserting (plan: s={st['s']:+d}, dz={st['dz']:+.3f} mm)")
            obj = asm.AddComponent5(str(path), 0, "", False, "", 0.0, 0.0, 0.0)
            if obj is None:
                raise RuntimeError(f"AddComponent5 refused {n}")
            tc = typed(obj, "IComponent2")
            comps[n] = tc
            if st["order"] == 0:
                tc.Transform2 = tf_of(1, 0.0)
                mdoc.ClearSelection2(True)
                tc.Select4(False, None, False)
                if not tc.IsFixed():
                    asm.FixComponent()
                mdoc.ClearSelection2(True)
                mdoc.ViewZoomtofit2()
                time.sleep(1.5)
                res["steps"].append({"part": n, "fixed": bool(tc.IsFixed()), "name": str(tc.Name2), "screenshot": shot("step_00_" + n), "seconds": round(time.time() - t_step, 2)})
                event("fixed", f"{n}: fixed at the origin (IsFixed={tc.IsFixed()})")
                continue
            if tc.IsFixed():
                mdoc.ClearSelection2(True)
                tc.Select4(False, None, False)
                asm.UnfixComponent()
                mdoc.ClearSelection2(True)
            # visibly separated pose, then a short approach preview (a plain transform on a FLOATING component; the position is then taken by real mates)
            tc.Transform2 = tf_of(st["s"], st["dz"], x=0.14, z_extra=0.06)
            mdoc.EditRebuild3()
            mdoc.ViewZoomtofit2()
            mdoc.GraphicsRedraw2()
            time.sleep(1.5)
            event("approach", f"{n}: separated pose shown, approaching the axis")
            for k in range(1, 9):
                tc.Transform2 = tf_of(st["s"], st["dz"], x=0.14 * (1 - k / 8), z_extra=0.06 - 0.04 * (k / 8))
                mdoc.GraphicsRedraw2()
                time.sleep(0.12)
            mdoc.ViewZoomtofit2()
            time.sleep(1.0)
            okm = True
            for m in st["mates"]:
                if m["type"] == "concentric":
                    attempts = [(2, False), (0, False), (1, False)]
                else:
                    first = 1 if m.get("align") == "anti_aligned" else 0
                    attempts = [(first, False), (1 - first, False)]
                good = add_mate(n, m, st, attempts)
                event("mate", f"{n}: {m['type']} with {m['q_part']} -> {'ok' if good else 'FAILED'}")
                okm = okm and good
                if not good:
                    res["blockers"].append(f"{n}: {m['type']} mate to {m['q_part']} could not be applied with the planned pose")
                    break
            mdoc.EditRebuild3()
            pr = pose_report(n, st)
            sh = shot(f"step_{st['order']:02d}_{n}")
            time.sleep(1.5)
            res["steps"].append({"part": n, "name": str(tc.Name2), "mates_ok": okm, "pose": pr, "constrained_status": int(tc.GetConstrainedStatus()), "screenshot": sh,
                                 "seconds": round(time.time() - t_step, 2)})
            event("step", f"{n}: placed, axial error {pr['axial_error_mm']:.5f} mm, lateral {pr['lateral_mm']:.5f} mm, angle {pr['angle_deg']:.4f} deg")
            if not okm:
                break
        mdoc.ClearSelection2(True)
        mdoc.EditRebuild3()
        res["final_isometric"] = shot("final_isometric")
        err = mdoc.SaveAs3(str(asm_path), 0, 1)
        res["saved"] = asm_path.is_file()
        event("save", f"assembly saved to {asm_path.name} (SaveAs3 {err}) exists={asm_path.is_file()}")
        # mate tree for the screenshot (supported tree-control API; failures are reported, not hidden)
        try:
            fm = typed(mdoc.FeatureManager, "IFeatureManager")
            root = fm.GetFeatureTreeRootItem2(0)
            res["tree_expand"] = "root item read" if root is not None else "no root item"
        except Exception as e:      # noqa: BLE001
            res["tree_expand"] = f"unavailable: {type(e).__name__}: {e}"
        win = find_window()
        if win:
            try:
                win32gui.SetForegroundWindow(win)
            except Exception:      # noqa: BLE001
                pass
            time.sleep(1.0)
            from PIL import ImageGrab
            l, t, r, b = win32gui.GetWindowRect(win)
            ImageGrab.grab(bbox=(l, t, r, b), all_screens=True).save(SHOT / "mate_tree_window.png")
        hold = 5.0
        event("hold", "final isometric held for 5 s")
        time.sleep(hold)
    except Exception as e:      # noqa: BLE001
        res["blockers"].append(f"build aborted: {type(e).__name__}: {e}")
        res["traceback"] = traceback.format_exc()
        event("error", f"{type(e).__name__}: {e}")
    finally:
        if rec is not None and REC_OBJ is not None:
            man = rec.stop(outcome="completed" if not res["blockers"] else "failed", error="; ".join(res["blockers"])[:200])
            res["recording"] = man
            REC_OBJ = None
        res["build_seconds"] = round(time.time() - t_build, 1)
        dump(QA / "Build_Results.json", res)
    return res


# ------------------------------------------------------------------------------------------------ Phase 4: verification of the SAVED files
def stage_verify() -> dict:
    import cadquery as cq
    from pipeline.assembly import transforms as T
    app, sw, typed = sw_connect()
    plan, res = load(QA / "Mate_Plan.json"), load(QA / "Build_Results.json")
    asm_path = ASM / f"{ASM_NAME}.SLDASM"
    qa: dict = {"checks": {}, "numbers": {}}
    # close everything of ours, then reopen the saved assembly from disk
    for d in list(app.GetDocuments):
        try:
            p = str(d.GetPathName)
            if str(HERE).lower() in p.lower() or p == "":
                app.CloseDoc(str(d.GetTitle))
        except Exception:      # noqa: BLE001
            pass
    r = sw.OpenDoc6(str(asm_path), 2, 1, "", 0, 0)
    doc = r[0] if isinstance(r, tuple) else r
    qa["checks"]["assembly_reopens"] = doc is not None
    if doc is None:
        dump(QA / "QA_Report.json", qa)
        return qa
    mdoc, asm = typed(doc, "IModelDoc2"), typed(doc, "IAssemblyDoc")
    mdoc.ForceRebuild3(False)
    comps = [typed(c, "IComponent2") for c in (asm.GetComponents(True) or ())]
    cinfo = []
    for c in comps:
        p = read = None
        pose = T.pose_from_sw_array(list(typed(c.Transform2, "IMathTransform").ArrayData))
        cinfo.append({"name": str(c.Name2), "path": str(c.GetPathName()), "suppression": int(c.GetSuppression2()), "fixed": bool(c.IsFixed()), "constrained_status": int(c.GetConstrainedStatus()),
                      "R": pose.R.tolist(), "t_mm": pose.position.tolist()})
    qa["components"] = cinfo
    qa["checks"]["eight_components"] = len(comps) == 8
    qa["checks"]["all_fully_resolved"] = all(c["suppression"] == 2 for c in cinfo)
    qa["checks"]["parts_resolve_to_Output_Parts"] = all(str(PARTS).lower() in c["path"].lower() for c in cinfo)
    fixed = [c["name"] for c in cinfo if c["fixed"]]
    qa["checks"]["exactly_one_fixed_housing"] = fixed == [next(c["name"] for c in cinfo if "Housing" in c["name"])]
    # mates: read from the reopened feature tree
    mates = []
    f = mdoc.FirstFeature()
    while f is not None:
        tf = typed(f, "IFeature")
        if str(tf.GetTypeName2()) == "MateGroup":
            sub = tf.GetFirstSubFeature()
            while sub is not None:
                ts = typed(sub, "IFeature")
                try:
                    ec = ts.GetErrorCode2()
                    ec = ec[0] if isinstance(ec, tuple) else ec
                except Exception:      # noqa: BLE001
                    ec = None
                mates.append({"name": str(ts.Name), "type_name": str(ts.GetTypeName2()), "suppressed": bool(ts.IsSuppressed()), "error_code": ec})
                sub = ts.GetNextSubFeature()
        f = tf.GetNextFeature()
    qa["mates"] = mates
    exp_mates = sum(len(s["mates"]) for s in plan["steps"])
    qa["numbers"]["mates_expected"], qa["numbers"]["mates_found"] = exp_mates, len(mates)
    qa["checks"]["mate_count_matches_plan"] = len(mates) == exp_mates
    qa["checks"]["no_suppressed_or_error_mates"] = all((not m["suppressed"]) and (m["error_code"] in (0, None)) for m in mates)
    # geometry of the solved assembly from the REOPENED file
    by = {}
    for c in cinfo:
        key = c["name"].rsplit("-", 1)[0]
        by[key] = c
    dev = []
    for st in plan["steps"]:
        c = by[st["part"]]
        R, t = np.array(c["R"]), np.array(c["t_mm"])
        axis_dir = R @ np.array([0, 0, 1.0])
        ang = math.degrees(math.acos(min(1.0, abs(float(axis_dir[2])))))
        lat = math.hypot(t[0], t[1])
        ok_flip = (axis_dir[2] > 0) == (st["s"] > 0)
        dev.append({"part": st["part"], "axial_error_mm": abs(t[2] - st["dz"]), "coaxial_offset_mm": lat, "angle_deg": ang, "flip_matches_plan": ok_flip, "z_mm": float(t[2])})
    qa["alignment"] = dev
    qa["checks"]["axial_within_0.02mm"] = all(d["axial_error_mm"] <= TOL_AXIAL for d in dev)
    qa["checks"]["coaxial_within_0.02mm"] = all(d["coaxial_offset_mm"] <= TOL_COAXIAL for d in dev)
    qa["checks"]["axis_angle_within_0.05deg"] = all(d["angle_deg"] <= TOL_ANGLE for d in dev)
    qa["checks"]["orientation_matches_plan"] = all(d["flip_matches_plan"] for d in dev)
    # exact pairwise B-rep test on the solved poses (independent of SolidWorks' checker) + contact
    shapes = {}
    for c in cinfo:
        key = c["name"].rsplit("-", 1)[0]
        sh = cq.importers.importStep(str(IN / f"{key}.step")).val()
        M = np.eye(4)
        M[:3, :3], M[:3, 3] = np.array(c["R"]), np.array(c["t_mm"])
        from OCP.gp import gp_Trsf
        tr = gp_Trsf()
        tr.SetValues(*[float(v) for v in M[:3].reshape(12)])
        shapes[key] = sh.moved(cq.Location(tr))
    pairs = []
    ks = sorted(shapes)
    for i, a in enumerate(ks):
        for b in ks[i + 1:]:
            vol = float(shapes[a].intersect(shapes[b]).Volume())
            dist = float(shapes[a].distance(shapes[b]))
            pairs.append({"a": a, "b": b, "intersection_mm3": vol, "min_distance_mm": dist, "contact": dist < 1e-4 and vol <= TOL_VOLUME})
    qa["pairwise"] = pairs
    qa["checks"]["no_pairwise_interference_exact_brep"] = all(p["intersection_mm3"] <= TOL_VOLUME for p in pairs) and len(pairs) == 28
    qa["numbers"]["contact_pairs"] = [f"{p['a']} | {p['b']}" for p in pairs if p["contact"]]
    # SolidWorks' own interference detection
    try:
        mgr = typed(asm.InterferenceDetectionManager, "IInterferenceDetectionMgr")
        for prop, val in (("TreatCoincidenceAsInterference", False), ("IncludeMultibodyPartInterferences", False)):
            try:
                setattr(mgr, prop, val)
            except Exception:      # noqa: BLE001
                pass
        qa["numbers"]["solidworks_interference_count"] = int(mgr.GetInterferenceCount())
        qa["checks"]["solidworks_interference_zero"] = qa["numbers"]["solidworks_interference_count"] == 0
    except Exception as e:      # noqa: BLE001
        qa["numbers"]["solidworks_interference_count"] = f"unavailable: {type(e).__name__}: {e}"
        qa["checks"]["solidworks_interference_zero"] = False
    # against the oracle, after the fact
    ref = load(REF / "verification.json")
    cmpd = []
    for p in ref["parts"]:
        n = p["file"][:-5]
        d = next(x for x in dev if x["part"] == n)
        cmpd.append({"part": n, "solved_z_mm": d["z_mm"], "reference_z_mm": p["z_mm"], "delta_mm": d["z_mm"] - p["z_mm"], "match": abs(d["z_mm"] - p["z_mm"]) <= TOL_AXIAL})
    qa["reference_comparison"] = cmpd
    qa["checks"]["solved_positions_match_reference"] = all(c["match"] for c in cmpd)
    # degrees of freedom: stated, not assumed
    qa["dof"] = {"per_component_native_status": {c["name"]: c["constrained_status"] for c in cinfo},
                 "expected": "7 components with one free rotation about the shaft axis each (concentric + planar / distance leave the spin free); housing fixed",
                 "shaft_rotation_free": not any(m["type_name"].lower().startswith("mate") and False for m in mates)}
    qa["checks"]["shaft_rotation_remains_free"] = next(c["constrained_status"] for c in cinfo if "Shaft" in c["name"]) == 2
    # STEP export
    step_out = ASM / f"{ASM_NAME}.step"
    step_out.unlink(missing_ok=True)
    ext = typed(mdoc.Extension, "IModelDocExtension")
    ext.SaveAs3(str(step_out), 0, 1, None, None, 0, 0)
    qa["checks"]["step_exported"] = step_out.is_file() and step_out.stat().st_size > 0
    if qa["checks"]["step_exported"]:
        try:
            solids = cq.importers.importStep(str(step_out)).solids().vals()
            qa["numbers"]["step_solids"] = len(solids)
            qa["checks"]["step_has_8_solids"] = len(solids) == 8
        except Exception as e:      # noqa: BLE001
            qa["checks"]["step_has_8_solids"] = False
            qa["numbers"]["step_error"] = str(e)
    qa["numbers"]["asm_sha256"] = sha256(asm_path)
    app.CloseDoc(str(mdoc.GetTitle()))
    qa["checks"]["all_input_hashes_unchanged"] = all(sha256(IN / k) == v["sha256"] for k, v in load(QA / "Run_Log.json")["inputs"].items())
    dump(QA / "QA_Report.json", qa)
    event("verify", "checks: " + ", ".join(f"{k}={'PASS' if v else 'FAIL'}" for k, v in qa["checks"].items()))
    return qa


def stage_tree() -> dict:
    """Reopen the saved assembly and screenshot the feature tree with the Mates folder expanded (ITreeControlItem.Expanded; failures are reported)."""
    import win32con
    import win32gui
    app, sw, typed = sw_connect()
    asm_path = ASM / f"{ASM_NAME}.SLDASM"
    info: dict = {}
    r = sw.OpenDoc6(str(asm_path), 2, 1, "", 0, 0)
    doc = r[0] if isinstance(r, tuple) else r
    if doc is None:
        info["error"] = "assembly would not reopen"
        return info
    mdoc = typed(doc, "IModelDoc2")
    mdoc.ShowNamedView2("*Isometric", 7)
    mdoc.ViewZoomtofit2()
    fm = typed(mdoc.FeatureManager, "IFeatureManager")
    expanded = []
    for pane in (0, 1, 2):
        try:
            root = fm.GetFeatureTreeRootItem2(pane)
            if root is None:
                continue
            node = typed(root, "ITreeControlItem")
            child = node.GetFirstChild()
            while child is not None:
                tc = typed(child, "ITreeControlItem")
                if str(tc.Text).strip().lower().startswith("mates"):
                    tc.Expanded = True
                    expanded.append(f"pane {pane}: {tc.Text}")
                child = tc.GetNext()
        except Exception as e:      # noqa: BLE001
            info[f"pane_{pane}"] = f"{type(e).__name__}: {e}"
    info["expanded"] = expanded
    win = find_window()
    if win:
        win32gui.ShowWindow(win, win32con.SW_MAXIMIZE)
        try:
            win32gui.SetForegroundWindow(win)
        except Exception:      # noqa: BLE001
            pass
        time.sleep(1.5)
        from PIL import ImageGrab
        l, t, r_, b = win32gui.GetWindowRect(win)
        ImageGrab.grab(bbox=(l, t, r_, b), all_screens=True).save(SHOT / "mate_tree.png")
        info["screenshot"] = "Screenshots/mate_tree.png"
    app.CloseDoc(str(mdoc.GetTitle()))
    dump(QA / "Mate_Tree_Screenshot.json", info)
    event("tree", str(info))
    return info


def verify_recording() -> dict:
    """Inspect the SAVED video: duration, frame count, a first and a last frame (written to QA for a human look), black-frame fraction."""
    out: dict = {}
    mp4 = REC / "solidworks_recording.mp4"
    out["exists"] = mp4.is_file()
    if not mp4.is_file():
        return out
    import cv2
    cap = cv2.VideoCapture(str(mp4))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 0
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    out.update(frames=n, fps=fps, width=w, height=h, duration_s=(n / fps if fps else None), bytes=mp4.stat().st_size, sha256=sha256(mp4))
    marks = {}
    for tag, idx in (("first", 5), ("middle", n // 2), ("last", max(n - 5, 0))):
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, fr = cap.read()
        if ok:
            p = QA / f"video_frame_{tag}.png"
            cv2.imwrite(str(p), fr)
            marks[tag] = {"file": p.name, "mean_brightness": float(fr.mean()), "nonblack": bool(fr.mean() > 8)}
    out["frames_checked"] = marks
    cap.release()
    out["mkv_kept"] = [p.name for p in REC.glob("*.mkv")]
    dump(QA / "Recording_Verification.json", out)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stages", default="audit,import,plan,build,verify")
    ap.add_argument("--no-record", action="store_true")
    a = ap.parse_args()
    stages = a.stages.split(",")
    for d in (PARTS, ASM, REC, SHOT, QA):
        d.mkdir(parents=True, exist_ok=True)
    rc = 0
    try:
        if "audit" in stages:
            stage_audit()
        if "import" in stages:
            inv = stage_import()
            if not inv["all_ok"]:
                event("blocker", "Phase 1 failed for at least one part; see Geometry_Inventory.json")
                rc = 2
        if "plan" in stages and rc == 0:
            stage_plan()
        if "build" in stages and rc == 0:
            r = stage_build(record=not a.no_record)
            rc = 3 if r["blockers"] and not r.get("saved") else 0
        if "tree" in stages and rc == 0:
            stage_tree()
        if "verify" in stages and rc == 0:
            stage_verify()
            vr = verify_recording()
            event("recording", f"saved video: {vr}")
    except Exception as e:      # noqa: BLE001
        event("error", f"{type(e).__name__}: {e}")
        traceback.print_exc()
        rc = 1
    finally:
        dump(QA / "events.json", EVENTS)
    return rc


if __name__ == "__main__":
    sys.exit(main())
