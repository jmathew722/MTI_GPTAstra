"""BuildPlan: Feature IR v2 (spec: docs/superpowers/specs/2026-09-28-feature-ir-v2-design.md).

The LLM (or the deterministic ``plan_from_v1``) *plans*. Compilers build. Every number
is an :mod:`pipeline.ir.expr` expression over drawing dimension IDs.

Conventions (decisions recorded in docs/superpowers/plans/2026-10-04-feature-ir-v2.md):

* **One part frame**, drawing units. ``corner``: the envelope's min corner at the
  origin (plates). ``axis_end``: the part axis is +Z, with the origin at the center
  of one end face (turned parts).
* **Refs are strings**: ``plane(front|top|right)``, ``face(F001,+Z)`` (planar face of F
  whose outward normal is that axis), ``axis(F001)``, ``wall(F002)`` (the curved side
  faces of F), ``axis(part)``. Edge queries: ``edge_between(<ref>,<ref>)``.
* **Sketch coordinates (u, v)** are the two GLOBAL axes in the sketch plane:
  front/±Z → (x, y), top/±Y → (x, z), right/±X → (y, z). Never a local frame.
* **Direction:** from a face, ``op: add`` extrudes outward and ``op: cut`` goes into
  the material. From a base plane, both go along +normal (front +Z, top +Y,
  right +X). ``offset`` moves the start plane along that normal.
* A turned part's necks, grooves and shoulders are steps in its ``revolve``
  stations, not separate cuts.
* **Datum (reference plane)**: a feature that is not material but a plane tilted off a base
  plane (an inclined branch, a slanted boss). Later prisms start on it with
  ``on: datum(F###)``; their (u, v) are LOCAL to the datum (origin at its ``through`` point) and
  both ``add`` and ``cut`` go along the datum's +normal (see :func:`datum_frame`).
"""
from __future__ import annotations

import math
import re
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from pipeline.ir.expr import ExprError, dim_ids, evaluate, parse, ungrounded_literals

IR_VERSION = "2.0"


def _to_expr(v):
    if isinstance(v, bool):
        raise ValueError("booleans are not expressions")
    if isinstance(v, (int, float)):
        return repr(v) if isinstance(v, float) else str(v)
    if not isinstance(v, str):
        raise ValueError(f"expected an expression string, got {type(v).__name__}")
    try:
        parse(v)
    except ExprError as e:
        raise ValueError(str(e)) from e
    return v.strip()


Expr = Annotated[str, BeforeValidator(_to_expr)]

_AXIS = r"[+-][XYZ]"
_FID = r"F\d{3,}"
_REF_RES = {
    "plane": re.compile(r"^plane\((front|top|right)\)$"),
    # optional 3rd arg: the face's coordinate along the axis (expression), needed when
    # a stepped body has several faces pointing the same way (SB11033's flange faces)
    "face": re.compile(rf"^face\(({_FID}),\s*({_AXIS})(?:,(.+))?\)$"),
    "axis": re.compile(rf"^axis\(({_FID}|part)\)$"),
    # optional 2nd arg: radius (expression) to pick one curved face of a stepped body
    "wall": re.compile(rf"^wall\(({_FID})(?:,(.+))?\)$"),
    # a reference plane built by a Datum feature (kind "datum"): a prism's "on" may name it
    "datum": re.compile(rf"^datum\(({_FID})\)$"),
}
_EDGE_RE = re.compile(r"^edge_between\((.+?),\s*((?:plane|face|axis|wall)\(.+\))\)$")
_UNIT_AXIS = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0), "Z": (0.0, 0.0, 1.0)}
_PLANE_NORMAL_AXIS = {"front": "Z", "top": "Y", "right": "X"}


def parse_ref(ref: str) -> tuple[str, tuple[str, ...]]:
    """``"face(F001,+Z)"`` -> ``("face", ("F001", "+Z"))``. Raises ValueError."""
    s = ref.replace(" ", "")
    for kind, rx in _REF_RES.items():
        m = rx.match(s)
        if m:
            groups = tuple(g for g in m.groups() if g is not None)
            if kind in ("face", "wall") and len(groups) == (3 if kind == "face" else 2):
                try:
                    parse(groups[-1])
                except ExprError as e:
                    raise ValueError(f"bad expression in {ref!r}: {e}") from e
            return kind, groups
    raise ValueError(f"not a valid ref: {ref!r}")


