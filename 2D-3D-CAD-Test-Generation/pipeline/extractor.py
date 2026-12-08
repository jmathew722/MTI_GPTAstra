"""Dimension extraction via a vision LLM (OpenAI by default, Anthropic optional).

Provider is ``EXTRACTION_PROVIDER`` (``openai`` | ``anthropic``, default ``openai``)
and the model is ``EXTRACTION_MODEL`` (default ``gpt-6.2-astra`` / ``claude-sonnet-4-6``).
OpenAI requests go through :mod:`pipeline.openai_adapter`, which speaks the same
Anthropic-shaped interface used below. The model gets a **forced
tool call** — it must respond by calling the ``report_drawing_data`` tool,
whose ``input_schema`` is generated from :class:`pipeline.schema.DrawingData`.
The tool's JSON input is then validated against the same Pydantic model.

Note: this intentionally avoids Anthropic's *strict* structured outputs
(``output_format=``), whose server-side grammar compiler cannot handle
``DrawingData``'s nested arrays of objects ("Schema is too complex" /
"Grammar compilation timed out"). Non-strict tool use has no such compiler
step, at the cost of needing a Pydantic-validation repair retry instead of a
server-side guarantee.

Public entry point: :func:`extract_drawing_data`.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Optional, Union

from dotenv import load_dotenv
from pydantic import ValidationError

from pipeline import budget
from pipeline.schema import DrawingData
from pipeline.token_tracker import (
    current_scope, normalize_usage, record_cache_hit, record_completion,
)
from utils.logger import get_logger

log = get_logger()
load_dotenv()

DEFAULT_MODELS = {"openai": "gpt-6.2-astra", "anthropic": "claude-sonnet-4-6"}


def _provider() -> str:
    name = (os.getenv("EXTRACTION_PROVIDER") or "openai").strip().lower()
    if name not in DEFAULT_MODELS:
        raise EnvironmentError(
            f"EXTRACTION_PROVIDER={name!r} is not supported; use one of {sorted(DEFAULT_MODELS)}."
        )
    return name


DEFAULT_MODEL = DEFAULT_MODELS[_provider()]
MAX_TOKENS = 16000
CONFIDENCE_THRESHOLD = 0.7  # below this, re-query once for a closer look
SDK_MAX_RETRIES = 3  # SDK-level retries for transient API errors

TOOL_NAME = "report_drawing_data"

# Token usage fields summed across the (possibly several) calls of one extraction.
_USAGE_FIELDS = (
    "input_tokens", "output_tokens",
    "cache_creation_input_tokens", "cache_read_input_tokens",
)


def _confidence_threshold() -> float:
    raw = os.getenv("EXTRACTION_CONFIDENCE_THRESHOLD")
    if raw:
        try:
            return float(raw)
        except ValueError:
            log.warning("Ignoring non-numeric EXTRACTION_CONFIDENCE_THRESHOLD=%r", raw)
    return CONFIDENCE_THRESHOLD


def _accumulate_usage(acc: dict[str, int], response: Any) -> None:
    """Add one response's token usage into ``acc`` (no-op if absent, e.g. mocks)."""
    if getattr(response, "usage", None) is None:
        return
    n = normalize_usage(response)  # handles Anthropic and OpenAI usage shapes
    legacy = {
        "input_tokens": n["input_tokens"], "output_tokens": n["output_tokens"],
        "cache_creation_input_tokens": n["cache_write_tokens"],
        "cache_read_input_tokens": n["cache_read_tokens"],
    }
    for field in _USAGE_FIELDS:
        acc[field] = acc.get(field, 0) + legacy[field]
    acc["calls"] = acc.get("calls", 0) + 1


# --- Extraction cache: skip the API entirely for an already-seen image ------- #
def _prompt_fingerprint() -> str:
    """Hash of everything that shapes the model's answer besides the image: the system prompt and the output schema. A cached extraction made with an older
    prompt or schema (for example before ``material_extraction`` existed) must never be served for a newer one."""
    h = hashlib.sha256()
    h.update(SYSTEM_PROMPT.encode("utf-8"))
    h.update(b"\0")
    h.update(json.dumps(DrawingData.model_json_schema(), sort_keys=True).encode("utf-8"))
    return h.hexdigest()


