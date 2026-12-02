"""Callout defaults (spec docs/superpowers/specs/2026-10-28-callout-defaults-design.md).

The planner leaves a feature ``unresolved`` when the drawing doesn't settle it, but it still
writes the feature's full geometry. For the recurring vague callouts (".030 R MAX", "C/R",
"BREAK ALL SHARP CORNERS", a tap with a thread depth only) these rules give the documented
answer instead of skipping the feature. The rule values were measured from MTI's own models of the
audit parts. Every rule applied is recorded on the feature (``DEFAULT Dn`` in its justification)
and returned for the report. A default sets a size, never a position (CLAUDE.md rule 6).

    plan, applied = apply_defaults(plan, dims)

``MTI_CALLOUT_DEFAULTS=0`` turns the rules off (every vague callout stays a question).
"""
from __future__ import annotations

import os
import re
from typing import Optional

from pipeline.ir.expr import ExprError, evaluate
from pipeline.ir.model import CSINK_ANGLE_DEFAULT, BuildPlan, EdgeOp, Hole, edge_selector

TINY_BREAK = 0.010          # inch; at or below this an edge break is not modelled (D2)
TAP_EXTRA_PITCHES = 5       # drill depth beyond the thread (D5): MTI's #10-32 x .38 holes are .536 deep

_R_MAX = re.compile(r"\bR\.?\s*MAX|RADI(?:I|US)\b.*\bMAX", re.I)
_C_OR_R = re.compile(r"\bC\s*/\s*R\b", re.I)
_GENERAL_OR_TYP = re.compile(r"\bALL\s+CHAMFERS\b|\bTYP\b", re.I)
_TAP_DEPTH = re.compile(r"(?:TAP|THD|TH'D)\b[^0-9.]*?(\d*\.\d+|\d+)\s*(?:DEEP|DP)\b", re.I)
_THREAD = re.compile(r"(M\d+(?:\.\d+)?(?:\s*[xX×]\s*\d+(?:\.\d+)?)?|#?\d+(?:/\d+)?-\d+|\.\d+-\d+)")


def enabled() -> bool:
    return os.environ.get("MTI_CALLOUT_DEFAULTS", "1") != "0"


def _value(expr, dims: dict[str, float]) -> Optional[float]:
    try:
        return evaluate(expr, dims).value
    except (ExprError, KeyError, TypeError, ValueError):
        return None


def _text(f) -> str:
    return " ".join(f.source_callouts)


def _flag(f, rule: str, note: str) -> str:
    return (f.justification + " " if f.justification else "") + f"DEFAULT {rule}: {note}"


def _thread(text: str) -> Optional[str]:
    """First thread size in a callout, written the way parse_thread reads it ("8-32" -> "#8-32")."""
    m = _THREAD.search(text.upper())
    if not m:
        return None
    t = m.group(1).replace(" ", "")
    if re.fullmatch(r"\d+-\d+", t) and int(t.split("-")[0]) <= 12:   # numbered screw size
        t = "#" + t
    return t


def _pitch_expr(thread: str) -> Optional[str]:
    """TAP_EXTRA_PITCHES pitches as an expression: inch "5 / tpi", metric "5 * pitch" (mm parts)."""
    m = re.fullmatch(r"M\d+(?:\.\d+)?[xX×](\d+(?:\.\d+)?)", thread)
    if m:
        return f"{TAP_EXTRA_PITCHES} * {m.group(1)}"
    m = re.search(r"-(\d+)$", thread)
    return f"{TAP_EXTRA_PITCHES} / {m.group(1)}" if m else None


def _edge(f: EdgeOp, dims) -> tuple[Optional[EdgeOp], str] | None:
    """(new feature or None to drop it, report note), or None when no rule applies."""
    text, size = _text(f), _value(f.size, dims)
    if not size:
        return None, "D4 not modelled: edge break with no printed size"
    if size <= TINY_BREAK:
        return None, f"D2 not modelled: {size:g} break is at or below {TINY_BREAK:g}"
    if _R_MAX.search(text) and not _C_OR_R.search(text):
        note = f"D1 fillet at the max value {size:g}"
        return f.model_copy(update={"status": "planned", "operation": "fillet",
                                    "justification": _flag(f, "D1", "max-only radius built at the max value")}), note
    if _C_OR_R.search(text):
        note = f"D3 chamfer {size:g} x 45 (C/R)"
        return f.model_copy(update={"status": "planned", "operation": "chamfer", "angle": "45",
                                    "justification": _flag(f, "D3", "chamfer-or-radius built as a 45 deg chamfer")}), note
    if _GENERAL_OR_TYP.search(text):
        note = f"D7 {f.operation} {size:g} on the {len(f.edges)} planned edge(s)"
        return f.model_copy(update={"status": "planned",
                                    "justification": _flag(f, "D7", "general/TYP callout applied to the planned edges")}), note
    return None