_EDGE_SELECTOR_RE = re.compile(r"^edges\((convex|concave)\)$")


def edge_selector(q: str) -> str | None:
    """'convex' / 'concave' for a whole-part selector (spec 2026-11-02-discrepancy-markup-design.md):
    every still-sharp circular edge coaxial with a turned part's axis whose corner is convex (an
    outside corner: general-note chamfers) or concave (an inside corner: general-note radii)."""
    m = _EDGE_SELECTOR_RE.match(q.replace(" ", ""))
    return m.group(1) if m else None


def parse_edge_query(q: str) -> tuple[str, str]:
    m = _EDGE_RE.match(q.replace(" ", ""))
    if not m:
        raise ValueError(f"not a valid edge query: {q!r} (use edge_between(<ref>,<ref>))")
    a, b = m.groups()
    parse_ref(a)
    parse_ref(b)
    return a, b


def ref_exprs(ref: str) -> list[str]:
    """Expressions embedded in a ref (face coordinate, wall radius)."""
    kind, args = parse_ref(ref)
    if (kind == "face" and len(args) == 3) or (kind == "wall" and len(args) == 2):
        return [args[-1]]
    return []


def resolve_ref(ref: str, dims: dict[str, float]) -> str:
    """The ref with its embedded expression evaluated: ``face(F001,+Z,0.565)``."""
    kind, args = parse_ref(ref)
    ex = ref_exprs(ref)
    if not ex:
        return ref.replace(" ", "")
    v = round(evaluate(ex[0], dims).value, 9)
    return f"{kind}({','.join(list(args[:-1]) + [repr(v)])})"


def resolve_edge_query(q: str, dims: dict[str, float]) -> str:
    if edge_selector(q):
        return q.replace(" ", "")
    a, b = parse_edge_query(q)
    return f"edge_between({resolve_ref(a, dims)},{resolve_ref(b, dims)})"


def ref_features(ref: str) -> set[str]:
    kind, args = parse_ref(ref)
    return {args[0]} if kind in ("face", "axis", "wall", "datum") and args[0] != "part" else set()


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- #
# Profiles (sketch coordinates u, v; see module doc)
# --------------------------------------------------------------------------- #
class Rect(_Base):
    shape: Literal["rect"] = "rect"
    w: Expr
    h: Expr
    anchor: Literal["corner", "center"] = "corner"
    u: Expr = "0"
    v: Expr = "0"


class Circle(_Base):
    shape: Literal["circle"] = "circle"
    d: Expr
    u: Expr = "0"
    v: Expr = "0"


class Slot(_Base):
    shape: Literal["slot"] = "slot"
    length: Expr  # center-to-center
    width: Expr
    angle: Expr = "0"  # degrees from +u
    u: Expr = "0"
    v: Expr = "0"


class Tube(_Base):
    """Rectangular or square tube section ("REC. TUBE 6 X 4 X .50"): outer w x h, wall t. One
    hollow profile, so a structural tube is one feature (spec 2026-11-09 large weldments §3.3)."""
    shape: Literal["tube"] = "tube"
    w: Expr
    h: Expr
    t: Expr
    anchor: Literal["corner", "center"] = "corner"
    u: Expr = "0"
    v: Expr = "0"


class Polygon(_Base):
    shape: Literal["polygon"] = "polygon"
    points: list[tuple[Expr, Expr]] = Field(min_length=3)


class Line(_Base):
    kind: Literal["line"] = "line"
    to: tuple[Expr, Expr]                 # end point (u, v)


class Arc(_Base):
    """A circular arc from the previous point to ``to`` about ``center``. Direction is explicit:
    a semicircular lobe is 180 deg either way (spec 2026-11-16-ir-path-profile-design.md)."""
    kind: Literal["arc"] = "arc"
    to: tuple[Expr, Expr]
    center: tuple[Expr, Expr]
    cw: bool = False                      # clockwise in the sketch's (u, v) frame


Segment = Annotated[Union[Line, Arc], Field(discriminator="kind")]


