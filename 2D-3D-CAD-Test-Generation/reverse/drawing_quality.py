"""Drawing Quality contract: eight MANDATORY hard gates (DQ01-DQ08) for a finished 3D -> 2D drawing.

Every gate is evaluated from MEASURED evidence only: the reopened native drawing (``reopen_check.json``), the exported
``drawing.pdf`` (PyMuPDF), and the worker's coverage/inventory JSON. A gate whose evidence is missing FAILS (status
``unmeasured``); it is never assumed to pass. There is NO aggregate score: ``production_ready`` is true only when all eight
gates pass. A save that succeeded proves nothing.

The V3 package's own DRAWING_QUALITY_CONTRACT.md was not supplied; the gate numbering below is this repo's mapping of the
requirements stated in the V3 execute prompt (recorded in EXECUTION_LEDGER.md). Thresholds are house layout rules, not
drafting-standard claims.

    DQ01  native isometric: exactly one, top-right of sheet 1, Shaded With Edges, verified after reopen AND in the exported PDF
    DQ02  no collisions: text/text, text/view geometry, lines through unrelated text (measured on the PDF)
    DQ03  nothing clipped or off-sheet; no view or text crosses the title block / sheet border
    DQ04  complete feature dimensioning: every applicable characteristic covered (hole X/Y location, diameter, depth, ...)
    DQ05  leaders / attachments: no dangling dimension, every machining note carries a leader to a feature
    DQ06  engineering symbols resolved: no literal markup (<MOD-DIAM>, %%c, ...), diameter callouts show a real symbol
    DQ07  projection and machining notes: views on the correct side for the method, aligned; exact notes verbatim
    DQ08  sheet use: views not clustered in one corner, balanced against the free sheet area
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Optional

SCHEMA = "DrawingQuality/1"
SW_DISP_SHADED = 3         # swDisplayMode_e.swSHADED, the constant reverse.standards sets (with the edges flag = Shaded With Edges)
GATES = {
    "DQ01": "Native isometric, top-right, Shaded With Edges (verified after reopen and in the PDF)",
    "DQ02": "No annotation / view collisions",
    "DQ03": "No clipping, no title-block or border intrusion",
    "DQ04": "Complete feature dimension coverage (X/Y location, diameter, depth)",
    "DQ05": "Dimensions attached, machining notes carry leaders",
    "DQ06": "Engineering symbols resolved (no literal markup)",
    "DQ07": "Correct projection and verbatim machining notes",
    "DQ08": "Balanced sheet utilisation",
}
# literal markup / escape strings that must never reach a finished drawing
MARKUP = re.compile(r"<\s*MOD-[A-Z]+\s*>|<\s*(?:DIM|HOLE-[A-Z]+)\s*>|%%[cCdDpP]|\\U\+[0-9A-Fa-f]{4}|&#\d+;|\{\\[A-Za-z]|<\s*/?\s*FONT[^>]*>|\bMOD-DIAM\b")
DIA_SYMBOLS = ("Ø", "ø", "∅", "⌀")
WATERMARK = "SOLIDWORKS EDUCATIONAL PRODUCT"      # licence watermark on student/academic seats: not drawing content
# default thresholds (house layout rules, not drafting-standard claims)
CLEAR_MM = 0.5
BAND_MM = 3.0
ISO_QUADRANT = 0.5        # the iso centre must lie in the top-right quadrant of the usable area
MIN_FILL = 0.25           # fraction of the iso region that must be shaded (non-white fill) in the PDF
OVERLAP_P0_FRACTION = 0.35   # overlap area / smaller box area at which two texts count as colliding (below: touching, a P1 warning)
MIN_COVERAGE_AREA = 0.08  # the views' summed area must use at least this fraction of the free sheet area


# ----------------------------------------------------------------------------------------------- helpers
def _j(p: Path) -> Optional[dict]:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _ov(a, b, clear: float = 0.0) -> bool:
    return a[0] < b[2] + clear and b[0] < a[2] + clear and a[1] < b[3] + clear and b[1] < a[3] + clear


def _inside(a, outer, tol: float = 0.0) -> bool:
    return a[0] >= outer[0] - tol and a[1] >= outer[1] - tol and a[2] <= outer[2] + tol and a[3] <= outer[3] + tol


def _area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _union(a, b):
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def _res(gate: str, status: str, summary: str, defects: Optional[list] = None, evidence: Optional[dict] = None) -> dict:
    """status: pass | fail | unmeasured (evidence missing: counts as a failure)."""
    return {"gate": gate, "title": GATES[gate], "status": status, "passed": status == "pass", "summary": summary,
            "defects": defects or [], "evidence": evidence or {}}


def _defect(code: str, message: str, *, severity: str = "P0", where: Optional[list] = None, sheet: int = 1, ref: str = "", repair: str = "") -> dict:
    d = {"code": code, "severity": severity, "message": message, "sheet": sheet}
    if where:
        d["bbox_mm"] = [round(v, 2) for v in where]
    if ref:
        d["ref"] = ref
    if repair:
        d["repair"] = repair
    return d


def _page_boxes(pdf: Path):
    """([{sheet, text, bbox_mm [x0,y0,x1,y1] y-up, size_pt}], [(w_mm, h_mm) per page]) from the exported PDF."""
    try:
        import fitz
    except ImportError:
        return None, None
    out, sizes = [], []
    doc = fitz.open(str(pdf))
    mm = 25.4 / 72.0
    for pno, page in enumerate(doc, 1):
        H = page.rect.height
        sizes.append((page.rect.width * mm, H * mm))
        for blk in page.get_text("dict")["blocks"]:
            for ln in blk.get("lines", []):
                txt = "".join(s["text"] for s in ln["spans"]).strip()
                if not txt or txt.upper().startswith(WATERMARK):
                    continue
                x0, y0, x1, y1 = ln["bbox"]
                out.append({"sheet": pno, "text": txt, "bbox_mm": [x0 * mm, (H - y1) * mm, x1 * mm, (H - y0) * mm],
                            "size_pt": max((s["size"] for s in ln["spans"]), default=0.0)})
    doc.close()
    return out, sizes


# ----------------------------------------------------------------------------------------------- inputs
class Evidence:
    """Everything the gates read. ``stage`` is the worker's stage directory; any field may be empty (then the gate is unmeasured)."""

    def __init__(self, stage: Path):
        d = Path(stage)
        self.stage = d
        self.plan = _j(d / "drawing_plan.json") or {}
        self.reopen = _j(d / "reopen_check.json")
        self.cov = _j(d / "dimension_coverage.json") or {}
        self.inv = _j(d / "inventory.json") or {}
        self.man = _j(d / "manifest.json") or {}
        self.pdf = d / "drawing.pdf" if (d / "drawing.pdf").is_file() else None
        self.texts, self.page_sizes = (_page_boxes(self.pdf) if self.pdf else (None, None))
        reg = self.plan.get("regions_m") or {}

        def mm(k):
            return [round(v * 1000.0, 3) for v in reg[k]] if reg.get(k) else None
        self.usable, self.title, self.notes_zone, self.sheet = mm("usable"), mm("title_block"), mm("notes"), mm("sheet")
        self.profile = str(self.plan.get("profile") or "")
        self.projection = str(self.plan.get("projection") or "")

    @property
    def views(self) -> list[dict]:
        return list((self.reopen or {}).get("views") or [])

    def view_boxes_mm(self) -> dict:
        """role -> outline bbox in sheet mm from the REOPENED native drawing (never the plan)."""
        out = {}
        for v in self.views:
            o = v.get("outline_m")
            if o and len(o) == 4:
                out[v.get("role") or v.get("name")] = [x * 1000.0 for x in o]
        return out