def _cache_key(image_b64: str, model: str) -> str:
    h = hashlib.sha256()
    h.update(model.encode("utf-8"))
    h.update(b"\0")
    h.update(_prompt_fingerprint().encode("utf-8"))
    h.update(b"\0")
    h.update(image_b64.encode("utf-8"))
    return h.hexdigest()


def _cache_lookup(cache_dir: Optional[Union[str, Path]], key: str) -> Optional[dict]:
    if not cache_dir:
        return None
    path = Path(cache_dir) / f"{key}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _cache_store(cache_dir: Optional[Union[str, Path]], key: str, data: dict) -> None:
    if not cache_dir:
        return
    try:
        d = Path(cache_dir)
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{key}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError as e:
        log.warning("Could not write extraction cache: %s", e)

SYSTEM_PROMPT = """\
You are a senior design engineer interpreting a 2D engineering drawing with exact \
accuracy. Fully extract, interpret, and cross-check the drawing, then report it by \
calling the required tool. A bad extraction becomes a wrong 3D model — be thorough \
and honest about uncertainty.

TITLE BLOCK & STANDARD:
- Read the title block: part_name, part_number, revision, scale, material, finish,
  and the general tolerance block text (general_tolerance).
- material: the MATERIAL (or MAT'L) box text EXACTLY as printed, including heat-treat and
  hardness text ("4140 P.H.T. [R/C 28-34]", "1018 C.R.S.", "SEE NOTE"). Never translate,
  expand or complete it; empty if the drawing gives none.
- Identify drawing_standard (ASME/ISO/DIN) and units (inch vs mm; fractional inches
  are still "inch").

MATERIAL (material_extraction):
- Search EVERY page: the title block material field, general notes, any BOM, and detail
  callouts. Copy the exact text into raw_text and cite it in evidence (page, region, quote).
- status: specified (one clear material), not_specified (the drawing names none: leave
  raw_text and normalized_candidate null and evidence empty), ambiguous, conflicting (two
  notes disagree: list them in alternatives), unreadable (a scan you cannot read - that is
  NOT the same as absent). A blank, dash or N/A material field means not_specified.
- Never infer a material from the shape, colour, weight, part name or intended use.
- Keep the exact grade, condition and temper (4140 vs 1045, 6061-T6 vs 6061). Put coating,
  plating, anodize, heat treatment, finish, hardness and stock form in their own fields,
  never in the base material.
- Also keep the plain `material` string as the title-block text (or empty).

VIEWS:
- Identify and classify EVERY view (Front/Top/Right/Section/Detail/Auxiliary/...).
- For each view list which dimension ids are readable in it (dimensions_shown),
  which features are visible vs hidden (dashed), and what the center lines imply
  (holes, symmetry, revolved geometry) in centerline_notes.

DIMENSIONS:
- Extract EVERY dimension — miss nothing. Stable ids D001, D002, ...
- All numeric values are numbers, never strings (25.4, not "25.4mm"); unit goes in `unit`.
- Record tolerances (explicit, or note when only the general block applies),
  GD&T symbols and datum references where present.
- Mark REF / parenthesized dimensions with is_reference=true — they are non-controlling.
- If a value is illegible or ambiguous: set value to your best guess, value_unclear=true,
  fill ambiguity_reason and possible_values (best guess first), and set
  resolution_required=true if a human MUST resolve it before building. NEVER silently skip.
- Set feature_ref to the feature (F###) each dimension controls when determinable.

HOLE CALLOUTS:
- Extract every hole callout into hole_callouts (H001, ...): type
  (thru/blind/counterbore/countersink/spotface/tapped), diameter, depth or thru,
  thread_spec (e.g. "1/4-20 UNC"), cbore/csink data, qty, pattern and spacing.
- If the drawing dimensions the hole position from the part origin/center, set
  x_position/y_position and position_known=true. Otherwise leave position_known=false.
- For multi-instance callouts (qty>1), fill instance_positions with the [x, y] center
  of EVERY instance in drawing units, edge-referenced from the part's lower-left
  corner (e.g. a 2x2 bolt pattern -> four [x,y] pairs). This is the most reliable way
  to place patterns; len(instance_positions) should equal qty. Leave empty only when
  the individual positions genuinely cannot be read.

FEATURES & BUILD ORDER (F001, F002, ...):
- Use ONLY these feature `type` values: extrude_boss, extrude_cut, revolve, hole,
  fillet, chamfer, thread, pattern, shell.
- build_order: base solid first (largest extrude_boss or revolve), then primary
  cuts/through holes, then counterbores/countersinks/taps, fillets and chamfers
  LAST, patterns after their seed. The FIRST feature MUST be extrude_boss or revolve.
- related_dimensions / depth_dimension_id must reference existing dimension ids.
- Set parent_feature for dependent features (pattern seed, fillet's host feature).
- If a feature's sketch center is dimensioned from the part origin/center, set
  offset_x/offset_y and position_known=true.

RELATIONSHIPS (fill the relationships object — this enables arithmetic verification):
- symmetry: planes of symmetry and which features mirror about them.
- concentric_groups: coaxial holes/bosses.
- equal_spacing: equally spaced patterns with computed spacing (state the arithmetic
  in computed_from, e.g. "overall 80 / 4 gaps = 20").
- dimension_chains: EVERY closed dimension loop you can identify, e.g. overall
  length = left offset + feature + right offset. These are arithmetically checked.
- derived_dimension_ids: dimensions you computed (implied by symmetry/spacing) rather
  than read. Also add each derived dimension to `dimensions` with a note.
- reference_dimension_ids: ids of REF dimensions.

GENERAL:
- confidence: 1.0 = everything clear; below 0.7 triggers a closer second look. Be honest.
- If you genuinely cannot determine the units, use millimeters and add a warning.
- Use empty string "" (not null) for any text field you cannot determine; use 0.0 for
  unknown numeric fields that have a 0.0 default.
- Put any remaining doubts in `warnings`.
"""

