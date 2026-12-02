"""Answer key <-> drawing cross-check (spec 2026-10-23). Flags, never fixes.

The goal is to catch keygen mistakes and wrong drawing<->model pairings, not to nitpick:
every false flag costs a person time, every missed one corrupts the benchmark. The checks:

key -> drawing
  * every hole diameter is stated (diameter/radius dimension or a hole callout). A hole that
    fits a TAP callout's tap drill is relabelled ``tapped_hole`` and gets ``thread``; a
    counterbore/countersink covered by a "FOR #10 SOC. HD. CAP SCR." callout needs no printed
    size when its drill fits that screw (clearance window, _fits_screw). A counterbore's
    ``cbore_d`` / ``cbore_depth`` are checked against the callout too.
  * every in-plane coordinate of every hole is explained by some drawing distance (from an
    envelope face, the part centre, another hole, or a bolt-circle radius/diameter).
  * every envelope extent is a drawing value (on a turned part: the OD), else
    ``overall_size_mismatch`` naming the drawing value that should replace it (2026-11-30).
  * every key chamfer / fillet size is stated somewhere (else ``unexplained_key_value``).
drawing -> key
  * every chamfer callout (".06 X 45°") and plain radius callout (".060 R.") has a key chamfer /
    fillet of its size, else ``missing_edge_feature`` with the size and count (2026-11-30).
  * every linear/aligned/diameter/radius/ordinate value equals some key quantity.
  * every hole callout's count equals the number of key holes it describes (or, when several
    callouts describe the same holes -- ".500-13 TAP FOR LIFT RING" + ".500-13 TAP (4) HOLES" --
    their summed count).
  * the drawing's units hint (if any) equals the key's units.

Tolerance: each drawing value carries its own tolerance -- the general tolerance for its
number of decimals, else FALLBACK_TOL for the key's units.
"""
from __future__ import annotations

import dataclasses as _dc
import datetime as _dt
import math
import re
from dataclasses import dataclass
from typing import Optional

from bench.callouts import _SCREW_NO, Callout, _num
from bench.dxfread import Dim, Drawing
from bench.features import HOLE_TYPES, Feature, Flag, Key

FALLBACK_TOL = {"inch": 0.005, "mm": 0.1}
ALWAYS_REVIEW = {"1807408E"}       # provisional pairing (spec): a person always reviews it

_EPS = 1e-9                        # float slack so 3.00 - 2.99 == .01 counts as within .01
_DIA_MARK = re.compile(r"%%C|\u00d8|DIA", re.IGNORECASE)
_BOLT_CIRCLE = re.compile(r"B\.?\s*C\b|BOLT\s*CIRCLE", re.IGNORECASE)
_NUM = re.compile(r"\d*\.\d+|\d+")
_EDGE_BREAK = re.compile(r"CHAM|X\s*45|BREAK", re.IGNORECASE)
SMALL_EDGE = {"inch": 0.07, "mm": 2.0}    # largest edge-break/chamfer dim that is never flagged

Stated = list[tuple[float, float]]   # (value, tolerance)


# ---- tolerance -------------------------------------------------------------------------------

def _tol(drawing: Drawing, units: str, decimals: Optional[int] = None) -> float:
    if decimals is not None and decimals in drawing.general_tol:
        return drawing.general_tol[decimals]
    return FALLBACK_TOL[units]


def _callout_decimals(c: Callout, value: float) -> Optional[int]:
    """Decimals of the number in the callout text that spells `value` (".47" -> 2)."""
    for tok in _NUM.findall(c.text):
        if "." in tok and abs(float(tok) - value) < _EPS:
            return len(tok.split(".")[1])
    return None


def _near(v: float, pool: Stated) -> bool:
    return any(abs(v - p) <= t + _EPS for p, t in pool)


# ---- what the drawing states -----------------------------------------------------------------

def _dim_values(d: Dim) -> list[float]:
    """Values a dimension can explain: a radius also states its diameter and vice versa."""
    if d.kind == "radius":
        return [d.shown, 2 * d.shown]
    if d.kind == "diameter":
        return [d.shown, d.shown / 2]
    return [d.shown]


def _usable(d: Dim) -> bool:
    return d.kind != "angular" and d.shown is not None and d.shown > _EPS