# ----------------------------------------------------------------------------------------------- DQ01
def _pdf_fill_fraction(pdf: Path, bbox_mm: list) -> Optional[float]:
    """Fraction of the bbox (sheet mm, y up) covered by non-white filled paths or raster images in the exported PDF (clipped area, capped at 1)."""
    try:
        import fitz
        doc = fitz.open(str(pdf))
        page = doc[0]
        mm = 25.4 / 72.0
        H = page.rect.height
        pad = 1.0
        r = fitz.Rect((bbox_mm[0] - pad) / mm, H - (bbox_mm[3] + pad) / mm, (bbox_mm[2] + pad) / mm, H - (bbox_mm[1] - pad) / mm)
        total = max(r.get_area(), 1e-9)
        covered = 0.0
        for dr in page.get_drawings():
            fill = dr.get("fill")
            if not fill or all(c > 0.97 for c in fill) or dr.get("rect") is None:
                continue
            clip = dr["rect"] & r
            if not clip.is_empty:
                covered += clip.get_area() * (1.0 if len(dr.get("items", [])) <= 4 else 0.55)   # a rectangle fills its bbox; a polygon about half
        for im in page.get_image_info():              # SOLIDWORKS exports a shaded view as a raster image
            clip = fitz.Rect(im["bbox"]) & r
            if not clip.is_empty:
                covered += clip.get_area()
        doc.close()
        return min(1.0, covered / total)
    except Exception:      # noqa: BLE001
        return None


RASTER_MAX_DARK = 0.05     # fraction of near-black pixels in a valid shaded raster (calibrated: valid 0.0, corrupt 0.19 - 1.0)
RASTER_MIN_COVER, RASTER_MAX_COVER = 0.08, 0.85      # soft-mask coverage of a valid shaded raster (calibrated 0.27 - 0.47; corrupt 0.0 / 0.03 or > 0.9)


