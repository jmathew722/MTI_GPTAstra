"""Blind-hole depth / counterbore evidence from the hole callout the drawing itself prints (measured on the exported PDF).

A Hole Wizard hole's native callout (``AddHoleCallout2``) reads like "Ø0.250 depth 0.313" or "Ø0.250 depth 0.313 cbore Ø0.500 depth 0.200": the depth is part of
the annotation.  The dimensioner cannot read that text back natively, so such a hole stays ``review_required`` (never silently passed).  This module closes it with MEASURED
evidence: in the exported PDF, the number equal to the model's depth must sit in the same callout as the number equal to the hole diameter (a text within ``SAME_CALLOUT_M``
of the diameter token), near the callout's native position.  A plain cut-extrude hole prints only its diameter, so no depth token exists and the item stays open.

Nothing is inferred: a coincidence needs the diameter token AND the depth token side by side, both equal to the MODEL's numbers within display precision.
Spec: docs/superpowers/specs/2026-12-10-dq-lane-solver-and-coverage-design.md (section 2.3, "callout evidence").
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

NEAR_CALLOUT_M = 0.075        # a callout's text may sit up to 75 mm from its native anchor
SAME_CALLOUT_M = 0.020        # depth and diameter tokens of ONE callout are within 20 mm of each other
_NUM = re.compile(r"(?<![0-9.])(\d+\.\d+)(?![0-9])")


def _fmt(value_m: float, units: str) -> float:
    return value_m / 0.0254 if units == "inch" else value_m * 1000.0


def _tol(units: str) -> float:
    return 0.0006 if units == "inch" else 0.006       # half a unit of the last displayed digit (0.001 in / 0.01 mm) plus rounding


def _tokens(texts: list) -> list[tuple[float, float, float]]:
    """[(value, cx_m, cy_m)] for every decimal number in the PDF text (a line may hold several: 'Ø 0.250  0.313')."""
    out = []
    for t in texts:
        found = _NUM.findall(t.text)
        if not found:
            continue
        cx, cy = t.center
        for i, v in enumerate(found):
            # spread several numbers of one text line across its width so their positions differ
            frac = (i + 0.5) / len(found)
            out.append((float(v), t.x0 + (t.x1 - t.x0) * frac, cy))
    return out


def _near(tokens: list, value: float, units: str, anchor: Optional[tuple[float, float]], radius: float) -> list[tuple[float, float, float]]:
    tol = _tol(units)
    return [t for t in tokens if abs(t[0] - value) <= tol and (anchor is None or ((t[1] - anchor[0]) ** 2 + (t[2] - anchor[1]) ** 2) ** 0.5 <= radius)]


def _pair(tokens: list, a: float, b: float, units: str, anchor) -> Optional[str]:
    """A token equal to ``a`` and a token equal to ``b`` within SAME_CALLOUT_M of each other, near ``anchor``."""
    ta = _near(tokens, a, units, anchor, NEAR_CALLOUT_M)
    tb = _near(tokens, b, units, anchor, NEAR_CALLOUT_M + SAME_CALLOUT_M)
    for x in ta:
        for y in tb:
            if x is not y and ((x[1] - y[1]) ** 2 + (x[2] - y[2]) ** 2) ** 0.5 <= SAME_CALLOUT_M:
                return f"{x[0]:.3f} and {y[0]:.3f}" if units == "inch" else f"{x[0]:.2f} and {y[0]:.2f}"
    return None


def apply(ledger: dict, inv: dict, annotations: list[dict], pdf: Path, units: str) -> int:
    """Mark ``H:depth`` / ``H:counterbore`` items covered when the exported callout prints the model's numbers. Returns the number of items changed."""
    from reverse import layout, qa
    items = ledger.get("items") or []
    todo = [i for i in items if i.get("status") == "review_required" and str(i.get("characteristic", "")).split(":")[-1] in ("depth", "counterbore", "counterbore_depth")
            and str(i.get("feature_id", "")).startswith("H")]
    if not todo or not Path(pdf).is_file():
        return 0
    pages = layout.measure_pdf(Path(pdf))
    if not pages:
        return 0
    tokens = _tokens(pages[0].texts)
    holes = {h["id"]: h for h in inv.get("holes", [])}
    pos = {a["id"]: a.get("position") for a in annotations if a.get("position")}
    changed = 0
    for it in todo:
        h = holes.get(it.get("feature_id"))
        if h is None:
            continue
        diam_item = next((j for j in items if j.get("feature_id") == h["id"] and str(j.get("characteristic", "")).endswith(":diameter") and j.get("annotation_id")), None)
        anchor = None
        if diam_item is not None and pos.get(diam_item["annotation_id"]):
            p = pos[diam_item["annotation_id"]]
            anchor = (float(p[0]), float(p[1]))
        if anchor is None:
            continue
        what = str(it["characteristic"]).split(":")[-1]
        d_small = _fmt(h["diameter_m"], units)
        found = None
        if what == "depth" and not h["through"]:
            found = _pair(tokens, d_small, _fmt(h["depth_m"], units), units, anchor)
        elif what in ("counterbore", "counterbore_depth") and h.get("counterbore"):
            cb = h["counterbore"]
            if "depth_m" in cb:
                f1 = _pair(tokens, _fmt(cb["diameter_m"], units), _fmt(cb["depth_m"], units), units, anchor)
                found = f1
        if found:
            it["status"] = "covered"
            it["annotation_id"] = diam_item["annotation_id"]
            it["reason"] = ""
            it["evidence"] = f"the exported callout prints the model's {what.replace('_', ' ')} (PDF text {found}) next to the hole's diameter"
            changed += 1
    if changed:
        ledger["coverage"] = qa.coverage_from_items(ledger["items"])
    return changed