def _dim_diameters(drawing: Drawing, units: str) -> Stated:
    """Diameters stated by dimensions: diameter/radius dims and linear dims marked with a
    diameter symbol; bolt-circle diameters excluded."""
    out: Stated = []
    for d in drawing.dims:
        if not _usable(d) or _BOLT_CIRCLE.search(d.text or ""):
            continue
        t = _tol(drawing, units, d.decimals)
        if d.kind == "diameter" or (d.kind in ("linear", "aligned") and _DIA_MARK.search(d.text or "")):
            out.append((d.shown, t))
        elif d.kind == "radius":
            out.append((2 * d.shown, t))
    return out


def _hole_diameters(drawing: Drawing, units: str) -> Stated:
    """Values that may state a hole DIAMETER: callout sizes, diameter/radius dims, and linear
    dims marked with a diameter symbol (section views). A bolt-circle diameter is excluded so it
    cannot explain a hole size by coincidence."""
    out = _dim_diameters(drawing, units)
    for c in drawing.callouts:
        for v in (c.d, c.cbore_d):
            if v:
                out.append((v, _tol(drawing, units, _callout_decimals(c, v))))
    return out


def _distances(drawing: Drawing, units: str) -> Stated:
    """Values that may locate a hole or match a key quantity: every non-angular dimension."""
    return [(v, _tol(drawing, units, d.decimals)) for d in drawing.dims if _usable(d)
            for v in _dim_values(d)]


def _positions(drawing: Drawing, units: str) -> Stated:
    """Distances that may locate a hole: every dimension plus each callout's bolt-circle
    diameter and radius ("(6) HLS. EQ. SP. ON 3.000 B.C.")."""
    out = _distances(drawing, units)
    for c in drawing.callouts:
        if c.bc_d:
            t = _tol(drawing, units, _callout_decimals(c, c.bc_d))
            out += [(c.bc_d, t), (c.bc_d / 2, t)]
    return out


# ---- what the key contains -------------------------------------------------------------------

def _centre_radius(h: Feature, env: list[float], tol: float) -> Optional[float]:
    """Radial distance of hole `h` from the part centre, only when the envelope seen along the
    hole axis is round/square (a bolt circle about the part centre is likely). Not used on
    rectangular plates, where a radial distance would match some stated value by coincidence
    and hide a misplaced hole."""
    if h.center is None or h.axis is None:
        return None
    plane = [i for i in range(3) if abs(h.axis[i]) <= 0.5]
    if len(plane) != 2 or abs(env[plane[0]] - env[plane[1]]) > tol:
        return None
    return math.sqrt(sum((h.center[i] - env[i] / 2) ** 2 for i in plane))


def _key_quantities(key: Key) -> list[float]:
    q = list(key.envelope)
    holes = [f for f in key.features if f.center is not None]
    for f in key.features:
        for v in (f.d, f.depth, f.cbore_d, f.cbore_depth, f.csink_d, f.offset):
            if v:
                q.append(v)
                if f.type in ("bore", "turned_diameter", "boss", "fillet", "slot"):
                    q.append(v / 2)
        if f.pattern and f.pattern.get("radius"):
            q += [f.pattern["radius"], 2 * f.pattern["radius"]]
        if f.size:
            q += [s for s in f.size if s]
    tol = FALLBACK_TOL[key.units]
    for f in holes:
        for i in range(3):
            q += [f.center[i], key.envelope[i] - f.center[i], abs(f.center[i] - key.envelope[i] / 2)]
        r = _centre_radius(f, key.envelope, tol) if f.type in HOLE_TYPES else None
        if r:
            q += [r, 2 * r]
    for i in range(3):
        q += _chain_steps(_unique_coords(holes, i, tol))
    return [x for x in q if x > _EPS]


def _unique_coords(holes: list[Feature], i: int, tol: float) -> list[float]:
    """Sorted hole-centre coordinates along axis i, merging values within tol."""
    out: list[float] = []
    for c in sorted(h.center[i] for h in holes if h.center is not None):
        if not out or c - out[-1] > tol:
            out.append(c)
    return out


def _chain_steps(coords: list[float]) -> list[float]:
    """Hole-to-hole distances a drawing states: chain dims (neighbouring coordinates) and
    baseline dims from a datum hole (the outermost coordinate at either end to every other).
    O(n) values; all-pairs differences would give O(n^2) and on a hole-dense part explain
    almost any number."""
    steps = [b - a for a, b in zip(coords, coords[1:])]
    if len(coords) > 2:
        steps += _baseline(coords, coords[0]) + _baseline(coords, coords[-1])
    return steps