def raster_health(pdf: Path, bbox_mm: Optional[list] = None) -> list[dict]:
    """Integrity of every raster image on page 1 (or only those inside ``bbox_mm``): SOLIDWORKS exports a shaded view as an image + soft mask.  A healthy one is light with
    a partial mask; an export that went wrong is solid black or empty.  Calibrated on live exports (see docs/solidflow-upgrades/iso-3d-to-2d/v3-evidence)."""
    out: list[dict] = []
    try:
        import fitz
        doc = fitz.open(str(pdf))
        page = doc[0]
        mm = 25.4 / 72.0
        H = page.rect.height
        region = None
        if bbox_mm:
            region = fitz.Rect((bbox_mm[0] - 1) / mm, H - (bbox_mm[3] + 1) / mm, (bbox_mm[2] + 1) / mm, H - (bbox_mm[1] - 1) / mm)
        info = {i["number"]: i for i in page.get_image_info(xrefs=True)}
        for im in page.get_images(full=True):
            xref, smask = im[0], im[1]
            meta = next((v for v in info.values() if v.get("xref") == xref), None)
            if region is not None and meta is not None and (fitz.Rect(meta["bbox"]) & region).is_empty:
                continue
            pix = fitz.Pixmap(doc, xref)
            if pix.alpha:
                pix = fitz.Pixmap(pix, 0)
            smp, n = pix.samples, pix.n
            msk = fitz.Pixmap(doc, smask).samples if smask else None
            total = pix.width * pix.height
            seen = dark_n = vis = 0
            for k in range(0, total, 5):          # every 5th pixel: colour at k*n, mask (when present) at k
                seen += 1
                if msk is not None and (k >= len(msk) or msk[k] <= 128):
                    continue                       # transparent: not visible, whatever colour is stored under it
                vis += 1
                i = k * n
                if smp[i] < 25 and smp[i + (1 if n > 1 else 0)] < 25 and smp[i + (2 if n > 2 else 0)] < 25:
                    dark_n += 1
            dark = dark_n / vis if vis else 0.0       # black fraction OF THE VISIBLE pixels
            cov = (vis / seen) if (msk is not None and seen) else None
            valid = dark <= RASTER_MAX_DARK and (cov is None or RASTER_MIN_COVER <= cov <= RASTER_MAX_COVER)
            out.append({"xref": xref, "w": pix.width, "h": pix.height, "dark_fraction": round(dark, 3), "mask_coverage": None if cov is None else round(cov, 3), "valid": bool(valid)})
        doc.close()
    except Exception as e:      # noqa: BLE001
        out.append({"valid": False, "error": f"{type(e).__name__}: {e}"})
    return out


def dq01(ev: Evidence) -> dict:
    if ev.reopen is None or not ev.views:
        return _res("DQ01", "unmeasured", "no reopen read-back of the native drawing (reopen_check.json has no view list)")
    if not any("outline_m" in v for v in ev.views):
        return _res("DQ01", "unmeasured", "the reopen read-back carries no view outlines/display modes (drawing built by a pre-DQ worker)")
    iso = [v for v in ev.views if v.get("role") == "iso"]
    defects: list = []
    evd: dict = {"iso_views": len(iso)}
    if not iso:
        return _res("DQ01", "fail", "no native isometric view on the reopened drawing",
                    [_defect("ISO_MISSING", "The drawing has no native isometric view.", repair="place a *Isometric view in the reserved top-right zone")], evd)
    if len(iso) > 1:
        defects.append(_defect("ISO_DUPLICATE", f"{len(iso)} isometric views found; exactly one is required."))
    v = iso[0]
    evd["view"] = v.get("name")
    mode, edges = v.get("display_mode"), v.get("edges_in_shaded")
    evd.update(display_mode=mode, edges_in_shaded=edges)
    if mode is None or edges is None:
        defects.append(_defect("ISO_STYLE_UNREAD", "Display style could not be read back after reopen.", ref=str(v.get("name"))))
    elif mode != SW_DISP_SHADED or not edges:
        defects.append(_defect("ISO_STYLE_WRONG", f"Isometric display is mode {mode} edges={edges}; Shaded With Edges required.", ref=str(v.get("name")),
                               repair="SetDisplayMode3(False, swSHADED, False, True) then read back"))
    ori = v.get("orientation")
    evd["orientation"] = ori
    if not ori:
        defects.append(_defect("ISO_ORIENTATION_UNREAD", "The saved view's orientation name could not be read back, so Isometric is unconfirmed (IView.GetOrientationName; language-dependent).", severity="P1", ref=str(v.get("name"))))
    elif "isometric" not in str(ori).lower():
        defects.append(_defect("ISO_ORIENTATION_WRONG", f"Orientation read back as '{ori}', not Isometric.", ref=str(v.get("name"))))
    box = v.get("outline_m")
    if box and ev.usable:
        b = [x * 1000.0 for x in box]
        evd["outline_mm"] = [round(x, 2) for x in b]
        ux0, uy0, ux1, uy1 = ev.usable
        cx, cy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
        if int(v.get("sheet", 1) or 1) != 1:
            defects.append(_defect("ISO_WRONG_SHEET", "The isometric is not on sheet 1."))
        if cx < ux0 + ISO_QUADRANT * (ux1 - ux0) or cy < uy0 + ISO_QUADRANT * (uy1 - uy0):
            defects.append(_defect("ISO_NOT_TOP_RIGHT", f"Isometric centre ({cx:.0f}, {cy:.0f}) mm is not in the top-right quadrant of the usable area.", where=b,
                                   repair="move the view into the reserved top-right zone"))
        elif (ux1 - b[2]) > 0.35 * (ux1 - ux0) or (uy1 - b[3]) > 0.35 * (uy1 - uy0):
            defects.append(_defect("ISO_NOT_IN_CORNER", "The isometric is in the top-right quadrant but far from the corner.", severity="P1", where=b))
        if not _inside(b, ev.usable, 0.5):
            defects.append(_defect("ISO_OUT_OF_BOUNDS", "The isometric outline leaves the usable sheet area.", where=b))
        if ev.title and _ov(b, ev.title):
            defects.append(_defect("ISO_ON_TITLE_BLOCK", "The isometric overlaps the title block.", where=b))
        for role, ob in ev.view_boxes_mm().items():
            if role != "iso" and _ov(b, ob):
                defects.append(_defect("ISO_OVERLAPS_VIEW", f"The isometric overlaps the {role} view.", where=b))
    else:
        defects.append(_defect("ISO_OUTLINE_UNREAD", "The isometric's outline could not be read after reopen."))
    if ev.pdf and box:
        frac = _pdf_fill_fraction(ev.pdf, [x * 1000.0 for x in box])
        evd["pdf_fill_fraction"] = None if frac is None else round(frac, 3)
        if frac is None:
            defects.append(_defect("ISO_PDF_UNREAD", "The exported PDF could not be inspected for the isometric.", severity="P1"))
        elif frac < MIN_FILL:
            defects.append(_defect("ISO_PDF_NOT_SHADED", f"Only {frac:.0%} of the isometric region is shaded in the exported PDF.", where=[x * 1000.0 for x in box]))
    elif not ev.pdf:
        defects.append(_defect("ISO_PDF_MISSING", "No exported PDF to verify the isometric against."))
    if ev.pdf and box:
        rh = raster_health(ev.pdf, [x * 1000.0 for x in box])
        evd["raster"] = rh
        if not rh:
            defects.append(_defect("ISO_RASTER_MISSING", "The exported PDF holds no shaded raster inside the isometric outline.", where=[x * 1000.0 for x in box]))
        for r_ in rh:
            if not r_.get("valid"):
                defects.append(_defect("ISO_RASTER_INVALID", f"The isometric's shaded image in the PDF is corrupt ({r_.get('dark_fraction')} black, mask coverage {r_.get('mask_coverage')}); re-export required.",
                                       where=[x * 1000.0 for x in box], repair="refresh the graphics, re-apply Shaded With Edges and export again"))
                break
    return _res("DQ01", "fail" if defects else "pass",
                "isometric verified: native, top-right, Shaded With Edges after reopen, shaded in the PDF" if not defects else f"{len(defects)} isometric defect(s)", defects, evd)


