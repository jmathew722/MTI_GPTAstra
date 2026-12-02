"""The Feature-IR path end to end (IR v2, Task 8):

    drawing -> extraction (GPT-6 Astra) -> plan (GPT-6 Astra) -> Gate 1 -> CadQuery reference
            -> native SolidWorks part (verified per feature) -> report

One function per part (``run_part``), so the CLI (``ir_run.py``, ``main.py --ir``) and a
future MCP tool (PRD D1) share it. Rules carried over from v1:
* a paid extraction is saved before anything else can fail (CLAUDE.md rule 9);
* every paid call goes through the $20 budget guard; a stop ends the whole run;
* nothing ambiguous is guessed: ``unresolved`` features become explicit human questions.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from utils.logger import get_logger

log = get_logger()

CODE_ROOT = Path(__file__).resolve().parent.parent
REPO = CODE_ROOT.parent


@dataclass
class PartSpec:
    part: str
    views: Path            # a folder of view PNGs or a single PDF/PNG
    units: str = ""


def dev_parts(manifest: Path = CODE_ROOT / "bench" / "manifest.yaml", split: str = "dev") -> list[PartSpec]:
    import yaml
    m = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    # mti_bench entries have no in-repo views (files live under MTI_BENCH_DATA); skip them here.
    return [PartSpec(p["part"], REPO / p["views"], p.get("units", ""))
            for p in m["splits"].get(split) or [] if p.get("source") != "mti_bench"]


def external_parts(split: str = "dev", manifest: Path = CODE_ROOT / "bench" / "manifest.yaml") -> list[str]:
    """mti_bench parts in a split: skipped by dev_parts() (files live under MTI_BENCH_DATA)."""
    import yaml
    m = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    return [p["part"] for p in m["splits"].get(split) or [] if p.get("source") == "mti_bench"]


BENCH_DRAWING = "drawing.pdf"     # rendered by image_prep at 300 dpi; drawing.png is only a review preview


def bench_part_specs(split: str = "dev", manifest: Path = CODE_ROOT / "bench" / "manifest.yaml",
                     root: Optional[Path] = None) -> tuple[list[PartSpec], list[str]]:
    """mti_bench parts of a split whose drawing is in MTI_BENCH_DATA: (runnable specs, missing part ids).
    Drawings stay outside git (confidential); without MTI_BENCH_DATA every part is missing."""
    import yaml
    if root is None:
        from bench import config
        try:
            root = config.data_root(required=False)
        except config.BenchConfigError:
            root = None
    m = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    specs, missing = [], []
    for p in m["splits"].get(split) or []:
        if p.get("source") != "mti_bench":
            continue
        drawing = Path(root) / p["part"] / BENCH_DRAWING if root else None
        if drawing is not None and drawing.is_file():
            specs.append(PartSpec(p["part"], drawing, p.get("units", "")))
        else:
            missing.append(p["part"])
    return specs, missing


def images_for(spec: PartSpec) -> list[tuple[str, str, str]]:
    """[(label, view_type, base64 png)] with the FULL sheet first (crops can hide callouts)."""
    from utils.image_prep import prepare_image
    v = spec.views
    if v.is_file():
        return [("FULL SHEET", "full", prepare_image(v))]
    out = []
    for name, label, vt in ((f"{spec.part}.png", "FULL SHEET", "full"),
                            (f"{spec.part}_front.png", "FRONT VIEW (crop)", "front"),
                            (f"{spec.part}_side.png", "SIDE VIEW (crop)", "side")):
        if (v / name).exists():
            out.append((label, vt, prepare_image(v / name)))
    if not out:
        raise FileNotFoundError(f"no view images for {spec.part} in {v}")
    return out


def get_extraction(spec: PartSpec, images, out_dir: Path, reuse: list[Path]) -> tuple[dict, str]:
    """Saved extraction if one exists (no cost), else a fresh GPT-6 Astra extraction."""
    for d in reuse:
        for cand in (d / spec.part / f"{spec.part}_extraction.json", d / f"{spec.part}_extraction.json"):
            if cand.exists():
                return json.loads(cand.read_text(encoding="utf-8")), f"reused {cand}"
    from pipeline.extractor import ExtractionError, extract_drawing_data, extract_drawing_data_multiview
    cache = CODE_ROOT / "output" / ".extraction_cache"
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        if len(images) == 1:
            data = extract_drawing_data(images[0][2], "image/png", cache_dir=cache)
        else:
            data = extract_drawing_data_multiview([(vt, b64, "image/png") for _, vt, b64 in images], cache_dir=cache)
    except ExtractionError as e:
        if e.raw is not None:   # rule 9: keep the paid output so it can be patched and rebuilt
            raw_path = out_dir / f"{spec.part}_extraction_raw.json"
            raw_path.write_text(json.dumps(e.raw, indent=2), encoding="utf-8")
            log.error("Extraction failed validation; raw model output saved to %s", raw_path)
        raise
    path = out_dir / f"{spec.part}_extraction.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")   # rule 9: saved first
    return data, f"extracted with GPT-6 Astra -> {path}"


def decision_log(plan) -> tuple[list[str], list[dict]]:
    """The engineer's calls in a plan (spec 2026-11-29): report lines and decisions.json rows."""
    lines, rows = [], []
    for f in plan.features:
        d = f.decision
        if d is None or f.status != "planned":
            continue
        lines.append(f"{f.id}: {d.question} -> {d.choice} ({d.basis}, {d.confidence} confidence)")
        rows.append({"feature": f.id, "kind": f.kind, "callouts": f.source_callouts, **d.model_dump(mode="json")})
    return lines, rows