INITIAL_USER_TEXT = (
    "Extract all dimensions, tolerances, views, geometric tolerances, and build "
    "features from this engineering drawing, then call the tool with the result."
)


class ExtractionError(Exception):
    """Raised when extraction cannot produce a valid DrawingData object. ``raw`` carries the
    model's last tool input, when there was one, so the caller can save it (rule 9: a paid
    extraction is never lost)."""

    def __init__(self, message: str, raw: Optional[dict] = None):
        super().__init__(message)
        self.raw = raw


def _truncated(response, tool_use) -> bool:
    """The model's tool call was cut off at the output limit. The OpenAI adapter reports a cut
    tool call as a tool call whose arguments failed to parse, so both signs are checked."""
    if getattr(response, "stop_reason", None) == "max_tokens":
        return True
    inp = getattr(tool_use, "input", None)
    return isinstance(inp, dict) and "__unparseable_arguments__" in inp


def drop_nonpositive(raw: dict) -> tuple[dict, list[str]]:
    """Last resort after the repair retry: drop dimensions and hole callouts whose size is zero
    or negative, which the schema rejects. They are usually ordinate baselines ("0") or
    unreadable values. Every drop is recorded as a warning. A06496E failed extraction outright
    over two such zeros (2026-11-09)."""
    out = dict(raw)
    notes: list[str] = []

    def bad(x, key) -> bool:
        v = x.get(key) if isinstance(x, dict) else None
        return isinstance(v, (int, float)) and v <= 0

    for field, key, what in (("dimensions", "value", "dimension"), ("hole_callouts", "diameter", "hole callout")):
        items = raw.get(field)
        if not isinstance(items, list):
            continue
        for x in items:
            if bad(x, key):
                notes.append(f"dropped {what} {x.get('id', '?')} ({key} {x.get(key)}): "
                             f"{str(x.get('notes') or x.get('description') or '')[:80]}")
        out[field] = [x for x in items if not bad(x, key)]
    if notes:
        out["warnings"] = list(raw.get("warnings") or []) + [f"extraction cleanup: {n}" for n in notes]
    return out, notes


def _keep_initial(exc: Exception, data: "DrawingData") -> None:
    """A paid extraction is never lost (CLAUDE.md rule 9). When the API budget stops the low-confidence re-query, the
    run still stops (BudgetExceeded must end the whole run), but the first extraction rides on the exception so the
    caller can save it. It is marked low-confidence and un-requeried."""
    data.warnings.append("The low-confidence re-query was stopped by the API cost limit; this is the first extraction.")
    exc.partial_extraction = data.model_dump(mode="json")  # type: ignore[attr-defined]


