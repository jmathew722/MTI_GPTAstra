"""Probe IDrawingDoc.AutoDimension on a COPY of a generated drawing (API validation for spec 02 'auto dimension').

    python tools/probe_autodim.py <drawing.slddrw> <out_dir>

Opens the copy silently, counts display dimensions per view, calls AutoDimension(swAutodimEntitiesAll, Baseline/Below, Baseline/Right) on the first
projected view, counts again, saves nothing over the source. Result JSON is printed.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    src, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    cp = out / "autodim_probe.slddrw"
    shutil.copyfile(src, cp)
    import pythoncom
    pythoncom.CoInitialize()
    from reverse import worker
    s = worker.CadSession()
    s.connect()
    app = s.typed(s.app, "ISldWorks")
    import win32com.client as w
    from win32com.client import VARIANT
    r_ = app.OpenDoc6(str(cp), 3, 1, "", 0, 0)
    doc = r_[0] if isinstance(r_, tuple) else r_
    res = {"opened": doc is not None, "err": r_[1] if isinstance(r_, tuple) else None}
    if doc is None:
        print(json.dumps(res))
        return 1
    try:
        dr = s.typed(doc, "IDrawingDoc")
        def count():
            n = 0
            views = []
            v = s.typed(dr.GetFirstView(), "IView")      # sheet
            v = v.GetNextView() if v else None
            while v is not None:
                vv = s.typed(v, "IView")
                d = vv.GetFirstDisplayDimension()
                k = 0
                while d is not None:
                    k += 1
                    d = s.typed(d, "IDisplayDimension").GetNext3()
                views.append({"name": vv.Name, "dims": k})
                n += k
                v = vv.GetNextView()
            return n, views
        before = count()
        res["before"] = before
        mdl = s.typed(doc, "IModelDoc2")
        names = [x["name"] for x in before[1]]
        target = next((n for n in names if "Drawing View" in n), None)
        res["target"] = target
        if target:
            mdl.ClearSelection2(True)
            ok = mdl.Extension.SelectByID2(target, "DRAWINGVIEW", 0, 0, 0, False, 0, None, 0)
            res["selected"] = bool(ok)
            r = dr.AutoDimension(1, 1, -1, 1, 1)
            res["call_returned"] = r
        res["after"] = count()
    except Exception as e:      # noqa: BLE001
        res["exception"] = repr(e)
    finally:
        app.CloseDoc(doc.GetTitle)
    (out / "autodim_probe.json").write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    print(json.dumps(res, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
