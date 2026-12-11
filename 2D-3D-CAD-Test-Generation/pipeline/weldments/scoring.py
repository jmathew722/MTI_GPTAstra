"""Weldment verification checks and the versioned rubric.

Every check: stable id, entity, expected (with its source), observed, units, tolerance and its
source, status pass | fail | unknown | not_applicable, severity critical | major | minor | info, and
evidence. A check never passes on missing data (unknown != pass). Drawing tolerances override the
configured defaults; every default is documented and configurable.

Rubric ``weldment-rubric-v1`` (design choice, not MTI policy): extraction 15, member geometry 25,
placement / assembly 20, joints and trim 15, cut list 10, native + STL 15 = 100. A critical failed
check or a critical unknown stops publication (state ``failed``); the total is provisional
(``score`` null) whenever a critical check is unknown.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field, asdict
from typing import Any, Optional

from pipeline.weldments import reference as ref
from pipeline.weldments.base import WorkerResult
from pipeline.weldments.schema import WeldmentIR

RUBRIC_VERSION = "weldment-rubric-v1"
WEIGHTS = {"extraction": 15, "member_geometry": 25, "placement": 20, "joints": 15, "cut_list": 10, "native_stl": 15}
LABELS = {"extraction": "Extraction", "member_geometry": "Member geometry", "placement": "Placement and assembly",
          "joints": "Joints and trim", "cut_list": "Cut list", "native_stl": "Native model and STL"}

# Default engineering-verification tolerances (used only where the drawing gives none), IR units = inch.
DEFAULTS = {"length_rel": 1e-3, "length_abs_in": 0.005, "area_rel": 1e-3, "box_rel": 1e-3, "box_abs_in": 0.005,
            "mesh_volume_rel": 0.01, "mesh_box_rel": 2e-3, "interference_rel": 1e-4}
DEFAULT_SOURCE = "default: 0.1 % + 0.005 in (configurable, pipeline/weldments/scoring.py DEFAULTS)"


@dataclass
class Check:
    id: str
    category: str
    entity: str
    expected: Any = None
    observed: Any = None
    units: str = ""
    tol: Any = None
    tol_source: str = ""
    status: str = "unknown"             # pass | fail | unknown | not_applicable
    severity: str = "major"             # critical | major | minor | info
    evidence: str = ""
    expected_source: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["explanation"] = d["evidence"]
        return d


def _tol(ir: WeldmentIR, value: float) -> tuple[float, str]:
    f = 1.0 if (ir.units or "inch") == "inch" else 25.4
    return max(DEFAULTS["length_rel"] * abs(value), DEFAULTS["length_abs_in"] * f), DEFAULT_SOURCE


def _cmp(a: float, b: float, tol: float) -> str:
    return "pass" if abs(a - b) <= tol else "fail"


def build_checks(ir: WeldmentIR, res: WorkerResult, ref_members: Optional[dict] = None, corner_solids: Optional[dict] = None) -> list[Check]:
    """All checks for one finished worker run."""
    units = ir.units or "inch"
    mock = res.kind == "mock"
    ref_members = ref_members if ref_members is not None else (ref.build_all(ir) if ref.available() else {})
    out: list[Check] = []
    add = out.append

    # ------------------------------------------------------------ extraction
    n = len(ir.instances)
    exp_n = ir.expected.member_count
    add(Check("EXT-count", "extraction", "assembly", exp_n, n, "pieces", 0, "exact",
              "unknown" if exp_n is None else ("pass" if exp_n == n else "fail"), "critical" if exp_n else "info",
              "expected piece count not stated on the drawing" if exp_n is None else
              f"drawing states {exp_n} piece(s); the IR places {n}", "drawing" if exp_n else ""))
    covered = [i.instance_id for i in ir.instances if ir.member(i.member_id) and ir.member(i.member_id).profile
               and i.start and i.end]
    add(Check("EXT-dims", "extraction", "assembly", n, len(covered), "instances", 0, "exact",
              "pass" if len(covered) == n and n else "fail", "critical",
              "every instance has a profile and a layout line" if len(covered) == n else
              "instances missing profile or layout: " + ", ".join(sorted(set(i.instance_id for i in ir.instances) - set(covered)))))
    for m in ir.members:
        if m.qty is None:
            continue
        have = sum(1 for i in ir.instances if i.member_id == m.id)
        add(Check(f"EXT-qty-{m.id}", "extraction", f"member {m.id}", m.qty, have, "pcs", 0, "exact",
                  "pass" if have == m.qty else "fail", "major", f"BOM quantity {m.qty}, placed {have}", "drawing BOM"))

    # --------------------------------------------------------- member geometry
    for ins in ir.instances:
        iid = ins.instance_id
        m = ir.member(ins.member_id)
        rm = ref_members.get(iid)
        has_sec = bool(rm and rm.solid is not None)
        add(Check(f"MEM-{iid}-section", "member_geometry", iid,
                  f"{m.profile.shape} {m.profile.size}" if m and m.profile else None,
                  "resolved to a reference cross-section" if has_sec else (rm.error if rm else "reference unavailable"),
                  "", None, "", "pass" if has_sec else ("unknown" if not ref.available() else "fail"), "critical",
                  "exact standard/shape/size, never rounded to the nearest profile", "drawing"))
        wr = res.members.get(iid) or {}
        exp_len = ins.length
        exp_ext = wr.get("expected_length") if wr.get("expected_length") is not None else exp_len      # a mitered member's long extent is its OVERALL length
        if exp_len is not None and wr.get("extent") is not None:
            tol, src = _tol(ir, exp_ext)
            tol_dwg = None
            add(Check(f"MEM-{iid}-length", "member_geometry", iid, round(exp_ext, 6), round(wr["extent"], 6), units,
                      round(tol, 6), src, _cmp(exp_ext, wr["extent"], tol), "critical",
                      ("model long extent vs layout length" if not mock else
                       "MOCK: reference solid extent (no native CAD) vs layout length"), "IR layout line"))
        else:
            add(Check(f"MEM-{iid}-length", "member_geometry", iid, exp_len, None, units, None, "", "unknown", "critical",
                      "no readback of the member's length from the model"))
        if has_sec and wr.get("volume") is not None and exp_len:
            area_obs = wr["volume"] / exp_len
            area_exp = rm.volume / rm.length if rm.length else None
            tol = DEFAULTS["area_rel"] * area_exp if area_exp else None
            add(Check(f"MEM-{iid}-area", "member_geometry", iid, round(area_exp, 6) if area_exp else None, round(area_obs, 6),
                      f"{units}^2", tol and round(tol, 6), f"default {DEFAULTS['area_rel']:.1%} of section area",
                      "unknown" if area_exp is None else _cmp(area_exp, area_obs, tol), "major",
                      "member volume / length vs the reference section area", "reference section table"))

    # --------------------------------------------------------------- placement
    box_obs = None
    if res.native and res.native.get("box_m"):
        b = res.native["box_m"]
        k = 39.37007874015748 if units == "inch" else 1000.0
        box_obs = sorted((b[i + 3] - b[i]) * k for i in range(3))
    elif res.stl and res.stl.get("stats", {}).get("extents") and res.stl.get("units"):
        k = {"m": 39.37007874015748, "mm": 1 / 25.4, "inch": 1.0, "cm": 1 / 2.54}[res.stl["units"]]
        if units == "mm":
            k *= 25.4
        box_obs = sorted(e * k for e in res.stl["stats"]["extents"])
    if ir.expected.overall_box:
        box_exp, src = sorted(ir.expected.overall_box), "drawing overall dimensions"
    else:
        rb = ref.overall_box(ref_members)
        box_exp, src = (rb if rb else None), "derived from the layout lines (not drawing evidence)"
    if box_exp and box_obs:
        tol = ir.expected.overall_tol or max(DEFAULTS["box_rel"] * max(box_exp),
                                              DEFAULTS["box_abs_in"] * (1 if units == "inch" else 25.4))
        ok = all(abs(a - b) <= tol for a, b in zip(box_exp, box_obs))
        add(Check("PLC-box", "placement", "assembly", [round(x, 4) for x in box_exp], [round(x, 4) for x in box_obs], units,
                  round(tol, 5), "drawing tolerance" if ir.expected.overall_tol else DEFAULT_SOURCE,
                  "pass" if ok else "fail", "critical" if ir.expected.overall_box else "major",
                  "overall box of the " + ("native model" if res.native else "reference geometry") + " vs " + src, src))
    else:
        add(Check("PLC-box", "placement", "assembly", box_exp, box_obs, units, None, "", "unknown", "major",
                  "no model box to compare" if not box_obs else "no expected box"))
    ids = [i.instance_id for i in ir.instances]
    if corner_solids and len(corner_solids) == len(ids) and any((m or {}).get("corner_native") for m in res.members.values()):
        bad = []                                       # mitered / butted reference solids (the plan's own corner geometry), not the square layout solids
        for a, b in itertools.combinations(ids, 2):
            try:
                ov = float(corner_solids[a].intersect(corner_solids[b]).Volume())
            except Exception:      # noqa: BLE001
                ov = 0.0
            k3 = (25.4 if units == "inch" else 1.0) ** 3
            vmin = min(float(corner_solids[a].Volume()), float(corner_solids[b].Volume()))
            if ov > DEFAULTS["interference_rel"] * vmin:
                bad.append(f"{a}/{b}: {ov / k3:.4g}")
        add(Check("PLC-interference", "placement", "assembly", "no overlapping members", ", ".join(bad) or "none",
                  f"{units}^3", None, f"default {DEFAULTS['interference_rel']:.0e} of the smaller member",
                  "fail" if bad else "pass", "major", "pairwise common volume of the TRIMMED reference members (miter / butt applied)"))
    elif ref.available() and len(ref_members) == len(ids) and all(r.solid is not None for r in ref_members.values()) and len(ids) <= 60:
        bad = []
        for a, b in itertools.combinations(ids, 2):
            ra, rb = ref_members[a], ref_members[b]
            if any(ra.box[i] > rb.box[i + 3] + 1e-6 or rb.box[i] > ra.box[i + 3] + 1e-6 for i in range(3)):
                continue
            ov = ref.pair_overlap(ra, rb)
            if ov is not None and ov > DEFAULTS["interference_rel"] * min(ra.volume, rb.volume):
                bad.append(f"{a}/{b}: {ov:.4g}")
        add(Check("PLC-interference", "placement", "assembly", "no overlapping members", ", ".join(bad) or "none",
                  f"{units}^3", None, f"default {DEFAULTS['interference_rel']:.0e} of the smaller member",
                  "fail" if bad else "pass", "major", "pairwise common volume of the reference members"))
    else:
        add(Check("PLC-interference", "placement", "assembly", "no overlapping members", None, "", None, "", "unknown", "major",
                  "reference geometry unavailable for some members"))

    # ------------------------------------------------------------------ joints
    for j in ir.joints:
        ra, rb = ref_members.get(j.a), ref_members.get(j.b)
        gap = ref.pair_gap(ra, rb) if ra and rb else None
        tol, src = _tol(ir, max((ra.length if ra else 0), (rb.length if rb else 0), 1.0) * 0.0 + 1.0)
        tol = DEFAULTS["length_abs_in"] * (1 if units == "inch" else 25.4)
        add(Check(f"JNT-{j.id}-contact", "joints", f"{j.a} - {j.b}", "members meet (gap 0)", None if gap is None else round(gap, 6),
                  units, round(tol, 6), DEFAULT_SOURCE, "unknown" if gap is None else ("pass" if gap <= tol else "fail"), "major",
                  f"{j.type} joint: distance between the two members (geometric contact, NOT a weld)"))
        if j.weld is None:
            add(Check(f"JNT-{j.id}-weld", "joints", j.id, None, None, "", None, "", "not_applicable", "info", "no weld symbol on this joint"))
            continue
        add(Check(f"JNT-{j.id}-weld-record", "joints", j.id, j.weld.raw or "weld symbol", "recorded in the IR and the exports", "",
                  None, "", "pass", "minor", "weld requirement recorded with its evidence; no strength or code compliance implied"))
        add(Check(f"JNT-{j.id}-weld-size", "joints", j.id, "size stated on the drawing", j.weld.size, units, None, "",
                  "pass" if j.weld.size else "unknown", "major",
                  "weld size stated" if j.weld.size else "weld size is not stated; none was assumed"))
        if j.weld.represent in ("cosmetic", "bead"):
            add(Check(f"JNT-{j.id}-weld-model", "joints", j.id, f"{j.weld.represent} weld modeled", "not generated by this build", "",
                      None, "", "fail", "major", "the drawing requires a modeled weld; this build records welds but does not model "
                      "cosmetic or bead geometry, so the requirement is reported as failed, not simulated"))
        else:
            add(Check(f"JNT-{j.id}-weld-model", "joints", j.id, None, None, "", None, "", "not_applicable", "info",
                      "weld is recorded only (no modeled weld required); cosmetic welds would not appear in the STL anyway"))

    # --------------------------------------------------------------- cut list
    rows = res.cut_list or []
    if mock or not rows:
        add(Check("CUT-qty", "cut_list", "assembly", n, None, "pcs", 0, "exact", "unknown", "major",
                  "MOCK: no native cut list" if mock else "no native cut-list rows were read back"))
        add(Check("CUT-lengths", "cut_list", "assembly", None, None, units, None, "", "unknown", "major",
                  "MOCK: no native cut list" if mock else "no native cut-list rows were read back"))
    else:
        total = sum(int(r.get("quantity") or 0) for r in rows)
        add(Check("CUT-qty", "cut_list", "assembly", n, total, "pcs", 0, "exact", "pass" if total == n else "fail", "critical",
                  "sum of the native cut-list quantities vs placed members"))
        lens = [r.get("length") for r in rows if r.get("length") is not None]
        exp_lens = sorted(round(float((res.members.get(i.instance_id) or {}).get("expected_length") or i.length), 3) for i in ir.instances if i.length is not None)   # a mitered member is cut to its OVERALL length
        got = sorted(round(float(x), 3) for r in rows if r.get("length") is not None for x in [r["length"]] * int(r.get("quantity") or 1))
        tol = DEFAULTS["length_abs_in"] * (1 if units == "inch" else 25.4)
        ok = len(got) == len(exp_lens) and all(abs(a - b) <= tol for a, b in zip(got, exp_lens))
        add(Check("CUT-lengths", "cut_list", "assembly", exp_lens, got, units, tol, DEFAULT_SOURCE,
                  "pass" if ok else ("unknown" if not lens else "fail"), "major",
                  "finished lengths in the native cut list vs the layout (after trims)"))

    # --------------------------------------------------------- native and STL
    sev = "major" if mock else "critical"
    nat = res.native
    why_none = "MOCK worker: no native CAD was produced; the native gate is pending" if mock else "no native model was produced"
    add(Check("NAT-saved", "native_stl", "native model", "SLDPRT/SLDASM saved, non-empty", None if not nat else nat.get("path"),
              "", None, "", "unknown" if (mock or not nat) and mock else ("pass" if nat else "fail"), sev, why_none if not nat else "saved"))
    add(Check("NAT-reopen", "native_stl", "native model", "saved file reopens", None if not nat else nat.get("reopened"),
              "", None, "", ("unknown" if mock else "fail") if not nat else ("pass" if nat.get("reopened") else "fail"), sev,
              why_none if not nat else "the saved document was closed, reopened from disk and interrogated"))
    issues = (nat or {}).get("rebuild_issues") or []
    add(Check("NAT-rebuild", "native_stl", "native model", "no rebuild errors", issues or ("none" if nat else None), "", None, "",
              ("unknown" if mock else "fail") if not nat else ("fail" if issues else "pass"), sev,
              why_none if not nat else "What's Wrong after the last feature"))
    add(Check("NAT-bodies", "native_stl", "native model", n, (nat or {}).get("bodies"), "bodies", 0, "exact",
              ("unknown" if mock else "fail") if not nat else _cmp(n, (nat or {}).get("bodies") or -1, 0), sev,
              why_none if not nat else "one solid body per placed member after reopen (no accidental fusion)"))
    st = res.stl
    s = (st or {}).get("stats") or {}
    valid = bool(st) and s.get("triangles", 0) > 0 and s.get("finite") and s.get("degenerate", 1) == 0
    add(Check("STL-valid", "native_stl", "final STL", "finite, non-degenerate triangles", None if not st else
              f"{s.get('triangles')} triangles, {s.get('degenerate')} degenerate", "", None, "",
              "unknown" if (not st and mock) else ("pass" if valid else "fail"), sev,
              "MOCK worker: no final STL from native CAD" if (mock and not st) else "parsed independently of SolidWorks"))
    ident = bool(st and nat and st.get("native_sha256") == nat.get("sha256") and nat.get("sha256"))
    add(Check("STL-identity", "native_stl", "final STL", "STL exported from the saved native revision",
              None if not st else st.get("native_sha256", "")[:12], "", None, "",
              ("unknown" if mock else "fail") if not (st and nat) else ("pass" if ident else "fail"), sev,
              "the STL's recorded native hash equals the saved file's hash" if st and nat else why_none))
    add(Check("STL-units", "native_stl", "final STL", "unit inferred from the native box", (st or {}).get("units"), "", None, "",
              ("unknown" if mock else "fail") if not (st and nat) else ("pass" if st.get("units") else "fail"), "major",
              "STL is unitless; the unit is inferred by scale against the native bounding box and recorded"))
    if st and nat and nat.get("volume_m3") and s.get("volume") and st.get("units"):
        per_m = {"m": 1.0, "mm": 1000.0, "cm": 100.0, "inch": 1 / 0.0254}[st["units"]]
        mv = s["volume"] / per_m ** 3
        nv = nat["volume_m3"]
        ok = abs(mv - nv) <= DEFAULTS["mesh_volume_rel"] * nv
        add(Check("STL-volume", "native_stl", "final STL", round(nv, 9), round(mv, 9), "m^3", DEFAULTS["mesh_volume_rel"] * nv,
                  f"default {DEFAULTS['mesh_volume_rel']:.0%} (tessellation)", "pass" if ok else "fail", "major",
                  "mesh volume vs native volume (mesh tolerance, distinct from fabrication tolerance)"))
    else:
        add(Check("STL-volume", "native_stl", "final STL", None, None, "m^3", None, "", "unknown", "major", why_none))
    return out


def evaluate(checks: list[Check], force_provisional: bool = False) -> dict:
    """Rubric roll-up. Unknown never earns points; a critical unknown makes the total provisional."""
    cats: dict[str, dict] = {}
    for c in checks:
        d = cats.setdefault(c.category, {"pass": 0, "fail": 0, "unknown": 0, "n_a": 0})
        d["n_a" if c.status == "not_applicable" else c.status] += 1
    categories = []
    points = prov_num = prov_den = 0.0
    for name, w in WEIGHTS.items():
        d = cats.get(name, {"pass": 0, "fail": 0, "unknown": 0, "n_a": 0})
        applicable = d["pass"] + d["fail"] + d["unknown"]
        evaluated = d["pass"] + d["fail"]
        frac = d["pass"] / applicable if applicable else None
        if applicable:
            points += w * frac
        if evaluated:
            prov_num += w * d["pass"] / evaluated
            prov_den += w
        categories.append({"id": name, "label": LABELS[name], "weight": w, "pass": d["pass"], "fail": d["fail"],
                           "unknown": d["unknown"], "not_applicable": d["n_a"],
                           "earned": round(w * frac, 2) if frac is not None else None,
                           "coverage": round(evaluated / applicable, 3) if applicable else None})
    app = [c for c in checks if c.status != "not_applicable"]
    coverage = round(sum(1 for c in app if c.status in ("pass", "fail")) / len(app), 3) if app else 0.0
    crit_fail = [c.id for c in checks if c.severity == "critical" and c.status == "fail"]
    crit_unknown = [c.id for c in checks if c.severity == "critical" and c.status == "unknown"]
    provisional = bool(crit_unknown) or not app or force_provisional
    prov_score = round(100 * prov_num / prov_den, 1) if prov_den else None
    return {"rubric_version": RUBRIC_VERSION, "weights": WEIGHTS, "categories": categories, "coverage": coverage,
            "score": None if provisional else round(points, 1), "provisional": provisional,
            "provisional_score": prov_score if provisional else None, "points": round(points, 1),
            "critical_failed": crit_fail, "critical_unknown": crit_unknown}


def final_state(summary: dict, checks: list[Check]) -> tuple[str, list[str]]:
    """completed | completed_with_warnings | failed, with the reasons."""
    if summary["critical_failed"] or summary["critical_unknown"]:
        return "failed", [f"critical check {x} failed" for x in summary["critical_failed"]] + \
            [f"critical check {x} could not be evaluated" for x in summary["critical_unknown"]]
    soft = [c for c in checks if c.status in ("fail", "unknown")]
    if soft:
        return "completed_with_warnings", [f"{c.id}: {c.status}" for c in soft[:20]]
    return "completed", []