def _baseline(coords: list[float], c: float) -> list[float]:
    """Distances from coordinate `c` to the outermost coordinates (datum holes); if `c` is itself
    a datum, to every coordinate."""
    if c in (coords[0], coords[-1]):    # exact float equality is safe: c is taken from coords itself
        return [abs(x - c) for x in coords if x != c]
    return [c - coords[0], coords[-1] - c]


# ---- taps ------------------------------------------------------------------------------------

def _thread_geometry(c: Callout, units: str) -> Optional[tuple[float, float]]:
    """(nominal major diameter, pitch) of a tap callout in key units."""
    if c.kind != "tap" or not c.nominal:
        return None
    if c.thread.startswith("M"):
        pitch_in = float(c.thread.split("X")[1]) / 25.4
    else:
        pitch_in = 1.0 / float(c.thread.rsplit("-", 1)[1])
    k = 25.4 if units == "mm" else 1.0
    return c.nominal * k, pitch_in * k


def _tap_for(h: Feature, taps: list[Callout], units: str, tol: float) -> Optional[Callout]:
    """The tap callout whose thread best fits hole `h`.

    A tapped hole is modelled either at the tap drill (~ nominal - pitch, e.g. 1/4-20 -> .201,
    3/8-16 -> .3125, M6x1 -> 5.0) or at the major diameter. The caller only asks for holes whose
    diameter no other callout/dimension states, so the major-diameter end of the window cannot
    swallow a stated plain hole. Accept d in
    [nominal - 1.3 * pitch, nominal]; this keeps a .250 drill off a .375-16 tap (whose window
    starts at .294). Among fits, the one closest to its tap drill wins."""
    best, best_err = None, math.inf
    for c in taps:
        g = _thread_geometry(c, units)
        if g is None:
            continue
        nominal, pitch = g
        if nominal - 1.3 * pitch - tol <= h.d <= nominal + tol:
            err = min(abs(h.d - (nominal - pitch)), abs(h.d - nominal)) / nominal
            if err < best_err:
                best, best_err = c, err
    return best


# ---- the check -------------------------------------------------------------------------------

def _cbore_match(h: Feature, c: Callout, tol: float) -> bool:
    return (c.kind == "cbore" and h.type == "counterbore"
            and (c.d is None or abs(h.d - c.d) <= tol + _EPS)
            and (c.cbore_d is None or (h.cbore_d is not None and abs(h.cbore_d - c.cbore_d) <= tol + _EPS)))


def _fits_screw(h: Feature, c: Callout, units: str, tol: float) -> bool:
    """Could hole `h` be the clearance drill for the screw named by callout `c`? Window
    [nominal, 1.2 x nominal + .07 in]: a .750 screw takes a .781-.812 drill, a #10 a .201-.257.
    Not an exact clearance table: it only keeps a screw callout from vouching for holes of a
    clearly different size. An unparsed screw size fits anything."""
    try:
        n = _SCREW_NO[c.screw] if c.screw.startswith("#") else _num(c.screw)
    except (KeyError, ValueError, ZeroDivisionError):
        return True
    k = 25.4 if units == "mm" else 1.0
    return h.d is not None and n * k - tol <= h.d <= (1.2 * n + 0.07) * k + tol


_SCREW_KIND = {"counterbore": "cbore", "countersink": "csink"}


def _by_screw(h: Feature, c: Callout, units: str, tol: float) -> bool:
    """Callout `c` sizes hole `h` by a screw standard ("DR. & C'BORE FOR .312 SOC. HD. CAP SCR.")."""
    return bool(c.screw) and _SCREW_KIND.get(h.type) == c.kind and _fits_screw(h, c, units, tol)


