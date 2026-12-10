"""DrawingIR: a versioned, separate document describing a finished 3D -> 2D drawing (Subproject 01, phase 02).

It is NOT the part IR (pipeline/ir) and never mutates the model or the native drawing. It is built from what the existing
worker already measured and wrote (manifest.json, drawing_plan.json, dimension_coverage.json, inventory.json, the exported
drawing.pdf) so every number has a source, and it records lineage: model hash, configuration, template, profile, standard
profile (projection method), sheet geometry, views, dimensions, annotations (exact text), reference evidence and layout
constraints. All positions are SHEET MILLIMETRES with the origin at the sheet's lower-left corner and y up (the
convention of reverse.layout). Canonical length unit is mm; the model's own units are kept as strings.

Honesty rules (hard): unknown stays None (never a placeholder); a tolerance is None unless the source says otherwise; a
view whose extent the worker did not record has ``bbox_mm = None`` and the checks report it as unmeasured.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

IR_SCHEMA = "DrawingIR/1"
M_TO_MM = 1000.0
PT_TO_MM = 25.4 / 72.0

BBox = list[float]   # [x0, y0, x1, y1] sheet mm


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SheetIR(_M):
    index: int
    name: str = ""
    width_mm: float
    height_mm: float
    usable_bbox_mm: Optional[BBox] = None
    title_block_bbox_mm: Optional[BBox] = None
    notes_bbox_mm: Optional[BBox] = None
    contents: list[str] = Field(default_factory=list)


class ViewIR(_M):
    id: str
    role: str                                  # front | top | right | iso | section | detail | auxiliary | other
    sw_name: str = ""
    view_type: str = ""                        # the direction actually shown: front | top | bottom | left | right | back | iso ("" = same as role)
    sheet: int = 1
    scale_num: Optional[float] = None
    scale_den: Optional[float] = None
    is_detail: bool = False
    parent: Optional[str] = None
    display_style: str = ""
    bbox_mm: Optional[BBox] = None             # None = the worker did not record this view's extent


class DimensionIR(_M):
    id: str
    characteristic: str                        # semantic target, e.g. "F003:diameter"
    category: str = ""
    feature_id: str = ""
    view_id: str = ""
    model_value_mm: Optional[float] = None
    units: str = "m"
    displayed_value_mm: Optional[float] = None   # None = no independent reading of the sheet value
    tolerance: Optional[str] = None            # None = not specified (never a placeholder)
    tolerance_provenance: Literal["explicit", "PMI", "user_approved", "none"] = "none"
    provenance: str = ""                       # model_dimension | feature_parameter | geometry_derived | PMI | user_approved
    verification_state: str = "unresolved"     # covered | not_applicable | unresolved | review_required
    attached: Optional[bool] = None            # None = attachment not inspected
    evidence: str = ""


class AnnotationIR(_M):
    id: str
    kind: str = "text"                         # text | note | dimension_text
    text: str
    sheet: int = 1
    bbox_mm: BBox
    height_mm: Optional[float] = None
    color: Optional[int] = None
    horizontal: bool = True
    leader_target: Optional[str] = None
    source: str = "worker"                     # worker | reference | user
    approval: str = "unreviewed"


class Lineage(_M):
    model_hash: str = ""
    model_name: str = ""
    configuration: str = ""
    template: str = ""
    template_hash: str = ""
    job_id: str = ""
    part_id: str = ""
    solidworks: str = ""


class StandardProfile(_M):
    profile: str = ""                          # e.g. us_third_angle_inch_c, iso_first_angle_mm_a3
    family: Literal["iso", "ansi", "other"] = "other"
    projection: Literal["first", "third", "unknown"] = "unknown"
    units: str = ""
    sheet_size: str = ""


class LayoutConstraints(_M):
    margin_mm: float = 6.0
    clearance_mm: float = 2.0
    min_text_height_mm: float = 2.5
    bbox_tol_mm: float = 0.5


class DrawingIR(_M):
    schema_: str = Field(default=IR_SCHEMA, alias="schema")
    ir_version: int = 1
    revision: int = 1
    lineage: Lineage = Field(default_factory=Lineage)
    standard: StandardProfile = Field(default_factory=StandardProfile)
    sheets: list[SheetIR] = Field(default_factory=list)
    views: list[ViewIR] = Field(default_factory=list)
    dimensions: list[DimensionIR] = Field(default_factory=list)
    annotations: list[AnnotationIR] = Field(default_factory=list)
    reference_evidence: dict[str, Any] = Field(default_factory=dict)
    layout_constraints: LayoutConstraints = Field(default_factory=LayoutConstraints)
    features: list[dict[str, Any]] = Field(default_factory=list)       # {id, kind, ...} from the model inventory
    gaps: list[str] = Field(default_factory=list)                      # what could not be read, stated plainly

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    def canonical_json(self) -> str:
        return json.dumps(self.model_dump(by_alias=True), sort_keys=True, separators=(",", ":"), default=str)

    def content_hash(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------------------------- builder
def _j(p: Path) -> Optional[dict]:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _mm_box(b) -> Optional[BBox]:
    return [round(float(v) * M_TO_MM, 3) for v in b] if b and len(b) == 4 else None


def family_of(profile: str) -> str:
    p = (profile or "").lower()
    if p.startswith("iso") or "_iso_" in p or p.startswith("din") or "a3" in p.split("_") or "a4" in p.split("_"):
        return "iso"
    if p.startswith("us_") or "ansi" in p:
        return "ansi"
    return "other"


def _sha_file(p: Path) -> str:
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        return ""


def build_drawing_ir(stage_dir: Path, *, measure_pdf: bool = True) -> DrawingIR:
    """Build the DrawingIR of one finished part from its stage directory (the folder that holds drawing.pdf and the JSON the
    worker wrote). Never raises on a missing artifact: the gap is recorded in ``ir.gaps``."""
    d = Path(stage_dir)
    man = _j(d / "manifest.json") or {}
    plan = _j(d / "drawing_plan.json") or {}
    cov = _j(d / "dimension_coverage.json") or {}
    inv = _j(d / "inventory.json") or {}
    fid = _j(d / "fidelity.json") or {}
    gaps: list[str] = []
    for name, obj in (("manifest.json", man), ("drawing_plan.json", plan), ("dimension_coverage.json", cov), ("inventory.json", inv)):
        if not obj:
            gaps.append(f"{name} is missing or unreadable")

    tmpl = man.get("template")
    tmpl_name = tmpl.get("name") if isinstance(tmpl, dict) else (str(tmpl) if tmpl else "")
    tmpl_hash = (tmpl.get("sha256") or tmpl.get("hash") or "") if isinstance(tmpl, dict) else ""
    lin = Lineage(model_hash=str(man.get("source_sha256") or ""), model_name=str(man.get("source_name") or ""),
                  configuration=str(man.get("configuration") or inv.get("configuration") or ""), template=tmpl_name or "",
                  template_hash=tmpl_hash, job_id=str(man.get("job_id") or ""), part_id=str(man.get("part_id") or ""),
                  solidworks=str((man.get("solidworks") or {}).get("version") if isinstance(man.get("solidworks"), dict) else (man.get("solidworks") or "")))
    proj = str(plan.get("projection") or man.get("projection") or "").lower()
    prof_name = str(plan.get("profile") or man.get("profile") or "")
    std = StandardProfile(profile=prof_name, family=family_of(prof_name),  # type: ignore[arg-type]
                          projection=proj if proj in ("first", "third") else "unknown",  # type: ignore[arg-type]
                          units=str(plan.get("units") or man.get("units") or ""), sheet_size=str(plan.get("sheet_size") or ""))

    reg = plan.get("regions_m") or {}
    sheets: list[SheetIR] = []
    sh = reg.get("sheet")
    sw_mm = (sh[2] - sh[0]) * M_TO_MM if sh else None
    sh_mm = (sh[3] - sh[1]) * M_TO_MM if sh else None
    for s in plan.get("sheets") or [{"index": 1, "name": "Sheet1", "contents": list((plan.get("views") or {}).keys())}]:
        if sw_mm is None:
            gaps.append("sheet size not recorded in drawing_plan.json")
            break
        sheets.append(SheetIR(index=int(s.get("index", 1)), name=str(s.get("name", "")), width_mm=round(sw_mm, 3), height_mm=round(sh_mm, 3),
                              usable_bbox_mm=_mm_box(reg.get("usable")), title_block_bbox_mm=_mm_box(reg.get("title_block")),
                              notes_bbox_mm=_mm_box(reg.get("notes")), contents=list(s.get("contents") or [])))

    scale = plan.get("scale") or {}
    sn, sd = scale.get("num"), scale.get("den")
    views: list[ViewIR] = []
    rects = plan.get("rects_m") or {}
    ref_views = ((plan.get("reference_layout") or {}).get("views") or {}) if isinstance(plan.get("reference_layout"), dict) else {}
    for role, swname in (plan.get("views") or {}).items():
        vtype = str((ref_views.get(role) or {}).get("type") or "").lower() or role
        sheet_no = next((s.index for s in sheets if role in s.contents), 1)
        is_iso = role == "iso"
        isc = plan.get("iso_scale")
        views.append(ViewIR(id=f"V-{role}", role=role, sw_name=str(swname), view_type=vtype, sheet=sheet_no,
                            scale_num=float(isc) if is_iso and isc else (float(sn) if sn else None),
                            scale_den=1.0 if is_iso and isc else (float(sd) if sd else None),
                            display_style="shaded_with_edges" if is_iso else "", bbox_mm=_mm_box(rects.get(role))))
    for sec in plan.get("sections") or []:
        views.append(ViewIR(id=f"V-{sec.get('name', 'section')}", role="detail" if sec.get("kind") == "detail" else "section",
                            sw_name=str(sec.get("name", "")), is_detail=sec.get("kind") == "detail", parent=sec.get("parent"),
                            bbox_mm=_mm_box(sec.get("rect_m"))))

    dims: list[DimensionIR] = []
    for it in cov.get("items") or []:
        val = it.get("value")
        unit = str(it.get("units") or "m")
        mm = float(val) * M_TO_MM if (val is not None and unit == "m") else None
        tol = str(it.get("tolerance") or "")
        has_tol = bool(tol) and tol.lower() not in ("not specified", "none", "")
        src = str(it.get("source") or "")
        dims.append(DimensionIR(id=str(it.get("annotation_id") or it.get("id")), characteristic=str(it.get("characteristic") or ""),
                                category=str(it.get("category") or ""), feature_id=str(it.get("feature_id") or ""),
                                view_id=f"V-{it['view']}" if it.get("view") else "", model_value_mm=None if mm is None else round(mm, 4),
                                units=unit, tolerance=tol if has_tol else None,
                                tolerance_provenance=("PMI" if src == "PMI" else "user_approved" if src == "user_approved" else "explicit") if has_tol else "none",
                                provenance=src, verification_state=str(it.get("status") or "unresolved"), evidence=str(it.get("evidence") or "")))

    anns: list[AnnotationIR] = []
    pdf = d / "drawing.pdf"
    if measure_pdf and pdf.is_file():
        try:
            from reverse.layout import measure_pdf as _measure
            for pm in _measure(pdf):
                for tb in pm.texts:
                    anns.append(AnnotationIR(id=str(tb.id), text=str(tb.text), sheet=int(tb.sheet or pm.page),
                                             bbox_mm=[round(v * M_TO_MM, 3) for v in (tb.x0, tb.y0, tb.x1, tb.y1)],
                                             height_mm=round(float(tb.size_pt) * PT_TO_MM, 3) if tb.size_pt else None,
                                             color=tb.color, horizontal=bool(tb.horizontal)))
        except Exception as e:     # noqa: BLE001 - a PDF that cannot be measured is a gap, not a crash
            gaps.append(f"drawing.pdf could not be measured: {type(e).__name__}: {e}")
    elif not pdf.is_file():
        gaps.append("drawing.pdf is missing, so no annotation positions were measured")

    feats = [{"id": f"H{i:03d}" if "id" not in h else h["id"], "kind": "hole", "diameter_m": h.get("diameter_m"), "through": h.get("through"),
              "axis": h.get("axis")} for i, h in enumerate(inv.get("holes") or [], 1)]
    feats += [{"id": f"B{i:03d}", "kind": "boss", "radius_m": b.get("radius_m"), "axis": b.get("axis")} for i, b in enumerate(inv.get("bosses") or [], 1)]

    ref = man.get("reference") if isinstance(man.get("reference"), dict) else {}
    ev = {"mode": ref.get("mode"), "status": ref.get("status") or ref.get("state"), "filename": ref.get("filename"),
          "notes": [n for n in (fid.get("notes") or []) if isinstance(n, dict)]}
    ir = DrawingIR(lineage=lin, standard=std, sheets=sheets, views=views, dimensions=dims, annotations=anns, reference_evidence=ev,
                   features=feats, gaps=gaps)
    return ir


def load_ir(path: Path) -> DrawingIR:
    return DrawingIR.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))


def save_ir(ir: DrawingIR, path: Path) -> Path:
    """Atomic write (temp file then replace): an interrupted run never leaves a half-written IR."""
    p = Path(path)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(ir.model_dump(by_alias=True), indent=2, default=str), encoding="utf-8")
    tmp.replace(p)
    return p