@dataclass
class IRResult:
    part: str
    extraction: str = ""
    plan_attempts: int = 0
    gate1: str = ""                        # OK | REJECT | NO PLAN
    planned: int = 0
    questions: list[str] = field(default_factory=list)      # unresolved features, as human questions
    flagged: list[str] = field(default_factory=list)        # planned with a justification -> review
    decisions: list[str] = field(default_factory=list)      # autonomous mode: engineer's calls, built
    mode: str = ""                                          # PIPELINE_MODE the plan was made in
    defaults: list[str] = field(default_factory=list)       # callout defaults applied (pipeline/ir/defaults.py)
    reference_step: str = ""
    volume: Optional[float] = None
    cq_skipped: dict = field(default_factory=dict)
    sw_ok: Optional[bool] = None
    sldprt: str = ""
    sw_features: dict = field(default_factory=dict)
    conventions: list[str] = field(default_factory=list)
    mti_review: list[str] = field(default_factory=list)     # advisory MTI modeling-practice findings    # MTI modeling conventions applied / fallen back
    material: str = ""                                      # SolidWorks material assignment summary (Track 4)
    plan_checks: dict = field(default_factory=dict)         # plan self-checks: findings, retry, outcome
    cost_usd: float = 0.0
    error: str = ""


class PartBudgetExceeded(RuntimeError):
    """One part spent its own budget (MTI_PART_BUDGET_USD); the batch goes on."""


def part_budget_usd() -> float:
    try:
        return float(os.getenv("MTI_PART_BUDGET_USD") or 5.0)
    except ValueError:
        return 5.0


def choose_route(spec: PartSpec, out: Path, staged_dir: Path, route: str, reuse_plan: bool):
    """Triage result, or None for the single pass. route: auto | single | staged (forced)."""
    from pipeline.staged.triage import Triage, triage
    if route == "single" or not (spec.views.is_file() and spec.views.suffix.lower() == ".pdf"):
        return None
    saved = staged_dir / "triage.json"
    if saved.exists():   # a resumed or rebuilt part keeps the route it was planned with
        t = Triage(**{k: v for k, v in json.loads(saved.read_text(encoding="utf-8")).items() if k != "sheet"})
    elif reuse_plan and (out / "plan.json").exists():
        return None
    else:
        t = triage(spec.views, staged_dir)
    if route == "staged":
        t.route = "staged"
        t.reasons.append("staged by request")
    return t


def staged_extract(spec: PartSpec, out: Path, staged_dir: Path, guard) -> tuple[dict, str]:
    """Per-tile extraction, merged; saved as the part's extraction (rule 9)."""
    from pipeline.extractor import extract_drawing_data
    from pipeline.staged.extract import staged_extraction
    from pipeline.ocr_locate import ocr_boxes, text_layer_boxes
    from pipeline.staged.tiles import find_tiles, split_dense
    cache = CODE_ROOT / "output" / ".extraction_cache"

    def extract(*a, **k):
        guard()
        return extract_drawing_data(*a, cache_dir=cache, **k)

    # a tile too dense for one call's output becomes bands of whole text lines (OCR cached by triage)
    # the PDF's own text layer when it has one (exact lines; OCR misses small text on big sheets)
    boxes = text_layer_boxes(spec.views) or ocr_boxes(spec.views, staged_dir / "ocr.json")
    tiles = split_dense(find_tiles(spec.views), boxes)
    data = staged_extraction(spec.views, tiles, staged_dir, extract=extract)
    path = out / f"{spec.part}_extraction.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data, f"staged extraction: {len(tiles)} tiles -> {path}"


