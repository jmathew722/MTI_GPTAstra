"""Drawing-is-ground-truth overrides (spec 2026-10-24, 'Key additions' 2; envelope and edge
features 2026-11-30).

Two sources, applied to a copy of the key (the effective key the scorer uses):
  * explicit ``Key.overrides`` written by a person (value / silent / expected_count / drawing_only /
    envelope / edge feature);
  * ``from_resolutions``: what the policy resolutions on the key's flags imply
    (bench.prep.drawing_wins_resolution writes them; the prefix is what counts):
      - ``drawing-silent`` on a feature flag -> that attribute is not scored;
      - ``drawing-wins`` on ``count_mismatch`` -> the drawing's instance count for that type;
      - ``drawing-wins`` on ``overall_size_mismatch`` naming one drawing value -> an envelope
        override (the key's body takes the drawing's size);
      - ``drawing-wins`` on ``missing_edge_feature`` with a stated count -> expected edge features
        (chamfers/fillets of the callout's size the drawing asks for); a fillet on a turned part is
        listed instead (it rounds a circular edge, a torus keygen does not read);
      - ``drawing-wins`` on ``unexplained_drawing_value``, or on an overall/edge flag the drawing
        does not pin down (several candidates, TYP with no count) -> a drawing-only value, reported only;
      - ``drawing-only`` on any flag -> a drawing-only value (a person judged it ambiguous).
An explicit override beats a derived one aimed at the same target, and a drawing value a person
tied to a feature (a value / envelope / edge override of that size) is no longer drawing-only.

Envelope override ``{"envelope_axis": i | "thickness" | "width" | "length", "value": v,
"model_value": e}``: the key's extent along axis i becomes v, and the features that depend on it
follow (see set_envelope). Edge override ``{"edge_feature": "chamfer" | "fillet", "size": s,
"count": n, "edges": [...], "tol": t}``: with ``edges`` ("outer" / "bore", optionally "@start" /
"@end") the chamfers are added to the key on those turned-part edges, placed like keygen reads
them, and the turned sections they cut are shortened; with only ``count`` they are drawing-only
instances matched by size (position not scored), like count overrides (see edge_features).
"""
from __future__ import annotations

import copy
import dataclasses
import re
from dataclasses import dataclass, field

from bench.callouts import parse
from bench.features import Feature, Key

# key attribute named in a flag detail ("counterbore cbore_depth=0.0437 ...") -> scored attribute
_ATTR = {"d": "size", "cbore_d": "size", "csink_d": "size", "depth": "depth", "cbore_depth": "depth"}
_ATTR_RX = re.compile(r"\b(cbore_depth|cbore_d|csink_d|depth|d)=")
_COUNT = re.compile(r"callout '(.*)' says (\d+), key has (\d+)", re.DOTALL)
_KIND_TYPE = {"tap": "tapped_hole", "cbore": "counterbore", "csink": "countersink"}
_TAG_TYPE = (("C'SINK", "countersink"), ("CSK", "countersink"), ("COUNTERSINK", "countersink"),
             ("C'BORE", "counterbore"), ("CBORE", "counterbore"), ("COUNTERBORE", "counterbore"),
             ("TAP", "tapped_hole"))
_DRAWING_VALUE = re.compile(r"^(.+?)\s+\(")       # "linear 0.375 (.375) matches ..." -> "linear 0.375"
_OVERALL = re.compile(r"axis (\d) = ([\d.eE+-]+) is not stated.*drawing overall value ([\d.eE+-]+)")
_EDGE = re.compile(r"^(chamfer|fillet) ([\d.]+) \(.*±([\d.]+)\): count (\d+)")
_EDGE_HEAD = re.compile(r"^(chamfer|fillet) ([\d.]+)")
EDGE_PREFIX = "EDGE"                              # ids of edge features a drawing override adds


@dataclass
class Effective:
    key: Key
    silent: set = field(default_factory=set)            # {(feature_id, attr)}
    expected_counts: dict = field(default_factory=dict)  # {feature type: count}
    drawing_only: list = field(default_factory=list)     # [str]
    expected_edges: list = field(default_factory=list)   # [{"type", "size", "count", "tol"}]: matched by size