class Path(_Base):
    """A closed outline of lines and arcs (pockets with rounded corners, lobes, keyholes). The last
    segment ends at ``start``. Coordinates may be literals copied from a printed outline row in the
    feature's source_callouts (check ``path_grounded``)."""
    shape: Literal["path"] = "path"
    start: tuple[Expr, Expr]
    segments: list[Segment] = Field(min_length=2)


Profile = Annotated[Union[Rect, Circle, Slot, Polygon, Tube, Path], Field(discriminator="shape")]


class Decision(_Base):
    """An engineer's call where the drawing left something open (autonomous mode; spec
    docs/superpowers/specs/2026-11-29-autonomous-decisions-design.md). Recorded, never silent."""
    question: str
    choice: str
    basis: Literal["drawing", "standard", "convention", "judgment"] = "judgment"
    alternatives: list[str] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"] = "medium"


# --------------------------------------------------------------------------- #
# Features
# --------------------------------------------------------------------------- #
class _Feature(_Base):
    id: str = Field(pattern=r"^F\d{3,}$")
    rationale: str = ""
    source_callouts: list[str] = Field(default_factory=list)
    status: Literal["planned", "unresolved", "unsupported"] = "planned"
    justification: str = ""   # required when an expression uses a literal outside {0, 1, 2}
    decision: Optional[Decision] = None   # autonomous mode: what was decided, on what basis

    def exprs(self) -> list[tuple[str, str]]:
        """(field path, expression) for every expression in the feature."""
        out: list[tuple[str, str]] = []

        def walk(obj, path):
            if isinstance(obj, Decision):   # text, not expressions
                return
            if isinstance(obj, BaseModel):
                for name in type(obj).model_fields:
                    walk(getattr(obj, name), f"{path}.{name}" if path else name)
            elif isinstance(obj, (list, tuple)):
                for i, x in enumerate(obj):
                    walk(x, f"{path}[{i}]")
            elif (isinstance(obj, str) and path and obj not in ("thru", "equal")
                  and self._is_expr_field(path)):
                out.append((path, obj))

        walk(self, "")
        return out

    _NON_EXPR = {"id", "kind", "rationale", "status", "justification", "on", "op", "shape",
                 "anchor", "type", "thread", "seed", "mode", "dir", "dir1", "dir2", "axis",
                 "edges", "source_callouts", "operation", "member", "side", "base", "tilt"}

    def _is_expr_field(self, path: str) -> bool:
        leaf = re.sub(r"\[\d+\]", "", path.rsplit(".", 1)[-1])
        return leaf not in self._NON_EXPR

    def refs(self) -> list[str]:
        return []


def datum_frame(base: str, tilt: str, angle_deg: float,
                through: tuple[float, float, float]) -> tuple[tuple[float, ...], ...]:
    """(origin, u, v, n) of a reference plane, in global part coordinates (drawing units).

    ``base`` is ``plane(front|top|right)``; its normal is n0 (+Z, +Y, +X). ``tilt`` is the global
    signed axis the normal leans toward (perpendicular to n0), ``angle_deg`` how far (0..90):
    ``n = cos(a) n0 + sin(a) tilt``. ``v`` is the in-plane direction that climbs the slope
    (``-sin(a) n0 + cos(a) tilt``) and ``u = v x n``, so (u, v, n) is right-handed. A datum
    leaning from the right plane toward +Z by 40 deg is the plane an inclined bore leaving a
    vertical wall at 40 deg above horizontal is sketched on. Signless by construction: the
    drawing's own angle goes in as printed, the direction is named, never a rotation sign."""
    kind, args = parse_ref(base)
    if kind != "plane":
        raise ValueError(f"a datum's base must be plane(front|top|right), got {base!r}")
    n0 = _UNIT_AXIS[_PLANE_NORMAL_AXIS[args[0]]]
    t = tuple(_UNIT_AXIS[tilt[1]][i] * (1.0 if tilt[0] == "+" else -1.0) for i in range(3))
    if abs(sum(n0[i] * t[i] for i in range(3))) > 1e-12:
        raise ValueError(f"tilt {tilt} is not perpendicular to {base}'s normal")
    a = math.radians(angle_deg)
    c, sn = math.cos(a), math.sin(a)
    n = tuple(c * n0[i] + sn * t[i] for i in range(3))
    v = tuple(-sn * n0[i] + c * t[i] for i in range(3))
    u = (v[1] * n[2] - v[2] * n[1], v[2] * n[0] - v[0] * n[2], v[0] * n[1] - v[1] * n[0])
    return tuple(through), u, v, n


