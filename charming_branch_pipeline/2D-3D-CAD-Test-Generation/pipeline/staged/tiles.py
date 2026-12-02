"""Split a drawing sheet into tiles, one per view, so each can be read at full resolution ($0).

A large sheet reduced to one 2576 px image leaves its text a few pixels high (SB18956: an E-size
sheet at 1:8). The views on a sheet are separate islands of ink: render the page small, erase
the border frame, close the small gaps inside each view, and take each connected region as a
tile. Each tile is then rendered from the PDF on its own, at up to TILE_DPI.
"""
from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from pathlib import Path

ANALYSIS_PX = 1600        # long edge of the low-resolution render used to find views
TILE_DPI = 300            # resolution cap for a rendered tile
TILE_MAX_PX = 2576        # each tile's long edge (the model's useful image size)
INK = 160                 # grey level below which a pixel is ink
FRAME_FRACTION = 0.85     # a connected region this large in both directions is the border
MIN_AREA_FRACTION = 0.004  # smaller regions (stray notes, balloons) join their nearest tile
MAX_TILES = 8             # one extraction call per tile
LONG_LINE = 0.25          # straight runs longer than this share of the sheet are frame lines
BORDER_BAND = 0.04        # marks wholly inside this outer band (zone labels, ticks) are ignored
TITLE_W, TITLE_H = 0.30, 0.22   # the title-block tile: bottom-right corner of the sheet
MIN_TEXT_PX = 12          # a tile is split when its text would render smaller than this
MAX_SPLIT = 9             # at most this many cells from one view tile
TILE_OVERLAP = 0.12       # overlap between the cells of a split tile


@dataclass
class Tile:
    index: int
    rect: tuple[float, float, float, float]   # page coordinates (points): x0, y0, x1, y1
    label: str = ""

    def to_dict(self) -> dict:
        return {"index": self.index, "rect": [round(v, 1) for v in self.rect], "label": self.label}


def _render_gray(page, long_px: int):
    import numpy as np
    import pymupdf as fitz
    z = long_px / max(page.rect.width, page.rect.height)
    pix = page.get_pixmap(matrix=fitz.Matrix(z, z), colorspace=fitz.csGRAY)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    return img, z


def find_regions(ink, gap_px: int) -> list[tuple[int, int, int, int]]:
    """Boxes (x0, y0, x1, y1, pixel units) of the islands of ink in a boolean image, after
    erasing any region that spans the image (the border frame) and closing gaps up to gap_px."""
    import numpy as np
    from scipy import ndimage

    ink = ink.copy()
    h, w = ink.shape
    # Long straight lines (the border, title-block grid, long extension lines) tie every view
    # together. Erase any horizontal or vertical run longer than LONG_LINE of the sheet.
    long_h = ndimage.binary_opening(ink, structure=np.ones((1, max(3, int(LONG_LINE * w)))))
    long_v = ndimage.binary_opening(ink, structure=np.ones((max(3, int(LONG_LINE * h)), 1)))
    ink &= ~(ndimage.binary_dilation(long_h | long_v, iterations=1))
    labels, n = ndimage.label(ink, structure=np.ones((3, 3)))
    for i, sl in enumerate(ndimage.find_objects(labels), start=1):
        if sl is None:
            continue
        if (sl[0].stop - sl[0].start) >= FRAME_FRACTION * h and (sl[1].stop - sl[1].start) >= FRAME_FRACTION * w:
            ink[labels == i] = False                 # the border frame (and anything drawn on it)
    grown = ndimage.binary_dilation(ink, structure=np.ones((3, 3)), iterations=max(1, gap_px))
    labels, n = ndimage.label(grown)
    boxes = []
    for sl in ndimage.find_objects(labels):
        if sl is not None:
            boxes.append((sl[1].start, sl[0].start, sl[1].stop, sl[0].stop))
    return _merge_small(boxes, w * h)


def _merge_small(boxes, area) -> list[tuple[int, int, int, int]]:
    big = [b for b in boxes if (b[2] - b[0]) * (b[3] - b[1]) >= MIN_AREA_FRACTION * area]
    small = [b for b in boxes if b not in big]
    if not big:
        return boxes
    for s in small:   # a stray note joins the nearest view
        cx, cy = (s[0] + s[2]) / 2, (s[1] + s[3]) / 2

        def dist(b):
            dx = max(b[0] - cx, 0, cx - b[2])
            dy = max(b[1] - cy, 0, cy - b[3])
            return dx * dx + dy * dy

        i = min(range(len(big)), key=lambda k: dist(big[k]))
        b = big[i]
        big[i] = (min(b[0], s[0]), min(b[1], s[1]), max(b[2], s[2]), max(b[3], s[3]))
    return sorted(big, key=lambda b: (b[1], b[0]))