def _attr_of(kind: str, detail: str) -> str:
    if kind == "unexplained_position":
        return "position"
    m = _ATTR_RX.search(detail)
    return _ATTR[m.group(1)] if m else "size"


def _callout_type(text: str) -> str:
    c = parse(text)
    if c is not None:
        if c.kind in _KIND_TYPE:
            return _KIND_TYPE[c.kind]
        return "blind_hole" if c.depth and not c.thru else "thru_hole"
    up = text.upper()
    return next((t for tag, t in _TAG_TYPE if tag in up), "thru_hole")


def _edge_label(detail: str) -> str:
    """"chamfer 0.03 (0.03 X 45, ...)" -> "chamfer 0.03"."""
    m = _EDGE_HEAD.match(detail)
    return f"{m.group(1)} {m.group(2)}" if m else detail.split(";")[0]


def from_resolutions(key: Key) -> list[dict]:
    """Structured overrides implied by policy resolutions (prep accept / human).

    Count flags of one type add up: expected = the sum of the flagged callouts' counts. Not the
    key's count plus each shortfall: "key has 0" usually means the key's holes of that type do
    not fit the callout (a metric twin, a wrong thread), not that they are absent, so adding
    would double count. The scorer only ever adds instances (expected - have, at least 0)."""
    out: list[dict] = []
    called: dict[str, int] = {}
    notes: dict[str, list[str]] = {}
    turned = any(f.type == "turned_diameter" for f in key.features)
    for f in key.flags:
        r = f.resolution or ""
        if r.startswith("drawing-silent") and f.feature:
            out.append({"feature": f.feature, "attr": _attr_of(f.kind, f.detail), "silent": True, "note": f.detail})
        elif r.startswith("drawing-wins") and f.kind == "count_mismatch":
            m = _COUNT.search(f.detail)
            if m:
                typ = _callout_type(m.group(1))
                called[typ] = called.get(typ, 0) + int(m.group(2))
                notes.setdefault(typ, []).append(f.detail)
        elif r.startswith("drawing-wins") and f.kind == "unexplained_drawing_value":
            m = _DRAWING_VALUE.match(f.detail)
            out.append({"drawing_only": m.group(1) if m else f.detail, "note": f.detail})
        elif r.startswith("drawing-wins") and f.kind == "overall_size_mismatch":
            m = _OVERALL.search(f.detail)
            if m:
                out.append({"envelope_axis": int(m.group(1)), "value": float(m.group(3)),
                            "model_value": float(m.group(2)), "note": f.detail})
            else:                             # several candidates / none / turned OD: a person decides
                out.append({"drawing_only": f.detail.split(";")[0], "note": f.detail})
        elif r.startswith("drawing-wins") and f.kind == "missing_edge_feature":
            m = _EDGE.match(f.detail)
            if m and m.group(1) == "fillet" and turned:
                # on a turned part a radius rounds a circular edge: a torus, which keygen does not
                # read, so no generated part could ever fill it. Listed, not scored.
                out.append({"drawing_only": _edge_label(f.detail), "note": f.detail + " (a fillet on a circular "
                            "edge: keygen does not read tori, so it cannot be scored)"})
            elif m:
                out.append({"edge_feature": m.group(1), "size": float(m.group(2)), "count": int(m.group(4)),
                            "tol": float(m.group(3)), "note": f.detail})
            else:                             # TYP / BOTH SIDES: the count needs a person
                out.append({"drawing_only": _edge_label(f.detail), "note": f.detail})
        elif r.startswith("drawing-only"):
            label = _edge_label(f.detail) if f.kind == "missing_edge_feature" else f.detail.split(";")[0]
            out.append({"drawing_only": label, "note": f.detail})
    for typ, n in called.items():
        out.append({"type": typ, "expected_count": n, "note": "; ".join(notes[typ])})
    return out