def _check_sizes(key: Key, drawing: Drawing, holes: list[Feature], tol: float) -> list[Flag]:
    flags: list[Flag] = []
    dias = _hole_diameters(drawing, key.units)
    depths = _distances(drawing, key.units) + [
        (c.depth, _tol(drawing, key.units, _callout_decimals(c, c.depth)))
        for c in drawing.callouts if c.depth and c.kind == "cbore"]
    taps = [c for c in drawing.callouts if c.kind == "tap"]

    def need(h: Feature, name: str, v: Optional[float], pool: Stated) -> None:
        if v and not _near(v, pool):
            flags.append(Flag("unexplained_key_value", f"{h.type} {name}={v:.4f} not stated on the drawing", h.id))

    for h in holes:
        if h.d is None:
            continue
        if h.type in ("thru_hole", "blind_hole", "tapped_hole") and not _near(h.d, dias):
            # a diameter the drawing states outright (drill callout, diameter dim) is a plain
            # hole even when it falls in a tap window: a .250 dowel hole next to 1/4-20 taps,
            # a .2031 drill next to a .250-28 tap
            tap = _tap_for(h, taps, key.units, tol)
            if tap is not None:
                h.thread, h.type = tap.thread, "tapped_hole"
                continue
        if any(_by_screw(h, c, key.units, tol) for c in drawing.callouts):
            continue                                  # sizes come from the named screw standard
        need(h, "d", h.d, dias)
        if h.type == "counterbore":
            need(h, "cbore_d", h.cbore_d, dias)
            # a bare "C'BORE .38 DP." note names no size, so it binds no particular counterbore
            matched = [c for c in drawing.callouts if _cbore_match(h, c, tol) and c.depth
                       and (c.d is not None or c.cbore_d is not None)]
            if matched and h.cbore_depth:
                need(h, "cbore_depth", h.cbore_depth,
                     [(c.depth, _tol(drawing, key.units, _callout_decimals(c, c.depth))) for c in matched])
            elif h.cbore_depth and not matched:
                need(h, "cbore_depth", h.cbore_depth, depths)
        if h.type == "countersink":
            need(h, "csink_d", h.csink_d, dias)
    return flags


def _radii(key: Key, h: Feature, tol: float) -> list[float]:
    """Bolt-circle radii that may locate `h`: its hole pattern's radius and, on a round/square
    envelope, its radial distance from the part centre."""
    radii = [p.pattern["radius"] for p in key.features
             if p.type == "hole_pattern" and h.id in p.members and p.pattern and p.pattern.get("radius")]
    r = _centre_radius(h, key.envelope, tol)
    if r is not None:
        radii.append(r)
    return radii


def _coord_candidates(h: Feature, i: int, env: list[float], coords: list[float]) -> list[float]:
    """Distances a drawing may state to locate coordinate i of `h`: to either envelope face, to
    the part centre, to the neighbouring hole coordinates (chain) and baseline from a datum hole.
    `coords` is _unique_coords of the holes along i."""
    c, e = h.center[i], env[i]
    neighbours: list[float] = []
    if coords:
        k = min(range(len(coords)), key=lambda j: abs(coords[j] - c))
        neighbours = [abs(coords[j] - c) for j in (k - 1, k + 1) if 0 <= j < len(coords)]
        neighbours += _baseline(coords, coords[k])      # baseline from a datum hole
    return [x for x in [c, e - c, abs(c - e / 2)] + neighbours if x > _EPS]


def _position_candidates(key: Key, holes: list[Feature], f: Feature, tol: float) -> list[float]:
    """Every distance that may locate feature `f`: bolt-circle radius/diameter plus each in-plane
    coordinate's candidates (the same list _check_positions tests)."""
    if f.center is None or f.axis is None:
        return []
    pool = holes if any(o is f for o in holes) else holes + [f]
    out = [v for r in _radii(key, f, tol) if r > _EPS for v in (r, 2 * r)]
    for i in (i for i in range(3) if abs(f.axis[i]) <= 0.5):
        out += _coord_candidates(f, i, key.envelope, _unique_coords(pool, i, tol))
    return out