_CSINK_FOR = re.compile(r"\bFOR\s+(#\s?\d+|\d+/\d+|\d*\.\d+|M\d+(?:\.\d+)?)", re.I)
_SHCS = re.compile(r"S\.?\s*H\.?\s*C\.?\s*S\b|SOC(?:KET|\.)?\s*HD\.?\s*CAP|SOC(?:KET|\.)?\s*HEAD\s*CAP", re.I)


# The planner's own words that a hole's PLACEMENT is still open (start face, centers): D10 fills
# sizes only, so such a hole stays unresolved (CLAUDE.md rule 6). A050411E (2026-11-02): "which
# ... countersunk face", "Zero coordinates ... placeholders" for four unlocated holes.
# A start-face question holds every hole of the same callout (they share the face); a location
# question holds only its own hole.
_FACE_Q = re.compile(r"\b(?:which|provisional)\b[^.?]*\b(?:face|side)\b"
                     r"|\b(?:face|side)\b[^.?]*\b(?:provisional|pending|unknown)\b", re.I)
_PLACEMENT_Q = re.compile(
    r"\bunlocated\b|\b(?:locations?|positions?|coordinates?|centers?)\b[^.]*\b(?:placeholders?|unknown|missing)\b"
    r"|\b(?:provide|missing)\b[^.]*\b(?:locations?|positions?|coordinates?|centers?)\b|" + _FACE_Q.pattern, re.I)


def _csink_callout(f) -> str:
    """The source callout a countersink is "FOR" (the D10 grouping key), or ''."""
    return next((c for c in f.source_callouts if _CSINK_FOR.search(c)), "")


def _csink(f: Hole, dims, units: str, open_callouts: frozenset = frozenset()) -> tuple[Hole, str] | None:
    """D10: a countersink "FOR" a named screw with no printed diameter ("C'SINK FOR #10 FLAT HD
    SCR", "DR. & C'SINK FOR .250 FLAT HD. SCR.") gets MTI's countersink diameter for that screw
    (Std 202.02.0003, local table only; flat head by default, the SHCS column when the callout
    names a socket head cap screw) and the screw system's standard angle when none is printed.
    A drill that is no clearance hole for the screw (the planner's placeholder: the screw's own
    nominal size, or nothing smaller than the countersink) becomes the table's normal clearance.
    A dimension with a filled value is cited instead of a literal. Sizes only: a hole whose
    placement the planner flagged as open keeps its sizes filled but stays unresolved.
    No table or no screw: the question stays."""
    from pipeline import mti_standards
    text = _text(f)
    m = _CSINK_FOR.search(text)
    if not m:
        return None
    head = "shcs" if _SHCS.search(text) else "fhcs"
    found = mti_standards.csink_for(m.group(1), head)
    if found is None:
        return None
    k = 1.0
    if (found["system"] == "inch") != (units == "inch"):
        k = 1 / 25.4 if units == "inch" else 25.4

    def cite(value: float) -> str:
        value = round(value * k, 6)
        return next((d for d, v in sorted(dims.items()) if abs(v - value) < 1e-6), f"{value:g}")

    upd = {"csink_d": cite(found["csink_d"])}
    if f.spec.csink_angle is None:
        upd["csink_angle"] = f"{CSINK_ANGLE_DEFAULT['inch' if found['system'] == 'inch' else 'mm']:g}"
    d = _value(f.spec.d, dims)
    what, size = ("flat-head" if head == "fhcs" else "SHCS"), found["size"]
    notes = [f"STANDARD-DERIVED {what} countersink for {size} ({mti_standards.SOURCE})"]
    if found["clearance"] and (d is None or abs(d - found["nominal"] * k) < 1e-6 or d >= found["csink_d"] * k):
        upd["d"] = cite(found["clearance"])
        notes.append(f"drill = normal clearance for {size} (the plan's drill was the screw size)")
    open_q = bool(_PLACEMENT_Q.search(f"{f.rationale} {f.justification}")) or _csink_callout(f) in open_callouts
    note = f"D10 countersink for {size} {what} screw" + ("; placement still open, left unresolved" if open_q else "")
    return f.model_copy(update={"status": f.status if open_q else "planned",
                                "spec": f.spec.model_copy(update=upd),
                                "justification": _flag(f, "D10", "; ".join(notes))}), note