_SCORED = ("size", "depth", "position", "type")
_PLACEMENT = {"center": "position", "offset": "position"}     # placement fields -> position
_FIELDS = {f.name for f in dataclasses.fields(Feature)}


def scored_attr(attr: str) -> str:
    """A key field (d, cbore_d, csink_d, depth, cbore_depth) or a scored attribute -> the scored
    attribute it belongs to (size / depth / position / type)."""
    if attr in _ATTR:
        return _ATTR[attr]
    if attr in _PLACEMENT:
        return _PLACEMENT[attr]
    if attr in _SCORED:
        return attr
    raise ValueError(f"override attr {attr!r} is neither a key field ({', '.join(_ATTR)}) "
                     f"nor a scored attribute ({', '.join(_SCORED)})")


def _normalised(o: dict) -> dict:
    """Silent entries name the scored attribute; value entries keep (and must name) a key field."""
    if o.get("silent") and "feature" in o:
        return {**o, "attr": scored_attr(o.get("attr"))}
    if "envelope_axis" in o or "edge_feature" in o:
        return o
    if "value" in o:
        attr = o.get("attr")
        # `size` is also a key field (planar extents, slot [length, width], chamfer legs): a list
        # value replaces that field; a scalar under the name means the scored attribute
        if attr == "position" or (attr == "size" and not isinstance(o["value"], list)):
            raise ValueError(f"value override on {o.get('feature')}: attr {attr!r} is a scored attribute, "
                             f"not a key field; name the field to replace ({', '.join(_ATTR)})")
        if attr not in _FIELDS:
            raise ValueError(f"value override on {o.get('feature')}: unknown key field {attr!r}")
    return o


def _field_attr(attr: str) -> str:
    """The scored attribute a value override's key field belongs to (the field itself if none)."""
    try:
        return scored_attr(attr)
    except ValueError:
        return attr


def override_attrs(key: Key, fid: str) -> set:
    """Scored attributes of feature `fid` that an override touches: explicit Key.overrides and
    those derived from policy resolutions (from_resolutions), as scored attribute names."""
    out = set()
    for o in [*from_resolutions(key), *key.overrides]:
        if o.get("feature") == fid and o.get("attr") and (o.get("silent") or "value" in o):
            out.add(_field_attr(o["attr"]))
    return out


def _target(o: dict) -> tuple:
    if "drawing_only" in o:
        return ("drawing_only", o["drawing_only"])
    if "expected_count" in o:
        return ("count", o["type"])
    if "envelope_axis" in o:
        return ("envelope", o["envelope_axis"])
    if "edge_feature" in o:
        return ("edge", o["edge_feature"], round(float(o["size"]), 6))
    if "value" in o:
        return ("value", o.get("feature"), o.get("attr"))
    return ("attr", o.get("feature"), o.get("attr"))


def _value_of(label: str):
    try:
        return float(label.split()[-1])
    except (ValueError, IndexError):
        return None


def _scalars(o: dict) -> list[float]:
    """The drawing values an explicit override ties to the key (a value, list value, envelope size
    or edge size): a drawing-only entry or a derived edge override of such a value is dropped."""
    out = []
    for name in ("value", "size"):
        v = o.get(name)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out.append(float(v))
        elif isinstance(v, list):
            out += [float(x) for x in v if isinstance(x, (int, float))]
    return out


def _tied(v, tied: list[float]) -> bool:
    return v is not None and any(abs(v - t) <= 1e-9 for t in tied)


# ---- envelope overrides ------------------------------------------------------------------------

_AXIS_NAMES = ("thickness", "width", "length")      # smallest, middle, largest extent


def envelope_axis(key: Key, axis) -> int:
    """An override's axis: an index 0-2, or thickness / width / length (smallest / middle / largest
    extent; must be unambiguous)."""
    if isinstance(axis, int) and 0 <= axis < len(key.envelope):
        return axis
    if axis in _AXIS_NAMES:
        order = sorted(range(len(key.envelope)), key=lambda i: key.envelope[i])
        i = order[_AXIS_NAMES.index(axis)]
        if sum(1 for e in key.envelope if abs(e - key.envelope[i]) < 1e-9) > 1:
            raise ValueError(f"envelope override: {axis!r} is ambiguous on {key.envelope}; give the axis index")
        return i
    raise ValueError(f"envelope override: axis {axis!r} is neither 0-2 nor one of {', '.join(_AXIS_NAMES)}")


