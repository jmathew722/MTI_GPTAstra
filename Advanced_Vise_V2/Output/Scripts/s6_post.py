"""Post-construction QA: exact B-rep interference, exported STEP re-import, holdout comparison with Reference (opened only now)."""
from vise_common import *
import itertools, numpy as np, cadquery as cq
from scipy.optimize import linear_sum_assignment
plan = load(QA / "mate_plan.json"); order = plan["order"]; pose = plan["poses_design_mm"]
sh = {n: cq.importers.importStep(str(IN / f"{n}.step")).val().translate(cq.Vector(*pose[n])) for n in order}
bb = {n: sh[n].BoundingBox() for n in order}
pairs = []; cont = []
for p, q in itertools.combinations(order, 2):
    a, b = bb[p], bb[q]
    if a.xmin <= b.xmax + 1e-6 and b.xmin <= a.xmax + 1e-6 and a.ymin <= b.ymax + 1e-6 and b.ymin <= a.ymax + 1e-6 and a.zmin <= b.zmax + 1e-6 and b.zmin <= a.zmax + 1e-6:
        v = sh[p].intersect(sh[q]).Volume(); d = sh[p].distTo(sh[q]) if hasattr(sh[p], "distTo") else None
        pairs.append({"a": p, "b": q, "intersection_mm3": round(v, 6)})
        if v <= 1e-3: cont.append([p, q])
bad = [x for x in pairs if x["intersection_mm3"] > 1e-3]
sw = load(QA / "interference_sw_native.json")
dump(QA / "interference_report.json", {"method_exact_brep": "OCC B-rep common volume of every pair at the planned (and SolidWorks-read-back verified, 0.0000 mm) poses; threshold 0.001 mm3", "pairs_checked_with_overlapping_bbox": len(pairs), "positive_intersections": bad, "contact_pairs_zero_volume": len(cont), "contact_pairs": cont,
    "solidworks_interference_detection": {k: {"count": v["count_reported"], "interferences": v["interferences"], "coincidence_treated_as_interference": False} for k, v in sw.items()}, "no_unintended_interference": (not bad) and all(v["count_reported"] == 0 for v in sw.values())})
print("interference positive:", len(bad), "contacts", len(cont))
# ---- exported STEP re-import
st = cq.importers.importStep(str(OUT / "Precision_Vise.step")); solids = st.val().Solids()
vol_ours = sum(sh[n].Volume() for n in order)
step_chk = {"solids": len(solids), "volume_mm3": sum(s.Volume() for s in solids), "expected_volume_mm3": vol_ours, "ok": len(solids) == 24 and abs(sum(s.Volume() for s in solids) - vol_ours) / vol_ours < 1e-4}
print("step", step_chk)
# ---- holdout comparison (Reference opened only now, after construction)
ref = cq.importers.importStep(str(REF / "Vise.step")).val().Solids()
print("reference solids", len(ref))
rv = [s.Volume() for s in ref]; rc = [np.array(s.Center().toTuple()) for s in ref]
ours_c = {n: np.array(sh[n].Center().toTuple()) for n in order}; ours_v = {n: sh[n].Volume() for n in order}
# datum: base centroid in each model; remaining differences reported per component
bi = int(np.argmin([abs(v - ours_v["01_Base"]) for v in rv])); 
cost = np.array([[abs(ours_v[n] - rv[j]) / ours_v[n] * 1e3 + np.linalg.norm((ours_c[n] - ours_c["01_Base"]) - (rc[j] - rc[bi])) for j in range(len(ref))] for n in order])
r, c = linear_sum_assignment(cost); rows = []
for i, j in zip(r, c):
    n = order[i]; d = (ours_c[n] - ours_c["01_Base"]) - (rc[j] - rc[bi]); rows.append({"part": n, "ref_index": int(j), "volume_rel_diff": float(abs(ours_v[n] - rv[j]) / ours_v[n]), "centroid_delta_mm": [round(float(x), 4) for x in d], "norm_mm": round(float(np.linalg.norm(d)), 4)})
cmp_ = {"reference": "Reference/Vise.step (holdout, opened after construction)", "datum": "base centroid", "assignment": "volume + relative centroid (Hungarian)", "reference_solids": len(ref), "rows": rows, "max_norm_mm": max(x["norm_mm"] for x in rows), "all_within_0.05mm": all(x["norm_mm"] < 0.05 for x in rows)}
dump(QA / "reference_comparison.json", {"step_reimport": step_chk, **cmp_}); print("ref max delta", cmp_["max_norm_mm"], cmp_["all_within_0.05mm"])
for x in sorted(rows, key=lambda x: -x["norm_mm"])[:6]: print(x)