def csink_placeholder(spec, dims) -> bool:
    """The planner's D10 placeholder: a countersink whose csink_d is the drill expression itself (or
    no wider than the drill, which no real countersink is). Planned that way for "C'SINK FOR <screw>"
    with no printed diameter, so D10 fills the size (2026-11-16)."""
    if spec.type != "csink" or spec.csink_d is None:
        return False
    if spec.csink_d.replace(" ", "") == spec.d.replace(" ", ""):
        return True
    cd, d = _value(spec.csink_d, dims), _value(spec.d, dims)
    return cd is not None and d is not None and cd <= d + 1e-9


def _unfilled(f: Hole, why: str) -> tuple[Hole, str]:
    """A placeholder countersink D10 can't fill: it must not build as a zero-width cone, so it
    becomes (or stays) a question."""
    why_q = (f.rationale + " " if f.rationale else "") + f"Countersink diameter not printed ({why})."
    return (f.model_copy(update={"status": "unresolved", "rationale": why_q}),
            f"D10 not applied: placeholder countersink size left unresolved ({why})")


def _hole(f: Hole, dims, units: str = "inch", open_callouts: frozenset = frozenset()) -> tuple[Hole, str] | None:
    text, spec = _text(f), f.spec
    on = f.on.replace(" ", "")
    if not (on.startswith(("face(", "plane(")) or re.fullmatch(r"wall\(F\d+,.+\)", on)):
        if csink_placeholder(spec, dims):
            return _unfilled(f, "no drillable start face")
        return None   # only starts the IR can drill from: a radial hole needs wall(F, r) (E031)
    if spec.type == "csink" and (spec.csink_d is None or csink_placeholder(spec, dims)):
        res = _csink(f, dims, units, open_callouts)
        if res is None and csink_placeholder(spec, dims):
            return _unfilled(f, "no screw size or no MTI screw table for it")
        return res
    if spec.depth is None:
        m = _TAP_DEPTH.search(text)
        thread = _thread(text)
        if not (m and thread):
            return None
        x = float(m.group(1))
        dim = next((k for k, v in sorted(dims.items()) if abs(v - x) < 1e-6), None)
        pitches = _pitch_expr(thread)
        if dim is None or pitches is None:
            return None
        new = spec.model_copy(update={"type": "tapped", "depth": f"{dim} + {pitches}", "thread": thread})
        note = f"D5 {thread} drill depth = {x:g} thread + {TAP_EXTRA_PITCHES} pitches"
        return f.model_copy(update={"status": "planned", "spec": new, "justification": _flag(
            f, "D5", f"drill depth = printed thread depth + {TAP_EXTRA_PITCHES} pitches "
                     f"(literal {pitches} is {TAP_EXTRA_PITCHES} thread pitches)")}), note
    if spec.type == "tapped" and f.status == "unresolved" and (m := _TAP_DEPTH.search(text)):
        # D5 when the planner already wrote the printed thread depth as the depth and asked only
        # for the drill allowance (SB18461 ".500-13 TAP 1.00 DEEP": "only thread depth given";
        # SB18966 "drill depth beyond full thread awaiting house allowance")
        thread = _thread(spec.thread or text) or spec.thread
        pitches = _pitch_expr(thread or "")
        depth = _value(spec.depth, dims)
        if pitches and depth is not None and abs(depth - float(m.group(1))) < 1e-6:
            new = spec.model_copy(update={"depth": f"{spec.depth} + {pitches}", "thread": thread})
            return f.model_copy(update={"status": "planned", "spec": new, "justification": _flag(
                f, "D5", f"drill depth = printed thread depth + {TAP_EXTRA_PITCHES} pitches "
                         f"(literal {pitches} is {TAP_EXTRA_PITCHES} thread pitches)")}), \
                f"D5 {thread} drill depth = {float(m.group(1)):g} thread + {TAP_EXTRA_PITCHES} pitches"
    if spec.type == "tapped" and "class" in f.rationale.lower():
        thread = _thread(spec.thread or text) or spec.thread
        new = spec.model_copy(update={"thread": thread})
        return f.model_copy(update={"status": "planned", "spec": new, "justification": _flag(
            f, "D6", "thread class doesn't change geometry; threads are cosmetic")}), f"D6 {thread}: class not needed"
    return None