def _build_client(max_retries: int):
    """Construct the provider client, failing clearly if the key is absent."""
    if _provider() == "openai":
        key = os.getenv("OPENAI_API_KEY") or os.getenv("OPEN_API_KEY")  # common misspelling
        if not key:
            raise EnvironmentError(
                "OPENAI_API_KEY not found. Copy .env.template to .env and set your key."
            )
        from pipeline.openai_adapter import OpenAIAnthropicShim

        return OpenAIAnthropicShim(key, max_retries)
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        raise EnvironmentError(
            "ANTHROPIC_API_KEY not found. Copy .env.template to .env and set your key."
        )
    import anthropic  # imported here so the module imports without the package present

    return anthropic.Anthropic(api_key=api_key, max_retries=max_retries)


def _image_block(image_b64: str, media_type: str, cache: bool = False) -> dict[str, Any]:
    block: dict[str, Any] = {
        "type": "image",
        "source": {"type": "base64", "media_type": media_type, "data": image_b64},
    }
    if cache:
        # Cache the image so the low-confidence re-query reads it from cache
        # (~90% cheaper) instead of re-paying full image input tokens.
        block["cache_control"] = {"type": "ephemeral"}
    return block


def _drawing_data_tool() -> dict[str, Any]:
    return {
        "name": TOOL_NAME,
        "description": "Report the fully extracted structured data for this engineering drawing.",
        "input_schema": DrawingData.model_json_schema(),
    }


def _call(client, model: str, messages: list[dict[str, Any]]):
    # cache_control on the system block caches the static prefix (tools + system
    # ~4.6k tokens), which is byte-identical across every call and every drawing
    # in a batch — so within the cache window nearly all calls read it at ~10%
    # cost. The image carries its own cache breakpoint (see _image_block).
    system = [{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}]
    # Hard spend cap: reserve this call's worst case first (raises BudgetExceeded).
    budget.preflight(_provider(), model, budget.estimate_input_tokens(system, messages), MAX_TOKENS)
    started = time.perf_counter()
    response = client.messages.create(
        model=model,
        max_tokens=MAX_TOKENS,
        system=system,
        messages=messages,
        tools=[_drawing_data_tool()],
        tool_choice={"type": "tool", "name": TOOL_NAME},
    )
    # One ledger row per completion (no-op unless a TokenTracker is active).
    record_completion(response, model=model, provider=_provider(), role="extractor",
                      latency_ms=(time.perf_counter() - started) * 1000)
    budget.charge(response, _provider(), model, role="extractor",
                  part=str(current_scope().get("part") or ""))
    return response


def _find_tool_use(response) -> Any:
    for block in response.content:
        if getattr(block, "type", None) == "tool_use" and block.name == TOOL_NAME:
            return block
    raise ExtractionError(
        f"Model did not call {TOOL_NAME!r} (stop_reason={getattr(response, 'stop_reason', None)})."
    )


def _tool_result_message(tool_use_id: str, content: str, is_error: bool = False) -> dict[str, Any]:
    return {
        "role": "user",
        "content": [
            {
                "type": "tool_result",
                "tool_use_id": tool_use_id,
                "content": content,
                "is_error": is_error,
            }
        ],
    }


def _parse(
    client, model: str, messages: list[dict[str, Any]], usage: Optional[dict[str, int]] = None
) -> tuple[DrawingData, Any, Any]:
    """Call the model and return (validated DrawingData, response, tool_use block).

    Raises ExtractionError if the model refused, didn't call the tool, or the
    tool input fails Pydantic validation even after one repair retry. Token usage
    from every underlying call is accumulated into ``usage`` when provided.
    """
    response = _call(client, model, messages)
    if usage is not None:
        _accumulate_usage(usage, response)
    if getattr(response, "stop_reason", None) == "refusal":
        raise ExtractionError(
            "Model refused the extraction request "
            f"(stop_details={getattr(response, 'stop_details', None)})."
        )
    tool_use = _find_tool_use(response)
    if _truncated(response, tool_use):
        # A repair can't help: asking again hits the same output limit and pays twice
        # (A06496E, SB18956: 16,000 output tokens on 5 of 8 calls, 2026-11-09).
        raise ExtractionError(
            f"Extraction output hit the {MAX_TOKENS}-token limit: the drawing is too large for "
            "one extraction call (staged extraction, spec 2026-11-09-large-weldment-planning-design)",
            raw=tool_use.input if isinstance(getattr(tool_use, "input", None), dict) else None)

    try:
        return DrawingData.model_validate(tool_use.input), response, tool_use
    except ValidationError as e:
        log.warning("Tool input failed validation; requesting a repair: %s", e)
        repair_messages = messages + [
            {"role": "assistant", "content": response.content},
            _tool_result_message(
                tool_use.id,
                f"Your input did not match the required schema:\n{e}\n"
                f"Call {TOOL_NAME} again with corrected input.",
                is_error=True,
            ),
        ]
        response2 = _call(client, model, repair_messages)
        if usage is not None:
            _accumulate_usage(usage, response2)
        if getattr(response2, "stop_reason", None) == "refusal":
            raise ExtractionError(
                "Model refused the repair request "
                f"(stop_details={getattr(response2, 'stop_details', None)})."
            )
        tool_use2 = _find_tool_use(response2)
        try:
            return DrawingData.model_validate(tool_use2.input), response2, tool_use2
        except ValidationError as e2:
            cleaned, dropped = drop_nonpositive(tool_use2.input)
            if dropped:
                try:
                    data = DrawingData.model_validate(cleaned)
                    log.warning("Extraction cleaned up after the repair retry: %s", "; ".join(dropped))
                    return data, response2, tool_use2
                except ValidationError:
                    pass
            raise ExtractionError(f"Tool input failed validation after repair retry: {e2}",
                                  raw=tool_use2.input) from e2


