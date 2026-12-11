"""Stage 1: preflight, STEP -> native SLDPRT (Output/Native_Parts), reopen, solid count + volume (computed from the STEP with CadQuery), face inventory."""
from vise_common import *
import platform


def main():
    for d in (PARTS, REC, SHOT, QA, LOGS):
        d.mkdir(parents=True, exist_ok=True)
    app, sw, typed = sw_connect()
    import cadquery as cq
    from pipeline import obs_recorder as obs
    pre = {"host": platform.platform(), "solidworks_revision": str(sw.RevisionNumber()), "visible": bool(app.Visible),
           "assembly_template": str(sw.GetUserPreferenceStringValue(9)), "obs": obs.capability(), "cadquery": cq.__version__,
           "obs_note": "Dedicated SolidFlow portable OBS profile + local websocket password (gitignored); OBS_PASSWORD not needed and never printed.",
           "disk_free_gb": round(__import__("shutil").disk_usage(str(OUT)).free / 1e9, 1), "inputs": {p.name: sha256(p) for p in sorted(IN.glob("*.step"))}}
    dump(QA / "preflight.json", pre)
    event("preflight", f"SolidWorks {pre['solidworks_revision']}, OBS {pre['obs'].get('version')} running={pre['obs'].get('running')}, {len(pre['inputs'])} inputs")
    inv = {"parts": {}}
    for step in sorted(IN.glob("*.step")):
        name = step.stem
        sldprt = PARTS / f"{name}.SLDPRT"
        sldprt.unlink(missing_ok=True)
        for d0 in list(app.GetDocuments or ()):
            try:
                if str(d0.GetTitle).lower().startswith(name.lower()):
                    app.CloseDoc(str(d0.GetTitle))
            except Exception:      # noqa: BLE001
                pass
        solids = cq.importers.importStep(str(step)).solids().vals()
        rec = {"step": step.name, "step_sha256": sha256(step), "step_solids": len(solids), "step_volume_mm3": float(sum(s.Volume() for s in solids)),
               "step_valid": all(s.isValid() for s in solids)}
        r = sw.LoadFile4(str(step), "", sw.GetImportFileData(str(step)), 0)
        doc = r[0] if isinstance(r, tuple) else r
        if doc is None:
            rec["error"] = "LoadFile4 returned nothing"
            inv["parts"][name] = rec
            continue
        d = typed(doc, "IModelDoc2")
        d.SaveAs3(str(sldprt), 0, 1)
        app.CloseDoc(str(d.GetTitle()))
        r = sw.OpenDoc6(str(sldprt), 1, 1, "", 0, 0)
        doc = r[0] if isinstance(r, tuple) else r
        if doc is None:
            rec["error"] = "saved SLDPRT would not reopen"
            inv["parts"][name] = rec
            continue
        d, pd = typed(doc, "IModelDoc2"), typed(doc, "IPartDoc")
        bodies = pd.GetBodies2(0, False) or ()
        mp = typed(typed(d.Extension, "IModelDocExtension").CreateMassProperty(), "IMassProperty")
        vol = float(mp.Volume) * 1e9
        rec.update(sldprt=str(sldprt.relative_to(HERE)), sldprt_sha256=sha256(sldprt), solid_bodies=len(bodies), volume_mm3=vol,
                   volume_rel_error=abs(vol - rec["step_volume_mm3"]) / rec["step_volume_mm3"], units="mm (API metres x 1000)")
        b = typed(bodies[0], "IBody2")
        rec["bbox_mm"] = [float(v) * 1000.0 for v in b.GetBodyBox()]
        rec["faces"] = face_records(b, typed)
        rec["ok"] = len(bodies) == 1 and len(solids) == 1 and rec["step_valid"] and rec["volume_rel_error"] < 1e-4
        app.CloseDoc(str(d.GetTitle()))
        inv["parts"][name] = rec
        event("import", f"{name}: bodies={len(bodies)} vol={vol:.2f} ok={rec['ok']}")
    inv["all_ok"] = all(p.get("ok") for p in inv["parts"].values()) and len(inv["parts"]) == 24
    dump(QA / "inventory.json", inv)
    print("ALL OK", inv["all_ok"])


if __name__ == "__main__":
    main()