class Datum(_Feature):
    """A reference plane tilted off a base plane: the way to reach geometry no base plane or face
    is parallel to (an inclined branch, a slanted boss, an oblique drilled bore). It adds no
    material. ``through`` is a point on the plane, in GLOBAL part coordinates (it is also the
    origin of the local (u, v) used by prisms that start on it). ``base`` is plane(front|top|right),
    ``tilt`` the signed axis the base normal leans toward ("+Z"), ``angle`` how far in degrees (the
    printed angle's D-ID). See :func:`datum_frame`."""
    kind: Literal["datum"] = "datum"
    base: str = "plane(right)"
    tilt: str = Field(pattern=r"^[+-][XYZ]$")
    angle: Expr
    through: tuple[Expr, Expr, Expr]

    @field_validator("base")
    @classmethod
    def _base(cls, v):
        if parse_ref(v)[0] != "plane":
            raise ValueError("datum.base must be plane(front|top|right)")
        return v

    def refs(self):
        return [self.base]

    def frame(self, dims: dict[str, float]):
        return datum_frame(self.base, self.tilt, evaluate(self.angle, dims).value,
                           tuple(evaluate(e, dims).value for e in self.through))


class Prism(_Feature):
    kind: Literal["prism"] = "prism"
    on: str = "plane(front)"
    offset: Expr = "0"
    profile: Profile
    depth: Union[Expr, Literal["thru"]]
    op: Literal["add", "cut"] = "add"
    member: str = ""      # weldment: the drawing item (rough-size table) this body is; add only
    # A drafted wall (2026-11-16, NIST MTC_BOX's 21.8 deg flange flare, MTC_COVER's chamfers):
    # degrees, + = the outline shrinks going deeper along the extrusion, - = it grows. "outside"
    # removes everything OUTSIDE the profile over the depth range (a cut only): a chart STEP row.
    taper: Expr = "0"
    side: Literal["inside", "outside"] = "inside"

    @field_validator("on")
    @classmethod
    def _on(cls, v):
        parse_ref(v)
        return v

    def refs(self):
        return [self.on]


class Station(_Base):
    z: Expr
    r: Expr


class Revolve(_Feature):
    kind: Literal["revolve"] = "revolve"
    axis: str = "axis(part)"
    outer: list[Station] = Field(min_length=2)
    inner: list[Station] = Field(default_factory=list)   # bore profile (empty = solid)
    op: Literal["add", "cut"] = "add"
    member: str = ""      # weldment: the drawing item this body is; add only

    @field_validator("axis")
    @classmethod
    def _axis(cls, v):
        if parse_ref(v)[0] != "axis":
            raise ValueError("revolve.axis must be an axis(...) ref")
        return v

    def refs(self):
        return [self.axis]


# Included angle of a countersink whose callout gives none: flat-head screws are 82 deg
# (inch, ASME B18.3) and 90 deg (metric, ISO 10642). Public standards, not MTI's table.
CSINK_ANGLE_DEFAULT = {"inch": 82.0, "mm": 90.0}


class HoleSpec(_Base):
    type: Literal["thru", "blind", "cbore", "csink", "tapped"] = "thru"
    d: Expr
    depth: Optional[Expr] = None          # blind/tapped
    cbore_d: Optional[Expr] = None
    cbore_depth: Optional[Expr] = None
    csink_d: Optional[Expr] = None        # countersink diameter at the start face
    csink_angle: Optional[Expr] = None    # included angle, degrees (None = CSINK_ANGLE_DEFAULT)
    thread: str = ""                      # cosmetic only (CLAUDE.md rule 7)


class Hole(_Feature):
    kind: Literal["hole"] = "hole"
    on: str                               # start face (or plane) and into-material direction
    u: Expr
    v: Expr
    spec: HoleSpec

    @field_validator("on")
    @classmethod
    def _on(cls, v):
        parse_ref(v)
        return v

    def refs(self):
        return [self.on]