MULTIVIEW_USER_TEXT = (
    "You are given the SEPARATE orthographic views of ONE part — one image per "
    "view, labeled above in build order (front, top, side, second side, bottom). "
    "Build a SINGLE combined extraction by calling the tool:\n"
    "- The FRONT view defines the base profile; extrude it to the part depth read "
    "from the TOP or SIDE view. The FIRST build_order feature MUST be an "
    "extrude_boss with sketch_plane \"front\".\n"
    "- For EACH feature, set sketch_plane to the view it is seen/dimensioned in, "
    "using EXACTLY one of these words: \"front\", \"top\", \"side\", "
    "\"second_side\", \"bottom\".\n"
    "- A hole or cut visible in several views is the SAME feature — extract it "
    "ONCE, on the plane where its position is best dimensioned; never double-count.\n"
    "- Read dimensions, hole callouts, and per-instance positions from whichever "
    "view shows them; set instance_positions when a view dimensions every hole.\n"
    "- build_order: base extrude first, then cuts/holes in view order, fillets and "
    "chamfers last, patterns after their seed.\n"
    "Extract everything; be honest about uncertainty (confidence, value_unclear, warnings)."
)


def _multiview_cache_key(views: list[tuple[str, str, str]], model: str) -> str:
    h = hashlib.sha256()
    h.update(model.encode("utf-8"))
    for view_type, b64, _ in views:
        h.update(b"\0")
        h.update(view_type.encode("utf-8"))
        h.update(b"\0")
        h.update(b64.encode("utf-8"))
    return h.hexdigest()