def _check_positions(key: Key, holes: list[Feature], stated: Stated, tol: float) -> list[Flag]:
    """Each in-plane coordinate of a hole must be explained. A coordinate is explained by a
    stated distance to an envelope face, the part centre or a neighbouring hole coordinate
    (chain dimension); by lying on the part centre or in line with another hole (implicit on
    drawings); or -- for both coordinates at once -- by a bolt-circle radius/diameter (keygen
    pattern, or radial distance from the centre of a round/square envelope) matching a dimension
    or a callout's "ON 3.000 B.C."."""
    flags: list[Flag] = []
    env = key.envelope
    chains = [_unique_coords(holes, i, tol) for i in range(3)]
    for h in holes:
        if h.center is None or h.axis is None:
            continue
        radii = _radii(key, h, tol)
        plane = [i for i in range(3) if abs(h.axis[i]) <= 0.5]
        if any(r > _EPS and (_near(r, stated) or _near(2 * r, stated)) for r in radii):
            continue
        for i in plane:
            c, e = h.center[i], env[i]
            aligned = any(abs(c - o.center[i]) <= tol for o in holes if o is not h and o.center is not None)
            if abs(c - e / 2) <= tol or aligned:
                continue
            cands = _coord_candidates(h, i, env, chains[i])
            if not any(_near(x, stated) for x in cands):
                flags.append(Flag("unexplained_position", f"{h.type} at {[round(x, 4) for x in h.center]}: "
                                  f"coordinate {'xyz'[i]} is not located by any drawing distance", h.id))
                break
    return flags


def _check_drawing_values(key: Key, drawing: Drawing, handled: frozenset = frozenset()) -> list[Flag]:
    """Every dimension, and every callout bolt-circle diameter, must equal a key quantity.
    Exceptions: dims the edge check (_check_edges) already judged (``handled``: chamfer callouts
    and plain radius callouts), and an edge-break dim (text has CHAM, "X 45" or BREAK) no larger
    than SMALL_EDGE -- they say nothing about placement."""
    flags: list[Flag] = []
    quantities = _key_quantities(key)
    for d in drawing.dims:
        if not _usable(d) or id(d) in handled:
            continue
        if d.shown <= SMALL_EDGE[key.units] + _EPS and _EDGE_BREAK.search(d.text or ""):
            continue
        t = _tol(drawing, key.units, d.decimals)
        if d.shown <= t:
            continue
        if not any(abs(d.shown - q) <= t + _EPS for q in quantities):
            flags.append(Flag("unexplained_drawing_value",
                              f"{d.kind} {d.shown:g} ({d.text or 'measured'}) matches no key quantity"))
    for c in drawing.callouts:        # "... EQ. SP. ON 3.000 B.C." states a diameter too
        if c.bc_d:
            t = _tol(drawing, key.units, _callout_decimals(c, c.bc_d))
            if not any(abs(c.bc_d - q) <= t + _EPS for q in quantities):
                flags.append(Flag("unexplained_drawing_value",
                                  f"bolt circle {c.bc_d:g} (callout '{c.text.strip()}') matches no key quantity"))
    return flags


# ---- edge breaks: chamfer and radius callouts (2026-11-30) ------------------------------------

_LIMIT_RADIUS = re.compile(r"\b(?:MAX|MIN|REF|APPX|APPROX)\b", re.IGNORECASE)
_EDGE_COUNT = re.compile(r"^\s*(\d+)\s*X\s|\(\s*(\d+)\s*\)|(\d+)\s*-?\s*PL", re.IGNORECASE)
_UNCOUNTED = re.compile(r"TYP|BOTH\s+SIDES|ALL\s+AROUND", re.IGNORECASE)
_ROUND_TYPES = ("slot", "boss", "bore", "turned_diameter", *HOLE_TYPES)


@dataclass
class EdgeCallout:
    """A chamfer ('.06 X 45°') or radius ('.060 R.') callout: an edge feature the drawing asks for."""
    type: str                   # chamfer | fillet
    size: float                 # chamfer leg / fillet radius
    count: Optional[int]        # stated edges; None for TYP / BOTH SIDES / ALL AROUND (a person counts)
    text: str
    tol: float
    dim: Dim

    def describe(self) -> str:
        what = f"{self.size:g} X 45" if self.type == "chamfer" else f"R{self.size:g}"
        n = f"count {self.count}" if self.count is not None else "count unknown (TYP / BOTH SIDES: a person counts the edges)"
        return f"{self.type} {self.size:g} ({what}, '{self.text.strip()}', ±{self.tol:g}): {n}"


def _edge_count(text: str) -> Optional[int]:
    m = _EDGE_COUNT.search(text or "")
    if m:
        return int(next(g for g in m.groups() if g))
    return None if _UNCOUNTED.search(text or "") else 1