class Pattern(_Feature):
    kind: Literal["pattern"] = "pattern"
    seed: str = Field(pattern=r"^F\d{3,}$")
    mode: Literal["linear", "grid", "circular"]
    dir: str = "+X"
    count: Expr = "1"
    pitch: Expr = "0"
    dir2: str = "+Y"
    count2: Expr = "1"
    pitch2: Expr = "0"
    axis: str = "axis(part)"
    start_angle: Expr = "0"               # degrees; literal allowed when the drawing implies it
    step: Union[Literal["equal"], Expr] = "equal"
    skip: list[int] = Field(default_factory=list)

    def refs(self):
        return [self.axis] if self.mode == "circular" else []


class EdgeOp(_Feature):
    kind: Literal["edge_op"] = "edge_op"
    operation: Literal["fillet", "chamfer"]
    size: Expr
    angle: Expr = "45"                    # chamfer angle, degrees
    edges: list[str] = Field(min_length=1)

    @field_validator("edges")
    @classmethod
    def _edges(cls, v):
        for q in v:
            if not edge_selector(q):
                parse_edge_query(q)
        return v

    def refs(self):
        return [r for q in self.edges if not edge_selector(q) for r in parse_edge_query(q)]


class StructuralProfile(_Base):
    """A weldment profile as the rough-size table prints it: library standard, shape and size
    ("ansi inch", "square tube", "3 x 3 x 0.25"). Text, not expressions."""
    standard: str = "ansi inch"
    shape: str
    size: str


_LAYOUT_AXIS = {"front": 2, "top": 1, "right": 0}   # the layout plane's normal: z, y, x


class Structural(_Feature):
    """A weldment structural member (spec 2026-11-29-structural-members-design.md): the profile
    swept straight along its layout line, one SolidWorks Structural Member per member, square-cut
    ends. ``start``/``end`` are the line's end points (x, y, z) in the part frame, GLOBAL
    coordinates; both lie in ``plane`` (the layout sketch plane, at their shared coordinate along
    its normal). The section is centered on the line, its first size number across the line in
    that plane. Joints come from the layout: a member fitted between two others ends at their faces."""
    kind: Literal["structural"] = "structural"
    start: tuple[Expr, Expr, Expr]
    end: tuple[Expr, Expr, Expr]
    plane: Literal["front", "top", "right"] = "front"
    profile: StructuralProfile
    op: Literal["add"] = "add"     # always adds a body (generic weldment rules read op)
    member: str = ""               # weldment: the rough-size table item this body is
    material: str = ""             # as printed (advisory; never guessed)

    def exprs(self) -> list[tuple[str, str]]:
        return ([(f"start[{i}]", e) for i, e in enumerate(self.start)]
                + [(f"end[{i}]", e) for i, e in enumerate(self.end)])

    def points(self, dims: dict[str, float]) -> tuple[tuple[float, ...], tuple[float, ...]]:
        ev = lambda e: evaluate(e, dims).value   # noqa: E731
        return tuple(ev(e) for e in self.start), tuple(ev(e) for e in self.end)


def check_datum_use(f, dims: dict[str, float], datums: set[str]) -> list[Finding]:
    """A Datum needs a tilt perpendicular to its base and an angle in (0, 90]; a feature that starts
    on one is a prism with no offset and a finite depth, and the datum must be built (planned)."""
    out: list[Finding] = []
    if isinstance(f, Datum):
        try:
            frame = f.frame(dims)
            ang = evaluate(f.angle, dims).value
        except ExprError:
            return out                                     # reported as bad_expr
        except ValueError as e:
            return [Finding(severity="error", code="datum_frame", feature=f.id, message=f"{f.id}: {e}")]
        if not 0.0 < ang <= 90.0:
            out.append(Finding(severity="error", code="datum_angle", feature=f.id,
                               message=f"{f.id}: a datum's angle is between 0 and 90 degrees (got {ang:g}); "
                                       "name the lean direction in tilt instead of a negative angle"))
        return out
    for r in f.refs():
        if parse_ref(r)[0] != "datum":
            continue
        fid = parse_ref(r)[1][0]
        if not isinstance(f, Prism):
            out.append(Finding(severity="error", code="datum_start", feature=f.id,
                               message=f"{f.id}: only a prism can start on a datum plane ({r})"))
            continue
        if fid not in datums:
            out.append(Finding(severity="error", code="datum_missing", feature=f.id,
                               message=f"{f.id}: {r} is not a built (planned) datum"))
        try:
            off = evaluate(f.offset, dims).value
        except ExprError:
            off = 0.0
        if abs(off) > 1e-12:
            out.append(Finding(severity="error", code="datum_offset", feature=f.id,
                               message=f"{f.id}: a feature on a datum plane starts AT it (offset 0); move the "
                                       "start by placing another datum through the new point"))
        if f.depth == "thru":
            out.append(Finding(severity="error", code="datum_thru", feature=f.id,
                               message=f"{f.id}: depth 'thru' is not defined along a datum's normal; "
                                       "give the length as an expression"))
    return out