def _at(a, b, eps: float) -> bool:
    return a is not None and abs(a - b) <= eps


def set_envelope(k: Key, i: int, new: float, model_value=None) -> None:
    """The key's extent along axis i becomes `new` (drawing wins on an overall size). The frame
    origin (the near face) stays; features that depend on the extent follow it:
      * a feature on the far face (centre at the old extent) moves to the new far face;
      * a feature centred on the old extent stays centred;
      * a feature spanning the old extent along axis i (thru hole / bore depth, a turned section
        the full length, a planar face's extent) spans the new one;
      * a plane at the old far face (normal along i) moves with it.
    Everything else keeps its coordinate from the near face. This is general on purpose: it fits a
    body that is simply thicker/wider than MTI's model, which is what an overall-size difference is."""
    old = float(k.envelope[i])
    if model_value is not None and abs(old - float(model_value)) > 1e-6:
        raise ValueError(f"envelope override axis {i}: key extent is {old:g}, override says model {model_value:g}")
    eps = max(1e-4, 1e-6 * old)
    for f in k.features:
        if f.center is not None:
            c = list(f.center)
            if _at(c[i], old, eps):
                c[i] = new
            elif _at(c[i], old / 2, eps) and old > eps:
                c[i] = new / 2
            f.center = c
        if f.axis is not None and abs(f.axis[i]) > 0.5 and _at(f.depth, old, eps):
            f.depth = new
        if f.normal is not None and abs(f.normal[i]) > 0.5 and f.offset is not None and _at(abs(f.offset), old, eps):
            f.offset = new if f.offset > 0 else -new
        if f.size and len(f.size) == len(k.envelope) and f.type in ("pocket_step", "flat") and _at(f.size[i], old, eps):
            f.size = [new if j == i else s for j, s in enumerate(f.size)]
    k.envelope = [new if j == i else e for j, e in enumerate(k.envelope)]


# ---- edge-feature overrides --------------------------------------------------------------------

def _ax(f: Feature):
    if f.axis is None:
        return None
    i = max(range(3), key=lambda j: abs(f.axis[j]))
    return i if abs(f.axis[i]) > 0.5 else None


def edge_features(k: Key, o: dict, start: int = 1) -> list[Feature]:
    """Chamfers an edge override puts on turned-part edges (``edges``), placed as keygen reads a
    chamfered part, and the turned sections shortened accordingly (changes `k`). Edges:
      * "outer": both ends of the largest turned diameter that lie on the part's end faces;
      * "bore": both ends of every bore that open on an end face;
      * "...@start" / "...@end": only the end on the near (frame origin) / far face.
    A conical chamfer's ``center`` is its low end on the axis, ``d`` its wide diameter (the OD, or the
    bore + 2 legs), ``depth`` its axial leg. A turned section loses a leg at each chamfered end and
    starts a leg later at a chamfered near end; a bore loses a leg at each chamfered end and keeps
    its mouth on the face (keygen moves a hole's mouth out through its chamfers). Fillets are only
    expressible by count (no ``edges``)."""
    if o.get("edge_feature") != "chamfer":
        raise ValueError(f"edge override {o}: only chamfers can be placed on edges; give a count instead")
    leg = float(o["size"])
    eps = max(1e-4, 1e-6 * max(k.envelope))
    turned = [f for f in k.features if f.type == "turned_diameter" and f.d and _ax(f) is not None]
    od = max((f.d for f in turned), default=None)
    out: list[Feature] = []
    for spec in o.get("edges") or []:
        what, _, end = str(spec).partition("@")
        if what not in ("outer", "bore") or end not in ("", "start", "end"):
            raise ValueError(f"edge override: unknown edge spec {spec!r} (outer / bore, optionally @start / @end)")
        if what == "outer":
            secs = [f for f in turned if abs(f.d - od) <= eps]
        else:
            secs = [f for f in k.features if f.type == "bore" and f.d and _ax(f) is not None]
        for f in secs:
            i = _ax(f)
            lo = f.center[i]
            hi = lo + (f.depth or 0.0)
            E = k.envelope[i]
            if what == "outer":
                ends = {"start": _at(lo, 0.0, eps), "end": _at(hi, E, eps)}
            else:                        # a bore's centre is its mouth; thru opens both faces
                ends = {"start": bool(f.thru) or _at(lo, 0.0, eps),
                        "end": bool(f.thru) or _at(lo, E, eps) or _at(hi, E, eps)}
            for side in ("start", "end"):
                if not ends[side] or (end and side != end):
                    continue
                c = list(f.center)
                c[i] = 0.0 if side == "start" else E - leg
                d = f.d if what == "outer" else f.d + 2 * leg
                out.append(Feature(id=f"{EDGE_PREFIX}{start + len(out)}", type="chamfer", axis=list(f.axis),
                                   center=c, d=d, depth=leg, note=f"drawing chamfer {leg:g} on the {what} edge ({side})"))
                if f.depth is not None:
                    f.depth -= leg
                if what == "outer" and side == "start":
                    f.center = [x + leg if j == i else x for j, x in enumerate(f.center)]
    if "count" in o and int(o["count"]) != len(out):
        raise ValueError(f"edge override {o.get('edges')}: places {len(out)} chamfer(s), count says {o['count']}")
    return out