def edge_callouts(drawing: Drawing, units: str) -> list[EdgeCallout]:
    """Chamfer callouts (any dim whose text spells a leg X angle) and plain radius callouts (a radius
    dim not marked MAX/MIN/REF/APPX: a limit or a note, not a feature). The tolerance is the
    drawing's for the printed decimals, at most half the size (a .06 chamfer at ±.03 would accept
    a sharp edge)."""
    from bench.dxfread import _plain, chamfer_leg
    out: list[EdgeCallout] = []
    for d in drawing.dims:
        if not _usable(d):
            continue
        text = d.text or ""
        leg = chamfer_leg(_plain(text))
        if leg is not None:
            typ, size = "chamfer", leg
        elif d.kind == "radius" and not _LIMIT_RADIUS.search(text):
            typ, size = "fillet", d.shown
        else:
            continue
        out.append(EdgeCallout(typ, size, _edge_count(_plain(text)), text,
                               min(_tol(drawing, units, d.decimals), size / 2), d))
    return out


def edge_sizes(f: Feature) -> list[float]:
    """What a chamfer/fillet callout sizes on a key feature: a planar chamfer's two legs, a conical
    chamfer's axial leg (its depth), a fillet's radius."""
    if f.type == "fillet":
        return [f.d / 2] if f.d else []
    if f.type == "chamfer":
        return [s for s in (f.size or []) if s] or ([f.depth] if f.depth else [])
    return []


def edge_fits(size: float, tol: float, f: Feature, typ: str) -> bool:
    legs = edge_sizes(f)
    return f.type == typ and bool(legs) and all(abs(v - size) <= tol + _EPS for v in legs)


def _check_edges(key: Key, drawing: Drawing) -> tuple[list[Flag], frozenset]:
    """drawing -> key: every chamfer / radius callout needs a key chamfer / fillet of its size
    (a radius may also be any round feature's, e.g. a slot end); else ``missing_edge_feature``.
    key -> drawing: a key chamfer / fillet whose size no drawing value states is an
    ``unexplained_key_value`` (the existing path). -> (flags, ids of the dims judged here)."""
    flags: list[Flag] = []
    handled: set[int] = set()
    calls = edge_callouts(drawing, key.units)
    for c in calls:
        handled.add(id(c.dim))
        if any(edge_fits(c.size, c.tol, f, c.type) for f in key.features):
            continue
        if c.type == "fillet" and any(f.d and f.type in _ROUND_TYPES and abs(f.d / 2 - c.size) <= c.tol + _EPS
                                      for f in key.features):
            continue                                    # a slot end, rounded boss... states this radius
        flags.append(Flag("missing_edge_feature", f"{c.describe()}; key has no {c.type} of that size"))
    pool = _distances(drawing, key.units)
    for f in key.features:
        if f.type not in ("chamfer", "fillet"):
            continue
        sizes = edge_sizes(f)
        if not sizes or all(any(abs(s - c.size) <= c.tol + _EPS for c in calls if c.type == f.type) or _near(s, pool)
                            for s in sizes):
            continue
        field_ = "d" if f.type == "fillet" else ("size" if f.size else "depth")
        v = f.d if f.type == "fillet" else (f.size if f.size else f.depth)
        shown = f"[{', '.join(f'{x:.4f}' for x in v)}]" if isinstance(v, list) else f"{v:.4f}"
        flags.append(Flag("unexplained_key_value", f"{f.type} {field_}={shown} not stated on the drawing", f.id))
    return flags, frozenset(handled)


# ---- overall size (2026-11-30) ----------------------------------------------------------------

def _axis_index(v) -> Optional[int]:
    if v is None:
        return None
    i = max(range(3), key=lambda j: abs(v[j]))
    return i if abs(v[i]) > 0.5 else None


def _size_values(drawing: Drawing, units: str, skip: frozenset) -> Stated:
    """Values that may state an overall size: linear/aligned/diameter dims (a radius as its
    diameter); chamfer callouts excluded."""
    out: Stated = []
    for d in drawing.dims:
        if not _usable(d) or id(d) in skip or d.kind == "ordinate":
            continue
        out.append((2 * d.shown if d.kind == "radius" else d.shown, _tol(drawing, units, d.decimals)))
    return out


