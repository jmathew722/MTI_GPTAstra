"""Drawing -> Weldment IR, reusing the existing extractor and planner (no parallel vision stack).

    PDF/PNG -> prepare_image -> extract_drawing_data (vision, paid, budget-guarded, saved first:
    rule 9) -> OpenAIPlanner().plan (a ``weldment`` BuildPlan of ``structural`` features) ->
    plan_to_ir.

Nothing here runs unless a user starts a run. Nothing is invented: a member whose profile the plan
does not state gets no profile (the spec gate then pauses the run); weld symbols are NOT
extracted by the v1 vision schema, so no weld is ever recorded unless the user adds it through a
correction (a warning says so). Features that are not structural members (plates, holes) are not
carried by this version of the IR and are listed as warnings.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Optional

from pipeline.weldments.schema import (Expected, Instance, Joint, MemberDef, ProfileRef, Provenance, SourceInfo,
                                       Unknown, WeldmentIR)


def pdf_pages(path: Path) -> int:
    try:
        if Path(path).suffix.lower() == ".pdf":
            import fitz
            with fitz.open(str(path)) as d:
                return d.page_count
    except Exception:      # noqa: BLE001
        return 0
    # a raster drawing is one page; a plan file (.json) or anything else has no drawing pages at all
    return 1 if Path(path).suffix.lower() in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"} else 0


def render_page(path: Path, page: int, dpi: int = 110) -> bytes:
    """PNG bytes of page ``page`` (1-based) of a PDF, or the image itself for a raster source."""
    p = Path(path)
    if p.suffix.lower() == ".pdf":
        import fitz
        with fitz.open(str(p)) as d:
            if not 1 <= page <= d.page_count:
                raise IndexError(page)
            return d[page - 1].get_pixmap(dpi=dpi).tobytes("png")
    if page != 1:
        raise IndexError(page)
    from PIL import Image
    import io
    buf = io.BytesIO()
    Image.open(p).convert("RGB").save(buf, "PNG")
    return buf.getvalue()


def plan_to_ir(plan, dims: dict[str, float], source: SourceInfo, extraction: Optional[dict] = None) -> WeldmentIR:
    """A weldment BuildPlan as a Weldment IR. Evidence is the plan's own callouts."""
    from pipeline.ir.model import Structural
    units = plan.frame.units
    members: dict[str, MemberDef] = {}
    mtable = {m.id: m for m in plan.members}
    instances: list[Instance] = []
    skipped: list[str] = []
    for f in plan.features:
        if not isinstance(f, Structural):
            if f.status == "planned":
                skipped.append(f.id)
            continue
        mid = f.member or f.id
        if mid not in members:
            row = mtable.get(mid)
            members[mid] = MemberDef(
                id=mid, material=(f.material or (row.material if row else "")),
                profile=ProfileRef(standard=f.profile.standard, shape=f.profile.shape, size=f.profile.size),
                qty=row.qty if row else None, description=(row.size if row else ""),
                evidence=Provenance(source="drawing", raw_text="; ".join(f.source_callouts)[:300]))
        a, b = f.points(dims)
        instances.append(Instance(instance_id=f"{mid}-{sum(1 for i in instances if i.member_id == mid) + 1}", member_id=mid,
                                  start=tuple(a), end=tuple(b),
                                  evidence=Provenance(source="drawing", raw_text="; ".join(f.source_callouts)[:300])))
    warnings = ["Weld symbols are not read by the vision extractor in this version: no weld was recorded. Add weld "
                "requirements through a correction if the drawing shows them."]
    if skipped:
        warnings.append(f"{len(skipped)} planned non-member feature(s) ({', '.join(skipped[:8])}) are not carried by the "
                        "weldment IR in this version (plates, holes and machining are not modeled here)")
    unknowns = [Unknown(field_path=f"instances[{i}]", question=q) for i, q in enumerate(plan_questions(plan))]
    ir = WeldmentIR(assembly_id=plan.part or "WELDMENT", source=source, units=units, members=list(members.values()),
                    instances=instances, unknowns=unknowns, warnings=warnings,
                    expected=Expected(member_count=sum(m.qty for m in plan.members) if plan.members else None))
    return ir


def plan_questions(plan) -> list[str]:
    return [f"{f.id}: {f.rationale}" for f in plan.features if f.status == "unresolved"]


def derive_joints(ir: WeldmentIR, tol: float | None = None) -> list[Joint]:
    """Joints from geometry: pairs of members whose reference solids touch. The type stays
    'unspecified' (contact alone does not say butt / miter / cope) and carries NO weld: contact is
    not a weld, and a weld is only ever recorded from the drawing or a correction."""
    from pipeline.weldments import reference as ref
    if not ref.available():
        return []
    tol = tol if tol is not None else 0.005 * (1 if (ir.units or "inch") == "inch" else 25.4)
    members = ref.build_all(ir)
    out: list[Joint] = []
    ids = [i.instance_id for i in ir.instances]
    for x in range(len(ids)):
        for y in range(x + 1, len(ids)):
            a, b = members[ids[x]], members[ids[y]]
            if a.solid is None or b.solid is None:
                continue
            if any(a.box[k] > b.box[k + 3] + tol or b.box[k] > a.box[k + 3] + tol for k in range(3)):
                continue
            gap = ref.pair_gap(a, b)
            if gap is not None and gap <= tol:
                out.append(Joint(id=f"J{len(out) + 1}", a=ids[x], b=ids[y], type="unspecified",
                                 evidence=Provenance(source="derived", raw_text=f"members touch (gap {gap:.4g})")))
    return out


def extract_weldment_ir(source: Path, out_dir: Path, *, reuse: list[Path] | None = None, progress=None) -> tuple[WeldmentIR, dict]:
    """Paid path: read the drawing and plan it. Returns (ir, info). Raises BudgetExceeded unchanged."""
    from pipeline import budget
    from pipeline.ir.from_v1 import dims_of, reference_ids
    from pipeline.ir_pipeline import PartSpec, get_extraction, images_for
    from pipeline.planner import OpenAIPlanner
    from pipeline.schema import DrawingData
    from pipeline.weldments.store import sha256_file

    source = Path(source)
    part = "".join(c for c in source.stem if c.isalnum() or c in "_-")[:40] or "WELDMENT"
    spec = PartSpec(part, source)
    spent0 = budget.spent_usd()
    out_dir.mkdir(parents=True, exist_ok=True)
    if progress:
        progress("reading the drawing")
    images = images_for(spec)
    raw, how = get_extraction(spec, images, out_dir, reuse or [])
    (out_dir / "extraction_raw.json").write_text(json.dumps(raw, indent=2), encoding="utf-8")
    m = DrawingData.model_validate(raw)
    dims, refs = dims_of(m), reference_ids(m)
    if progress:
        progress("planning the members")
    pr = OpenAIPlanner().plan(m, [(label, b64) for label, _, b64 in images], dims, refs)
    if pr.plan is None:
        raise RuntimeError(f"planner produced no plan: {pr.error}")
    (out_dir / "plan.json").write_text(json.dumps({"dims": dims, "plan": pr.plan.model_dump(mode="json")}, indent=2), encoding="utf-8")
    if not pr.plan.weldment:
        raise RuntimeError("the planner did not treat this drawing as a weldment (weldment: false); use the 2D to 3D workflow")
    src = SourceInfo(name=source.name, sha256=sha256_file(source), pages=pdf_pages(source))
    ir = plan_to_ir(pr.plan, dims, src, raw)
    ir.joints = derive_joints(ir)
    return ir, {"how": how, "cost_usd": round(budget.spent_usd() - spent0, 4), "attempts": pr.attempts}