def apply(key: Key) -> Effective:
    """The effective key: a deep copy with value, envelope and placed edge-feature overrides applied,
    plus the silent attributes, expected instance counts, expected edge features (by size) and
    drawing-only values. The original key is not changed. Order: values, then envelope (features
    follow the body), then edges (they cut the sections as they now are)."""
    k = copy.deepcopy(key)
    eff = Effective(key=k)
    explicit = [_normalised(o) for o in k.overrides]
    tied = [v for o in explicit for v in _scalars(o)]
    # a person's value for a field beats derived silence on the scored attribute it belongs to
    valued = {(o.get("feature"), _field_attr(o["attr"])) for o in explicit if "value" in o and "attr" in o}
    merged: dict[tuple, dict] = {}
    derived = from_resolutions(k)
    tied_derived = [v for o in derived if "envelope_axis" in o or "edge_feature" in o for v in _scalars(o)]
    for o in derived:
        if "drawing_only" in o and _tied(_value_of(o["drawing_only"]), tied + tied_derived):
            continue                          # this value is now tied to the key (a feature, the body, an edge)
        if "edge_feature" in o and _tied(float(o["size"]), [v for x in explicit if "edge_feature" not in x
                                                             for v in _scalars(x)]):
            continue                          # a person already set a key feature to this size
        if o.get("silent") and (o.get("feature"), o.get("attr")) in valued:
            continue
        merged[_target(o)] = o
    for o in explicit:                        # explicit last: it wins
        merged[_target(o)] = o
    envelopes, edges = [], []
    for o in merged.values():
        if "drawing_only" in o:
            eff.drawing_only.append(o["drawing_only"])
        elif "expected_count" in o:
            eff.expected_counts[o["type"]] = int(o["expected_count"])
        elif "envelope_axis" in o:
            envelopes.append(o)
        elif "edge_feature" in o:
            edges.append(o)
        elif o.get("silent"):
            eff.silent.add((o["feature"], o["attr"]))
        elif "value" in o:
            setattr(k.feature(o["feature"]), o["attr"], o["value"])
    for o in envelopes:
        set_envelope(k, envelope_axis(k, o["envelope_axis"]), float(o["value"]), o.get("model_value"))
    n = 1
    for o in edges:
        if o.get("edges"):
            placed = edge_features(k, o, start=n)
            k.features += placed
            n += len(placed)
        else:
            eff.expected_edges.append({"type": o["edge_feature"], "size": float(o["size"]),
                                       "count": int(o.get("count", 1)), "tol": o.get("tol")})
    return eff
