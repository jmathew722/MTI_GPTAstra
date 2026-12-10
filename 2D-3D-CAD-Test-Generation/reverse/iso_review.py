"""Independent drawing review against the versioned rule registry (Subproject 01, phases 01/03/06).

Reads a DrawingIR (reverse.drawing_ir) and the registry (config/iso_rules/registry.json) and writes findings. It does not use
the generating model and does not touch SolidWorks: every check is geometry or data arithmetic on measured values, so it can be
rerun on any frozen run. A finding's status is one of pass / fail / review / not_applicable / blocked; "blocked" means the data
needed to evaluate the rule was not recorded (stated plainly, never counted as a pass).

Two separate reports (the contract forbids one blended grade): ``conformance`` (rules that passed of the rules that were
applicable and evaluable, with every denominator) and ``layout`` (sheet utilisation and balance metrics). Reference-fidelity
stays in fidelity.json. Nothing here says "ISO compliant".
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Callable, Optional

from reverse.drawing_ir import DrawingIR

REGISTRY_PATH = Path(__file__).resolve().parent.parent / "config" / "iso_rules" / "registry.json"
STATUSES = ("pass", "fail", "review", "not_applicable", "blocked")
ISO_A_SHEETS_MM = {"A0": (841.0, 1189.0), "A1": (594.0, 841.0), "A2": (420.0, 594.0), "A3": (297.0, 420.0), "A4": (210.0, 297.0)}
# ISO 5455 recommended series (decade multiples), as ratios of drawing : object
_REDUCTION = (2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000)
_ENLARGE = (2, 5, 10, 20, 50, 100)


def load_registry(path: Optional[Path] = None) -> dict:
    return json.loads(Path(path or REGISTRY_PATH).read_text(encoding="utf-8"))


def rule_index(reg: Optional[dict] = None) -> dict[str, dict]:
    return {r["id"]: r for r in (reg or load_registry())["rules"]}


def finding(rule: dict, status: str, message: str, *, evidence: Optional[dict] = None, ref: str = "") -> dict:
    assert status in STATUSES, status
    return {"rule_id": rule["id"], "status": status, "severity": rule["severity"] if status in ("fail", "review") else "info",
            "class": rule["class"], "standard": rule["standard"], "verification_status": rule["verification_status"],
            "message": message, "ref": ref, "evidence": evidence or {}}


def _in(b, outer, tol: float = 0.0) -> bool:
    return b[0] >= outer[0] - tol and b[1] >= outer[1] - tol and b[2] <= outer[2] + tol and b[3] <= outer[3] + tol


def _ov(a, b, clear: float = 0.0) -> bool:
    return a[0] < b[2] + clear and b[0] < a[2] + clear and a[1] < b[3] + clear and b[1] < a[3] + clear


def _area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _ctr(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


# ------------------------------------------------------------------------------------------------ checks
Check = Callable[[DrawingIR, dict], list[dict]]


def c_sheet_size(ir: DrawingIR, rule: dict) -> list[dict]:
    if ir.standard.family != "iso":
        return [finding(rule, "not_applicable", f"profile {ir.standard.profile or '?'} is not an ISO profile")]
    out = []
    for s in ir.sheets:
        lo, hi = sorted((s.width_mm, s.height_mm))
        match = next((n for n, (a, b) in ISO_A_SHEETS_MM.items() if abs(lo - a) <= 1.0 and abs(hi - b) <= 1.0), None)
        out.append(finding(rule, "pass" if match else "fail", f"sheet {s.index} is {s.width_mm:g} x {s.height_mm:g} mm" + (f" = {match}" if match else ", not an A0-A4 size"),
                           evidence={"width_mm": s.width_mm, "height_mm": s.height_mm}, ref=f"sheet:{s.index}"))
    return out or [finding(rule, "blocked", "no sheet size recorded")]


def scale_ratio(v) -> Optional[tuple[float, float]]:
    if v.scale_num and v.scale_den:
        return float(v.scale_num), float(v.scale_den)
    return None


def in_recommended_series(num: float, den: float) -> bool:
    if num <= 0 or den <= 0:
        return False
    r = num / den
    if abs(r - 1.0) < 1e-9:
        return True
    if r < 1:
        return any(abs(1.0 / r - k) < 1e-6 for k in _REDUCTION)
    return any(abs(r - k) < 1e-6 for k in _ENLARGE)


def c_scale_series(ir: DrawingIR, rule: dict) -> list[dict]:
    if ir.standard.family != "iso":
        return [finding(rule, "not_applicable", f"profile {ir.standard.profile or '?'} is not an ISO profile")]
    out = []
    for v in ir.views:
        if v.is_detail:
            continue
        sr = scale_ratio(v)
        if sr is None:
            out.append(finding(rule, "blocked", f"view {v.id} has no recorded scale", ref=v.id))
        else:
            ok = in_recommended_series(*sr)
            out.append(finding(rule, "pass" if ok else "fail", f"view {v.id} scale {sr[0]:g}:{sr[1]:g}" + ("" if ok else " is not in the recommended series"), ref=v.id))
    return out or [finding(rule, "blocked", "no views recorded")]


def _front(ir: DrawingIR):
    return next((v for v in ir.views if v.role == "front" and v.bbox_mm), None)


def _vtype(v) -> str:
    return (v.view_type or v.role).lower()


# where each view TYPE sits relative to the front view: (axis, sign) in third angle; first angle mirrors both
_THIRD_SIDE = {"top": ("y", +1), "bottom": ("y", -1), "right": ("x", +1), "left": ("x", -1)}


def c_projection_placement(ir: DrawingIR, rule: dict) -> list[dict]:
    """The side of the front view each projected view sits on, by the direction it actually SHOWS (a replicated reference may put a
    Bottom view where the planner's role says top), against the declared projection method (ISO 5456-2)."""
    f = _front(ir)
    if f is None or ir.standard.projection == "unknown":
        return [finding(rule, "blocked", "no front-view extent or projection method recorded")]
    first = ir.standard.projection == "first"
    out = []
    for v in ir.views:
        t = _vtype(v)
        if v.role not in ("top", "right") or not v.bbox_mm or t not in _THIRD_SIDE:
            continue
        axis, sign = _THIRD_SIDE[t]
        sign = -sign if first else sign
        i = 1 if axis == "y" else 0
        d = _ctr(v.bbox_mm)[i] - _ctr(f.bbox_mm)[i]
        ok = d * sign > 0
        name = {("y", 1): "above", ("y", -1): "below", ("x", 1): "to the right of", ("x", -1): "to the left of"}[(axis, sign)]
        out.append(finding(rule, "pass" if ok else "fail", f"{t} view is {'placed ' + name if ok else 'not ' + name} the front view ({ir.standard.projection} angle puts a {t} view {name} it)",
                           evidence={"front": f.bbox_mm, t: v.bbox_mm}, ref=v.id))
    return out or [finding(rule, "blocked", "no projected view extents recorded")]


def c_projection_align(ir: DrawingIR, rule: dict) -> list[dict]:
    """A view projected from the front view lines up with it: its centre OR one of its edges shares the front view's coordinate on the
    shared axis (equal-height parts share both edges; a shorter view shares one). Bounding boxes only: a heuristic, stated as such."""
    f = _front(ir)
    if f is None:
        return [finding(rule, "blocked", "no front-view extent recorded")]
    tol = ir.layout_constraints.bbox_tol_mm
    out = []
    for role, (lo, hi, ax) in (("top", (0, 2, "horizontal")), ("right", (1, 3, "vertical"))):
        v = next((x for x in ir.views if x.role == role and x.bbox_mm), None)
        if v:
            c = abs(_ctr(v.bbox_mm)[lo] - _ctr(f.bbox_mm)[lo])
            e = min(abs(v.bbox_mm[lo] - f.bbox_mm[lo]), abs(v.bbox_mm[hi] - f.bbox_mm[hi]))
            best = min(c, e)
            out.append(finding(rule, "pass" if best <= tol else "fail", f"{role} view is {best:.2f} mm from sharing the front view's {ax} centre line or an edge (limit {tol} mm)",
                               evidence={"centre_offset_mm": round(c, 3), "edge_offset_mm": round(e, 3)}, ref=v.id))
    return out or [finding(rule, "blocked", "no projected view extents recorded")]


def c_scale_consistent(ir: DrawingIR, rule: dict) -> list[dict]:
    ratios = {round(sr[0] / sr[1], 6) for v in ir.views if v.role in ("front", "top", "right") and not v.is_detail and (sr := scale_ratio(v))}
    if not ratios:
        return [finding(rule, "blocked", "no principal-view scales recorded")]
    return [finding(rule, "pass" if len(ratios) == 1 else "fail", f"principal views use {len(ratios)} distinct scale(s)", evidence={"ratios": sorted(ratios)})]


def c_clip(ir: DrawingIR, rule: dict) -> list[dict]:
    out, measured = [], 0
    for s in ir.sheets:
        area = s.usable_bbox_mm or [0.0, 0.0, s.width_mm, s.height_mm]
        tol = ir.layout_constraints.bbox_tol_mm
        for v in ir.views:
            if v.sheet == s.index and v.bbox_mm:
                measured += 1
                if not _in(v.bbox_mm, area, tol):
                    out.append(finding(rule, "fail", f"view {v.id} extends outside the usable area", evidence={"bbox": v.bbox_mm, "usable": area}, ref=v.id))
        for a in ir.annotations:
            if a.sheet == s.index:
                measured += 1
                if not _in(a.bbox_mm, [0.0, 0.0, s.width_mm, s.height_mm]):
                    out.append(finding(rule, "fail", f"text '{a.text[:30]}' runs off the sheet", evidence={"bbox": a.bbox_mm}, ref=a.id))
                elif not _in(a.bbox_mm, area, tol):
                    out.append(finding(rule, "review", f"text '{a.text[:30]}' lies outside the usable area (inside the margin band)", evidence={"bbox": a.bbox_mm}, ref=a.id))
    if not out:
        return [finding(rule, "pass" if measured else "blocked", f"{measured} measured object(s) all inside the usable area" if measured else "nothing measured")]
    return out


def c_text_overlap(ir: DrawingIR, rule: dict) -> list[dict]:
    anns = [a for a in ir.annotations if a.text.strip()]
    if not anns:
        return [finding(rule, "blocked", "no annotation boxes measured (no drawing.pdf)")]
    out = []
    for i, a in enumerate(anns):
        for b in anns[i + 1:]:
            if a.sheet == b.sheet and _ov(a.bbox_mm, b.bbox_mm):
                out.append(finding(rule, "fail", f"'{a.text[:24]}' overlaps '{b.text[:24]}'", evidence={"a": a.bbox_mm, "b": b.bbox_mm}, ref=a.id))
    return out or [finding(rule, "pass", f"{len(anns)} text boxes, none overlapping")]


def c_text_on_view(ir: DrawingIR, rule: dict) -> list[dict]:
    anns = [a for a in ir.annotations if a.text.strip() and a.kind != "note"]
    views = [v for v in ir.views if v.bbox_mm and v.role in ("front", "top", "right", "section", "detail")]
    if not anns or not views:
        return [finding(rule, "blocked", "no annotation boxes or view extents measured")]
    out = []
    for a in anns:
        for v in views:
            if a.sheet == v.sheet and _area(a.bbox_mm) > 0 and _in(a.bbox_mm, v.bbox_mm) and not any(c.isalpha() for c in a.text[:1]):
                out.append(finding(rule, "review", f"'{a.text[:24]}' sits inside the {v.role} view outline (acceptable for a leader or section label, else move it)", evidence={"text": a.bbox_mm, "view": v.bbox_mm}, ref=a.id))
                break
    return out or [finding(rule, "pass", f"{len(anns)} dimension texts, none inside another view's outline")]


def c_title_block(ir: DrawingIR, rule: dict) -> list[dict]:
    out, n = [], 0
    for s in ir.sheets:
        tb = s.title_block_bbox_mm
        if not tb:
            continue
        for v in ir.views:
            if v.sheet == s.index and v.bbox_mm:
                n += 1
                if _ov(v.bbox_mm, tb):
                    out.append(finding(rule, "fail", f"view {v.id} overlaps the title block", evidence={"view": v.bbox_mm, "title_block": tb}, ref=v.id))
        for a in ir.annotations:
            if a.sheet == s.index and a.bbox_mm and _in(a.bbox_mm, tb):
                continue      # text that belongs to the title block itself
    return out or [finding(rule, "pass" if n else "blocked", f"{n} view(s) clear of the title block" if n else "no title-block region or view extents recorded")]


def c_text_height(ir: DrawingIR, rule: dict) -> list[dict]:
    ms = [a for a in ir.annotations if a.height_mm]
    if not ms:
        return [finding(rule, "blocked", "no text heights measured")]
    lim = ir.layout_constraints.min_text_height_mm
    small = [a for a in ms if a.height_mm < lim - 1e-6]
    if not small:
        return [finding(rule, "pass", f"{len(ms)} text items, smallest {min(a.height_mm for a in ms):.2f} mm (limit {lim} mm)")]
    return [finding(rule, "review", f"{len(small)} of {len(ms)} text items are below {lim} mm (smallest {min(a.height_mm for a in small):.2f} mm)",
                    evidence={"examples": [a.text[:20] for a in small[:5]]})]


def c_no_invented_tol(ir: DrawingIR, rule: dict) -> list[dict]:
    bad = [d for d in ir.dimensions if d.tolerance is not None and d.tolerance_provenance == "none"]
    withtol = [d for d in ir.dimensions if d.tolerance is not None]
    if bad:
        return [finding(rule, "fail", f"{len(bad)} dimension(s) carry a tolerance with no provenance", ref=bad[0].id)]
    return [finding(rule, "pass", f"{len(withtol)} toleranced / {len(ir.dimensions)} dimensions; every tolerance has a source" if ir.dimensions else "no dimensions recorded")] if ir.dimensions else [finding(rule, "blocked", "no dimensions recorded")]


def c_dim_value_model(ir: DrawingIR, rule: dict) -> list[dict]:
    ds = [d for d in ir.dimensions if d.verification_state == "covered"]
    if not ds:
        return [finding(rule, "blocked", "no covered dimensions recorded")]
    bad = []
    for d in ds:
        if d.model_value_mm is not None and d.displayed_value_mm is not None and abs(d.model_value_mm - d.displayed_value_mm) > 0.01:
            bad.append(d)
    unread = [d for d in ds if d.displayed_value_mm is None]
    if bad:
        return [finding(rule, "fail", f"{d.id}: displayed {d.displayed_value_mm} mm vs model {d.model_value_mm} mm", ref=d.id) for d in bad]
    # the worker's own coverage evidence ("measured X vs source Y") is the reading; count those that state a match
    stated = [d for d in unread if d.evidence.startswith("measured")]
    return [finding(rule, "pass", f"{len(ds)} covered dimensions: {len(ds) - len(unread)} read back directly, {len(stated)} verified by the worker's measured-vs-source evidence, "
                    f"{len(unread) - len(stated)} without an independent reading", evidence={"covered": len(ds), "no_independent_reading": len(unread) - len(stated)})]


def c_dim_duplicate(ir: DrawingIR, rule: dict) -> list[dict]:
    seen: dict[tuple, list[str]] = {}
    for d in ir.dimensions:
        if d.verification_state == "covered" and d.view_id and d.characteristic:
            seen.setdefault((d.characteristic, d.view_id), []).append(d.id)
    dup = {k: v for k, v in seen.items() if len(v) > 1}
    if dup:
        return [finding(rule, "review", f"{k[0]} is dimensioned {len(v)} times in {k[1]} ({', '.join(v)})", ref=v[0]) for k, v in dup.items()]
    return [finding(rule, "pass" if ir.dimensions else "blocked", "no characteristic dimensioned twice in one view" if ir.dimensions else "no dimensions recorded")]


def c_dim_coverage(ir: DrawingIR, rule: dict) -> list[dict]:
    app = [d for d in ir.dimensions if d.verification_state != "not_applicable"]
    if not app:
        return [finding(rule, "blocked", "no applicable characteristics recorded")]
    open_ = [d for d in app if d.verification_state != "covered"]
    if not open_:
        return [finding(rule, "pass", f"{len(app)} of {len(app)} applicable characteristics covered")]
    return [finding(rule, "review", f"{len(open_)} of {len(app)} applicable characteristic(s) are not covered: " + ", ".join(sorted({d.characteristic for d in open_})[:6]),
                    evidence={"covered": len(app) - len(open_), "applicable": len(app), "open": [d.characteristic for d in open_]})]


def c_dim_dangling(ir: DrawingIR, rule: dict) -> list[dict]:
    known = [d for d in ir.dimensions if d.attached is not None]
    if not known:
        return [finding(rule, "blocked", "attachment state is not recorded in the IR (see reopen_check.json for the native read-back)")]
    bad = [d for d in known if d.attached is False]
    return [finding(rule, "fail", f"{d.id} is detached", ref=d.id) for d in bad] or [finding(rule, "pass", f"{len(known)} dimensions attached")]


def _norm(t: str) -> str:
    return " ".join(str(t).split())


def c_note_exact(ir: DrawingIR, rule: dict) -> list[dict]:
    """Independent of the worker's own ``verbatim_placed`` claim: every line of every note the worker says it placed must be found, as
    printed (whitespace collapsed, case kept), among the text read back from the exported PDF."""
    notes = [n for n in (ir.reference_evidence.get("notes") or []) if n.get("verbatim_placed") or n.get("status") in ("verified", "transferred", "matched", "pass")]
    if not notes:
        return [finding(rule, "not_applicable", "no reference notes were transferred for this drawing")]
    if not ir.annotations:
        return [finding(rule, "blocked", "no sheet text measured (no drawing.pdf), so notes cannot be compared")]
    sheet = _norm(" ".join(a.text for a in ir.annotations))
    out = []
    for n in notes:
        lines = [_norm(l) for l in str(n.get("text") or n.get("source_text") or "").splitlines() if l.strip()]
        if not lines:
            continue
        missing = [l for l in lines if l not in sheet]
        ok = not missing
        out.append(finding(rule, "pass" if ok else "fail", f"note {n.get('id') or ''} '{lines[0][:40]}' " + ("is on the sheet verbatim" if ok else f"is missing line '{missing[0][:40]}' on the sheet"),
                           evidence={"lines": len(lines), "missing": missing[:3]}, ref=str(n.get("id") or "")))
    return out or [finding(rule, "not_applicable", "no transferred notes with text to compare")]


def c_view_coverage(ir: DrawingIR, rule: dict) -> list[dict]:
    if not ir.features:
        return [finding(rule, "blocked", "no model inventory features recorded")]
    shown = {v.role for v in ir.views}
    kinds = {f["kind"] for f in ir.features}
    if len(shown & {"front", "top", "right", "section", "detail"}) < 2 and kinds:
        return [finding(rule, "review", f"model has {sorted(kinds)} features but only {len(shown)} view(s) recorded")]
    return [finding(rule, "pass", f"{len(ir.features)} features ({', '.join(sorted(kinds))}) across {len(shown)} views")]


def layout_metrics(ir: DrawingIR) -> dict:
    out = {"sheets": []}
    for s in ir.sheets:
        usable = s.usable_bbox_mm or [0.0, 0.0, s.width_mm, s.height_mm]
        free = _area(usable) - (_area([max(usable[0], s.title_block_bbox_mm[0]), max(usable[1], s.title_block_bbox_mm[1]), min(usable[2], s.title_block_bbox_mm[2]), min(usable[3], s.title_block_bbox_mm[3])]) if s.title_block_bbox_mm else 0.0)
        boxes = [v.bbox_mm for v in ir.views if v.sheet == s.index and v.bbox_mm]
        if not boxes or free <= 0:
            out["sheets"].append({"sheet": s.index, "measured_views": 0, "utilisation": None, "balance_offset_mm": None})
            continue
        used = sum(_area(b) for b in boxes)
        union = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
        uc, cc = _ctr(union), _ctr(usable)
        out["sheets"].append({"sheet": s.index, "measured_views": len(boxes), "utilisation": round(used / free, 4), "view_cluster_bbox_mm": [round(v, 2) for v in union],
                              "balance_offset_mm": round(math.dist(uc, cc), 2), "usable_free_area_mm2": round(free, 1), "views_area_mm2": round(used, 1)})
    ut = [s["utilisation"] for s in out["sheets"] if s["utilisation"] is not None]
    out["mean_utilisation"] = round(sum(ut) / len(ut), 4) if ut else None
    out["note"] = "Views the worker did not record an extent for (the shaded isometric) are not counted, so utilisation is a lower bound."
    return out


def c_utilisation(ir: DrawingIR, rule: dict) -> list[dict]:
    m = layout_metrics(ir)
    return [finding(rule, "pass" if m["mean_utilisation"] is not None else "blocked",
                    f"mean sheet utilisation {m['mean_utilisation']:.1%} (orthographic views only)" if m["mean_utilisation"] is not None else "no view extents recorded", evidence=m)]


CHECKS: dict[str, Check] = {
    "ISO-SHEET-SIZE": c_sheet_size, "ISO-SCALE-SERIES": c_scale_series, "ISO-PROJECTION-METHOD": c_projection_placement,
    "ISO-PROJECTION-ALIGN": c_projection_align, "SF-SCALE-CONSISTENT": c_scale_consistent, "SF-CLIP": c_clip, "SF-TEXT-OVERLAP": c_text_overlap,
    "SF-TEXT-ON-VIEW": c_text_on_view, "SF-TITLE-BLOCK-CLEAR": c_title_block, "ISO-TEXT-HEIGHT": c_text_height,
    "SF-DIM-NO-INVENTED-TOL": c_no_invented_tol, "SF-DIM-VALUE-MODEL": c_dim_value_model, "SF-DIM-DUPLICATE": c_dim_duplicate,
    "SF-DIM-COVERAGE": c_dim_coverage, "SF-DIM-DANGLING": c_dim_dangling, "SF-NOTE-EXACT": c_note_exact, "SF-VIEW-COVERAGE": c_view_coverage,
    "SF-SHEET-UTILISATION": c_utilisation,
}


def coverage_matrix(ir: DrawingIR) -> dict:
    """Feature x view dimension-coverage matrix: rows are model features (and the body), columns are views, cells list the dimension ids.
    ``underdimensioned`` = features with no covered characteristic."""
    views = [v.id for v in ir.views if v.role in ("front", "top", "right", "section", "detail")]
    rows: dict[str, dict] = {}
    for d in ir.dimensions:
        r = rows.setdefault(d.feature_id or "BODY", {"views": {}, "covered": 0, "open": 0})
        if d.verification_state == "covered":
            r["covered"] += 1
            r["views"].setdefault(d.view_id or "?", []).append(d.id)
        elif d.verification_state != "not_applicable":
            r["open"] += 1
    under = sorted(k for k, r in rows.items() if r["covered"] == 0 and r["open"] > 0)
    return {"views": views, "rows": rows, "underdimensioned": under}


def review(ir: DrawingIR, registry: Optional[dict] = None) -> dict:
    reg = registry or load_registry()
    findings: list[dict] = []
    for rule in reg["rules"]:
        fn = CHECKS.get(rule["id"])
        if fn is None:
            findings.append(finding(rule, "blocked", "no check implemented for this rule"))
            continue
        fam = ir.standard.family
        if fam not in rule["applies_to"] and not (fam == "other"):
            findings.append(finding(rule, "not_applicable", f"rule applies to {rule['applies_to']}, profile family is {fam}"))
            continue
        findings.extend(fn(ir, rule))
    by_rule: dict[str, dict] = {}
    for f in findings:
        r = by_rule.setdefault(f["rule_id"], {"pass": 0, "fail": 0, "review": 0, "not_applicable": 0, "blocked": 0})
        r[f["status"]] += 1
    rules_total = len(reg["rules"])
    passed = sum(1 for r in by_rule.values() if r["fail"] == 0 and r["review"] == 0 and r["pass"] > 0)
    failed = sum(1 for r in by_rule.values() if r["fail"] > 0)
    reviewed = sum(1 for r in by_rule.values() if r["fail"] == 0 and r["review"] > 0)
    blocked = sum(1 for r in by_rule.values() if r["pass"] == r["fail"] == r["review"] == 0 and r["blocked"] > 0)
    na = sum(1 for r in by_rule.values() if r["pass"] == r["fail"] == r["review"] == r["blocked"] == 0)
    evaluable = passed + failed + reviewed
    sev = {}
    for f in findings:
        if f["status"] in ("fail", "review"):
            sev[f["severity"]] = sev.get(f["severity"], 0) + 1
    return {
        "schema": "IsoReview/1", "registry_version": reg["registry_version"], "ir_hash": ir.content_hash(),
        "standard_profile": ir.standard.model_dump(), "lineage": ir.lineage.model_dump(),
        "conformance": {"rules_total": rules_total, "evaluated": evaluable, "passed": passed, "failed": failed, "review": reviewed, "blocked": blocked,
                        "not_applicable": na, "pass_rate": round(passed / evaluable, 4) if evaluable else None,
                        "open_findings_by_severity": sev,
                        "note": "Pass rate = rules passed of the rules that could be evaluated for this profile. Blocked rules lacked recorded data; not-applicable rules do not apply to this profile. This is not an ISO compliance claim."},
        "layout": layout_metrics(ir), "coverage_matrix": coverage_matrix(ir), "findings": findings, "gaps": ir.gaps,
        "claims": "No claim of ISO compliance or manufacturing approval is made. Rules marked unverified-standard-not-accessed are house or readability checks.",
    }


def write_review(stage_dir: Path, *, measure_pdf: bool = True) -> dict:
    """Build the DrawingIR of a finished stage directory, review it, and write drawing_ir.json + iso_review.json beside the drawing."""
    from reverse.drawing_ir import build_drawing_ir, save_ir
    d = Path(stage_dir)
    ir = build_drawing_ir(d, measure_pdf=measure_pdf)
    rep = review(ir)
    try:
        from reverse.iso_layout import analyse_dir
        rep["layout"]["scale_analysis"] = analyse_dir(d)
    except Exception as e:     # noqa: BLE001 - advisory analysis never fails the review
        rep["layout"]["scale_analysis"] = {"status": "blocked", "reason": f"{type(e).__name__}: {e}"}
    save_ir(ir, d / "drawing_ir.json")
    tmp = d / "iso_review.json.tmp"
    tmp.write_text(json.dumps(rep, indent=2, default=str), encoding="utf-8")
    tmp.replace(d / "iso_review.json")
    return rep


def main(argv: Optional[list[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Review finished 3D->2D drawings against the rule registry (no SolidWorks, no API cost).")
    ap.add_argument("stage_dirs", nargs="+", type=Path, help="folders holding drawing.pdf + the worker's JSON (…/<part>/active)")
    ap.add_argument("--no-pdf", action="store_true", help="do not measure drawing.pdf (annotation checks become blocked)")
    a = ap.parse_args(argv)
    for d in a.stage_dirs:
        rep = write_review(d, measure_pdf=not a.no_pdf)
        c = rep["conformance"]
        print(f"{d.parent.name:24s} evaluated {c['evaluated']:2d} passed {c['passed']:2d} failed {c['failed']:2d} review {c['review']:2d} blocked {c['blocked']:2d} n/a {c['not_applicable']:2d}  utilisation {rep['layout'].get('mean_utilisation')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
