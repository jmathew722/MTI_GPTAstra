"""Staged extraction: one extraction call per tile, then a $0 merge into one DrawingData.

One call per view keeps each output well inside the output limit (SB18956 and A06496E hit
16,000 tokens reading a whole sheet) and reads every view at full resolution. Each tile's result
is saved as it arrives (rule 9), so a re-run resumes at the first missing tile.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Optional

from pipeline.staged.tiles import Tile

ID_FIELDS = {"dimensions": "D", "hole_callouts": "H", "features": "F"}
TILE_TEXT = (
    "This image is TILE {k} of {n} cut from ONE larger engineering drawing sheet ({label}). "
    "Other tiles show the rest of the sheet and are read separately. Extract every dimension, "
    "tolerance, hole callout, note and feature visible IN THIS TILE, exactly as printed; do not "
    "guess at anything cut off at the tile's edge (another tile has it whole). If this tile "
    "shows the title block or the parts list, read units, tolerances, material and every "
    "parts-list row. Then call the tool with the result."
)


def tile_text(tile: Tile, n: int) -> str:
    return TILE_TEXT.format(k=tile.index, n=n, label=tile.label or "a view")


def _rename(obj: Any, mapping: dict[str, str]) -> Any:
    """Replace every string that is exactly an old id (anywhere in the structure)."""
    if isinstance(obj, dict):
        return {k: _rename(v, mapping) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_rename(v, mapping) for v in obj]
    if isinstance(obj, str):
        return mapping.get(obj, obj)
    return obj


def merge(tiles: list[tuple[Tile, dict]]) -> dict:
    """One DrawingData dict from per-tile extractions: ids renumbered into one sequence (every
    reference rewritten), each dimension tagged with its tile, header fields from the title
    block tile (else the most common value), confidence the lowest of the tiles."""
    out: dict[str, Any] = {k: [] for k in ("views", "dimensions", "hole_callouts", "features",
                                           "geometric_tolerances", "build_order", "warnings")}
    out["relationships"] = {}
    counters = {p: 0 for p in ID_FIELDS.values()}
    headers: dict[str, list[str]] = {}
    title_headers: dict[str, str] = {}
    confidences = []
    for tile, data in tiles:
        mapping: dict[str, str] = {}
        for field, prefix in ID_FIELDS.items():
            for item in data.get(field) or []:
                old = item.get("id")
                if old and old not in mapping:
                    counters[prefix] += 1
                    mapping[old] = f"{prefix}{counters[prefix]:03d}"
        d = _rename(data, mapping)
        tag = f"[tile {tile.index}: {tile.label or 'view'}]"
        for dim in d.get("dimensions") or []:
            dim["notes"] = (f"{tag} {dim.get('notes') or ''}").strip()
        for key in ("views", "dimensions", "hole_callouts", "features", "geometric_tolerances", "build_order"):
            out[key] += d.get(key) or []
        out["warnings"] += [f"{tag} {w}" for w in d.get("warnings") or []]
        for k, v in (d.get("relationships") or {}).items():
            if isinstance(v, list):
                out["relationships"].setdefault(k, []).extend(v)
        for k in ("part_name", "part_number", "revision", "drawing_standard", "units", "scale",
                  "material", "finish", "general_tolerance"):
            v = d.get(k)
            if v:
                headers.setdefault(k, []).append(v)
                if tile.label == "title block":
                    title_headers[k] = v
        if isinstance(d.get("confidence"), (int, float)):
            confidences.append(float(d["confidence"]))
    for k, vals in headers.items():
        out[k] = title_headers.get(k) or Counter(vals).most_common(1)[0][0]
    out.setdefault("units", "inch")
    out["confidence"] = min(confidences) if confidences else 0.0
    out["warnings"].append(f"staged extraction: {len(tiles)} tiles merged; ids renumbered per tile")
    return out


def staged_extraction(pdf: Path, tiles: list[Tile], out_dir: Path,
                      extract: Optional[Callable[..., dict]] = None, page_no: int = 1) -> dict:
    """Extract each tile (resuming from saved tiles), merge, validate as DrawingData."""
    from pipeline.schema import DrawingData
    from pipeline.staged.tiles import render_tile
    if extract is None:
        from pipeline.extractor import extract_drawing_data as extract
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "tiles.json").write_text(json.dumps([t.to_dict() for t in tiles], indent=2), encoding="utf-8")
    results = []
    for t in tiles:
        path = out_dir / f"tile_{t.index:02d}_extraction.json"
        if path.exists():
            results.append((t, json.loads(path.read_text(encoding="utf-8"))))
            continue
        data = extract(render_tile(pdf, t, page_no), "image/png", user_text=tile_text(t, len(tiles)),
                       requery=False)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")   # rule 9: saved as it arrives
        results.append((t, data))
    merged = merge(results)
    return DrawingData.model_validate(merged).model_dump(mode="json")


_ROW = re.compile(r"\b\d*\.?\d+\s*[Xx]\s*\d*\.?\d+\s*[Xx]\s*\d*\.?\d+")


def count_table_rows(texts: list[str]) -> int:
    """Rough-size rows in OCR text ("1.50 X 14.00 X 19.50", "REC. TUBE 6 X 4 X .50 X 140.12")."""
    return sum(1 for t in texts if _ROW.search(t))


def id_tiles(tiles: list[tuple[Tile, dict]]) -> dict[str, int]:
    """{merged id: tile index} for dimensions, hole callouts and features, by replaying merge()'s
    numbering (same tiles, same order). Lets a planning zone get only its own tiles' items without
    changing the saved extraction (2026-11-16)."""
    counters = {p: 0 for p in ID_FIELDS.values()}
    out: dict[str, int] = {}
    for tile, data in tiles:
        seen: set[str] = set()
        for field, prefix in ID_FIELDS.items():
            for item in data.get(field) or []:
                old = item.get("id")
                if old and old not in seen:
                    seen.add(old)
                    counters[prefix] += 1
                    out[f"{prefix}{counters[prefix]:03d}"] = tile.index
    return out
