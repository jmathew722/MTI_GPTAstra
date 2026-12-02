"""300 DPI render check of every generated drawing PDF in a v9 run (spec 04: 'test PDF rendering at 300 DPI and full-page preview').

    python tools/v9_render_check.py final     -> outputs/solidflow_upgrade/final/overlays/<case>_{generated,source}_titleblock_300dpi.png + render_check.json

Per case: page count / size of the exported PDF, whether page 1 renders at 300 DPI, the fraction of non-white pixels touching the outer 3 mm of the page (a clipped annotation
would put ink there), and a title-block crop (lower-right quarter) of the generated and the source sheet for visual comparison.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parents[2] / "outputs" / "solidflow_upgrade"


def render(pdf: Path, page: int, dpi: int = 300):
    doc = fitz.open(pdf)
    pg = doc[page]
    pix = pg.get_pixmap(dpi=dpi)
    return pix, pg.rect, len(doc)


def edge_ink(pix, mm: float = 3.0, dpi: int = 300) -> float:
    n = int(mm / 25.4 * dpi)
    w, h, s = pix.width, pix.height, pix.samples
    nc = pix.n
    ink = tot = 0
    def px(x, y):
        o = (y * w + x) * nc
        return s[o] < 200 or s[o + 1] < 200 or s[o + 2] < 200
    for y in range(h):
        if y < n or y >= h - n:
            xs = range(0, w, 3)
        else:
            xs = list(range(0, n, 2)) + list(range(w - n, w, 2))
        for x in xs:
            tot += 1
            ink += 1 if px(x, y) else 0
    return round(ink / max(1, tot), 6)


def main(run: str) -> int:
    out = ROOT / run / "overlays"
    out.mkdir(parents=True, exist_ok=True)
    res = {}
    # evidence folders only keep small files; the full PDFs live in the job dirs, so use the copies the driver saved (drawing.pdf, reference/source.pdf)
    for case in sorted((ROOT / run / "drawings").iterdir()):
        for part in [p for p in case.iterdir() if p.is_dir()]:
            gen, src = part / "drawing.pdf", part / "reference" / "source.pdf"
            if not gen.is_file():
                continue
            pix, rect, n = render(gen, 0)
            rec = {"pages": n, "page_mm": [round(rect.width / 72 * 25.4, 1), round(rect.height / 72 * 25.4, 1)], "dpi": 300, "px": [pix.width, pix.height], "edge_ink_ratio_3mm": edge_ink(pix)}
            for tag, p in (("generated", gen), ("source", src)):
                if p.is_file():
                    doc = fitz.open(p)
                    pg = doc[0]
                    r = pg.rect
                    pm = pg.get_pixmap(dpi=300, clip=fitz.Rect(r.x0 + r.width * 0.55, r.y0 + r.height * 0.62, r.x1, r.y1))
                    f = out / f"{case.name}_{tag}_titleblock_300dpi.png"
                    pm.save(f)
                    rec[f"{tag}_titleblock_png"] = f.name
            res[case.name] = rec
    (ROOT / run / "reports").mkdir(parents=True, exist_ok=True)
    (ROOT / run / "reports" / "render_check.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