# ----------------------------------------------------------------------------------------------- DQ02
def _in_title(t: dict, ev: Evidence) -> bool:
    return bool(ev.title and _inside(t["bbox_mm"], ev.title, 3.0))


def _same_block(a: dict, b: dict) -> bool:
    """Consecutive lines of ONE multi-line note are spaced by SOLIDWORKS itself."""
    return abs(a["bbox_mm"][0] - b["bbox_mm"][0]) < 1.0 and abs(a["bbox_mm"][1] - b["bbox_mm"][3]) < 3.0


def _seg_through(s, box) -> bool:
    """The segment passes through the box interior with a real run inside it (a landing on one edge is legal)."""
    x0, y0, x1, y1 = s
    bx0, by0, bx1, by1 = box
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x0 - bx0), (dx, bx1 - x0), (-dy, y0 - by0), (dy, by1 - y0)):
        if abs(p) < 1e-12:
            if q < 0:
                return False
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return False
                t0 = max(t0, r)
            else:
                if r < t0:
                    return False
                t1 = min(t1, r)
    return t1 > t0 and (t1 - t0) * math.hypot(dx, dy) > 0.8


def _stroke_text_crossings(pdf: Optional[Path], texts: list[dict]) -> list[dict]:
    if not pdf:
        return []
    try:
        import fitz
    except ImportError:
        return []
    out = []
    mm = 25.4 / 72.0
    doc = fitz.open(str(pdf))
    for pno, page in enumerate(doc, 1):
        H = page.rect.height
        segs = []
        for dr in page.get_drawings():
            if dr.get("fill") and not dr.get("color"):
                continue
            for it in dr.get("items", []):
                if it[0] == "l":
                    p, q = it[1], it[2]
                    if math.hypot(q.x - p.x, q.y - p.y) * mm >= 4.0:
                        segs.append((p.x * mm, (H - p.y) * mm, q.x * mm, (H - q.y) * mm))
        for t in texts:
            if t["sheet"] != pno:
                continue
            b = t["bbox_mm"]
            w, h = b[2] - b[0], b[3] - b[1]
            core = [b[0] + 0.15 * w, b[1] + 0.3 * h, b[2] - 0.15 * w, b[3] - 0.3 * h]
            if any(_seg_through(s, core) for s in segs):
                out.append({"text": t["text"], "bbox_mm": b, "sheet": pno})
    doc.close()
    return out