def _span(key: Key, i: int) -> float:
    """How much room along axis i the key's located round features need (holes, bores, slots
    and bosses whose axis lies across i): a body dimension must be at least this."""
    lo, hi = math.inf, -math.inf
    for f in key.features:
        if f.center is None or f.axis is None or abs(f.axis[i]) > 0.5 or f.type not in _ROUND_TYPES:
            continue
        r = max(x for x in (f.d, f.cbore_d, f.csink_d, 0.0) if x is not None) / 2
        lo, hi = min(lo, f.center[i] - r), max(hi, f.center[i] + r)
    return hi - lo if hi > lo else 0.0


def _check_overall(key: Key, drawing: Drawing, skip: frozenset = frozenset()) -> list[Flag]:
    """Every envelope extent must be stated on the drawing (an overall length, width, thickness or
    diameter). On a turned part the extents across the turned axis are the OD's (a flat may cut
    one), so there the OD must be stated instead. An unstated extent is an
    ``overall_size_mismatch`` naming the drawing value that should replace it when exactly one
    fits: not another extent, between half and twice the extent, and big enough to hold the key's
    holes/bores located across that axis. Several fits are listed for a person; none is said."""
    env = key.envelope
    pool = _size_values(drawing, key.units, skip)
    flags: list[Flag] = []

    def stated(v: float) -> bool:
        return _near(v, pool)

    turned = [f for f in key.features if f.type == "turned_diameter" and f.d]
    od = max(turned, key=lambda f: f.d) if turned else None
    ax_t = _axis_index(od.axis) if od is not None else None
    if od is not None and not stated(od.d):
        flags.append(Flag("overall_size_mismatch", f"turned OD {od.d:g} ({od.id}) is not stated on the drawing",
                          od.id))
    for i, e in enumerate(env):
        if e <= _EPS or stated(e):
            continue
        if od is not None and ax_t is not None and i != ax_t and e <= od.d + FALLBACK_TOL[key.units]:
            continue                                      # across the turned axis: the OD states it
        others = [env[j] for j in range(3) if j != i]
        need = _span(key, i)
        cands = sorted({round(v, 6) for v, t in pool
                        if e / 2 <= v <= 2 * e and v >= need - t
                        and not any(abs(v - o) <= t + _EPS for o in others)}, key=lambda v: (abs(v - e), v))
        head = f"key envelope axis {i} = {e:g} is not stated on the drawing"
        if len(cands) == 1:
            detail = f"{head}; drawing overall value {cands[0]:g}"
        elif cands:
            detail = f"{head}; drawing candidates {', '.join(f'{v:g}' for v in cands)}: a person picks"
        else:
            detail = f"{head}; no drawing value fits"
        flags.append(Flag("overall_size_mismatch", detail))
    return flags


def _callout_holes(c: Callout, holes: list[Feature], tol: float, units: str = "inch") -> list[str]:
    """Ids of the key holes a callout describes: taps by thread, counterbores/countersinks by
    type (and size when printed; drill fitting the screw when one is named), plain drill
    callouts by diameter among non-counterbored holes."""
    def screw_ok(h: Feature) -> bool:
        return not c.screw or _fits_screw(h, c, units, tol)

    if c.kind == "tap":
        return [h.id for h in holes if h.thread == c.thread]
    if c.kind == "cbore":
        return [h.id for h in holes if _cbore_match(h, c, tol) and screw_ok(h)]
    if c.kind == "csink":
        return [h.id for h in holes if h.type == "countersink" and screw_ok(h)
                and (c.d is None or abs(h.d - c.d) <= tol + _EPS)]
    return [h.id for h in holes if h.type in ("thru_hole", "blind_hole", "tapped_hole")
            and h.d is not None and c.d is not None and abs(h.d - c.d) <= tol + _EPS]


def _check_counts(drawing: Drawing, holes: list[Feature], tol: float, units: str = "inch") -> list[Flag]:
    """A counted callout must match exactly -- or, when several callouts describe the same set
    of key holes, their counts must add up; an uncounted one ("TYP." or a single hole) must
    describe at least one key hole."""
    flags: list[Flag] = []
    described = [frozenset(_callout_holes(c, holes, tol, units)) for c in drawing.callouts]
    for c, ids in zip(drawing.callouts, described):
        n = len(ids)
        total = sum(o.count for o, oids in zip(drawing.callouts, described) if oids == ids)
        if (c.count > 1 and n not in (c.count, total)) or (c.count <= 1 and n == 0):
            flags.append(Flag("count_mismatch", f"callout '{c.text.strip()}' says {c.count}, key has {n}"))
    return flags


