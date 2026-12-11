"""OPTIONAL assembly drawing export (Subproject 01 hand-off). An assembly run never depends on this module: it is imported only when the run option ``export_drawing`` is set.

Native drawing of the SAVED assembly: one Isometric view of the ``.SLDASM`` and a Bill of Materials table (``IView.InsertBomTable4``, SolidWorks' own BOM template), saved as
``.SLDDRW`` and exported to PDF. Everything is proven by READ-BACK after the drawing is reopened from disk: the number of model views, and the BOM table's rows
(item, part number, quantity) read from the table annotation. Verified live 2026-12-10 on SolidWorks 2025 SP5 (bolted_plate: 4 BOM rows with quantities 1 / 1 / 4 / 4).

Not done here, by design: dimensioning, balloons, per-component part drawings (those are the 3D -> 2D pipeline's job: ``python -m reverse.cli run --parts <component .SLDPRT>``),
tolerances, notes. The drawing is a PRELIMINARY / FOR REVIEW overview, never a released drawing.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

PAPER_ANSI_B = (2, 17 * 0.0254, 11 * 0.0254)
BOM_TEMPLATE = Path(r"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\lang\english\bom-all.sldbomtbt")
TOP_LEFT = 1                       # swBOMConfigurationAnchor_e: swBOMConfigurationAnchor_TopLeft
PARTS_ONLY = 2                     # swBomType_e: swBomType_PartsOnly (one row per distinct component, quantity = instances)


def _template() -> Path:
    p = Path(__file__).resolve().parents[2] / "config" / "drawing_templates" / "solidflow-ansi-b.DRWDOT"
    if not p.is_file():
        raise FileNotFoundError(f"drawing template not found: {p}")
    return p


def read_bom(mdl_typed, typed) -> list[dict]:
    """Rows of the first BOM table of a drawing, read from the table annotation: [{item, part_number, quantity}] (header row dropped)."""
    f = mdl_typed.FirstFeature()
    while f is not None:
        tf = typed(f, "IFeature")
        if str(tf.GetTypeName2()) == "BomFeat":
            bf = typed(tf.GetSpecificFeature2(), "IBomFeature")
            tables = bf.GetTableAnnotations()
            if tables:
                ta = typed(tables[0], "ITableAnnotation")
                head = [str(ta.Text2(0, c, True)).strip().upper() for c in range(ta.ColumnCount)]
                col = {name: i for i, name in enumerate(head)}
                rows = []
                for r in range(1, ta.RowCount):
                    cells = [str(ta.Text2(r, c, True)).strip() for c in range(ta.ColumnCount)]
                    try:
                        q = int(float(cells[col.get("QTY.", len(cells) - 1)]))
                    except (TypeError, ValueError):
                        q = None
                    rows.append({"item": cells[col.get("ITEM NO.", 0)], "part_number": cells[col.get("PART NUMBER", 1)], "quantity": q})
                return rows
        f = tf.GetNextFeature()
    return []


def export_assembly_drawing(app, asm_path: Path, out_dir: Path, *, name: Optional[str] = None) -> dict:
    """Create, save, reopen, read back and PDF-export the drawing. Returns a record; raises RuntimeError with the failing step if SolidWorks refuses something."""
    from pipeline.solidworks_builder import typed

    asm_path = Path(asm_path).resolve()
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    name = name or asm_path.stem
    drw_path, pdf_path = out_dir / f"{name}.SLDDRW", out_dir / f"{name}.pdf"
    for p in (drw_path, pdf_path):
        p.unlink(missing_ok=True)
    sw = typed(app, "ISldWorks")
    rec: dict = {"assembly": str(asm_path), "steps": []}
    opened_here = None
    try:
        if app.GetOpenDocumentByName(str(asm_path)) is None:
            r = sw.OpenDoc6(str(asm_path), 2, 1, "", 0, 0)
            opened_here = r[0] if isinstance(r, tuple) else r
            if opened_here is None:
                raise RuntimeError("the saved assembly would not open")
        paper, w, h = PAPER_ANSI_B
        model = sw.NewDocument(str(_template()), paper, w, h)
        if model is None:
            raise RuntimeError("NewDocument returned nothing for the drawing template")
        mdl, drw = typed(model, "IModelDoc2"), typed(model, "IDrawingDoc")
        v = drw.CreateDrawViewFromModelView3(str(asm_path), "*Isometric", 0.25, 0.11, 0)
        if v is None:
            raise RuntimeError("CreateDrawViewFromModelView3 refused the isometric view")
        vv = typed(v, "IView")
        # fit the view into the free drawing area (about 0.24 x 0.15 m): size at the current scale, then rescale
        try:
            ol = vv.GetOutline()                       # [x1, y1, x2, y2] in metres on the sheet
            cur = float(vv.ScaleDecimal)
            wd, ht = abs(ol[2] - ol[0]), abs(ol[3] - ol[1])
            if wd > 0 and ht > 0:
                vv.ScaleDecimal = max(1e-4, cur * min(0.24 / wd, 0.15 / ht))
        except Exception as e:      # noqa: BLE001 - the drawing is still valid at the template's default scale
            rec["steps"].append(f"view scale left at default ({type(e).__name__})")
        rec["steps"].append("isometric view created")
        tt = str(BOM_TEMPLATE) if BOM_TEMPLATE.is_file() else ""
        bom = vv.InsertBomTable4(False, 0.03, 0.26, TOP_LEFT, PARTS_ONLY, "Default", tt, False, 1, False)
        if bom is None:
            raise RuntimeError("InsertBomTable4 refused the BOM table")
        rec["steps"].append("BOM table inserted")
        title = str(mdl.GetTitle())
        code = typed(mdl.Extension, "IModelDocExtension").SaveAs3(str(drw_path), 0, 1, None, None, 0, 0)
        if not drw_path.is_file() or drw_path.stat().st_size == 0:
            raise RuntimeError(f"the drawing was not saved (SaveAs3 {code})")
        rec["steps"].append("saved")
        app.CloseDoc(str(typed(model, "IModelDoc2").GetTitle()))
        # ---- reopen from disk and read back
        r = sw.OpenDoc6(str(drw_path), 3, 1, "", 0, 0)       # swDocDRAWING
        re = r[0] if isinstance(r, tuple) else r
        if re is None:
            raise RuntimeError("the saved drawing would not reopen")
        rmdl, rdrw = typed(re, "IModelDoc2"), typed(re, "IDrawingDoc")
        views = 0
        vw = typed(rdrw.GetFirstView(), "IView")           # the first view is the sheet itself
        nxt = vw.GetNextView()
        while nxt is not None:
            views += 1
            nxt = typed(nxt, "IView").GetNextView()
        rows = read_bom(rmdl, typed)
        rec.update({"slddrw": str(drw_path), "reopened": True, "model_views": views, "bom_rows": rows, "sheet": "ANSI B", "template": _template().name})
        pdf_code = typed(rmdl.Extension, "IModelDocExtension").SaveAs3(str(pdf_path), 0, 1, None, None, 0, 0)
        rec["pdf"] = str(pdf_path) if pdf_path.is_file() and pdf_path.stat().st_size > 0 else None
        if rec["pdf"] is None:
            rec["pdf_error"] = f"PDF export failed (SaveAs3 {pdf_code})"
        app.CloseDoc(str(rmdl.GetTitle()))
        return rec
    finally:
        if opened_here is not None:
            try:
                app.CloseDoc(str(typed(opened_here, "IModelDoc2").GetTitle()))
            except Exception:      # noqa: BLE001
                pass


def drawing_checks(ir, res):
    """Verification checks for the optional drawing (appended by the orchestrator only when an export was requested). Expected values come from the independent BOM."""
    from pipeline.assembly import bom as B
    from pipeline.assembly.verify import _chk
    d = getattr(res, "drawing", None)
    if not d:
        return []
    if d.get("error"):
        return [_chk("drawing.created", ir.assembly_id, "assembly drawing exported", d["error"], "fail", "major", evidence="optional drawing export")]
    out = [_chk("drawing.reopened", ir.assembly_id, True, bool(d.get("reopened")), "pass" if d.get("reopened") else "fail", "major", evidence="the saved .SLDDRW reopened from disk"),
           _chk("drawing.views", ir.assembly_id, ">= 1 model view", d.get("model_views"), "pass" if (d.get("model_views") or 0) >= 1 else "fail", "major", evidence="views read back from the reopened drawing"),
           _chk("drawing.pdf", ir.assembly_id, "PDF exported", d.get("pdf") or d.get("pdf_error"), "pass" if d.get("pdf") else "fail", "minor", evidence="exported from the reopened drawing")]
    exp = {}
    comps = {c.id: c for c in ir.components}
    for i in ir.instances:       # a subassembly is listed under its own document name (the rolled-up BOM), not the component id
        c = comps.get(i.component)
        key = (c.subassembly if c is not None and getattr(c, "subassembly", None) else i.component)
        exp[key] = exp.get(key, 0) + 1
    got = {r["part_number"]: r["quantity"] for r in d.get("bom_rows") or []}
    for cid, q in sorted(exp.items()):
        out.append(_chk(f"drawing.bom.{cid}", cid, q, got.get(cid), "pass" if got.get(cid) == q else "fail", "major", units="pcs", evidence="BOM table row read back from the reopened drawing"))
    return out
