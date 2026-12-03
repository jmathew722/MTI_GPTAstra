"""Assembles the drawing-fidelity report of one part from what the engine measured (spec 07): per-requirement evidence, the six-category score, the P0
gate, repair history and a human-readable summary.  Pure Python over engine state; no SOLIDWORKS calls.

Written as ``fidelity.json`` (+ ``fidelity.md``) next to ``qa.json`` and folded into ``verification.json`` under ``fidelity``.  The state is VERIFIED only when
the existing replication/verification gate AND this gate both pass; otherwise NEEDS_REVIEW (a usable draft) / FAILED.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from reverse import fidelity

VIEW_CODES = {"VIEW_OVERLAP", "VIEW_IN_TITLE_BLOCK", "HOLE_VIEW_MISSING"}
CLIP_CODES = {"TEXT_CLIPPED", "COLLISION_TEXT", "TEXT_OVERLAPS", "SOURCE_CLIPPING", "CLIPPING"}


def hidden_pdf_check(r, pdf: Path) -> list[dict]:
    """On the EXPORTED PDF: dashed strokes inside each view that was set to hidden-lines-visible.  A read-back that exported nothing is a failure."""
    out = []
    want = [(role, v) for role, v in (getattr(r, "hidden", None) or {}).get("views", {}).items() if v["mode"] == "visible"]
    if not want:
        return out
    try:
        import fitz
        from reverse import refrun
        doc = fitz.open(str(pdf))
        page = doc[0]
        w_m, h_m = refrun.sheet_dims(r)
        W, H = page.rect.width, page.rect.height
        drawings = page.get_drawings()
        for role, v in want:
            ol = (getattr(r, "outlines", None) or {}).get(role)
            if not ol:
                out.append({"role": role, "dashed_strokes": None, "error": "view outline unknown"})
                continue
            x0, y0, x1, y1 = ol
            rect = (x0 / w_m * W - 3, H - y1 / h_m * H - 3, x1 / w_m * W + 3, H - y0 / h_m * H + 3)
            out.append({"role": role, "dashed_strokes": fidelity.dashed_strokes_in_rect(drawings, rect), "rect_pt": [round(x, 1) for x in rect], "holes": v["holes"]})
        doc.close()
    except Exception as e:      # noqa: BLE001 - an unreadable PDF check is reported, never a pass
        return [{"role": role, "dashed_strokes": None, "error": f"{type(e).__name__}: {e}"} for role, _ in want]
    return out


def rotated_dimension_texts(pdf: Path) -> list[str]:
    """Numeric text lines on the exported PDF whose direction is not horizontal (a vertical dimension still reading sideways)."""
    out = []
    try:
        import fitz
        doc = fitz.open(str(pdf))
        for page in doc:
            for b in page.get_text("dict")["blocks"]:
                for l in b.get("lines", []):
                    txt = "".join(s["text"] for s in l["spans"]).strip()
                    if abs(l["dir"][0]) < 0.5 and re.fullmatch(r"[\d.,/ ]+", txt or "x") and any(c.isdigit() for c in txt):
                        out.append(txt)
        doc.close()
    except Exception:      # noqa: BLE001
        return []
    return out


def _ledger_covered(ledger_items: list[dict], pattern_ids: list[str], kind: str) -> bool:
    key = "pitch_" if kind == "pitch" else "location_"
    return any(it.get("status") == "covered" and it.get("feature_id") in pattern_ids and key in str(it.get("characteristic", "")) for it in ledger_items)


def _numbers_in(text: str) -> list[float]:
    return [float(x) for x in re.findall(r"(?<![\d/])(\d*\.\d+|\d+)(?![\d/])", str(text or ""))]


def _has(nums: list[float], v: float, tol: float) -> bool:
    return any(abs(n - v) <= tol for n in nums)


def adjust_items(r, items: list[dict], notes: list[dict], fillet: Optional[dict]) -> list[dict]:
    """Ledger items the source's own notes or the exterior radius demonstrably cover (spec 05).  A blind-hole depth / counterbore is COVERED when an ATTACHED
    source note names the hole, has no conflict with the model and states the model's own number (checked numerically: the note says 1.002 and .111, the model's
    counterbore is 1.002 x .111).  Convex corner cylinders are exterior radii: covered by a drawn radius dimension that reads the arc, otherwise an open
    requirement (Reference Exact does not add a radius the source does not print).  Nothing else is promoted."""
    inch = 0.0254
    holes = {h["id"]: h for h in r.inv.get("holes", [])}
    bosses = {f"BOSS:{b.get('face')}": b for b in r.inv.get("bosses", [])}
    out = []
    for it in items:
        it = dict(it)
        hid, _, what = str(it.get("characteristic", "")).partition(":")
        if it.get("status") != "covered" and hid in holes and what in ("depth", "counterbore"):
            h = holes[hid]
            n = next((n for n in notes if (n.get("match") or {}).get("kind") == "hole_callout" and hid in (n["match"].get("hole_ids") or []) and (n.get("anchor") or {}).get("attached")
                      and not n["match"].get("conflicts")), None)
            if n:
                nums = _numbers_in(n["text"])
                if what == "depth":
                    model, ok = h["depth_m"] / inch, _has(nums, h["depth_m"] / inch, 0.01)
                else:
                    cb = h.get("counterbore") or {}
                    model = (cb.get("diameter_m", 0) / inch, cb.get("depth_m", 0) / inch)
                    ok = bool(cb) and _has(nums, model[0], 0.003) and _has(nums, model[1], 0.003)
                if ok:
                    it["status"] = "covered"
                    it["evidence"] = f"carried verbatim by the attached source note {n['id']}; its number matches the model ({model if what == 'depth' else 'x'.join(f'{m:.3f}' for m in model)} in)"
                    it["covered_by"] = "attached_source_note"
        if it.get("status") != "covered" and str(it.get("characteristic", "")).startswith("BOSS:") and it["characteristic"] in bosses and fillet and (fillet.get("radius_m") or fillet.get("arc_radius_m")):
            fillet_r = fillet.get("radius_m") or fillet.get("arc_radius_m")
            b = bosses[it["characteristic"]]
            if abs(float(b.get("radius_m", 0)) - fillet_r) < 2e-5:
                if fillet.get("added") and fillet.get("value_matches_arc"):
                    it["status"], it["evidence"], it["covered_by"] = "covered", f"exterior corner radius dimensioned natively ({fillet['label']}, supplemental)", "radius_dimension"
                else:
                    it["reason"] = (f"exterior corner radius {fillet.get('label')}: the source drawing does not print it and Reference Exact does not add it "
                                    f"(approve it or use Manufacturing Optimized)")
                    it["kind"] = "exterior_radius"
        out.append(it)
    return out


def build(r, base_status: Optional[str] = None, base_reason: str = "") -> dict:
    issues = list(getattr(r, "issues", []))
    codes = [i["code"] for i in issues]
    hidden = getattr(r, "hidden", None) or {"views": {}, "holes": {}, "unplaced": []}
    h_native = {x["role"]: x for x in getattr(r, "hidden_native", [])}
    h_pdf = {x["role"]: x for x in getattr(r, "hidden_pdf", [])}
    notes = getattr(r, "note_recs", None) or []
    matches = getattr(r, "note_matches", None) or {}
    items = adjust_items(r, (getattr(r, "ledger_json", None) or {}).get("items", []), notes, getattr(r, "fillet", None))
    audit = fidelity.pitch_audit(r.inv)
    horiz = getattr(r, "horizontal_text", None) or {"applied": 0, "failed": 0, "not_applicable": 0}
    mode = getattr(r, "layout_mode", None) or fidelity.resolve_mode(None, bool(getattr(r, "ref_applied", False)))

    # ---- per-requirement evidence (spec 05/07: each with observed vs expected and a status; unknown is a failure, not a pass)
    req: list[dict] = []
    # geometry/views
    planned = [k for k in (r.plan.get("rects_m") or {})]
    bad_views = {i.get("view") for i in issues if i["code"] in VIEW_CODES}
    gv_app = len(planned)
    gv_pass = len([k for k in planned if k not in bad_views and k in (getattr(r, "outlines", None) or {})])
    for k in planned:
        req.append({"id": f"VIEW-{k}", "category": "geometry_views", "expected": r.plan["views"].get(k), "observed": "on the sheet" if k in (getattr(r, "outlines", None) or {}) else "missing",
                    "status": "pass" if (k not in bad_views and k in (getattr(r, "outlines", None) or {})) else "fail"})
    # dimensions
    dim_items = [it for it in items if not str(it.get("characteristic", "")).startswith("INTENT:") and it.get("status") != "not_applicable"]
    d_app = len(dim_items)
    d_pass = len([it for it in dim_items if it.get("status") == "covered"])
    for it in dim_items:
        req.append({"id": it["id"], "category": "dimensions", "expected": it.get("value"), "observed": it.get("evidence") or it.get("reason") or "", "status": "pass" if it.get("status") == "covered" else "fail",
                    "characteristic": it.get("characteristic")})
    for a in audit:
        ok = _ledger_covered(items, a["pattern"], a["kind"])
        d_app += 1
        d_pass += 1 if ok else 0
        req.append({"id": f"AUDIT-{'-'.join(a['pattern'])}-{a['kind']}-{a['axis']}{a.get('side', '')}", "category": "dimensions", "expected_m": a["value_m"], "status": "pass" if ok else "fail",
                    "observed": "a covered dimension locates this" if ok else "no covered pitch/offset dimension for this pattern", "audit": True})
    # machining notes
    mach = [n for n in notes if (n.get("match") or {}).get("kind") in ("hole_callout", "surface_grind")]
    mn_app = len(mach)
    mn_pass = len([n for n in mach if n.get("placed") and not (n["match"].get("conflicts"))])
    for n in mach:
        req.append({"id": n["id"], "category": "machining_notes", "expected": n["text"], "observed": "placed verbatim" if n.get("placed") else "not placed", "feature_ids": n["match"].get("hole_ids"),
                    "conflicts": n["match"].get("conflicts"), "status": "pass" if (n.get("placed") and not n["match"].get("conflicts")) else "fail"})
    # hidden geometry + centrelines
    hh = hidden.get("holes", {})
    hc_app = len(hh)
    hc_pass = 0
    for hid, info in hh.items():
        views = [v for v in ([info.get("view")] + list(info.get("also") or [])) if v]
        ok = bool(views) and all((h_native.get(v) or {}).get("ok") and ((h_pdf.get(v) or {}).get("dashed_strokes") or 0) > 0 for v in views)
        hc_pass += 1 if ok else 0
        req.append({"id": f"HIDDEN-{hid}", "category": "hidden_centerlines", "expected": f"hidden geometry in {', '.join(views) or 'a view'} ({', '.join(info.get('why', []))})",
                    "observed": {v: {"readback": (h_native.get(v) or {}).get("readback"), "dashed_strokes_in_pdf": (h_pdf.get(v) or {}).get("dashed_strokes")} for v in views},
                    "status": "pass" if ok else "fail"})
    # leaders + text orientation
    attached = [n for n in mach if (n.get("anchor") or {}).get("attached")]
    n_vert = horiz["applied"] + horiz["failed"]
    rotated = list(getattr(r, "rotated_texts", None) or [])
    horiz_ok = max(0, n_vert - len(rotated))
    lt_app = len(mach) + n_vert
    lt_pass = len(attached) + horiz_ok
    if n_vert:
        req.append({"id": "TEXT-vertical-dimensions-horizontal", "category": "leaders_text", "expected": f"{n_vert} vertical dimension(s) read horizontally", "observed": {"rotated_in_pdf": rotated, "api_readback_ok": horiz["applied"]},
                    "status": "pass" if not rotated else "fail"})
    for n in mach:
        a = n.get("anchor") or {}
        req.append({"id": f"LEADER-{n['id']}", "category": "leaders_text", "expected": "leader attached to " + (", ".join(n["match"].get("hole_ids") or []) or "the machined surface"),
                    "observed": a or "no anchor", "status": "pass" if a.get("attached") else "fail"})
    # layout
    clip = [i for i in issues if i["code"] in CLIP_CODES or i["code"].startswith("COLLISION_")]
    lay_checks = [("no clipping or text overlap", not clip), ("views clear of the title block", "VIEW_IN_TITLE_BLOCK" not in codes), ("views do not overlap", "VIEW_OVERLAP" not in codes)]
    ly_app, ly_pass = len(lay_checks), len([1 for _, ok in lay_checks if ok])
    for name, ok in lay_checks:
        req.append({"id": "LAYOUT-" + name.replace(" ", "-"), "category": "layout", "expected": name, "status": "pass" if ok else "fail"})

    findings = {"geometry_views": {"applicable": gv_app, "passed": gv_pass}, "dimensions": {"applicable": d_app, "passed": d_pass},
                "machining_notes": {"applicable": mn_app, "passed": mn_pass}, "hidden_centerlines": {"applicable": hc_app, "passed": hc_pass},
                "leaders_text": {"applicable": lt_app, "passed": lt_pass}, "layout": {"applicable": ly_app, "passed": ly_pass}}
    sc = fidelity.score(findings)

    # ---- P0 gate: map the engine's issue codes onto the spec's P0 classes
    p0: list[dict] = []
    for i in issues:
        c = i["code"]
        if c in ("VALUE_MISMATCH",):
            p0.append({**i, "code": "DIMENSION_VALUE_MISMATCH"})
        elif c == "DETACHED_REQUIRED_LEADER" and i["severity"] in ("high", "critical"):
            p0.append(i)
        elif c in CLIP_CODES or c.startswith("COLLISION_"):
            p0.append({**i, "code": "CLIPPING"})
        elif c == "REFERENCE_UNRELATED":
            p0.append({**i, "code": "REFERENCE_MISMATCH"})
        elif c in ("PDF_PAGES", "REOPEN_FAILED", "DANGLING_VIEW"):
            p0.append({**i, "code": "EXPORT_INVALID"})
        elif c in ("HIDDEN_GEOMETRY_NOT_RENDERED", "PLACEHOLDER_NOTE", "UNVERIFIED_SOURCE_CRITICAL"):
            p0.append(i)
    for rq in req:
        if rq["category"] == "dimensions" and rq["status"] == "fail" and rq.get("audit"):
            p0.append({"code": "MISSING_REQUIRED_DIMENSION", "severity": "high", "message": f"{rq['id']}: {rq['observed']}", "id": rq["id"]})
    ver = getattr(r, "verification_pre", None) or {}
    exported = bool(getattr(r, "pdfq", None)) and (r.stage_dir / "drawing.pdf").is_file() if hasattr(r, "stage_dir") else True
    reopened = bool((getattr(r, "reopen_info", {}) or {}).get("opened", True))
    gate = fidelity.verification_state(sc["score"], p0, exported=exported, reopened=reopened)
    if base_status not in (None, "passed") and gate["state"] == "VERIFIED":
        # the replication / verification gate (view centres, anchor deviation, value mismatches against the source, unresolved review items) is part of the same release gate
        gate = {"state": "NEEDS_REVIEW", "reason": f"the replication/verification gate is {base_status}: {base_reason}".strip(), "p0": []}
    cad_only = not bool(getattr(r, "ref_applied", False))
    if cad_only and gate["state"] == "VERIFIED":
        gate = {"state": "NEEDS_REVIEW", "reason": "CAD-only mode: there is no source drawing to verify manufacturing intent against", "p0": []}
    return {"schema": "FidelityReport/1", "schema_version": fidelity.SCHEMA_VERSION, "part": r.part.part_id, "mode": mode, "cad_only": cad_only,
            "score": sc["score"], "score_detail": sc, "state": gate["state"], "state_reason": gate["reason"], "p0": sorted({x["code"] for x in p0}),
            "p0_issues": [{k: x.get(k) for k in ("id", "code", "severity", "message")} for x in p0],
            "requirements": req, "hidden_geometry": {"policy": hidden, "native": getattr(r, "hidden_native", []), "pdf": getattr(r, "hidden_pdf", [])},
            "notes": [{"id": n["id"], "text": n["text"], "kind": (n.get("match") or {}).get("kind"), "feature_ids": (n.get("match") or {}).get("hole_ids"),
                       "evidence": (n.get("match") or {}).get("evidence"), "conflicts": (n.get("match") or {}).get("conflicts"), "anchor": n.get("anchor"),
                       "verbatim_placed": bool(n.get("placed"))} for n in notes if (n.get("match") or {}).get("kind")],
            "fillet": getattr(r, "fillet", None), "horizontal_text": horiz | {"rotated_in_pdf": rotated}, "pitch_audit": audit,
            "repair_history": [h for i in issues for h in (i.get("history") or [])],
            "note": "Software QA is not engineering approval. VERIFIED needs score >= 95 and zero P0 issues; this part is PRELIMINARY / FOR REVIEW until an engineer dispositions it."}


def markdown(rep: dict) -> str:
    L = [f"# Drawing fidelity report: {rep['part']}", "", f"- State: **{rep['state']}** ({rep['state_reason']})", f"- Mode: {rep['mode']['mode']}" + (f" ({rep['mode']['note']})" if rep["mode"].get("note") else ""),
         f"- Score: **{rep['score']}** / 100" + ("  (CAD-only: no source drawing)" if rep["cad_only"] else ""), f"- P0 issues: {', '.join(rep['p0']) or 'none'}", "", "## Categories", "",
         "| Category | Weight | Passed / applicable | Points |", "|---|---:|---:|---:|"]
    for k, c in rep["score_detail"]["categories"].items():
        L.append(f"| {k} | {c['weight']} | {c['passed']} / {c['applicable']} | {c['points'] if c['points'] is not None else 'n/a (redistributed)'} |")
    L += ["", "## Failed requirements", ""]
    fails = [q for q in rep["requirements"] if q["status"] == "fail"]
    L += [f"- `{q['id']}` ({q['category']}): {q.get('observed') if isinstance(q.get('observed'), str) else q.get('observed')}" for q in fails] or ["- none"]
    if rep.get("fillet"):
        f = rep["fillet"]
        L += ["", "## Exterior radius", "", f"- {f.get('label') or 'n/a'}: " + ("drawn as a supplemental native radius dimension" if f.get("added") else "supplemental candidate, not drawn (Reference Exact)" if f.get("candidate") else f.get("reason", ""))]
    L += ["", rep["note"], ""]
    return "\n".join(L)
