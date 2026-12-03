"""Probe how SOLIDWORKS 2025 makes a linear dimension's text horizontal (spec 05 API validation).  Creates a throw-away drawing from a generated template on a copy of
a part, adds one vertical dimension, tries the document preference values and the per-dimension calls, and prints every read-back.

    python tools/probe_dimtext.py <part.sldprt> <template.drwdot>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    part, tpl = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    import pythoncom
    pythoncom.CoInitialize()
    from reverse import worker
    s = worker.CadSession()
    s.connect()
    T = s.typed
    app = T(s.app, "ISldWorks")
    out: dict = {"prefs": {}}
    mdl = T(app.NewDocument(str(tpl), 12, 0.4318, 0.2794), "IModelDoc2")
    drw = T(mdl, "IDrawingDoc")
    ext = T(mdl.Extension, "IModelDocExtension")
    try:
        v = drw.CreateDrawViewFromModelView3(str(part), "*Top", 0.2, 0.15, 0)
        mdl.ClearSelection2(True)
        tv = T(v, "IView")
        tv.ScaleDecimal = 1.0
        ol = [float(x) for x in tv.GetOutline()]
        ents = tv.GetVisibleEntities2(None, 1) or ()
        lines = []
        for e in ents:
            te = T(e, "IEdge")
            cv = T(te.GetCurve(), "ICurve")
            if cv.IsLine():
                p = te.GetCurveParams2()
                lines.append((e, p))
        # the left silhouette edge: select and add a vertical dimension
        left = min(lines, key=lambda t: min(t[1][0], t[1][3]))
        T(left[0], "IEntity").Select4(False, None)
        dd = mdl.AddVerticalDimension2(ol[0] - 0.02, (ol[1] + ol[3]) / 2, 0)
        out["created"] = dd is not None
        td = T(dd, "IDisplayDimension")
        out["initial"] = {"type": int(td.GetType()), "broken": int(td.GetBrokenLeader2()), "use_doc": bool(td.GetUseDocBrokenLeader()), "offset": bool(td.OffsetText), "solid": bool(td.SolidLeader), "brokenp": bool(td.BrokenLeader)}
        for val in range(0, 6):
            try:
                out["prefs"][f"372={val}"] = {"set": bool(ext.SetUserPreferenceInteger(372, 0, val)), "get": int(ext.GetUserPreferenceInteger(372, 0))}
            except Exception as e:      # noqa: BLE001
                out["prefs"][f"372={val}"] = repr(e)
        steps = {}
        for name, fn in (("OffsetText", lambda: setattr(td, "OffsetText", True)), ("SolidLeader", lambda: setattr(td, "SolidLeader", True)), ("BrokenLeader", lambda: setattr(td, "BrokenLeader", True)),
                         ("CenterText", lambda: setattr(td, "CenterText", False))):
            try:
                fn()
                steps[name] = "ok"
            except Exception as e:      # noqa: BLE001
                steps[name] = repr(e)
        for m in (1, 2, 3, 4):
            try:
                steps[f"SetBrokenLeader2({m})"] = {"ret": td.SetBrokenLeader2(False, m), "get": int(td.GetBrokenLeader2())}
            except Exception as e:      # noqa: BLE001
                steps[f"SetBrokenLeader2({m})"] = repr(e)
        out["steps"] = steps
        an = T(td.GetAnnotation(), "IAnnotation")
        out["annotation_angle_props"] = {k: str(getattr(an, k, "n/a")) for k in ("Angle",) if hasattr(an, k)}
        out["position_before"] = [float(x) for x in an.GetPosition()]
        # try moving the text away from the dimension line (a custom text position)
        an.SetPosition2(out["position_before"][0] - 0.03, out["position_before"][1] + 0.02, 0)
        out["position_after"] = [float(x) for x in an.GetPosition()]
        out["broken_after_move"] = int(td.GetBrokenLeader2())
        try:
            mdl.EditRebuild3()
        except Exception:      # noqa: BLE001
            pass
        pdf = ROOT.parent / "outputs" / "v2work" / "dimtext_probe.pdf"
        pdf.unlink(missing_ok=True)
        exp = app.GetExportFileData(1)
        T(exp, "IExportPdfData").ViewPdfAfterSaving = False
        ext.SaveAs3(str(pdf), 0, 1, exp, None, 0, 0)
        out["pdf"] = str(pdf)
    except Exception as e:      # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {e}"
    finally:
        try:
            mdl.SetSaveFlag()
            app.CloseDoc(str(mdl.GetTitle()))
        except Exception:      # noqa: BLE001
            pass
    print(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