def check_structural(f: Structural, dims: dict[str, float]) -> list[Finding]:
    """Zero-length line, end points off the layout plane, a profile with no library file (error),
    a size with no reference cross-section (warning: the reference can't build it)."""
    from pipeline.ir import sections

    out: list[Finding] = []
    p = f.profile
    if not sections.known_shape(p.standard, p.shape):
        out.append(Finding(severity="error", code="structural_profile", feature=f.id,
                           message=f"{f.id}: no bundled profile {p.standard!r} / {p.shape!r} "
                                   f"(known: {dict(sections.BUNDLED_SHAPES)})"))
    elif sections.section(p.standard, p.shape, p.size) is None:
        out.append(Finding(severity="warning", code="structural_size", feature=f.id,
                           message=f"{f.id}: no reference cross-section for {p.shape} {p.size!r} "
                                   f"(supported: {sections.supported(p.standard, p.shape)})"))
    try:
        a, b = f.points(dims)
    except ExprError:
        return out                                     # reported as bad_expr
    if math.dist(a, b) < 1e-9:
        out.append(Finding(severity="error", code="structural_zero_length", feature=f.id,
                           message=f"{f.id}: the layout line has zero length ({a})"))
    i = _LAYOUT_AXIS[f.plane]
    if abs(a[i] - b[i]) > 1e-9:
        out.append(Finding(severity="error", code="structural_plane", feature=f.id,
                           message=f"{f.id}: the line leaves the {f.plane} layout plane "
                                   f"({'xyz'[i]} {a[i]:g} -> {b[i]:g}); pick the plane that holds it"))
    return out


FeatureIR = Annotated[Union[Prism, Revolve, Hole, Pattern, EdgeOp, Structural, Datum], Field(discriminator="kind")]


class Frame(_Base):
    origin_kind: Literal["corner", "axis_end"]
    units: Literal["inch", "mm"]
    view_map: dict[str, str] = Field(default_factory=dict)   # e.g. {"front": "-Z", "side": "+X"}


class Finding(_Base):
    severity: Literal["error", "warning", "info"]
    code: str
    feature: str = ""
    message: str


class Member(_Base):
    """One item of a weldment's rough-size table ("ITEM / QTY / ROUGH SIZE / MAT'L")."""
    id: str = Field(pattern=r"^[A-Za-z0-9]{1,4}$")   # the item letter or number as printed
    qty: int = Field(default=1, ge=1)
    size: str = ""        # rough size as printed, e.g. "1.50 X 14.00 X 19.50"
    material: str = ""