def staged_planning(spec: PartSpec, m, full_image, dims, refs, staged_dir: Path, guard):
    """Skeleton + zones + cohesion validator; an incoherent result is not built."""
    from pipeline.planner import OpenAIPlanner, PlanResult
    from pipeline.staged.plan import staged_plan
    from pipeline.staged.tiles import Tile, render_tile
    from pipeline.staged.tiles import find_tiles
    tj = staged_dir / "tiles.json"
    if tj.exists():
        tiles = [Tile(t["index"], tuple(t["rect"]), t.get("label", ""))
                 for t in json.loads(tj.read_text(encoding="utf-8"))]
    else:   # extraction reused from a single pass: tile the sheet now ($0)
        tiles = find_tiles(spec.views)
        staged_dir.mkdir(parents=True, exist_ok=True)
        tj.write_text(json.dumps([t.to_dict() for t in tiles], indent=2), encoding="utf-8")
    from pipeline.staged.tiles import planning_tiles
    zones = [t for t in planning_tiles(tiles) if t.label != "title block"]
    views = [(t.index, t.label or "view", render_tile(spec.views, t)) for t in zones]
    # the read tiles each zone covers (a table's bands are one zone): its dimensions only
    zone_tiles = {z.index: {t.index for t in tiles if z.rect[0] - 1e-6 <= t.rect[0] and t.rect[2] <= z.rect[2] + 1e-6
                            and z.rect[1] - 1e-6 <= t.rect[1] and t.rect[3] <= z.rect[3] + 1e-6} for z in zones}

    class Guarded:
        def __init__(self):
            self.p = OpenAIPlanner()

        def plan(self, *a, **k):
            guard()
            return self.p.plan(*a, **k)

    label, _, b64 = full_image
    from pipeline.staged.extract import id_tiles
    read = [(t, json.loads((staged_dir / f"tile_{t.index:02d}_extraction.json").read_text(encoding="utf-8")))
            for t in tiles if (staged_dir / f"tile_{t.index:02d}_extraction.json").exists()]
    sr = staged_plan(Guarded(), m, (label, b64), views, dims, refs, staged_dir, zone_tiles=zone_tiles,
                     id_tile=id_tiles(read) if len(read) == len(tiles) else None)
    plan = sr.plan if not sr.error else None
    return PlanResult(plan, attempts=sr.attempts, error=sr.error)


@dataclass
class Built:
    """A plan after callout defaults, Gate 1 and (if Gate 1 passed) the CadQuery reference."""
    plan: Any
    dims: dict
    defaults: list
    hard: list
    cq: Any = None


def save_plan(out: Path, dims: dict, refs, plan, name: str = "plan.json") -> None:
    (out / name).write_text(json.dumps({"dims": dims, "reference_ids": sorted(refs),
                                        "plan": plan.model_dump(mode="json")}, indent=2), encoding="utf-8")


def gate_and_build(plan, dims: dict, raw: dict, refs, out: Path, drawing_material: str = "") -> Built:
    """Defaults, the drawing's material, build order, nominal fractions, Gate 1; the CadQuery
    reference only when Gate 1 passes."""
    from pipeline.ir.compile_cadquery import emit_script, run_script
    from pipeline.ir.defaults import apply_defaults, nominal_fractions   # after saving: plan.json stays the planner's own
    from pipeline.ir.order import edge_ops_last
    from pipeline.materials import with_drawing_material
    plan, defaults = apply_defaults(plan, dims)
    plan = with_drawing_material(plan, drawing_material)   # the planner may leave it empty
    plan, moved = edge_ops_last(plan)                       # MTI C4: fillets and chamfers last (E048)
    if moved:
        defaults.append(f"build order: {', '.join(moved)} moved after the cuts (fillets and chamfers last)")
    dims, fractions = nominal_fractions(plan, dims, raw)   # D9: two-place prints of 1/16 fractions
    hard = [f for f in plan.check(dims, refs) if f.severity == "error" and f.code != "unresolved"]
    b = Built(plan, dims, defaults + fractions, hard)
    if not hard:
        b.cq = run_script(emit_script(plan, dims, strict=False), out)
    return b