def dq02(ev: Evidence) -> dict:
    if not ev.texts:
        return _res("DQ02", "unmeasured", "no text boxes could be measured from drawing.pdf")
    defects = []
    ts = [t for t in ev.texts if not _in_title(t, ev)]
    for i, a in enumerate(ts):
        for b in ts[i + 1:]:
            if a["sheet"] != b["sheet"]:
                continue
            if _ov(a["bbox_mm"], b["bbox_mm"], -0.05):
                ix = max(0.0, min(a["bbox_mm"][2], b["bbox_mm"][2]) - max(a["bbox_mm"][0], b["bbox_mm"][0]))
                iy = max(0.0, min(a["bbox_mm"][3], b["bbox_mm"][3]) - max(a["bbox_mm"][1], b["bbox_mm"][1]))
                frac = (ix * iy) / max(1e-9, min(_area(a["bbox_mm"]), _area(b["bbox_mm"])))
                if frac >= OVERLAP_P0_FRACTION:        # glyphs really sit on each other
                    defects.append(_defect("TEXT_OVERLAP", f"'{a['text'][:24]}' overlaps '{b['text'][:24]}' ({frac:.0%} of the smaller box)", where=_union(a["bbox_mm"], b["bbox_mm"]), sheet=a["sheet"], repair="move the annotation to a free lane"))
                else:                                   # line boxes of one callout touching: legible, reported as a warning
                    defects.append(_defect("TEXT_TOUCHING", f"'{a['text'][:24]}' touches '{b['text'][:24]}' ({frac:.0%})", severity="P1", where=_union(a["bbox_mm"], b["bbox_mm"]), sheet=a["sheet"]))
            elif _ov(a["bbox_mm"], b["bbox_mm"], CLEAR_MM) and not _same_block(a, b) and not _same_block(b, a):
                defects.append(_defect("TEXT_TOO_CLOSE", f"'{a['text'][:24]}' is closer than {CLEAR_MM} mm to '{b['text'][:24]}'", severity="P1", where=_union(a["bbox_mm"], b["bbox_mm"]), sheet=a["sheet"]))
    vb = {r: b for r, b in ev.view_boxes_mm().items() if r in ("front", "top", "right")}
    for t in ts:
        for r, b in vb.items():
            if _inside(t["bbox_mm"], b, -1.0) and not t["text"].upper().startswith(("SCALE", "SECTION", "DETAIL", "VIEW")):
                defects.append(_defect("TEXT_ON_VIEW", f"'{t['text'][:24]}' is placed inside the {r} view outline.", severity="P1", where=t["bbox_mm"], sheet=t["sheet"]))
                break
    for c in _stroke_text_crossings(ev.pdf, ts):
        defects.append(_defect("LINE_THROUGH_TEXT", f"A line crosses the text '{c['text'][:24]}'.", where=c["bbox_mm"], sheet=c["sheet"], repair="re-lane the dimension"))
    p0 = [d for d in defects if d["severity"] == "P0"]
    return _res("DQ02", "fail" if p0 else "pass", f"{len(p0)} blocking collision(s), {len(defects) - len(p0)} warning(s) on {len(ts)} text boxes" if defects else f"{len(ts)} text boxes, no collisions", defects, {"text_boxes": len(ts), "p0": len(p0)})


# ----------------------------------------------------------------------------------------------- DQ03
def dq03(ev: Evidence) -> dict:
    if ev.reopen is None and not ev.texts:
        return _res("DQ03", "unmeasured", "neither reopened view outlines nor PDF text could be measured")
    sheet = ev.sheet or ([0, 0, ev.page_sizes[0][0], ev.page_sizes[0][1]] if ev.page_sizes else None)
    if sheet is None:
        return _res("DQ03", "unmeasured", "no sheet geometry recorded")
    usable = ev.usable or sheet
    defects = []
    for t in ev.texts or []:
        b = t["bbox_mm"]
        if _in_title(t, ev):
            continue
        if not _inside(b, sheet, 0.0):
            defects.append(_defect("TEXT_OFF_SHEET", f"'{t['text'][:24]}' runs off the sheet.", where=b, sheet=t["sheet"]))
        elif not _inside(b, usable, 0.3):
            defects.append(_defect("TEXT_OUTSIDE_BORDER", f"'{t['text'][:24]}' crosses the drawing border.", where=b, sheet=t["sheet"]))
        elif ev.title and _ov(b, ev.title) and not _inside(b, ev.title, BAND_MM):
            defects.append(_defect("TEXT_ON_TITLE_BLOCK", f"'{t['text'][:24]}' collides with the title block.", where=b, sheet=t["sheet"]))
    for role, b in ev.view_boxes_mm().items():
        if not _inside(b, usable, 0.5):
            defects.append(_defect("VIEW_OUT_OF_BOUNDS", f"The {role} view extends outside the usable area.", where=b))
        if ev.title and _ov(b, ev.title):
            defects.append(_defect("VIEW_ON_TITLE_BLOCK", f"The {role} view overlaps the title block.", where=b))
    measured = bool(ev.texts) or bool(ev.view_boxes_mm())
    return _res("DQ03", "fail" if defects else ("pass" if measured else "unmeasured"),
                f"{len(defects)} clipping / title-block defect(s)" if defects else "nothing clipped, title block clear", defects)