def _pilot_of(f: Hole, out: list) -> Optional[int]:
    """Index in ``out`` of the planned tap that the unresolved blind hole ``f`` is the pilot
    drill of: same start, position and diameter, no depth of its own (SB12006/07/09/10:
    "#10-32 TAP .38 DEEP" planned as a tap plus an unresolved drill at the same spot)."""
    if f.spec.depth is not None or f.spec.type not in ("blind", "tapped"):
        return None
    key = (f.on.replace(" ", ""), f.u, f.v, f.spec.d)
    for i, g in enumerate(out):
        if (isinstance(g, Hole) and g.status == "planned" and g.spec.type == "tapped" and g.spec.depth
                and (g.on.replace(" ", ""), g.u, g.v, g.spec.d) == key):
            return i
    return None


def _drill_for(f: Hole, out: list, dims: dict[str, float]) -> Optional[int]:
    """Index in ``out`` of the planned drill that the unresolved tap ``f`` belongs in: same
    start, position and diameter, at least as deep."""
    if f.spec.type != "tapped" or f.spec.depth is None:
        return None
    key, depth = (f.on.replace(" ", ""), f.u, f.v, f.spec.d), _value(f.spec.depth, dims)
    for i, g in enumerate(out):
        if (isinstance(g, Hole) and g.status == "planned" and g.spec.type == "blind" and g.spec.depth
                and (g.on.replace(" ", ""), g.u, g.v, g.spec.d) == key
                and depth is not None and (_value(g.spec.depth, dims) or 0) >= depth):
            return i
    return None


def apply_defaults(plan: BuildPlan, dims: dict[str, float]) -> tuple[BuildPlan, list[str]]:
    if not enabled():   # no defaults: a placeholder countersink is a question, never a zero-width cone
        held = [_unfilled(f, "callout defaults off") if isinstance(f, Hole) and csink_placeholder(f.spec, dims)
                else (f, None) for f in plan.features]
        return (plan.model_copy(update={"features": [f for f, _ in held]}),
                [f"{f.id}: {n}" for f, n in held if n])
    out, applied = [], []
    # D10 also fills the planner's placeholder countersinks (csink_d = the drill), planned or not
    pending = {f.id for f in plan.features if isinstance(f, Hole) and csink_placeholder(f.spec, dims)}
    # D10: a start-face question on one countersink holds every hole of the same callout (they
    # share the face; A050411E asked "which countersunk face" on the first hole only)
    open_callouts = frozenset(
        c for g in plan.features if isinstance(g, Hole) and g.status == "unresolved" and g.spec.type == "csink"
        and (c := _csink_callout(g)) and _FACE_Q.search(f"{g.rationale} {g.justification}"))
    for f in plan.features:
        res = None
        if f.status == "unresolved" and isinstance(f, Hole) and (i := _pilot_of(f, out)) is not None:
            # D5 for a tap and its pilot: ONE tap drilled thread depth + 5 pitches (MTI: one
            # Hole Wizard tap; a second tap on top of the first can't be volume-checked as one)
            tap = out[i]
            pitches = _pitch_expr(_thread(tap.spec.thread or _text(f)) or "")
            if pitches:
                out[i] = tap.model_copy(update={
                    "spec": tap.spec.model_copy(update={"depth": f"{tap.spec.depth} + {pitches}"}),
                    "justification": _flag(tap, "D5", f"drill depth = printed thread depth + "
                                                      f"{TAP_EXTRA_PITCHES} pitches (pilot {f.id} merged)")})
                applied.append(f"{f.id}: D5 pilot drill merged into tap {tap.id} "
                               f"(drill = thread + {TAP_EXTRA_PITCHES} pitches)")
                continue
        if f.status == "unresolved" and isinstance(f, Hole) and (i := _drill_for(f, out, dims)) is not None:
            # the other way round (2N2664 F024/F025): a planned drill and an unresolved tap at the
            # same spot -> the drill becomes the tap (thread is cosmetic, D6). A tap shallower
            # than its drill cut nothing on its own ("cut removed no material").
            drill = out[i]
            thread = _thread(f.spec.thread or _text(f)) or f.spec.thread
            out[i] = drill.model_copy(update={
                "spec": drill.spec.model_copy(update={"type": "tapped", "thread": thread}),
                "justification": _flag(drill, "D6", f"tapped {thread} (tap {f.id} merged; threads are cosmetic)")})
            applied.append(f"{f.id}: D6 tap {thread} merged into drill {drill.id}")
            continue
        if f.status == "unresolved" or f.id in pending:
            if isinstance(f, EdgeOp):
                res = _edge(f, dims)
            elif isinstance(f, Hole):
                res = _hole(f, dims, plan.frame.units, open_callouts)
        if res is None:
            out.append(f)
            continue
        new, note = res
        applied.append(f"{f.id}: {note}")
        if new is not None:
            out.append(new)
    if plan.frame.origin_kind == "axis_end":
        out, more = _general_note_edges(plan, out, dims)
        applied += more
    return plan.model_copy(update={"features": out}), applied