def self_check(plan0, b: Built, m, dims0: dict, raw: dict, refs, out: Path, replan=None, skip: str = ""):
    """Plan self-checks (spec 2026-11-23-plan-self-checks-design.md): findings on the planner's own
    plan; warnings go back ONCE through ``replan(history)`` (None: record only). The retry plan is
    adopted if it passes Gate 1 and builds; otherwise the first plan stands. Never blocks.
    Returns (built, report, extra planner completions)."""
    from pipeline.ir import plan_checks as pc
    if not pc.enabled():
        return b, {"enabled": False}, 0
    if skip:
        return b, {"enabled": True, "skipped": skip}, 0
    first = pc.run_checks(plan0, b.dims, m, b.cq.feature_map)
    rep = {"enabled": True, "first": [f.model_dump() for f in first], "retried": False, "outcome": "", "after": []}
    worth = pc.retry_worthy(first)
    if not worth:
        rep["outcome"] = "no findings to send back" if not first else "info only"
        return b, rep, 0
    if replan is None:
        rep["outcome"] = "recorded only (no re-plan for a reused plan)"
        return b, rep, 0
    pr = replan([pc.feedback(plan0, worth)])
    rep["retried"] = True
    extra = pr.attempts
    if pr.plan is None or pr.error:
        rep["outcome"] = f"kept the first plan: the retry {'gave no plan' if pr.plan is None else 'failed Gate 1'} ({pr.error})"
        return b, rep, extra
    try:
        b2 = gate_and_build(pr.plan, dims0, raw, refs, out / "plan_retry", getattr(m, "material", ""))
    except Exception as e:   # noqa: BLE001 - a retry that doesn't build never costs the first plan
        rep["outcome"] = f"kept the first plan: the retry did not build ({type(e).__name__}: {str(e)[:200]})"
        return b, rep, extra
    if b2.hard:
        rep["outcome"] = "kept the first plan: the retry failed Gate 1 (" + "; ".join(
            f"{f.code}:{f.feature}" for f in b2.hard) + ")"
        return b, rep, extra
    after = pc.run_checks(pr.plan, b2.dims, m, b2.cq.feature_map)
    rep["after"] = [f.model_dump() for f in after]
    (out / "plan.json").replace(out / "plan_attempt1.json")
    save_plan(out, dims0, refs, pr.plan)
    b2 = gate_and_build(pr.plan, dims0, raw, refs, out, getattr(m, "material", ""))   # the adopted reference
    left = {(f.code, f.feature) for f in pc.retry_worthy(after)}
    fixed = [f for f in worth if (f.code, f.feature) not in left]
    rep["outcome"] = f"adopted the retry plan: {len(fixed)} of {len(worth)} finding(s) cleared"
    import shutil
    shutil.rmtree(out / "plan_retry", ignore_errors=True)   # rebuilt in the part folder
    return b2, rep, extra