# ----------------------------------------------------------------------------------------------- DQ04
def dq04(ev: Evidence) -> dict:
    items = ev.cov.get("items") or []
    if not items:
        return _res("DQ04", "unmeasured", "no dimension_coverage.json items")
    app = [i for i in items if i.get("status") != "not_applicable"]
    defects = []
    by_feat: dict = {}
    intent = [i for i in app if str(i.get("characteristic", "")).startswith("INTENT:")]
    app = [i for i in app if i not in intent]      # tolerances / finish / thread spec / datums are NEVER invented: they stay review items, not generation defects
    for i in app:
        by_feat.setdefault(i.get("feature_id") or "?", []).append(i)
        if i.get("status") != "covered":
            c = str(i.get("characteristic"))
            kind = "HOLE_DEPTH_MISSING" if c.endswith(":depth") else "LOCATION_MISSING" if "location" in c else "DIM_MISSING"
            defects.append(_defect(kind, f"{c}: {i.get('reason') or i.get('status')}", ref=c,
                                   repair="add a native dimension in a view where the feature is visible; use a hidden-line or section view for depths"))
    for h in ev.inv.get("holes") or []:
        hid = h.get("id")
        chars = {str(i.get("characteristic")).split(":", 1)[-1] for i in by_feat.get(hid, [])}
        if chars & {"callout", "section"}:       # a pattern member is covered by its representative's callout / section
            continue
        if any(c.startswith("pitch_circle") for c in chars):      # a bolt-circle hole is located by the pitch circle (diameter, or radius from the pattern centre) + angles
            if "diameter" not in chars:
                defects.append(_defect("HOLE_DIAMETER_UNPLANNED", f"{hid}: no diameter characteristic planned", ref=str(hid)))
            continue
        if "diameter" not in chars:
            defects.append(_defect("HOLE_DIAMETER_UNPLANNED", f"{hid}: no diameter characteristic planned", ref=str(hid)))
        if not any(c.startswith("location") for c in chars):
            defects.append(_defect("HOLE_LOCATION_UNPLANNED", f"{hid}: no X/Y location characteristic planned", ref=str(hid)))
    for dd in ev.cov.get("duplicates") or []:
        defects.append(_defect("DIM_DUPLICATE", f"duplicate dimension {dd}", severity="P1"))
    cov = sum(1 for i in app if i.get("status") == "covered")
    return _res("DQ04", "fail" if defects else "pass", f"{cov} of {len(app)} applicable characteristics covered" + (f"; {len(defects)} defect(s)" if defects else ""), defects,
                {"covered": cov, "applicable": len(app), "review_items_not_invented": [i.get("characteristic") for i in intent]})


# ----------------------------------------------------------------------------------------------- DQ05
def dq05(ev: Evidence) -> dict:
    ann = _j(ev.stage / "annotation_inventory.json")
    if ann is None:
        return _res("DQ05", "unmeasured", "no native annotation inventory (annotation_inventory.json) recorded for attachment/leader checks")
    defects = []
    for a in ann.get("dimensions", []):
        if a.get("dangling") is True or a.get("attached_entities") == 0:
            defects.append(_defect("DIM_DANGLING", f"dimension {a.get('id')} is not attached to geometry", ref=str(a.get("id"))))
    for n in ann.get("notes", []):
        if n.get("machining") and not n.get("leader_count"):
            defects.append(_defect("NOTE_NO_LEADER", f"machining note '{str(n.get('text'))[:30]}' has no leader to a feature", ref=str(n.get("id")),
                                   repair="InsertNote with the feature edge selected, then verify GetLeaderCount > 0"))
    return _res("DQ05", "fail" if defects else "pass", f"{len(defects)} attachment/leader defect(s)" if defects else "all dimensions attached, all machining notes leadered", defects,
                {"dimensions": len(ann.get("dimensions", [])), "notes": len(ann.get("notes", []))})


# ----------------------------------------------------------------------------------------------- DQ06
def _vector_dia_symbols(pdf: Optional[Path], texts: list[dict]) -> int:
    """Small many-segment vector glyphs (ring + slash, <= 5 mm) immediately left of a numeric text box: the diameter symbol as SOLIDWORKS exports it."""
    if not pdf:
        return 0
    try:
        import fitz
    except ImportError:
        return 0
    mm = 25.4 / 72.0
    n = 0
    doc = fitz.open(str(pdf))
    for pno, page in enumerate(doc, 1):
        H = page.rect.height
        glyphs = []
        for dr in page.get_drawings():
            r = dr["rect"]
            if r.width * mm <= 5.0 and r.height * mm <= 5.0 and sum(1 for it in dr.get("items", []) if it[0] in ("l", "c")) >= 12:
                glyphs.append([r.x0 * mm, (H - r.y1) * mm, r.x1 * mm, (H - r.y0) * mm])
        for t in texts:
            if t["sheet"] != pno or not re.match(r"^[0-9.]", t["text"]):
                continue
            b = t["bbox_mm"]
            if any(0 <= b[0] - g[2] <= 3.0 and g[1] < b[3] and g[3] > b[1] for g in glyphs):
                n += 1
    doc.close()
    return n