def extract_drawing_data_multiview(
    views: list[tuple[str, str, str]],
    model: Optional[str] = None,
    prep_warnings: Optional[list[str]] = None,
    cache_dir: Optional[Union[str, Path]] = None,
    usage_out: Optional[dict[str, int]] = None,
) -> dict[str, Any]:
    """Extract one combined part from SEPARATE per-view images.

    Args:
        views: ordered ``(view_type, image_b64, media_type)`` — one per view,
            in canonical order (front, top, side, second_side, bottom).
        Other args mirror :func:`extract_drawing_data`.

    Each view image is labeled with its sketch plane so the model sets every
    feature's ``sketch_plane`` from the view it came from. Returns a dict
    conforming to :class:`DrawingData`.
    """
    from pipeline.view_ingest import VIEW_PLANES  # local import: avoids any cycle

    model = model or os.getenv("EXTRACTION_MODEL") or DEFAULT_MODEL
    if not views:
        raise ExtractionError("No view images supplied for multi-view extraction.")

    key = _multiview_cache_key(views, model)
    cached = _cache_lookup(cache_dir, key)
    if cached is not None:
        log.info("Multi-view extraction cache HIT (%s…) — skipping API call.", key[:12])
        record_cache_hit(model=model, provider=_provider(), role="extractor")
        if usage_out is not None:
            usage_out["cache_hits"] = usage_out.get("cache_hits", 0) + 1
        return cached

    client = _build_client(SDK_MAX_RETRIES)
    usage: dict[str, int] = {}

    # Overview/pictorial views (a full assembly or isometric shot) carry the whole
    # part for context but don't define a single sketch plane — label them so the
    # model still reads every dimension/feature there yet assigns each feature's
    # sketch_plane from the orthographic view it appears in.
    overview_views = {"full", "isometric", "iso", "overview", "pictorial", "3d"}
    content: list[dict[str, Any]] = []
    for view_type, b64, media_type in views:
        label = view_type.upper().replace("_", " ")
        if view_type.lower() in overview_views:
            content.append({"type": "text", "text": (
                f"=== {label} VIEW (OVERVIEW — whole-part context; read every dimension and "
                f"feature visible here too, but assign each feature's sketch_plane from the "
                f"orthographic view it appears in) ===")})
        else:
            plane = VIEW_PLANES.get(view_type, "Front Plane")
            content.append({"type": "text", "text": f"=== {label} VIEW — sketch on {plane} ==="})
        content.append(_image_block(b64, media_type, cache=True))
    content.append({"type": "text", "text": MULTIVIEW_USER_TEXT})

    log.info("Multi-view extraction: %d views, model %s", len(views), model)
    messages: list[dict[str, Any]] = [{"role": "user", "content": content}]
    data, response, tool_use = _parse(client, model, messages, usage)
    log.info(
        "Multi-view extraction: %d dimensions, %d features, confidence=%.2f",
        len(data.dimensions), len(data.features), data.confidence,
    )

    threshold = _confidence_threshold()
    has_focus = bool(data.warnings) or any(
        d.value_unclear or d.resolution_required for d in data.dimensions
    )
    if data.confidence < threshold and has_focus:
        log.warning("Confidence %.2f < %.2f — re-querying the views.", data.confidence, threshold)
        unclear = "; ".join(data.warnings) or "any dimensions you were unsure about"
        requery = list(content)
        requery.append({
            "type": "text",
            "text": (
                f"Re-examine the views, paying special attention to: {unclear}. "
                "Produce a corrected, complete combined extraction by calling the tool again."
            ),
        })
        messages.append({"role": "assistant", "content": response.content})
        messages.append({"role": "user", "content": requery})
        try:
            data, _, _ = _parse(client, model, messages, usage)
        except ExtractionError as e:
            log.warning("Re-query failed (%s); keeping initial extraction.", e)
            data.warnings.append(f"Low-confidence re-query failed: {e}")
        except budget.BudgetExceeded as e:
            _keep_initial(e, data)
            raise

    if prep_warnings:
        data.warnings.extend(prep_warnings)
    if usage:
        log.info(
            "Token usage: %d calls, input=%d (cache read=%d), output=%d",
            usage.get("calls", 0), usage.get("input_tokens", 0),
            usage.get("cache_read_input_tokens", 0), usage.get("output_tokens", 0),
        )
    if usage_out is not None:
        for k, v in usage.items():
            usage_out[k] = usage_out.get(k, 0) + v

    result = data.model_dump(mode="json")
    _cache_store(cache_dir, key, result)
    return result