def run_part(spec: PartSpec, out_root: Path, reuse: list[Path], sw_app=None, pmap=None,
             template: Optional[str] = None, reuse_plan: bool = False, route: str = "auto") -> IRResult:
    from pipeline import budget
    from pipeline.ir.from_v1 import dims_of, reference_ids
    from pipeline.planner import OpenAIPlanner
    from pipeline.schema import DrawingData
    from pipeline.token_tracker import scope
    from run_models import resolve_unknowns

    out = out_root / spec.part
    out.mkdir(parents=True, exist_ok=True)
    res = IRResult(spec.part)
    spent0 = budget.spent_usd()
    try:
        images = images_for(spec)

        def guard():   # per-part budget (spec 2026-11-09 large weldments §3.1), before each paid call
            if budget.spent_usd() - spent0 > part_budget_usd():
                raise PartBudgetExceeded(f"{spec.part} reached its ${part_budget_usd():.2f} part budget; "
                                         "stages so far are saved and a re-run resumes from them")

        staged_dir = out / "staged"
        tri = choose_route(spec, out, staged_dir, route, reuse_plan)
        if tri is not None and tri.route == "ask":
            res.gate1, res.error = "NO PLAN", "ask: " + "; ".join(tri.reasons)
            return res
        staged = tri is not None and tri.route == "staged"
        with scope(part=spec.part):
            if staged and not (out / f"{spec.part}_extraction.json").exists():
                raw, res.extraction = staged_extract(spec, out, staged_dir, guard)
            else:
                raw, res.extraction = get_extraction(spec, images, out, reuse)
            resolve_unknowns(raw, spec.part)
            m = DrawingData.model_validate(raw)
            dims, refs = dims_of(m), reference_ids(m)
            saved = out / "plan.json"
            from_saved = reuse_plan and saved.exists()
            if from_saved:   # rebuild after a compiler change: no API call
                from pipeline.ir.model import BuildPlan
                from pipeline.planner import PlanResult
                pr = PlanResult(BuildPlan.model_validate(json.loads(saved.read_text(encoding="utf-8"))["plan"]))
            elif staged:
                pr = staged_planning(spec, m, images[0], dims, refs, staged_dir, guard)
            else:
                pr = OpenAIPlanner().plan(m, [(label, b64) for label, _, b64 in images], dims, refs)
        res.plan_attempts = pr.attempts
        if pr.plan is None:
            res.gate1, res.error = ("INCOHERENT" if pr.error.startswith("incoherent") else "NO PLAN"), pr.error
            return res
        dims0 = dims
        save_plan(out, dims0, refs, pr.plan)
        b = gate_and_build(pr.plan, dims0, raw, refs, out, m.material)
        if not b.hard:
            replan = None
            if not from_saved and not staged:
                def replan(history):   # the checks' single retry: one completion, guarded and recorded
                    guard()
                    with scope(part=spec.part, gate="plan_checks"):
                        return OpenAIPlanner().plan(m, [(label, b64) for label, _, b64 in images], dims0, refs,
                                                    history=history, max_repairs=0)
            b, res.plan_checks, extra = self_check(pr.plan, b, m, dims0, raw, refs, out, replan,
                                                   skip="staged route (own cohesion validator)" if staged else "")
            res.plan_attempts += extra
        plan, dims, res.defaults = b.plan, b.dims, b.defaults
        res.gate1 = "REJECT" if b.hard else "OK"
        res.planned = sum(1 for f in plan.features if f.status == "planned")
        res.questions = [f"{f.id}: {f.rationale}" for f in plan.features if f.status == "unresolved"]
        res.flagged = [f"{f.id}: {f.justification}" for f in plan.features
                       if f.status == "planned" and f.justification]
        from pipeline.planner import pipeline_mode
        res.mode = pipeline_mode()
        res.decisions, records = decision_log(plan)
        (out / "decisions.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
        if b.hard:
            res.error = "; ".join(f"{f.code}:{f.feature}" for f in b.hard)
            return res
        from pipeline.ir.mti_review import review
        res.mti_review = [f"[{f.code}] {f.message}" for f in review(plan, dims)]
        cq = b.cq
        res.reference_step, res.volume, res.cq_skipped = str(cq.step_path), cq.feature_map["volume"], cq.feature_map["skipped"]
        if sw_app is not None:
            from pipeline.ir.compile_solidworks import compile_solidworks
            rep = compile_solidworks(sw_app, plan, dims, cq.feature_map, out, template, pmap)
            res.sw_ok, res.sldprt = rep.ok, rep.sldprt or ""
            res.conventions = [f"origin centered: {rep.origin_ok}"] + rep.conventions
            res.material = (rep.material or {}).get("summary", "")
            res.sw_features = {f.fid: f.status + (f" ({f.note})" if f.note else "") for f in rep.features}
    except PartBudgetExceeded as e:   # this part only; the batch goes on (unlike the ledger cap)
        res.error = str(e)
        log.error("%s", e)
    except Exception as e:
        from pipeline.budget import BudgetExceeded
        if isinstance(e, BudgetExceeded):
            raise
        res.error = f"{type(e).__name__}: {e}"[:400]
        log.error("IR run failed for %s: %s", spec.part, res.error)
    finally:
        res.cost_usd = round(budget.spent_usd() - spent0, 4)
        (out / "ir_report.json").write_text(json.dumps(res.__dict__, indent=2, default=str), encoding="utf-8")
    return res


def plan_check_lines(res: IRResult) -> list[str]:
    """The run printout's plan self-check lines: each warning sent back, then the outcome."""
    pc = res.plan_checks or {}
    lines = [f"   PLAN CHECK [{f['code']}] {f['message'][:200]}" for f in pc.get("first", [])
             if f.get("severity") == "warning"]
    if pc.get("outcome") and lines:
        lines.append(f"   PLAN CHECK -> {pc['outcome']}")
    return lines


def connect_sw():
    from pipeline.ir.compile_solidworks import probe_plane_map
    from pipeline.solidworks_builder import connect_to_solidworks
    template = os.getenv("SOLIDWORKS_TEMPLATE_PATH") or None
    app = connect_to_solidworks()
    return app, probe_plane_map(app, template), template