def dq06(ev: Evidence) -> dict:
    if not ev.texts:
        return _res("DQ06", "unmeasured", "no PDF text")
    defects = []
    for t in ev.texts:
        m = MARKUP.search(t["text"])
        if m:
            defects.append(_defect("SYMBOL_UNRESOLVED", f"literal markup '{m.group(0)}' in '{t['text'][:40]}'", where=t["bbox_mm"], sheet=t["sheet"], repair="render the symbol through the dimension text, not a string"))
    n_dia = sum(1 for i in ev.cov.get("items") or [] if str(i.get("characteristic", "")).endswith(":diameter") and i.get("status") == "covered")
    n_sym = sum(1 for t in ev.texts if any(s in t["text"] for s in DIA_SYMBOLS)) + _vector_dia_symbols(ev.pdf, ev.texts)
    if n_dia and n_sym == 0:
        defects.append(_defect("DIAMETER_SYMBOLS_ABSENT", f"{n_dia} diameter dimension(s) are covered but no diameter symbol (text or vector glyph) is present in the PDF."))
    return _res("DQ06", "fail" if defects else "pass", f"{len(defects)} symbol defect(s)" if defects else f"no literal markup in {len(ev.texts)} text lines; {n_sym} diameter symbol(s) drawn",
                defects, {"diameter_dims": n_dia, "diameter_symbols": n_sym})


# ----------------------------------------------------------------------------------------------- DQ07
_THIRD = {"top": ("y", +1), "right": ("x", +1)}


def _norm(s: str) -> str:
    return re.sub(r"[\s ]+", "", s or "").upper()


def dq07(ev: Evidence) -> dict:
    boxes = ev.view_boxes_mm()
    basis = "reopened native outlines"
    if not boxes:                      # a pre-DQ worker: fall back to the planned rectangles, clearly labelled
        boxes = {k: [x * 1000.0 for x in v] for k, v in (ev.plan.get("rects_m") or {}).items()}
        basis = "plan (not reopened)"
    f = boxes.get("front")
    if f is None or ev.projection not in ("first", "third"):
        return _res("DQ07", "unmeasured", "front view or projection method missing")
    first = ev.projection == "first"
    defects = []
    for role in ("top", "right"):
        b = boxes.get(role)
        if not b:
            continue
        axis, sign = _THIRD[role]
        sign = -sign if first else sign
        i, j = (1, 0) if axis == "y" else (0, 1)
        if ((b[i] + b[i + 2]) / 2 - (f[i] + f[i + 2]) / 2) * sign <= 0:
            defects.append(_defect("PROJECTION_SIDE_WRONG", f"The {role} view is on the wrong side of the front view for {ev.projection}-angle projection.", where=b))
        off = abs((b[j] + b[j + 2]) / 2 - (f[j] + f[j + 2]) / 2)
        if off > 1.5 and basis != "plan (not reopened)":
            defects.append(_defect("PROJECTION_MISALIGNED", f"The {role} view is not aligned with the front view ({off:.1f} mm off).", where=b))
    fid = _j(ev.stage / "fidelity.json") or {}
    req = [n for n in (fid.get("notes") or []) if isinstance(n, dict) and n.get("required") and n.get("source_text")]
    blob = _norm(" ".join(t["text"] for t in (ev.texts or [])))
    for n in req:
        if _norm(n["source_text"]) not in blob:
            defects.append(_defect("NOTE_NOT_VERBATIM", f"required note '{n['source_text'][:40]}' is not on the exported drawing verbatim", ref=str(n.get("id"))))
    return _res("DQ07", "fail" if defects else "pass", f"{len(defects)} projection/note defect(s) ({basis})" if defects else f"projection correct and aligned ({basis}); {len(req)} exact note(s) verbatim",
                defects, {"basis": basis, "exact_notes_checked": len(req)})


# ----------------------------------------------------------------------------------------------- DQ08
def dq08(ev: Evidence) -> dict:
    boxes = dict(ev.view_boxes_mm())
    basis = "reopened native outlines"
    if not boxes:
        boxes = {k: [x * 1000.0 for x in v] for k, v in (ev.plan.get("rects_m") or {}).items()}
        basis = "plan (not reopened)"
    if not boxes or not ev.usable:
        return _res("DQ08", "unmeasured", "no view outlines or usable area")
    ux0, uy0, ux1, uy1 = ev.usable
    free = _area(ev.usable) - (_area([max(ux0, ev.title[0]), max(uy0, ev.title[1]), min(ux1, ev.title[2]), min(uy1, ev.title[3])]) if ev.title else 0.0)
    used = sum(_area(b) for b in boxes.values())
    union = [min(b[0] for b in boxes.values()), min(b[1] for b in boxes.values()), max(b[2] for b in boxes.values()), max(b[3] for b in boxes.values())]
    frac = used / free if free > 0 else 0.0
    spread_x, spread_y = (union[2] - union[0]) / (ux1 - ux0), (union[3] - union[1]) / (uy1 - uy0)
    defects = []
    if frac < MIN_COVERAGE_AREA:
        defects.append(_defect("SHEET_UNDERUSED", f"views occupy {frac:.1%} of the free sheet area (< {MIN_COVERAGE_AREA:.0%}); a larger standard scale or better placement is needed", severity="P1"))
    if spread_x < 0.55 or spread_y < 0.45:
        defects.append(_defect("VIEWS_CLUSTERED", f"the view group spans only {spread_x:.0%} x {spread_y:.0%} of the usable sheet; views are clustered", severity="P1", where=union))
    ortho = [b for r, b in boxes.items() if r in ("front", "top", "right")]
    if ortho:
        mx = sum((b[0] + b[2]) / 2 for b in ortho) / len(ortho)
        my = sum((b[1] + b[3]) / 2 for b in ortho) / len(ortho)
        if mx < ux0 + 0.25 * (ux1 - ux0) and my < uy0 + 0.25 * (uy1 - uy0):
            defects.append(_defect("ORTHO_IN_CORNER", "the orthographic views sit in the lower-left corner of the sheet", severity="P1", where=union))
    return _res("DQ08", "fail" if defects else "pass", f"utilisation {frac:.1%}, spread {spread_x:.0%}x{spread_y:.0%} ({basis})" + (f"; {len(defects)} defect(s)" if defects else ""), defects,
                {"utilisation": round(frac, 4), "spread": [round(spread_x, 3), round(spread_y, 3)], "basis": basis})