class BuildPlan(_Base):
    ir_version: str = IR_VERSION
    part: str
    frame: Frame
    features: list[FeatureIR]
    notes: list[str] = Field(default_factory=list)
    weldment: bool = False                            # welded construction: one body per member
    members: list[Member] = Field(default_factory=list)
    material: str = ""                                # title-block MATERIAL as printed (pipeline/materials.py)

    def feature(self, fid: str):
        return next((f for f in self.features if f.id == fid), None)

    def check(self, dims: dict[str, float], reference_ids: frozenset[str] = frozenset()) -> list[Finding]:
        """The deterministic core of Gate 1 (PRD B1). Errors can't be overruled (B3)."""
        found: list[Finding] = []
        seen: set[str] = set()
        used: set[str] = set()
        datums = {g.id for g in self.features if isinstance(g, Datum) and g.status == "planned"}
        for f in self.features:
            if f.id in seen:
                found.append(Finding(severity="error", code="duplicate_id", feature=f.id,
                                     message=f"feature id {f.id} is used twice"))
            if f.status == "unresolved":
                found.append(Finding(severity="error", code="unresolved", feature=f.id,
                                     message=f"{f.id} is unresolved: {f.rationale or 'no grounded geometry'}"))
            elif f.status == "unsupported":
                found.append(Finding(severity="info", code="unsupported", feature=f.id,
                                     message=f"{f.id} is unsupported and will not be built"))
            if f.decision is not None and not (f.decision.question.strip() and f.decision.choice.strip()):
                found.append(Finding(severity="error", code="bad_decision", feature=f.id,
                                     message=f"{f.id}: a decision needs the question and the choice made"))
            # Grounding and references of a feature that is not built (unresolved/unsupported)
            # are part of its open question, not a broken build: warnings, so a feature the
            # staged merge contained never rejects the whole part at Gate 1 (A04039E 2026-11-24).
            # bad_expr stays an error everywhere (an expression must always parse).
            soft = "error" if f.status == "planned" else "warning"
            for path, e in f.exprs():
                try:
                    used |= evaluate(e, dims).dim_ids
                except ExprError as err:
                    found.append(Finding(severity="error", code="bad_expr", feature=f.id,
                                         message=f"{path} = {e!r}: {err}"))
                    continue
                # Counts ("4X") and angles ("EQ SP") come from callouts, not lengths. A path
                # coordinate copied from its printed outline row is grounded (path_grounded).
                if path.startswith(("profile.start", "profile.segments")):
                    if ungrounded_literals(e) and not _printed_in(e, f.source_callouts):
                        found.append(Finding(severity=soft, code="path_grounded", feature=f.id,
                                             message=f"{path} = {e!r} is not printed in the feature's "
                                                     "source_callouts (copy outline coordinates exactly)"))
                    continue
                if (ungrounded_literals(e) and not f.justification
                        and not path.endswith(("angle", "start_angle", "count", "count2", "step", "taper"))):
                    found.append(Finding(severity=soft, code="ungrounded_literal", feature=f.id,
                                         message=f"{path} = {e!r} uses literal(s) "
                                                 f"{sorted(ungrounded_literals(e))} without a justification"))
            for r in f.refs():
                for e in ref_exprs(r):
                    try:
                        used |= evaluate(e, dims).dim_ids
                    except ExprError as err:
                        found.append(Finding(severity="error", code="bad_expr", feature=f.id,
                                             message=f"{r}: {err}"))
                for rf in ref_features(r):
                    if rf not in seen:
                        found.append(Finding(severity=soft, code="dangling_ref", feature=f.id,
                                             message=f"{r} refers to {rf}, which is not an earlier feature"))
            if isinstance(f, Prism) and isinstance(f.profile, Path) and f.status == "planned":
                found += check_path(f, dims)
            if isinstance(f, Prism) and f.status == "planned":
                if f.side == "outside" and f.op != "cut":
                    found.append(Finding(severity="error", code="bad_side", feature=f.id,
                                         message=f"{f.id}: side 'outside' is only valid for a cut"))
                if str(f.taper).strip() not in ("0", "0.0") and f.depth == "thru":
                    found.append(Finding(severity="error", code="bad_taper", feature=f.id,
                                         message=f"{f.id}: a tapered prism needs a depth, not 'thru'"))
            if isinstance(f, Structural) and f.status == "planned":
                found += check_structural(f, dims)
            if f.status == "planned":
                found += check_datum_use(f, dims, datums)
            if isinstance(f, Pattern) and f.seed not in seen:
                found.append(Finding(severity=soft, code="dangling_ref", feature=f.id,
                                     message=f"pattern seed {f.seed} is not an earlier feature"))
            seen.add(f.id)
        for d in sorted(set(dims) - used - set(reference_ids)):
            found.append(Finding(severity="warning", code="unused_dimension",
                                 message=f"{d} is not used by any feature"))
        found += self.check_weldment()
        return found

    def check_weldment(self) -> list[Finding]:
        """Weldment rules: every planned add body names a listed member, and each member has as
        many bodies as its quantity (one add feature per body; machining cuts come after)."""
        found: list[Finding] = []
        bodies = [f for f in self.features if isinstance(f, (Prism, Revolve, Structural))]
        tagged = [f for f in bodies if f.member]
        for f in tagged:
            if f.op != "add":
                found.append(Finding(severity="error", code="member_on_cut", feature=f.id,
                                     message=f"{f.id} is a cut; only an add feature can be member {f.member}"))
        if not self.weldment:
            for f in bodies:
                if isinstance(f, Structural):
                    found.append(Finding(severity="error", code="structural_without_weldment", feature=f.id,
                                         message=f"{f.id} is a structural member but the plan is not a "
                                                 "weldment (weldment: true)"))
            if tagged or self.members:
                found.append(Finding(severity="error", code="member_without_weldment",
                                     message="members are set but the plan is not a weldment (weldment: true)"))
            return found
        ids = {m.id for m in self.members}
        if not ids:
            found.append(Finding(severity="error", code="weldment_without_members",
                                 message="a weldment plan must list its members (the rough-size table)"))
        for f in bodies:
            if f.op == "add" and f.status == "planned" and not f.member:
                found.append(Finding(severity="error", code="body_without_member", feature=f.id,
                                     message=f"{f.id} adds material but names no member"))
            elif f.member and ids and f.member not in ids:
                found.append(Finding(severity="error", code="unknown_member", feature=f.id,
                                     message=f"{f.id} names member {f.member}, which is not in members"))
        for m in self.members:
            n = sum(1 for f in tagged if f.member == m.id and f.op == "add" and f.status == "planned")
            if n != m.qty:
                found.append(Finding(severity="warning", code="member_count",
                                     message=f"member {m.id}: qty {m.qty} but {n} planned body/bodies"))
        return found


