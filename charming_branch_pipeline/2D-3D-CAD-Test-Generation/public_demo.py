#!/usr/bin/env python3
"""Public demo parts (no MTI data): NIST public-domain SolidWorks models -> a generated 2D drawing
+ the 3D answer key, laid out like an MTI audit part so mti_batch.py / mti_score.py work on them.

NIST's own test-case drawings are 3D annotated views whose notes defer most dimensions to the
CAD model, so the pipeline can't read sizes from them. Instead each NIST model gets a standard
third-angle drawing (front, top, right) with its own model dimensions and hole callouts
inserted by SolidWorks. Cleaner than a shop scan; say so when demoing.

    python public_demo.py prep --root <public-demo-data/nist> CTC01 CTC04 MTC_BOX ...
    python mti_batch.py --out <root>/parts CTC01 ...        (paid, budget-guarded)
    python mti_score.py --out <root>/parts CTC01 ...

Layout: <root>/parts/<CASE>/source/<CASE>.SLDPRT (a copy), <CASE>.pdf (generated drawing),
ground_truth.step / .json (mti_groundtruth.summarize). Never write into the MTI output tree.
WINDOWS + SOLIDWORKS ONLY. NIST: "can be used without any restrictions"; acknowledge NIST, no logo.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

MBD = "NIST-FTC-CTC-PMI-CAD-models/SolidWorks MBD 2018"
MTC = "NIST-MTC-Assembly/SolidWorks"
CASES = {
    "CTC01": f"{MBD}/nist_ctc_01_asme1_rd_sw1802.SLDPRT",
    "CTC02": f"{MBD}/nist_ctc_02_asme1_rc_sw1802.SLDPRT",
    "CTC04": f"{MBD}/nist_ctc_04_asme1_rd_sw1802.SLDPRT",
    "CTC05": f"{MBD}/nist_ctc_05_asme1_rd_sw1802.SLDPRT",
    "FTC06": f"{MBD}/nist_ftc_06_asme1_rd_sw1802.SLDPRT",
    "FTC08": f"{MBD}/nist_ftc_08_asme1_rc_sw1802.SLDPRT",
    "FTC09": f"{MBD}/nist_ftc_09_asme1_rd_sw1802.SLDPRT",
    "MTC_BOX": f"{MTC}/nist_mtc_crada_box_rev-D.SLDPRT",
    "MTC_COVER": f"{MTC}/nist_mtc_crada_cover_rev-B.SLDPRT",
    "MTC_PLATE": f"{MTC}/nist_mtc_crada_plate_rev-A.SLDPRT",
}
DRAWING_TEMPLATE = r"C:\ProgramData\SolidWorks\SOLIDWORKS 2025\templates\Drawing.DRWDOT"
PAPER, SHEET_W, SHEET_H = 5, 1.1176, 0.8636             # swDwgPaperEsize, 44 x 34 in (m): room for
                                                         # spread-out views, the chart and an isometric
# swInsertAnnotation_e (swconst.tlb): dimensions marked + not marked for drawing, hole callouts,
# instance counts ("4X"), Hole Wizard location dimensions
ANNOTATIONS = 32768 | 524288 | 1048576 | 16 | 131072
SCALES = [(4, 1), (2, 1), (1, 1), (1, 2), (1, 3), (1, 4), (1, 5), (1, 8), (1, 10), (1, 16)]
# Spread-out layout (2026-11-16): crowded views put dimensions and leaders on top of each other
# (MTC_COVER: "crossing leaders", "an R3.2 leader ending inside the body"). Views are laid out with
# VIEW_GAP between them on an E sheet, the dimensions are auto-arranged, and a shaded isometric
# shows pockets and steps in 3D.
# API names and enums read from sldworks.tlb / swconst.tlb: IView.Position, SetDisplayMode4,
# IDrawingDoc.CreateDrawViewFromModelView3, IModelDocExtension.AlignDimensions.
VIEW_GAP = 0.08            # m between views on the sheet: room for their dimensions
VIEW_MARGIN = 0.08         # m from the sheet edge to the front view
VIEWS_W, VIEWS_H = 0.63 * 1.1176, 0.8636   # the left part of the sheet; the chart is on the right
CHART_X = 0.645                            # chart note's left edge, share of the sheet width
ALIGN_AUTO_ARRANGE = 0                                    # swAlignDimensionType_AutoArrange
SHADED_EDGES = 7                                          # swDisplayMode_e.swSHADED_EDGES
DISPLAY_DIMENSION = 4                                     # swAnnotationType_e.swDisplayDimension
ISO_SCALE = 0.5                                           # isometric at half the sheet scale


def pick_scale(ext_m: tuple[float, float, float]) -> tuple[int, int]:
    """Largest standard scale at which front + right side by side and front + top stacked fit
    within ~70% of a D sheet (room for dimensions)."""
    x, y, z = ext_m
    fit = min((VIEWS_W - 2 * VIEW_MARGIN - VIEW_GAP) / (x + z), (VIEWS_H - 2 * VIEW_MARGIN - VIEW_GAP) / (y + z))
    return next(((n, d) for n, d in SCALES if n / d <= fit), SCALES[-1])


def _views(dd) -> list:
    """The drawing views (not the sheet), with their outlines (m on the sheet)."""
    from pipeline.solidworks_builder import typed
    out = []
    v = typed(dd.GetFirstView(), "IView")
    first = True
    while v is not None:
        if not first:
            out.append((v, list(v.GetOutline())))
        first = False
        n = v.GetNextView()
        v = typed(n, "IView") if n is not None else None
    return out


def layout_views(dd) -> None:
    """Front view lower left, top view above it and right view beside it (third angle), with
    VIEW_GAP between them for dimensions and leaders. Views are placed explicitly: nudging a child
    view moved its parent off the sheet (2026-11-16). The front view is the one aligned with both
    others; SolidWorks keeps the children aligned, so it is placed first."""
    views = _views(dd)
    if len(views) != 3:
        return
    c = {id(v): ((o[0] + o[2]) / 2, (o[1] + o[3]) / 2, o[2] - o[0], o[3] - o[1]) for v, o in views}
    tol = 1e-4

    def lined(a, b, k):
        return abs(c[id(a)][k] - c[id(b)][k]) < tol

    front = next((v for v, _ in views if sum(lined(v, w, 0) or lined(v, w, 1) for w, _ in views if w is not v) == 2), None)
    if front is None:
        return
    top = next(v for v, _ in views if v is not front and lined(v, front, 0))
    right = next(v for v, _ in views if v is not front and lined(v, front, 1))
    _, _, wf, hf = c[id(front)]
    _, _, _, ht = c[id(top)]
    _, _, wr, _ = c[id(right)]
    from pipeline.solidworks_builder import com_doubles
    # Position is the outline's centre; it must be a VT_R8 array (a Python tuple was read as
    # (0, x): probe 2026-11-16). Moving the front view carries the aligned views with it.
    xf, yf = VIEW_MARGIN + wf / 2, VIEW_MARGIN + hf / 2
    front.Position = com_doubles(xf, yf)
    top.Position = com_doubles(xf, yf + hf / 2 + VIEW_GAP + ht / 2)
    right.Position = com_doubles(xf + wf / 2 + VIEW_GAP + wr / 2, yf)


def arrange_dimensions(drw, annotations) -> None:
    """AutoArrange the inserted dimensions (they come in stacked on top of each other)."""
    from pipeline.solidworks_builder import typed
    from win32com.client.dynamic import Dispatch
    dims = [typed(a, "IAnnotation") for a in (annotations or ())]
    dims = [a for a in dims if a.GetType() == DISPLAY_DIMENSION]
    if not dims:
        return
    mdl = Dispatch(drw._oleobj_)
    mdl.ClearSelection2(True)
    for a in dims:
        a.Select2(True, 0)
    typed(mdl.Extension, "IModelDocExtension").AlignDimensions(ALIGN_AUTO_ARRANGE, 0.0)
    mdl.ClearSelection2(True)


def add_isometric(dd, part: Path, sheet_scale: float) -> str:
    """A shaded isometric, lower right, at ISO_SCALE of the sheet scale: no dimensions, it shows
    the pockets, lands and steps the orthographic views only outline."""
    from pipeline.solidworks_builder import typed
    v = dd.CreateDrawViewFromModelView3(str(part.resolve()), "*Isometric", 0.84 * SHEET_W, 0.20 * SHEET_H, 0)
    if v is None:
        return ""
    iv = typed(v, "IView")
    iv.UseSheetScale = False
    iv.ScaleDecimal = sheet_scale * ISO_SCALE
    iv.SetDisplayMode4(False, SHADED_EDGES, False, True, False)
    return iv.Name


def generate_drawing(app, part: Path, out_pdf: Path, step: Path = None) -> dict:
    """Open the part, make a D-size third-angle drawing with its model dimensions, save PDF.
    With ``step`` (the exported model), a feature location chart (public_chart) is added: the
    model dimensions give sizes but often no positions (MTC_PLATE, MTC_COVER, 2026-11-10/11)."""
    from pipeline.solidworks_builder import _g, typed
    from mti_groundtruth import union_box
    res = typed(app, "ISldWorks").OpenDoc6(str(part.resolve()), 1, 1, "", 0, 0)   # part, silent
    doc = res[0] if isinstance(res, tuple) else res
    if doc is None:
        raise RuntimeError(f"could not open {part}: {res}")
    from win32com.client.dynamic import Dispatch
    pdoc = Dispatch(doc._oleobj_)
    bb = union_box([list(b.GetBodyBox()) for b in pdoc.GetBodies2(0, False)])
    ext = tuple(bb[i + 3] - bb[i] for i in range(3))
    num, den = pick_scale(ext)
    # the part's own units (swUnitsLinear 47: swMM 0 / swINCHES 3); NIST's CTC/FTC are metric
    metric = typed(pdoc.Extension, "IModelDocExtension").GetUserPreferenceInteger(47, 0) in (0, 1, 2)
    drw = app.NewDocument(DRAWING_TEMPLATE, PAPER, SHEET_W, SHEET_H)
    if drw is None:
        raise RuntimeError("NewDocument returned no drawing (template?)")
    ext_d = typed(Dispatch(drw._oleobj_).Extension, "IModelDocExtension")
    ext_d.SetUserPreferenceInteger(263, 0, 5 if metric else 3)        # swUnitSystem: MMGS 5 / IPS 3
    ext_d.SetUserPreferenceInteger(49, 0, 1 if metric else 3)         # swUnitsLinearDecimalPlaces
    dd = typed(drw, "IDrawingDoc")
    typed(dd.GetCurrentSheet(), "ISheet").SetScale(num, den, True, True)
    if not dd.Create3rdAngleViews2(str(part.resolve())):
        raise RuntimeError("Create3rdAngleViews2 failed")
    layout_views(dd)                     # before the dimensions, so they are placed in the room
    # InsertModelAnnotations4 with InsertAllAnnotations: the only variant that brought dimensions
    # in on these models (InsertModelAnnotations3: 0 on CTC01). Duplicate + hidden-feature
    # dimensions allowed: without them CTC01 got 8 of its 141 model dimensions, with them 87.
    annotations = dd.InsertModelAnnotations4(0, ANNOTATIONS, True, True, True, False, True, False)
    # The model's own MBD notes (material, ASME notes, serial marking) come in too and land on
    # the views (MTC parts): drop inserted notes (swNote = 6); dimensions and hole callouts stay.
    notes = [typed(a, "IAnnotation") for a in (annotations or ())]
    notes = [a for a in notes if a.GetType() == 6]
    if notes:
        mdl = Dispatch(drw._oleobj_)
        mdl.ClearSelection2(True)
        for a in notes:
            a.Select2(True, 0)
        mdl.EditDelete()
    n_ann = (len(annotations) if annotations else 0) - len(notes)
    arrange_dimensions(drw, annotations)
    iso = add_isometric(dd, part, num / den)
    # The default template has no title block: a note says what a title block would
    note = Dispatch(drw._oleobj_).InsertNote(
        f"PART: {part.stem}   SCALE {num}:{den}   THIRD ANGLE PROJECTION\n"
        f"ALL DIMENSIONS IN {'MILLIMETERS' if metric else 'INCHES'}\n"
        "SOURCE: NIST MBE PMI TEST MODEL (PUBLIC DOMAIN). DRAWING GENERATED FROM THE MODEL.")
    if note is not None:
        typed(typed(note, "INote").GetAnnotation(), "IAnnotation").SetPosition2(0.03 * SHEET_W, 0.06, 0)
    chart_rows = 0
    if step is not None:
        from public_chart import chart_for_step
        # The chart is written in the frame of the view that shows the most of the part (the
        # plan view), through that view's own model-to-view rotation: SolidWorks' model axes and
        # the STEP's need not match the sheet (on MTC_PLATE the "front" view is the edge view).
        views = []
        v = typed(dd.GetFirstView(), "IView")
        while v is not None:
            out = v.GetOutline()
            if v.Name != iso:                       # the isometric is never the chart's frame
                views.append((abs((out[2] - out[0]) * (out[3] - out[1])), v, out))
            n = v.GetNextView()
            v = typed(n, "IView") if n is not None else None
        _, cv, out = max(views[1:], key=lambda t: t[0])           # skip the sheet itself
        from public_chart import view_matrix
        m = view_matrix(list(cv.ModelToViewTransform.ArrayData), bb, num / den, out)
        text = chart_for_step(step, metric, matrix=m)
        chart_rows = len(text.splitlines()) - 4
        cn = Dispatch(drw._oleobj_).InsertNote(text)
        if cn is not None:   # the empty upper right of the sheet (the views sit left and below)
            typed(typed(cn, "INote").GetAnnotation(), "IAnnotation").SetPosition2(CHART_X * SHEET_W, 0.97 * SHEET_H, 0)
        lab = Dispatch(drw._oleobj_).InsertNote(
            "CHART VIEW: FEATURE LOCATION CHART X (RIGHT), Y (UP) AS SHOWN HERE, ORIGIN AT ITS LOWER-LEFT CORNER")
        if lab is not None:
            typed(typed(lab, "INote").GetAnnotation(), "IAnnotation").SetPosition2(out[0], out[1] - 0.035, 0)
    Dispatch(drw._oleobj_).ForceRebuild3(False)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    out_pdf.unlink(missing_ok=True)
    code = Dispatch(drw._oleobj_).SaveAs3(str(out_pdf.resolve()), 0, 1)
    if code != 0 or not out_pdf.exists():
        raise RuntimeError(f"PDF export failed (SaveAs3 {code})")
    app.CloseDoc(_g(drw, "GetTitle"))
    app.CloseDoc(_g(doc, "GetTitle"))
    return {"scale": f"{num}:{den}", "extent_in": [round(e / 0.0254, 3) for e in ext], "annotations": n_ann,
            "units": "mm" if metric else "inch", "chart_rows": chart_rows}


def prep(root: Path, cases: list[str]) -> int:
    from mti_groundtruth import summarize
    from pipeline.ir_pipeline import connect_sw
    app, _, _ = connect_sw()
    parts = root / "parts"
    bad = 0
    for case in cases:
        src = root / "extracted" / CASES[case]
        d = parts / case
        (d / "source").mkdir(parents=True, exist_ok=True)
        model = d / "source" / f"{case}.SLDPRT"
        shutil.copyfile(src, model)
        try:
            gt = summarize(app, model, d)                       # writes ground_truth.step
            (d / "ground_truth.json").write_text(json.dumps(gt, indent=2), encoding="utf-8")
            drw = generate_drawing(app, model, d / "source" / f"{case}.pdf", step=d / "ground_truth.step")
            (d / "public_source.json").write_text(json.dumps(
                {"case": case, "nist_file": CASES[case], "license": "NIST: use without restriction; acknowledge NIST",
                 "drawing": "generated: third-angle front/top/right + model dimensions (public_demo.py)", **drw},
                indent=2), encoding="utf-8")
            print(f"{case:10s} ok  scale {drw['scale']}  {drw['annotations']} annotations  {drw['chart_rows']} chart rows  "
                  f"size {drw['extent_in']} in  volume {gt.get('volume_mm3')}", flush=True)
        except Exception as e:  # noqa: BLE001  one part must not stop the rest
            bad += 1
            print(f"{case:10s} ERROR {type(e).__name__}: {e}", flush=True)
            try:   # an open copy locks the next run's file; best effort, never hides the error
                from pipeline.solidworks_builder import _g
                for doc in list(_g(app, "GetDocuments") or ()):
                    app.CloseDoc(_g(doc, "GetTitle"))
            except Exception as ce:  # noqa: BLE001
                print(f"{case:10s} (could not close open documents: {ce})", flush=True)
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prep")
    p.add_argument("cases", nargs="+", choices=sorted(CASES))
    p.add_argument("--root", type=Path, required=True)
    args = ap.parse_args()
    return prep(args.root, args.cases)


if __name__ == "__main__":
    sys.exit(main())
