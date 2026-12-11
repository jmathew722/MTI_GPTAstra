"""One continuous run: [OBS start verified] -> assembly -> verification gate -> native exploded view -> animations -> collapse -> reopen checks -> [OBS stop] -> video checks."""
from __future__ import annotations
import sys, time, shutil, traceback, json
import numpy as np
import vise_common as vc
from vise_common import *
from s3_build import Builder
import s4_explode as X, s5_verify as V
from ui_lib import click, shot as ui_shot

def reopen(b, path):
    title = path.stem
    b.app.CloseDoc(str(path.name)) if False else None
    for d in [b.mdoc]: pass
    b.sw.CloseDoc(str(path))   # closes by path/name
    time.sleep(1.5)
    errs = 0; warns = 0
    doc = b.sw.OpenDoc6(str(path), 2, 0, "", errs, warns)
    d = doc[0] if isinstance(doc, tuple) else doc
    b.sw.ActivateDoc2(path.name, False, 0)
    d = b.sw.ActiveDoc
    b.asm, b.mdoc = b.typed(d, "IAssemblyDoc"), b.typed(d, "IModelDoc2"); b.ext = b.typed(b.mdoc.Extension, "IModelDocExtension")
    b.mdoc.ViewZoomtofit2(); time.sleep(1.0)
    return doc

def positions(b):
    return {str(b.typed(c, "IComponent2").Name2).rsplit("-", 1)[0]: X._pos(b.typed, b.typed(c, "IComponent2")) for c in b.asm.GetComponents(True)}

def show_tree_status(b, shot_name):
    """feature tree with Mates expanded + status bar visible."""
    click(22, 197); time.sleep(0.6)                       # FeatureManager tab
    try:
        from pipeline.solidworks_builder import typed as _t
        fm = b.typed(b.mdoc.FeatureManager, "IFeatureManager"); r = b.typed(fm.GetFeatureTreeRootItem2(0), "ITreeControlItem")
        it = r.GetFirstChild()
        while it is not None:
            t = b.typed(it, "ITreeControlItem")
            if str(t.Text).strip() == "Mates": t.Expanded = True
            it = t.GetNext()
    except Exception as e: event("tree", f"could not expand Mates: {e}")
    time.sleep(1.0)
    ui_shot(str(SHOT / f"{shot_name}.png"))

