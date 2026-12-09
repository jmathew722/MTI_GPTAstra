"""Planner: a vision LLM writes a Feature-IR BuildPlan from DrawingData + the drawing images.

IR v2 Task 7 (spec: docs/superpowers/specs/2026-09-28-feature-ir-v2-design.md, Planner).

* One tool, ``submit_build_plan``, whose input is a :class:`pipeline.ir.model.BuildPlan`.
* **Model: GPT-6 Astra (OpenAI) only** (project decision 2026-10-04: no model
  benchmark). It goes through :mod:`pipeline.openai_adapter` (Responses API, non-strict
  function tool), the same path the extractor uses. The ``Planner`` base class keeps the
  repair loop provider-neutral if another backend is ever needed.
* **Deterministic repair loop (Gate-1 lite):** a plan that fails Pydantic validation, or
  whose ``BuildPlan.check`` has structural errors (bad expression, dangling ref,
  ungrounded literal, duplicate id), goes back with the findings, up to
  ``MAX_REPAIRS`` times. ``unresolved`` features are allowed: they are the honest answer
  for things a drawing doesn't settle.
* Every completion goes through the $20 budget guard and the token ledger (role "planner").
Model IDs come from ``config/models.json``; nothing is hard-coded at a call site.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from pydantic import ValidationError

from pipeline import budget
from pipeline.ir.model import BuildPlan, Finding
from pipeline.schema import DrawingData
from pipeline.token_tracker import current_scope, record_completion, scope
from utils.logger import get_logger

log = get_logger()

CONFIG = Path(__file__).resolve().parent.parent / "config" / "models.json"
TOOL_NAME = "submit_build_plan"
MAX_REPAIRS = 2
# path_grounded since 2026-11-24: sent back like an ungrounded literal (spec 2026-11-16 §2.2); it was
# rejected outright, and GPT-6.2 Astra lost A04039E, A05029E and SB19256 to it
STRUCTURAL = {"bad_expr", "dangling_ref", "ungrounded_literal", "duplicate_id", "path_grounded", "bad_decision"}
GOLDEN_EXAMPLE = Path(__file__).resolve().parent.parent / "tests" / "golden" / "ir" / "demo_plate.json"


def pinned(provider: str) -> tuple[str, dict]:
    """The planner model for ``provider`` from ``config/models.json``.

    ``PLANNER_MODEL`` overrides the pin for a model experiment (e.g. the GPT-6.2 Astra A/B,
    spec 2026-11-24). The usage ledger records the model on every row, so runs stay attributable.
    """
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    model = cfg["planner"][provider]
    override = os.getenv("PLANNER_MODEL", "").strip()
    if override and override != model:
        log.warning("PLANNER_MODEL=%s overrides the pinned planner model %s (experiment run)", override, model)
        model = override
    return model, cfg.get("planner_settings", {}).get(provider, {})


SYSTEM_PROMPT = """\
You are a senior manufacturing engineer turning a 2D engineering drawing into a typed CAD \
build plan (Feature IR v2). You get the drawing images (the FULL sheet first, then view \
crops) and a prior machine extraction (DrawingData) whose dimension IDs (D###) you must use. \
Deterministic code builds your plan in CadQuery and SolidWorks, so geometry must be exact.

Submit the plan by calling the submit_build_plan tool exactly once.

FRAME (one per part, drawing units):
- Turned/round parts: origin_kind "axis_end". The part axis is +Z, z = 0 at one end face.
- Prismatic parts: origin_kind "corner". The envelope min corner is at the origin, built toward +X, +Y, +Z.
- Sketch coordinates (u, v) are GLOBAL in-plane coordinates: front/±Z faces -> (x, y),
  top/±Y -> (x, z), right/±X -> (y, z). Never use a local frame.

REFS (strings): plane(front|top|right); face(F###,±X|±Y|±Z) or face(F###,±Z,<z expr>) to pick one of
several parallel faces of a stepped body; wall(F###) or wall(F###,<radius expr>) for curved faces;
axis(part) or axis(F###); datum(F###) (a reference plane built by a datum feature). Edge queries: edge_between(<ref>,<ref>).

DIRECTION: from a face, op "add" goes outward and op "cut" goes into the material. From a base
plane, both go +normal; "offset" moves the start plane. Holes start at "on" and go into the
material; depth "thru" cuts through everything. A RADIAL hole (drilled into the outside of a
turned part, toward its axis) starts on wall(F###,<radius expr>), with u = its angle in degrees
about the part axis from +X toward +Y (as drawn in the end view) and v = its axial station z;
depth is radial from that surface ("THRU (1) WALL" = the wall thickness, "thru" = the whole
diameter). Repeat it with a circular pattern about axis(part).

FEATURES: prism (rect/circle/slot/polygon/path profile), revolve (outer/inner (z, r) stations; a
turned part's necks, grooves and shoulders are steps in the stations, not separate cuts), hole
(thru/blind/cbore/csink/tapped; threads are cosmetic: give the tap drill as d), pattern
(linear/grid/circular about axis(part)), edge_op (fillet/chamfer on edge queries), datum (a
reference plane, below).
REFERENCE PLANES (kind "datum"): anything inclined, slanted or oblique (an angled branch or boss, a
bore drilled at 40 deg, a feature on a face no base plane is parallel to) is NOT unsupported: build
a datum plane square to the feature's axis, then sketch the feature on it. One datum feature:
{"kind": "datum", "id": "F###", "base": "plane(front|top|right)", "tilt": "+X|-X|+Y|-Y|+Z|-Z",
"angle": <the printed angle's D-ID>, "through": [x, y, z]}. The plane's normal is the base plane's
normal leaned toward "tilt" by "angle" degrees (0 < angle <= 90): pick the base plane whose normal
is the feature axis' nearest axis, and "tilt" = the global axis the feature axis leans toward. A bore
whose axis rises 40 deg above horizontal toward +X: base plane(right) (normal +X), tilt "+Z",
angle 40. An angle measured from the other axis is 90 minus it. "through" is a GLOBAL point the
feature axis passes through (usually where it meets another axis: expressions over the D-IDs, e.g.
the column axis at the printed height). Then a PRISM starts on it: "on": "datum(F###)", "offset": 0,
a finite "depth" ALONG the axis (never "thru"), and the profile's (u, v) are LOCAL to the plane,
origin at "through" (a feature centered on the axis is u = 0, v = 0). Both op "add" and op "cut"
run along the datum's +normal from the plane. So an inclined tube is a circle prism "add" on the
datum, its bore a smaller circle prism "cut" on the same datum, and its end trimmed square to a
printed position by an ordinary prism "cut" from plane(front|top|right) with an offset, or
bored deeper with a second datum placed through the new start point. Run the tube's depth past
the trim so the trim cuts it clean (a length like "D017 / cos(D015) + D013" over the dimension
that bounds it). Only prisms (circle, rect, polygon profiles) start on a datum; do not pattern them.
A slot profile's length is CENTER-TO-CENTER of its two end radii, not the overall length:
overall = length + width. A slot drawn as "R .62 at 2.94 from center, open to the edge" has its
end center at 2.94; (u, v) is the midpoint between the two end centers.
A COUNTERSUNK hole ("C'SINK", "CSK", "COUNTERSINK", "82° x .50 DIA", "90° X Ø13", "100° CSK",
"C'SINK FOR #10 FLAT HD SCR") is type csink: d = the drill, csink_d = the countersink diameter
AT THE START FACE, csink_angle = the included angle in degrees (82, 90, 100, ...; null if not
printed). Thru unless a drill depth is given. A callout that names the screw but prints no
countersink diameter ("C'SINK FOR #10 FLAT HD SCR", "DR. & C'SINK FOR .250 FLAT HD. SCR."): still
plan it as type csink, with d = the drill expression (the screw size if no drill is printed),
csink_d = THE SAME expression as d (a placeholder), csink_angle null, the callout text in
source_callouts, and a justification "countersink size from callout default D10 (MTI screw
table)". Callout default D10 then fills csink_d, the standard angle and the clearance drill from
MTI's screw table; never invent or compute those sizes yourself.
THE COUNTERSUNK FACE is the face the countersink is drawn on; plan "on" as that face. In the plan
(end-on) view, a hole drawn as two concentric circles (the larger one the countersink rim) is
countersunk on the viewed (near) face. In a section or side view the cone opens toward the
countersunk face. A countersink drawn only in hidden lines is on the far face. Only if the views
genuinely don't show it, mark the hole unresolved with a rationale asking which face is
countersunk, but STILL give it type csink and its full size (as above): only the face stays open.
PATH profiles: any closed outline with arcs (rounded pockets, lobes, keyholes, obrounds; an outline
row "FROM x,y > x,y > ARC Rr C cx,cy TO x,y CW|CCW ..."):
{"shape": "path", "start": [u, v], "segments": [{"kind": "line", "to": [u, v]},
{"kind": "arc", "to": [u, v], "center": [cu, cv], "cw": true|false}, ...]}; the last segment ends at
start. Copy coordinates EXACTLY as printed (e.g. "87.08"; they are checked against the row in
source_callouts, which must hold that row) and give each arc's printed direction. Never replace an
arc with polygon points, and never mark an outline unsupported because it has arcs. A pocket that
leaves material inside (LEAVE ISLAND) is the outer path cut plus the island path added back over
the same depth range.
STEP rows ("REMOVE ALL MATERIAL OUTSIDE THIS OUTLINE"): ONE prism cut with "side": "outside" and that
outline as its profile, over the row's depth range. TAPERED rows (an outline that changes linearly
with depth, "WALLS a DEG"): one prism with "taper": a in degrees, + when the outline shrinks going
deeper, - when it grows, its profile the outline at the start of the depth range (from the row's two
outlines, at their printed depths, extended linearly to the range's start). Never approximate a
taper with steps.

MATERIAL: copy the drawing's "material" (title block) into the plan's "material" exactly as printed
(empty if none). Never translate it to a library name; the pipeline maps it.

WELDMENTS: a part drawn as WELDED CONSTRUCTION (a "WELDED CONSTRUCTION" / "WELD, NORMALIZE & FINISH
MACHINE" note with an ITEM / QTY / ROUGH SIZE / MAT'L table) is a weldment. Set "weldment": true
and list every table row in "members" (id = the item letter or number as printed, qty, size and
material as printed). Build each member BODY as ONE add feature (prism or revolve) naming it in
"member"; a member with qty 2 gets two add features with the same member id. Size each body to
its FINISHED geometry from the views, not the rough size (rough sizes include machining stock).
A tube is its outer prism plus a cut for the bore. Members touch but never overlap: a plate
welded onto another stops at its face. Machining done after welding (holes, bores, faced
surfaces) is ordinary cut/hole features with no member. Never model weld beads.
STRUCTURAL MEMBERS: a member whose table row names a standard tube, pipe, angle or channel size
("SQ. TUBE 3 X 3 X .25", "REC. TUBE 6 X 4 X .25") is ONE "structural" feature per body, not a prism:
{"kind": "structural", "start": [x, y, z], "end": [x, y, z], "plane": "front"|"top"|"right",
"profile": {"standard": "ansi inch", "shape": "square tube"|"rectangular tube"|"pipe"|"angle iron"|
"c channel"|"s section", "size": "3 x 3 x 0.25"}, "member": item id}. start/end = the member's
CENTERLINE end points (global part coordinates, expressions); both lie in "plane" (front: same z,
top: same y, right: same x). The section is centered on the line; its first size number lies across
the line in that plane, the second along the plane's normal. Ends are square-cut butt joints: a rail
runs its full length, a member fitted between two rails ends at their inner faces. Plates, bars and
machined blocks stay prisms.

NUMBERS ARE EXPRESSIONS over the D-IDs: "D003", "D001 / 2", "(D001 - D002) / 2". 1 and 2 are
free only as scale factors. Any other literal, or any added/subtracted constant, needs a
"justification" on that feature that cites its source: a value printed on the drawing but missing
from the extraction ("1.000 DIA. read from section A-A"), or a named standard ("drill .281 for a
.250 SHCS, standard counterbore chart"). Counts ("4X") and angles may be literal.
A value that follows from a printed ANGLE uses sin, cos or tan of that angle's D-ID (in degrees) and
sqrt where needed: "D040 * tan(D013)", "D038 * cos(D013 / 2)", never a typed-out constant such as
0.267949. Outline (path) coordinates on a dimensioned drawing are expressions like these; only a
coordinate copied from a printed outline row may be a literal.

THE EXTRACTION CAN BE WRONG. Trust the drawing: re-read every value against the images, prefer the
full sheet over crops (crops can hide callouts), and use section views to tell bores from solid.

CUTS MUST OVERSHOOT. A cut meant to break through a surface must extend PAST it, never end exactly
on it: SolidWorks rejects zero-thickness (coincident or tangent) geometry. Size the profile or depth
with a larger existing dimension (e.g. reach the OD with "D001", not "D001 / 2"; run a full-length
keyway from "-D004" to "D002 + D004"), or use depth "thru". Only the overshoot leaves the part, so the
geometry is unchanged. A cut that must STOP inside the material (a blind slot) uses the exact dimension.

GROUNDED IS NOT THE SAME AS PRINTED. These are PLANNED (status "planned") with a justification,
never "unresolved"; the report flags them for review:
- Sizes a named standard fixes: the clearance drill and counterbore for a named socket-head cap
  screw (use the SHCS TABLE below), or the tap drill for a named thread (e.g. 5/16 for 3/8-16 UNC).
- Symmetry the drawing shows: holes drawn mirror-image about a centerline with one side
  dimensioned (e.g. "2-HLS" at +-2.75, or a 3-hole pattern given as 2.875 / 2.490 / 1.438) are
  placed symmetrically.
- Extents the views show: a keyway or slot runs exactly as far as its lines run in the views.
- Blind drilled holes: a printed drill depth is to the FULL DIAMETER (standard drafting
  convention; ASME Y14.5). Model a flat-bottom blind hole of that depth; the drill point is
  cosmetic. Plan it; the drill-point angle is not a question for a human.
Use "unresolved" only when the drawing gives NO basis.

PRINTED PRECISION. Printed values are rounded to the places shown. Values that agree within half a
unit of the last printed place (+-0.005 at two decimals, +-0.05 at one, +-0.0005 at three) are the
SAME value: an arc printed R3.18 whose center is 3.17 from its tangent point is one tangent arc.
Build it from the printed radius and center; never ask about a difference within that precision. A
larger difference is a real conflict: ask.
DEPTH RANGES. A table or chart row that gives "DEPTH a-b" bounds that feature: remove material
only from depth a to depth b (measured from the face its view names). Never plan it "thru" unless
its range runs the part's full thickness.

NEVER GUESS. If the drawing does not settle something (an edge break given only as "TYP" without
clear edges, a radius given only as a MAX, "C/R" chamfer-or-radius, an unreadable callout), add the
feature with status "unresolved" and a one-line rationale stating the question for a human.
Use "unsupported" for features outside the IR (threads beyond cosmetic, lofts, ...). An inclined or
oblique feature is inside the IR: build it on a datum plane (REFERENCE PLANES above), never "unsupported".
Give every feature a short rationale and the verbatim callout text in source_callouts.
"""
NEVER_GUESS = 'NEVER GUESS. If the drawing does not settle something (an edge break given only as "TYP" without\nclear edges, a radius given only as a MAX, "C/R" chamfer-or-radius, an unreadable callout), add the\nfeature with status "unresolved" and a one-line rationale stating the question for a human.\n'
CSK_ASK = "genuinely don't show it, mark the hole unresolved with a rationale asking which face is\ncountersunk, but STILL give it type csink and its full size (as above): only the face stays open."


# --- modes (spec 2026-11-29-autonomous-decisions-design.md) --------------------------------- #
# SYSTEM_PROMPT above is the REVIEW-mode text (ask a human when the drawing doesn't settle it).
# Autonomous mode (the default) swaps those instructions for an engineer's decision, recorded.
DECIDE = """DECIDE LIKE AN ENGINEER (autonomous mode). Never leave a feature out because the drawing is not
perfectly explicit: a part missing a feature is wrong for certain, a reasoned call is usually right.
When the drawing leaves something open, make the call a working engineer would, build the feature
(status "planned") and record it in the feature's "decision":
{"question": what was open, "choice": what you built, "basis": "drawing" | "standard" |
"convention" | "judgment", "alternatives": [the other readings], "confidence": "high" | "medium" | "low"}.
Prefer, in this order: what the views and sections show (extents, symmetry, counts, which face) ->
a named standard (fastener charts, tap drills, spotface cleanup depth, ASME Y14.5) -> drafting
convention (a family / tabulated drawing builds the row whose dash number matches the part number,
else the first row; a limit-only size like "R .03 MAX" or a min/max pair is modeled at the printed
limit or the mean of the pair) -> your best engineering judgment. Numbers stay expressions over the
D-IDs; a value you chose that the drawing does not print needs the usual justification.
Keep status "unresolved" ONLY for (a) a callout you cannot read at all, and (b) the house-rule
callouts, which a measured MTI rule settles after planning: a radius given only as "R ... MAX" on an
edge break, "C/R", "BREAK ALL SHARP CORNERS" / general edge-break notes, and a tap given only a
thread depth. Give those their full geometry and a one-line rationale.
"""
CSK_DECIDE = """genuinely don't show it, decide the countersunk face (the face the hole is dimensioned
from, else the face it is viewed on) and record it as a decision; give it type csink and its full
size (as above)."""


def pipeline_mode() -> str:
    """PIPELINE_MODE: "autonomous" (default: decide, document, build) or "review" (ask a human)."""
    mode = os.environ.get("PIPELINE_MODE", "autonomous").strip().lower()
    return mode if mode in ("autonomous", "review") else "autonomous"


def system_prompt(mode: str | None = None) -> str:
    if (mode or pipeline_mode()) == "review":
        return SYSTEM_PROMPT
    return SYSTEM_PROMPT.replace(NEVER_GUESS, DECIDE).replace(CSK_ASK, CSK_DECIDE)


def _tool() -> dict:
    return {"name": TOOL_NAME,
            "description": "Submit the complete Feature IR v2 build plan for this drawing.",
            "input_schema": BuildPlan.model_json_schema()}


def drawing_payload(m: DrawingData) -> str:
    """Compact DrawingData for the prompt: what the planner needs to cite D-IDs."""
    dims = [{k: v for k, v in d.model_dump(mode="json").items()
             if k in ("id", "type", "value", "unit", "applies_to", "feature_ref", "view", "is_reference",
                      "tolerance_plus", "tolerance_minus", "notes", "value_unclear")}
            for d in m.dimensions]
    return json.dumps({
        "part": m.part_number or m.part_name, "units": m.units.value,
        "general_tolerance": m.general_tolerance, "material": m.material, "dimensions": dims,
        "hole_callouts": [h.model_dump(mode="json") for h in m.hole_callouts],
        "features_read": [{"id": f.id, "type": f.type.value, "description": f.description} for f in m.features],
        "warnings": m.warnings,
    }, separators=(",", ":"))


@dataclass
class PlanResult:
    plan: Optional[BuildPlan]
    findings: list[Finding] = field(default_factory=list)
    attempts: int = 0
    error: str = ""
    model: str = ""
    provider: str = ""


class Planner:
    provider = ""

    def __init__(self, model: Optional[str] = None, client: Any = None):
        pm, settings = pinned(self.provider)
        self.model = model or pm
        self.settings = settings
        self._client = client

    # provider hook: one completion -> Anthropic-shaped response (content blocks, usage, stop_reason)
    def _complete(self, system: str, messages: list[dict]) -> Any:
        raise NotImplementedError

    def plan(self, drawing: DrawingData, images: list[tuple[str, str]], dims: dict[str, float],
             reference_ids: frozenset[str] = frozenset(), history: Optional[list[str]] = None,
             instruction: str = "", base: Optional[BuildPlan] = None,
             max_repairs: Optional[int] = None) -> PlanResult:
        """images: [(label, base64 png)], full sheet first.

        ``max_repairs`` caps the Gate-1 repair turns (default ``MAX_REPAIRS``); the plan
        self-checks' retry passes 0, so it costs exactly one completion.

        Staged planning (pipeline/staged/plan.py): ``instruction`` is the stage's task (skeleton
        only, or one zone's machining). With ``base`` (the frozen skeleton) the returned features
        are a zone: Gate 1 checks them together with the base and reports only the zone's own
        findings."""
        example = json.loads(GOLDEN_EXAMPLE.read_text(encoding="utf-8"))
        from pipeline.fasteners import SHCS_INCH, SOURCE
        shcs = "SHCS TABLE (" + SOURCE + "): nominal -> (drill, cbore dia, cbore depth): " + "; ".join(
            f"{k:g} -> {v}" for k, v in SHCS_INCH.items())
        # Content shared by every call on this part comes first (full sheet, SHCS table, example),
        # then what is specific to this call (zone image, its DrawingData, instruction): the
        # provider caches a request's shared prefix, so staged zones reuse it (2026-11-16: only
        # the system prompt was cached and each zone re-sent ~48k tokens).
        content: list[dict] = []

        def image(label, b64):
            content.append({"type": "text", "text": f"=== {label} ==="})
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}})
        for label, b64 in images[:1]:
            image(label, b64)
        content.append({"type": "text", "text":
                        shcs + "\n\n"
                        "EXAMPLE of a correct plan for a different, synthetic part (format reference only):\n"
                        + json.dumps({"dims": example["dims"], "plan": example["plan"]}, separators=(",", ":"))})
        for label, b64 in images[1:]:
            image(label, b64)
        content.append({"type": "text", "text":
                        "DrawingData for THIS part (cite these D-IDs):\n" + drawing_payload(drawing)
                        + ("\n\nPrevious attempt findings to fix:\n" + "\n".join(history) if history else "")
                        + (f"\n\n{instruction}" if instruction else "")
                        + f"\n\nCall {TOOL_NAME} with the complete plan."})
        messages: list[dict] = [{"role": "user", "content": content}]
        res = PlanResult(None, model=self.model, provider=self.provider)
        for attempt in range(1, (MAX_REPAIRS if max_repairs is None else max_repairs) + 2):
            res.attempts = attempt
            with scope(role="planner", attempt=attempt):
                response = self._complete(system_prompt(), messages)
            if getattr(response, "stop_reason", None) == "refusal":
                res.error = f"refusal: {getattr(response, 'stop_details', None)}"
                return res
            call = next((b for b in response.content if getattr(b, "type", None) == "tool_use"
                         and getattr(b, "name", "") == TOOL_NAME), None)
            if call is None:
                feedback = f"You did not call {TOOL_NAME}. Call it now with the complete plan."
                messages += [{"role": "assistant", "content": response.content},
                             {"role": "user", "content": [{"type": "text", "text": feedback}]}]
                res.error = "no tool call"
                continue
            try:
                plan = BuildPlan.model_validate(call.input)
            except ValidationError as e:
                feedback = f"The plan failed schema validation:\n{e}\nFix it and call {TOOL_NAME} again."
                res.error = "schema"
            else:
                res.plan = plan
                if base is not None:   # a zone: check it in context, report only its own findings
                    own = {f.id for f in plan.features}
                    whole = base.model_copy(update={"features": list(base.features) + list(plan.features)})
                    res.findings = [f for f in whole.check(dims, reference_ids)
                                    if f.feature in own and f.code != "unused_dimension"]
                else:
                    res.findings = plan.check(dims, reference_ids)
                bad = [f for f in res.findings if f.severity == "error" and f.code in STRUCTURAL]
                if not bad:
                    res.error = ""
                    return res
                feedback = ("Deterministic Gate-1 checks rejected the plan. Fix ONLY these, keep everything else:\n"
                            + "\n".join(f"- [{f.code}] {f.feature}: {f.message}" for f in bad)
                            + f"\nCall {TOOL_NAME} again with the full corrected plan.")
                res.error = "gate1"
            messages += [{"role": "assistant", "content": response.content},
                         {"role": "user", "content": [{"type": "tool_result", "tool_use_id": call.id,
                                                       "content": feedback, "is_error": True}]}]
        return res


class OpenAIPlanner(Planner):
    provider = "openai"

    def _complete(self, system, messages):
        from pipeline.openai_adapter import OpenAIAnthropicShim

        key = os.getenv("OPENAI_API_KEY") or os.getenv("OPEN_API_KEY")
        if self._client is None and not key:
            raise EnvironmentError("OPENAI_API_KEY not found.")
        client = self._client or OpenAIAnthropicShim(key, 3)
        max_tokens = int(self.settings.get("max_tokens", 16000))
        budget.preflight(self.provider, self.model, budget.estimate_input_tokens(system, messages), max_tokens)
        started = time.perf_counter()
        response = client.messages.create(model=self.model, max_tokens=max_tokens, system=system,
                                          messages=messages, tools=[_tool()],
                                          tool_choice={"type": "tool", "name": TOOL_NAME})
        record_completion(response, model=self.model, provider=self.provider, role="planner",
                          latency_ms=(time.perf_counter() - started) * 1000)
        budget.charge(response, self.provider, self.model, role="planner",
                      part=str(current_scope().get("part") or ""))
        return response


PLANNERS = {"openai": OpenAIPlanner}