def _union(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _area(b):
    return (b[2] - b[0]) * (b[3] - b[1])


def _overlaps(a, b) -> bool:
    """Mostly the same region: the overlap is over half the smaller box. Views have irregular
    outlines, so their boxes often overlap a little without sharing ink; merging on any overlap
    cascaded every sheet into one tile."""
    ix = min(a[2], b[2]) - max(a[0], b[0])
    iy = min(a[3], b[3]) - max(a[1], b[1])
    return ix > 0 and iy > 0 and ix * iy > 0.5 * min(_area(a), _area(b))


def consolidate(boxes, max_tiles: int) -> list:
    """Merge boxes that overlap (a view's dimension lines cross another's box), then merge the
    pair whose union adds the least area until at most max_tiles remain. Each call costs about
    a dollar, so a sheet is read in a handful of tiles, not one per island of ink."""
    boxes = list(boxes)
    changed = True
    while changed:
        changed = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                if _overlaps(boxes[i], boxes[j]):
                    boxes[i] = _union(boxes[i], boxes.pop(j))
                    changed = True
                    break
            if changed:
                break
    while len(boxes) > max_tiles:
        best = None
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                u = _union(boxes[i], boxes[j])
                cost = _area(u) - _area(boxes[i]) - _area(boxes[j])
                if best is None or cost < best[0]:
                    best = (cost, i, j, u)
        _, i, j, u = best
        boxes[i] = u
        boxes.pop(j)
        boxes = consolidate(boxes, len(boxes))   # a merge can create new overlaps
    return sorted(boxes, key=lambda b: (b[1], b[0]))


def strip_long_lines(ink):
    """Erase horizontal/vertical runs longer than LONG_LINE of the sheet (border, title-block
    grid, long extension lines): they would otherwise bridge the gaps between views."""
    import numpy as np
    from scipy import ndimage
    h, w = ink.shape
    long_h = ndimage.binary_opening(ink, structure=np.ones((1, max(3, int(LONG_LINE * w)))))
    long_v = ndimage.binary_opening(ink, structure=np.ones((max(3, int(LONG_LINE * h)), 1)))
    ink = ink & ~ndimage.binary_dilation(long_h | long_v, iterations=1)
    # Zone labels and tick marks between the sheet edge and the frame (1..12, A..H) sit in
    # every column and row and block the XY-cut. Drop marks lying wholly in the border band.
    mh, mw = int(BORDER_BAND * h), int(BORDER_BAND * w)
    labels, _ = ndimage.label(ink, structure=np.ones((3, 3)))
    for i, sl in enumerate(ndimage.find_objects(labels), start=1):
        if sl is None:
            continue
        ys, xs = sl
        if ys.stop <= mh or ys.start >= h - mh or xs.stop <= mw or xs.start >= w - mw:
            ink[sl][labels[sl] == i] = False
    return ink


def _runs(empty) -> list[tuple[int, int]]:
    """(start, stop) of each run of True."""
    out, start = [], None
    for i, e in enumerate(list(empty) + [False]):
        if e and start is None:
            start = i
        elif not e and start is not None:
            out.append((start, i))
            start = None
    return out


def xy_cut(ink, min_gap: int, box=None, depth: int = 0) -> list[tuple[int, int, int, int]]:
    """Recursive XY-cut: split the region along its widest empty horizontal or vertical band
    (at least min_gap pixels) until no such band is left. Views on a drawing are separated by
    blank bands, so the leaves are views (or the title block, the parts table, notes)."""
    import numpy as np
    h, w = ink.shape
    x0, y0, x1, y1 = box or (0, 0, w, h)
    sub = ink[y0:y1, x0:x1]
    rows, cols = np.flatnonzero(sub.any(axis=1)), np.flatnonzero(sub.any(axis=0))
    if rows.size == 0:
        return []
    x0, x1, y0, y1 = x0 + cols[0], x0 + cols[-1] + 1, y0 + rows[0], y0 + rows[-1] + 1   # trim
    if depth > 16:
        return [(x0, y0, x1, y1)]
    sub = ink[y0:y1, x0:x1]
    best = None   # (gap width, axis, start, stop) in sub coordinates
    for axis, empty in (("y", ~sub.any(axis=1)), ("x", ~sub.any(axis=0))):
        for a, b in _runs(empty):
            if b - a >= min_gap and (best is None or b - a > best[0]):
                best = (b - a, axis, a, b)
    if best is None:
        return [(x0, y0, x1, y1)]
    _, axis, a, b = best
    if axis == "y":
        halves = [(x0, y0, x1, y0 + a), (x0, y0 + b, x1, y1)]
    else:
        halves = [(x0, y0, x0 + a, y1), (x0 + b, y0, x1, y1)]
    return [r for hb in halves for r in xy_cut(ink, min_gap, hb, depth + 1)]


def find_tiles(pdf: Path, page_no: int = 1, gap_fraction: float = 0.012,
               max_tiles: int = MAX_TILES) -> list[Tile]:
    """Tiles (page coordinates) for the views on one page of a PDF: XY-cut on the ink with the
    long lines removed, tiny pieces folded into their nearest tile, then at most max_tiles."""
    import pymupdf as fitz
    with fitz.open(pdf) as doc:
        page = doc[page_no - 1]
        img, z = _render_gray(page, ANALYSIS_PX)
        ink = strip_long_lines(img < INK)
        leaves = xy_cut(ink, max(2, int(round(gap_fraction * max(img.shape)))))
        h, w = ink.shape
        # longest tile (analysis pixels) whose text still renders at MIN_TEXT_PX
        text_px = text_height_px(ink)
        max_long = TILE_MAX_PX * text_px / MIN_TEXT_PX * (ANALYSIS_PX / max(w, h)) if text_px else None
        boxes = []
        for b in consolidate(_merge_small(leaves, ink.size), max_tiles):
            boxes += [(g, "view") for g in split_large(b, max_long)]
        # The title block (units, general tolerances, material, sheet n of m) is in the
        # bottom-right corner by convention; its text often sits in the border band.
        boxes.append(((int(w * (1 - TITLE_W)), int(h * (1 - TITLE_H)), w, h), "title block"))
        ox, oy = page.rect.x0, page.rect.y0
        return [Tile(i, (ox + b[0] / z, oy + b[1] / z, ox + b[2] / z, oy + b[3] / z), label)
                for i, (b, label) in enumerate(boxes, start=1)]


def text_height_px(ink) -> float:
    """Typical character height (analysis pixels): the median height of the small marks that
    look like characters. 0.0 if there are too few to tell."""
    import numpy as np
    from scipy import ndimage
    labels, _ = ndimage.label(ink, structure=np.ones((3, 3)))
    hs = []
    for sl in ndimage.find_objects(labels):
        if sl is None:
            continue
        hh, ww = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if 2 <= hh <= 0.03 * ink.shape[0] and ww <= 1.5 * hh:   # character-shaped
            hs.append(hh)
    return float(np.median(hs)) if len(hs) >= 20 else 0.0


def split_large(box, max_long) -> list[tuple[int, int, int, int]]:
    """A tile longer than max_long (analysis pixels) would put its text under MIN_TEXT_PX once
    rendered at TILE_MAX_PX: split it into an overlapping grid of cells no longer than
    max_long, so a dimension on a cut line is whole in at least one cell."""
    x0, y0, x1, y1 = box
    if not max_long or max(x1 - x0, y1 - y0) <= max_long:
        return [box]
    cell = max_long / (1 + 2 * TILE_OVERLAP)
    nx, ny = max(1, -(-(x1 - x0) // int(cell))), max(1, -(-(y1 - y0) // int(cell)))
    if nx * ny > MAX_SPLIT:                   # never more than MAX_SPLIT cells from one view
        nx, ny = min(nx, 3), min(ny, 3)
    sx, sy = (x1 - x0) / nx, (y1 - y0) / ny
    ox, oy = int(TILE_OVERLAP * sx), int(TILE_OVERLAP * sy)
    return [(max(x0, int(x0 + i * sx) - ox), max(y0, int(y0 + j * sy) - oy),
             min(x1, int(x0 + (i + 1) * sx) + ox), min(y1, int(y0 + (j + 1) * sy) + oy))
            for j in range(ny) for i in range(nx)]


def render_tile(pdf: Path, tile: Tile, page_no: int = 1, margin_pt: float = 6.0) -> str:
    """One tile as a base64 PNG: at TILE_DPI, or less so its long edge stays within TILE_MAX_PX."""
    import pymupdf as fitz
    with fitz.open(pdf) as doc:
        page = doc[page_no - 1]
        r = fitz.Rect(*tile.rect) + (-margin_pt, -margin_pt, margin_pt, margin_pt)
        r &= page.rect
        z = min(TILE_DPI / 72, TILE_MAX_PX / max(r.width, r.height))
        pix = page.get_pixmap(matrix=fitz.Matrix(z, z), clip=r)
        return base64.b64encode(pix.tobytes("png")).decode("ascii")


# ---- output-size split (2026-11-12) ------------------------------------------------------------
# A tile is also split when its text carries more numbers than one extraction can return: each
# number becomes a dimension entry, and a dense table (NIST MTC_BOX's location chart with pocket
# outlines) ran past the 16,000-token output limit even as its own tile. The tile is cut into
# horizontal bands between text lines (local OCR, PDF points), so no row is split or read twice.
BAND_NUMBERS = 120         # numbers per band; MTC_PLATE overflowed one call at about 160
TEXT_BLOCK = 0.25          # only a tile mostly covered by text (a table or chart) is banded;
                           # a view is never cut through
_NUM = re.compile(r"\d*\.\d+|\d+")


def split_dense(tiles: list[Tile], boxes: list[dict], max_numbers: int = BAND_NUMBERS) -> list[Tile]:
    """Tiles with at most ``max_numbers`` OCR numbers each; denser tiles become bands of whole
    text lines. Tiles are renumbered in order."""
    out: list[Tile] = []
    for t in tiles:
        x0, y0, x1, y1 = t.rect
        inside = [b for b in boxes if x0 <= (b["rect"][0] + b["rect"][2]) / 2 <= x1
                  and y0 <= (b["rect"][1] + b["rect"][3]) / 2 <= y1]
        total = sum(len(_NUM.findall(b["text"])) for b in inside)
        text_area = sum((b["rect"][2] - b["rect"][0]) * (b["rect"][3] - b["rect"][1]) for b in inside)
        if (total <= max_numbers or t.label == "title block"
                or text_area < TEXT_BLOCK * max(1e-9, (x1 - x0) * (y1 - y0))):
            out.append(t)
            continue
        lines: list[list[dict]] = []                       # text lines, top to bottom
        for b in sorted(inside, key=lambda b: (b["rect"][1] + b["rect"][3]) / 2):
            cy = (b["rect"][1] + b["rect"][3]) / 2
            h = b["rect"][3] - b["rect"][1]
            if lines and abs(cy - lines[-1][0]["_cy"]) <= 0.5 * h:
                lines[-1].append({**b, "_cy": cy})
            else:
                lines.append([{**b, "_cy": cy}])
        bands, count, start = [], 0, y0
        for i, line in enumerate(lines):
            n = sum(len(_NUM.findall(b["text"])) for b in line)
            if count and count + n > max_numbers:
                top = min(b["rect"][1] for b in line)
                prev_bottom = max(b["rect"][3] for b in lines[i - 1])
                cut = (prev_bottom + top) / 2                # in the gap between two lines
                bands.append((start, cut))
                start, count = cut, 0
            count += n
        bands.append((start, y1))
        for k, (a, b) in enumerate(bands, start=1):
            out.append(Tile(0, (float(x0), float(a), float(x1), float(b)),
                            f"table band {k} of {len(bands)}"))
    for i, t in enumerate(out, start=1):
        t.index = i
    return out


def planning_tiles(tiles: list[Tile]) -> list[Tile]:
    """Planning zones: the bands of one table become one zone again (its whole rect). Bands exist
    so each extraction's output fits; planning the table once halves its cost (NIST MTC_BOX: five
    chart bands were five zones, $5.78 for one part, 2026-11-15) and keeps a pocket that spans
    two bands in one zone."""
    out: list[Tile] = []
    for t in tiles:
        prev = out[-1] if out else None
        if (prev is not None and t.label.startswith("table band") and prev.label.startswith("table")
                and abs(prev.rect[0] - t.rect[0]) < 1e-6 and abs(prev.rect[2] - t.rect[2]) < 1e-6
                and abs(prev.rect[3] - t.rect[1]) < 1e-6):
            out[-1] = Tile(prev.index, (prev.rect[0], prev.rect[1], prev.rect[2], t.rect[3]), "table")
        else:
            out.append(Tile(t.index, t.rect, "table" if t.label.startswith("table band") else t.label))
    return out