def main(record=True):
    t0 = time.time(); R = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "blockers": []}
    b = Builder(record=record)
    expected_mates = sum(len(v) for v in b.plan["mates"].values())
    try:
        b.close_leftovers(); b.open_parts(); b.new_assembly()
        if record:
            if not b.start_recording(): raise RuntimeError("OBS recording did not start; stopping before the first insertion")
            R["recording_start"] = b.rec_start
        b.insert_all(); b.final_view(hold=5.0)
        asm_path = b.save(); R["assembly"] = str(asm_path)
        b.ext.SaveAs3(str(SHOT / "assembled_isometric.png"), 0, 1, None, None, 0, 0)
        show_tree_status(b, "assembled_tree_status")
        # --- verification gate (live, recorded)
        g1 = V.check(b, "after_build", expected_mates); g1i = V.interference(b, "after_build")
        # STEP export of the assembly
        step = OUT / "Precision_Vise.step"; e = b.ext.SaveAs3(str(step), 0, 1, None, None, 0, 0); R["step_export"] = {"path": step.name, "exists": step.is_file(), "bytes": step.stat().st_size if step.is_file() else 0}
        b.save()
        reopen(b, asm_path); b.view_iso(hold=1.0)
        g2 = V.check(b, "after_reopen", expected_mates); g2i = V.interference(b, "after_reopen")
        show_tree_status(b, "reopened_tree_status")
        R["gate_collapsed"] = {"build": {k: g1[k] for k in g1 if k not in ("components", "mate_features")}, "reopen": {k: g2[k] for k in g2 if k not in ("components", "mate_features")}}
        V.write_csv(g2["components"], extra={})
        dump(QA / "mate_features_reopened.json", g2["mate_features"])
        pre = positions(b)
        # --- exploded view phase (recording continues)
        xlog, before = X.explode_phase(b, hold=5.0)
        X.animate(b, xlog)
        b.asm.ShowExploded2(False, X.VIEW); b.view_iso(); time.sleep(1.0)
        post = positions(b)
        dpos = max(float(np.linalg.norm(post[n][0] - pre[n][0])) for n in pre); drot = max(float(np.abs(post[n][1] - pre[n][1]).max()) for n in pre)
        xlog["collapse_check"] = {"max_position_diff_mm": dpos, "max_rotation_matrix_diff": drot, "ok": dpos <= 0.01 and drot <= 1e-6, "exploded_flag": bool(b.mdoc.IsExploded())}
        typed_mv = b.typed(b.mdoc.ActiveView, "IModelView"); typed_mv.DisplayMode = 5
        show_tree_status(b, "collapsed_tree_status"); b.view_iso(hold=1.0)
        b.ext.SaveAs3(str(SHOT / "collapsed_final.png"), 0, 1, None, None, 0, 0)
        b.save()
        reopen(b, asm_path)
        names = list(b.asm.GetExplodedViewNames2("Default") or ())
        g3 = V.check(b, "after_explode_reopen", expected_mates)
        post2 = positions(b)
        d2 = max(float(np.linalg.norm(post2[n][0] - pre[n][0])) for n in pre)
        xlog["reopen"] = {"exploded_view_names": names, "persists": X.VIEW in names, "is_exploded_after_open": bool(b.mdoc.IsExploded()), "max_position_diff_mm": d2, "steps_after_reopen": int(b.typed(b.mdoc.GetConfigurationByName("Default"), "IConfiguration").GetNumberOfExplodeSteps())}
        # the view is accessible: show and collapse it once more natively, then leave the deliverable collapsed
        b.asm.ShowExploded2(True, X.VIEW); time.sleep(2.0); xlog["reopen"]["explodes_after_reopen"] = bool(b.mdoc.IsExploded())
        b.asm.ShowExploded2(False, X.VIEW); b.view_iso(); time.sleep(1.0)
        xlog["reopen"]["collapsed_again"] = not bool(b.mdoc.IsExploded())
        gi3 = V.interference(b, "after_explode_reopen")
        V.write_csv(g3["components"])
        b.final_view(hold=5.0); b.ext.SaveAs3(str(SHOT / "collapsed_final.png"), 0, 1, None, None, 0, 0)
        show_tree_status(b, "collapsed_final_tree"); time.sleep(5.0)
        b.save()
        R["gate_final"] = {k: g3[k] for k in g3 if k not in ("components", "mate_features")}
        dump(QA / "explode_step_log.json", xlog)
        dump(QA / "interference_sw_native.json", {"after_build": g1i, "after_reopen": g2i, "after_explode_reopen": gi3})
        dump(QA / "mate_log.json", {"mates": b.mate_log, "steps": b.steps})
        R["explode"] = {k: xlog[k] for k in ("step_count", "renamed_ok", "explode_lines", "explode_sketch_opened", "collapse_check", "reopen", "animation")}
    except Exception as e:      # noqa: BLE001
        R["blockers"].append(f"{type(e).__name__}: {e}"); R["traceback"] = traceback.format_exc(); event("error", f"{type(e).__name__}: {e}")
    finally:
        if record and vc.REC_OBJ is not None:
            R["recording"] = b.rec.stop(outcome="completed" if not R["blockers"] else "failed", error="; ".join(R["blockers"])[:200]); vc.REC_OBJ = None
        R["seconds"] = round(time.time() - t0, 1); dump(QA / "run_results.json", R)
    print(json.dumps({k: R.get(k) for k in ("blockers", "seconds")}, indent=1))
    return R
if __name__ == "__main__":
    main(record="--no-record" not in sys.argv)