# ----------------------------------------------------------------------------------------------- driver
GATE_FUNCS = {"DQ01": dq01, "DQ02": dq02, "DQ03": dq03, "DQ04": dq04, "DQ05": dq05, "DQ06": dq06, "DQ07": dq07, "DQ08": dq08}


def evaluate(stage_dir: Path) -> dict:
    """All eight hard gates on one stage directory. ``production_ready`` is the AND of the gates: no score can offset a failure."""
    ev = Evidence(Path(stage_dir))
    gates = []
    for k, fn in GATE_FUNCS.items():
        try:
            gates.append(fn(ev))
        except Exception as e:      # noqa: BLE001 - a crashing gate is a failed gate, never a pass
            gates.append(_res(k, "unmeasured", f"gate crashed: {type(e).__name__}: {e}"))
    failed = [g["gate"] for g in gates if not g["passed"]]
    return {"schema": SCHEMA, "part": ev.man.get("part_id") or Path(stage_dir).parent.name, "production_ready": not failed, "failed_gates": failed,
            "status": "PRODUCTION_READY" if not failed else "BLOCKED", "gates": gates,
            "note": "Mandatory gates only; no aggregate score. A failed or unmeasured gate blocks production export. This is a layout/annotation quality check, not manufacturing approval or ISO compliance."}


def render_overlay(stage_dir: Path, rep: dict, dpi: int = 110) -> Optional[Path]:
    """drawing_quality_overlay.png: the exported sheet with every defect that has a location boxed (P0 red, P1 amber) and its code printed. None when nothing can be drawn."""
    d = Path(stage_dir)
    pdf = d / "drawing.pdf"
    boxes = [(g["gate"], x) for g in rep.get("gates", []) for x in g.get("defects", []) if x.get("bbox_mm")]
    if not pdf.is_file():
        return None
    try:
        import fitz
        doc = fitz.open(str(pdf))
        page = doc[0]
        H = page.rect.height
        mm = 25.4 / 72.0
        for gate, x in boxes:
            if int(x.get("sheet", 1)) != 1:
                continue
            b = x["bbox_mm"]
            r = fitz.Rect(b[0] / mm, H - b[3] / mm, b[2] / mm, H - b[1] / mm) + (-3, -3, 3, 3)
            col = (0.85, 0.1, 0.1) if x.get("severity") == "P0" else (0.89, 0.7, 0.29)
            page.draw_rect(r, color=col, width=1.6)
            page.insert_text((r.x0, max(r.y0 - 2, 8)), f"{gate} {x['code']}", fontsize=7, color=col)
        out = d / "drawing_quality_overlay.png"
        page.get_pixmap(dpi=dpi).save(str(out))
        doc.close()
        return out
    except Exception:      # noqa: BLE001 - the overlay is a convenience; the JSON report is the evidence
        return None


def write_quality(stage_dir: Path) -> dict:
    rep = evaluate(stage_dir)
    d = Path(stage_dir)
    if render_overlay(d, rep):
        rep["overlay"] = "drawing_quality_overlay.png"
    tmp = d / "drawing_quality.json.tmp"
    tmp.write_text(json.dumps(rep, indent=2, default=str), encoding="utf-8")
    tmp.replace(d / "drawing_quality.json")
    return rep


def main(argv: Optional[list[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Evaluate the DQ01-DQ08 hard gates on finished drawings (no SolidWorks, no API cost).")
    ap.add_argument("stage_dirs", nargs="+", type=Path)
    a = ap.parse_args(argv)
    rc = 0
    for d in a.stage_dirs:
        r = write_quality(d)
        row = " ".join(f"{g['gate']}:{'P' if g['passed'] else ('U' if g['status'] == 'unmeasured' else 'F')}" for g in r["gates"])
        print(f"{d.parent.name:20s} {r['status']:17s} {row}")
        rc |= 0 if r["production_ready"] else 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
