"""Triage ($0, before any paid call): single pass, staged, or ask first.

Signals, all local:
- how many numbers the sheet carries (local OCR): the size of one extraction's output. The two
  parts that hit the 16,000-token output limit read 147 and 153; every part that worked in one
  pass read 98 or fewer (61 audit parts, 2026-11-09). NIST MTC_COVER with its location chart read
  114 and also hit the limit (2026-11-12), so the line is 105, between 98 and 114;
- the number of rough-size (parts list) rows (OCR splits rows, so this undercounts);
- "SHEET n OF m" (a sheet of a set whose other sheets may be missing);
- the sheet's text height at 2576 px: reported only. It was too coarse to route on (it would have
  staged A00122E, which scores 1.0 in one pass).

Small parts keep today's single pass (SB18966, SB18461 planned and built that way). Big ones go
staged. A sheet that is one of several goes to "ask": run only on request, and say which sheets
are missing (SB18956 is sheet 2 of 3; the other two aren't in MTI's folder).
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

SINGLE_MAX_MEMBERS = 6        # more rough-size rows than this -> staged
MAX_NUMBERS_SINGLE = 105      # more numbers on the sheet than this -> staged (output-size proxy)
FULL_IMAGE_PX = 2576
_NUMBER = re.compile(r"\d*\.\d+|\d{2,}")
_SHEET = re.compile(r"SHEET\s*(\d+)\s*OF\s*(\d+)", re.I)


@dataclass
class Triage:
    route: str                       # single | staged | ask
    reasons: list[str] = field(default_factory=list)
    numbers: int = 0                 # numbers on the sheet (OCR)
    sheet_text_px: float = 0.0       # text height on the whole sheet at 2576 px
    table_rows: int = 0
    sheet: Optional[tuple[int, int]] = None   # (n, of m)
    welded: bool = False
    chart: bool = False              # a feature location chart (public_chart) is on the sheet

    def to_dict(self) -> dict:
        return asdict(self)


def decide(numbers: int, table_rows: int, sheet: Optional[tuple[int, int]], welded: bool,
           sheets_available: int = 1, sheet_text_px: float = 0.0, chart: bool = False) -> Triage:
    t = Triage("single", sheet_text_px=round(sheet_text_px, 1), table_rows=table_rows, sheet=sheet,
               welded=welded, numbers=numbers, chart=chart)
    if sheet and sheet[1] > 1 and sheets_available < sheet[1]:
        t.route = "ask"
        t.reasons.append(f"sheet {sheet[0]} of {sheet[1]}; only {sheets_available} available: "
                         "the other sheets may define geometry this one doesn't")
        return t
    if table_rows > SINGLE_MAX_MEMBERS:
        t.route = "staged"
        t.reasons.append(f"{table_rows} parts-list rows (> {SINGLE_MAX_MEMBERS})")
    if chart:
        t.route = "staged"
        t.reasons.append("a feature location chart: each row becomes several dimensions, too much for "
                         "one extraction's output (NIST MTC_PLATE, 79 numbers, hit the limit 2026-11-12)")
    if numbers > MAX_NUMBERS_SINGLE:
        t.route = "staged"
        t.reasons.append(f"{numbers} numbers on the sheet (> {MAX_NUMBERS_SINGLE}): too much for one "
                         "extraction's output")
    if t.route == "single":
        t.reasons.append("small enough for one extraction and one plan")
    return t


def sheet_of(texts: list[str]) -> Optional[tuple[int, int]]:
    for t in texts:
        m = _SHEET.search(t)
        if m:
            return int(m.group(1)), int(m.group(2))
    return None


def triage(pdf: Path, out_dir: Path, page_no: int = 1, sheets_available: int = 1) -> Triage:
    """Measure and decide; writes triage.json. OCR is cached as ocr.json (rapidocr, local)."""
    import pymupdf as fitz
    from pipeline.ocr_locate import ocr_boxes
    from pipeline.staged.extract import count_table_rows
    from pipeline.staged.tiles import ANALYSIS_PX, INK, _render_gray, strip_long_lines, text_height_px

    with fitz.open(pdf) as doc:
        img, _ = _render_gray(doc[page_no - 1], ANALYSIS_PX)
    px = text_height_px(strip_long_lines(img < INK)) * FULL_IMAGE_PX / ANALYSIS_PX
    out_dir.mkdir(parents=True, exist_ok=True)
    texts = [b["text"] for b in ocr_boxes(pdf, out_dir / "ocr.json")] if page_no == 1 else []
    joined = " ".join(texts).upper()
    numbers = sum(1 for x in texts if _NUMBER.search(x))
    from pipeline.ocr_locate import text_layer_boxes
    layer = " ".join(b["text"] for b in text_layer_boxes(pdf, page_no)).upper()
    t = decide(numbers, count_table_rows(texts), sheet_of(texts), "WELD" in joined, sheets_available, px,
               chart="LOCATION CHART" in joined or "LOCATION CHART" in layer)
    (out_dir / "triage.json").write_text(json.dumps(t.to_dict(), indent=2), encoding="utf-8")
    return t