_ALL_CHAMFERS = re.compile(r"\bALL\s+CHAMFERS\b", re.I)
_ALL_RADII = re.compile(r"\bALL\s+(RADII|FILLETS)\b", re.I)


def _general_note_edges(plan: BuildPlan, out: list, dims: dict[str, float]) -> tuple[list, list[str]]:
    """D8 (turned parts): a general note applies to EVERY edge it covers, not only the ones the plan
    names. "ALL CHAMFERS .06 x 45 U.O.S." -> a chamfer on every still-sharp outside corner;
    "ALL RADII .047 MAX" -> a fillet at the max on every still-sharp inside corner. Added last, so
    edges the drawing treats explicitly are already rounded or chamfered and are left alone.
    Measured on 2N2664: MTI's model has these on every such edge (0.26% of overlap)."""
    if any(isinstance(g, EdgeOp) and any(edge_selector(q) for q in g.edges) for g in out):
        return out, []                                   # the plan already does it
    nid = max(int(g.id[1:]) for g in plan.features) + 1
    added, notes = [], []
    for rx, op, sel, rule in ((_ALL_CHAMFERS, "chamfer", "edges(convex)", "chamfer"),
                              (_ALL_RADII, "fillet", "edges(concave)", "fillet")):
        src = next((g for g in plan.features if isinstance(g, EdgeOp) and rx.search(_text(g))), None)
        size = _value(src.size, dims) if src else None
        if not size or size <= TINY_BREAK:
            continue
        add = EdgeOp(id=f"F{nid:03d}", operation=op, size=src.size, angle=src.angle if op == "chamfer" else "45",
                     edges=[sel], source_callouts=src.source_callouts, rationale=f"general note on every {sel[6:-1]} edge",
                     justification=_flag(src.model_copy(update={"justification": ""}), "D8",
                                         f"general note applied to every still-sharp {sel[6:-1]} edge"))
        added.append(add)
        notes.append(f"{add.id}: D8 {op} {size:g} on every still-sharp {sel[6:-1]} edge (general note)")
        nid += 1
    return out + added, notes


_TWO_PLACE = re.compile(r"2\s*PLACE\s*DIM\.?\s*[±+\-]+\s*(\.\d+)", re.I)


def nominal_fractions(plan: BuildPlan, dims: dict[str, float], extraction: dict | None) -> tuple[dict[str, float], list[str]]:
    """D9 (prismatic parts): a TWO-PLACE dimension within .005 of a 1/16" fraction is that fraction.
    Old drawings print fractional stock and sizes rounded to two places (".38" for 3/8 plate,
    "34.38" for 34-3/8). MTI's models use the fraction on every A-Series plate checked (A00121E/M,
    A00122E 0.9865 -> 1.0000, A00134E, A00143E); turned SB parts keep the printed value (SB12055
    6.12), so turned parts are left alone. Two-place is read from the dimension's tolerance: it must
    equal the drawing's 2-place general tolerance (".440" is three-place, +-.010: never rounded;
    A00160E). Reference/derived values (tolerance 0) and unreadable title blocks are left alone."""
    if not enabled() or plan.frame.origin_kind != "corner" or not extraction:
        return dims, []
    m = _TWO_PLACE.search(str(extraction.get("general_tolerance") or ""))
    if not m:
        return dims, []
    two = float(m.group(1))
    tol = {d["id"]: (d.get("tolerance_plus") or 0.0, d.get("tolerance_minus") or 0.0)
           for d in extraction.get("dimensions", [])}
    out, applied = dict(dims), []
    for k, v in dims.items():
        if k not in tol or abs(tol[k][0] - two) > 1e-9 or abs(tol[k][1] - two) > 1e-9:
            continue
        f = round(v * 16) / 16
        if 0 < abs(v - f) <= 0.0051:
            out[k] = f
            applied.append(f"{k}: D9 {v:g} -> {f:g} (two-place print of a 1/16 fraction)")
    return out, applied