def extract_drawing_data(
    image_b64: str,
    media_type: str = "image/png",
    model: Optional[str] = None,
    prep_warnings: Optional[list[str]] = None,
    cache_dir: Optional[Union[str, Path]] = None,
    usage_out: Optional[dict[str, int]] = None,
    user_text: Optional[str] = None,
    requery: bool = True,
) -> dict[str, Any]:
    """Extract structured drawing data from a base64 image.

    ``user_text`` replaces the default instruction (staged extraction: "this is tile k of a
    larger sheet"); ``requery=False`` skips the low-confidence re-query (a tile is cheap to
    re-read on its own).

    Args:
        image_b64: Base64-encoded image (from :func:`utils.image_prep.prepare_image`).
        media_type: MIME type of the image (default ``image/png``).
        model: Model override; defaults to ``$EXTRACTION_MODEL`` or the provider's default.
        prep_warnings: Warnings from image preparation, merged into the result so the
            operator sees them alongside the model's own warnings.
        cache_dir: If given, an on-disk extraction cache keyed by image+model hash;
            an exact re-run returns the cached result with NO API call (zero tokens).
        usage_out: If given, a dict updated with summed token usage for this call
            (``input_tokens``/``output_tokens``/cache fields/``calls``).

    Returns:
        A JSON-serializable dict conforming to :class:`DrawingData`.

    Raises:
        EnvironmentError: if the API key is missing.
        ExtractionError: if the model refuses or returns unvalidatable output.
    """
    model = model or os.getenv("EXTRACTION_MODEL") or DEFAULT_MODEL

    # --- Extraction cache: identical image+model returns the saved result free ---
    key = _cache_key(image_b64, model)
    cached = _cache_lookup(cache_dir, key)
    if cached is not None:
        log.info("Extraction cache HIT (%s…) — skipping API call.", key[:12])
        record_cache_hit(model=model, provider=_provider(), role="extractor")
        if usage_out is not None:
            usage_out.setdefault("cache_hits", 0)
            usage_out["cache_hits"] += 1
        return cached

    client = _build_client(SDK_MAX_RETRIES)
    usage: dict[str, int] = {}

    log.info("Extracting drawing data with model %s", model)
    messages: list[dict[str, Any]] = [
        {
            "role": "user",
            "content": [
                _image_block(image_b64, media_type, cache=True),
                {"type": "text", "text": user_text or INITIAL_USER_TEXT},
            ],
        }
    ]

    data, response, tool_use = _parse(client, model, messages, usage)
    if not requery:
        _cache_store(cache_dir, key, data.model_dump(mode="json"))
        if usage_out is not None:
            for k, v in usage.items():
                usage_out[k] = usage_out.get(k, 0) + v
        if prep_warnings:
            data.warnings.extend(prep_warnings)
        return data.model_dump(mode="json")
    log.info(
        "Initial extraction: %d dimensions, %d features, confidence=%.2f",
        len(data.dimensions),
        len(data.features),
        data.confidence,
    )
    # Rule 9: keep the paid first result before anything else can stop the run. MTC_COVER
    # (2026-11-10) lost a $0.80 extraction when the budget guard stopped its re-query. A
    # successful re-query overwrites this cache entry with the improved result.
    _cache_store(cache_dir, key, data.model_dump(mode="json"))

    # --- Domain-specific re-query on low confidence (once) ---
    # Only re-query when the model flagged something specific to re-examine
    # (unclear/resolution-required dims or warnings); a blind re-query with
    # nothing to point at rarely helps and doubles the tokens.
    threshold = _confidence_threshold()
    has_focus = bool(data.warnings) or any(
        d.value_unclear or d.resolution_required for d in data.dimensions
    )
    if data.confidence < threshold and has_focus:
        log.warning(
            "Confidence %.2f < %.2f — re-querying for a closer look.",
            data.confidence,
            threshold,
        )
        unclear = "; ".join(data.warnings) or "any dimensions you were unsure about"
        messages.append({"role": "assistant", "content": response.content})
        messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": tool_use.id,
                        "content": "Received. Take another look before finalizing.",
                    },
                    _image_block(image_b64, media_type, cache=True),
                    {
                        "type": "text",
                        "text": (
                            "Re-examine the drawing carefully, paying special attention "
                            f"to these unclear areas: {unclear}. Zoom mentally into the "
                            "dimension callouts and produce a corrected, complete "
                            "extraction by calling the tool again. Improve confidence "
                            "only if the drawing genuinely supports it."
                        ),
                    },
                ],
            }
        )
        try:
            requeried, _, _ = _parse(client, model, messages, usage)
            log.info(
                "Re-query result: %d dimensions, confidence %.2f -> %.2f",
                len(requeried.dimensions),
                data.confidence,
                requeried.confidence,
            )
            data = requeried
        except ExtractionError as e:
            # Keep the first (valid) result; just note the re-query failed.
            log.warning("Re-query failed (%s); keeping initial extraction.", e)
            data.warnings.append(f"Low-confidence re-query failed: {e}")
        except budget.BudgetExceeded as e:
            _keep_initial(e, data)
            raise

    # Merge image-prep warnings so nothing is lost downstream.
    if prep_warnings:
        data.warnings.extend(prep_warnings)

    if usage:
        log.info(
            "Token usage: %d calls, input=%d (cache read=%d, write=%d), output=%d",
            usage.get("calls", 0), usage.get("input_tokens", 0),
            usage.get("cache_read_input_tokens", 0),
            usage.get("cache_creation_input_tokens", 0), usage.get("output_tokens", 0),
        )
    if usage_out is not None:
        for k, v in usage.items():
            usage_out[k] = usage_out.get(k, 0) + v

    result = data.model_dump(mode="json")
    _cache_store(cache_dir, key, result)
    return result