def plan_dim_ids(plan: BuildPlan) -> frozenset[str]:
    return frozenset(i for f in plan.features for _, e in f.exprs() for i in dim_ids(e))


# --------------------------------------------------------------------------- #
# path profiles (spec 2026-11-16-ir-path-profile-design.md)
# --------------------------------------------------------------------------- #
def _printed_in(expr: str, callouts: list[str]) -> bool:
    """A literal expression appears, as printed, in one of the callouts."""
    s = str(expr).strip()
    pat = re.compile(r"(?<![\d.])" + re.escape(s) + r"(?![\d])")
    return any(pat.search(c) for c in callouts)


def _decimals(exprs: list[str]) -> int:
    d = [len(x.split(".")[1]) for x in (str(e).strip() for e in exprs) if re.fullmatch(r"-?\d+\.\d+", x)]
    return max(d) if d else 3


def path_points(p: "Path", dims: dict[str, float]):
    """(start, [(kind, end, center, cw)]) evaluated."""
    ev = lambda e: evaluate(e, dims).value   # noqa: E731
    start = (ev(p.start[0]), ev(p.start[1]))
    segs = [(s.kind, (ev(s.to[0]), ev(s.to[1])),
             (ev(s.center[0]), ev(s.center[1])) if s.kind == "arc" else None,
             getattr(s, "cw", False)) for s in p.segments]
    return start, segs


def check_path(f, dims: dict[str, float]) -> list[Finding]:
    """path_closed and arc_radius, to printed precision: 1.5 units of the last printed place (two
    decimals: 0.015; rounding both the centre and an end point can move a radius by ~0.007)."""
    out: list[Finding] = []
    p = f.profile
    try:
        start, segs = path_points(p, dims)
    except ExprError:
        return out                                     # reported as bad_expr
    raw = [x for s in p.segments for x in (*s.to, *(getattr(s, "center", None) or ()))] + list(p.start)
    tol = 1.5 * 10 ** -_decimals(raw)
    prev = start
    for i, (kind, end, center, _) in enumerate(segs):
        if kind == "arc":
            r1, r2 = math.dist(prev, center), math.dist(end, center)
            if abs(r1 - r2) > tol:
                out.append(Finding(severity="error", code="arc_radius", feature=f.id,
                                   message=f"segment {i}: arc radius {r1:.4f} at its start, {r2:.4f} at its end "
                                           f"(more than {tol:g} apart)"))
        prev = end
    if math.dist(prev, start) > tol:
        out.append(Finding(severity="error", code="path_closed", feature=f.id,
                           message=f"the path ends at {prev}, not at its start {start}"))
    return out