def check(key: Key, drawing: Drawing) -> list[Flag]:
    """Cross-check `key` against `drawing` and return the flags; key values are never edited.

    Side effect: holes that fit a TAP callout are relabelled (type -> tapped_hole, thread set).
    Call it on a freshly loaded/generated key, not on one already cross-checked against a
    different drawing, or stale relabels carry over.

    A tap callout whose thread size is unknown gives an ``unparsed_thread`` flag and is then
    ignored (no relabel, no count check) instead of raising."""
    flags: list[Flag] = []
    tol = _tol(drawing, key.units)
    if drawing.units_hint and drawing.units_hint != key.units:
        flags.append(Flag("units_mismatch", f"drawing says {drawing.units_hint}, key is {key.units}"))
    usable = []
    for c in drawing.callouts:
        try:
            _thread_geometry(c, key.units)
        except (KeyError, ValueError, IndexError, AttributeError, ZeroDivisionError):
            flags.append(Flag("unparsed_thread", f"callout '{c.text.strip()}': thread {c.thread!r} not understood"))
            continue
        usable.append(c)
    drawing = _dc.replace(drawing, callouts=usable)
    holes = [f for f in key.features if f.type in HOLE_TYPES]
    flags += _check_sizes(key, drawing, holes, tol)
    flags += _check_positions(key, holes, _positions(drawing, key.units), tol)
    edge_flags, handled = _check_edges(key, drawing)
    flags += _check_drawing_values(key, drawing, handled)
    flags += _check_counts(drawing, holes, tol, key.units)
    flags += edge_flags
    chamfers = frozenset(id(c.dim) for c in edge_callouts(drawing, key.units) if c.type == "chamfer")
    flags += _check_overall(key, drawing, chamfers)
    return flags


# ---- links (scorer, spec 2026-10-24 "Key additions" 1) ---------------------------------------

def _linked(targets: list[Optional[float]], pool: Stated) -> Stated:
    """The stated (value, tolerance) pairs within their own tolerance of any target."""
    out: Stated = []
    for p, t in pool:
        if any(v and v > _EPS and abs(v - p) <= t + _EPS for v in targets) and (p, t) not in out:
            out.append((p, t))
    return out


def link(key: Key, drawing: Drawing) -> Key:
    """Record, for each key feature with a centre, the drawing values that explain its size,
    position and depth (``Feature.links``) and the tightest of their tolerances
    (``Feature.tol``). An attribute nothing explains gets no entry (the scorer then uses its
    fallback tolerance). Flags, sign-off, types and geometry are untouched; idempotent."""
    units = key.units
    holes = [f for f in key.features if f.type in HOLE_TYPES]
    hole_dias = _hole_diameters(drawing, units)
    dim_dias = _dim_diameters(drawing, units)
    positions = _positions(drawing, units)
    depths = _distances(drawing, units) + [
        (c.depth, _tol(drawing, units, _callout_decimals(c, c.depth))) for c in drawing.callouts if c.depth]
    tol = _tol(drawing, units)
    for f in key.features:
        if f.center is None:
            continue
        found = {
            "size": _linked([f.d, f.cbore_d, f.csink_d], hole_dias if f.type in HOLE_TYPES else dim_dias),
            "position": _linked(_position_candidates(key, holes, f, tol), positions),
            "depth": _linked([f.depth, f.cbore_depth], depths),
        }
        f.links = {a: sorted({p for p, _ in s}) for a, s in found.items() if s}
        f.tol = {a: min(t for _, t in s) for a, s in found.items() if s}
    return key


# ---- sign-off --------------------------------------------------------------------------------

def _today() -> str:
    return _dt.date.today().isoformat()


def sign_auto(key: Key, tool: str) -> bool:
    """Auto sign-off: no flags at all and not a part that must be reviewed by a person."""
    if key.flags or key.part in ALWAYS_REVIEW:
        return False
    key.signoff = {"kind": "auto", "by": "crosscheck", "tool": tool, "date": _today()}
    return True


def sign_human(key: Key, by: str) -> bool:
    """Human sign-off: every flag must carry a resolution."""
    if key.open_flags():
        return False
    key.signoff = {"kind": "human", "by": by, "date": _today()}
    return True
