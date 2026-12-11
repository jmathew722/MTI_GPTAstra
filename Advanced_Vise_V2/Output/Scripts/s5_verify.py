"""Verification gate: mates, component status, interference, STEP export, reopen persistence."""
from __future__ import annotations
import csv, time
import numpy as np
from vise_common import *
CONSTR = {1: "unknown", 2: "underconstrained", 3: "fully constrained", 4: "overconstrained", 5: "no solution", 6: "invalid", 7: "autosolve off"}
def mate_features(b):
    out = []; f = b.mdoc.FirstFeature()
    while f is not None:
        ft = b.typed(f, "IFeature")
        if str(ft.GetTypeName2()) == "MateGroup":
            s = ft.GetFirstSubFeature()
            while s is not None:
                sf = b.typed(s, "IFeature")
                out.append({"name": str(sf.Name), "type": str(sf.GetTypeName2()), "error_code": int(sf.GetErrorCode2()[0] if isinstance(sf.GetErrorCode2(), tuple) else sf.GetErrorCode2()), "suppressed": bool(sf.IsSuppressed())})
                s = sf.GetNextSubFeature()
        f = ft.GetNextFeature()
    return out
def components(b):
    rows = []
    for c in b.asm.GetComponents(True):
        tc = b.typed(c, "IComponent2")
        try: st = int(tc.GetConstrainedStatus())
        except Exception: st = 1
        try: dof = tc.GetRemainingDOFs()
        except Exception: dof = None
        rows.append({"component": str(tc.Name2), "fixed": bool(tc.IsFixed()), "suppressed": bool(tc.IsSuppressed()), "constrained_status_enum": st, "constrained_status": CONSTR.get(st, str(st))})
    return sorted(rows, key=lambda r: r["component"])
def interference(b, label):
    b.mdoc.ClearSelection2(True)
    mgr = b.typed(b.asm.InterferenceDetectionManager, "IInterferenceDetectionMgr")
    mgr.TreatCoincidenceAsInterference = False; mgr.TreatSubAssembliesAsComponents = True; mgr.IncludeMultibodyPartInterferences = True
    mgr.MakeInterferingPartsTransparent = False; mgr.ShowIgnoredInterferences = False; mgr.UseTransform = False
    ifs = mgr.GetInterferences() or (); res = []
    for i in ifs:
        ii = b.typed(i, "IInterference")
        res.append({"volume_mm3": float(ii.Volume) * 1e9, "components": [str(b.typed(c, "IComponent2").Name2) for c in (ii.Components or ())]})
    n = mgr.GetInterferenceCount(); mgr.Done()
    return {"label": label, "count_reported": int(n), "interferences": res, "treat_coincidence_as_interference": False}
def check(b, label, expect_mates, expect_comps=24):
    b.mdoc.ForceRebuild3(False); b.asm.ResolveAllLightweight()
    mf = mate_features(b); cs = components(b)
    bad = [m for m in mf if m["error_code"] != 0 or m["suppressed"]]
    nonbase = [c for c in cs if not c["fixed"]]
    res = {"label": label, "mate_count": len(mf), "expected_mates": expect_mates, "mates_with_error_or_suppressed": bad,
           "component_count": len(cs), "fixed_components": [c["component"] for c in cs if c["fixed"]],
           "not_fully_constrained": [c["component"] for c in nonbase if c["constrained_status_enum"] != 3],
           "mate_features": mf, "components": cs}
    res["pass"] = (len(mf) == expect_mates and not bad and len(cs) == expect_comps and res["fixed_components"] == ["01_Base-1"] and not res["not_fully_constrained"])
    event("verify", f"{label}: mates {len(mf)}/{expect_mates}, bad {len(bad)}, fixed {res['fixed_components']}, not fully constrained {res['not_fully_constrained']} -> {'PASS' if res['pass'] else 'FAIL'}")
    return res
def write_csv(rows, extra=None):
    with open(QA / "component_status.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["component", "fixed", "constrained_status", "enum", "mates", "evidence"])
        for r in rows:
            n = r["component"].rsplit("-", 1)[0]; mm = (extra or {}).get(n, [])
            w.writerow([r["component"], r["fixed"], r["constrained_status"], r["constrained_status_enum"], "; ".join(mm), "IComponent2.GetConstrainedStatus (swFullyConstrained=3) after rebuild + reopen; IsFixed only for the base"])
