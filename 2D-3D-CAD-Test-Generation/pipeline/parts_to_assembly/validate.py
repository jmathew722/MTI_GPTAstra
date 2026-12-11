"""Stage 1: input validation (folder, drawing PDF, BOM). Never trusts a path: resolved, inside the parts folder, no symlinks, non-empty, hashed."""
from __future__ import annotations

import csv
from pathlib import Path

from .contract import sha256_file

MAX_OCC = 35
MIN_OCC = 4
EXTS = (".step", ".stp")


class InputError(ValueError):
    pass


def read_bom(bom_csv: Path) -> list[dict]:
    rows = list(csv.DictReader(open(bom_csv, encoding="utf-8-sig")))
    if not rows:
        raise InputError("the BOM is empty")
    low = {k.lower().strip(): k for k in rows[0]}
    idk = low.get("id") or low.get("part_id") or low.get("item") or next(iter(rows[0]))
    fk = low.get("file") or low.get("filename")
    dk = low.get("description") or low.get("name")
    qk = low.get("quantity") or low.get("qty")
    out = []
    for r in rows:
        try:
            q = int(float(r[qk])) if qk else 1
        except Exception:      # noqa: BLE001
            raise InputError(f"bad quantity for {r.get(idk)}")
        if q < 1:
            raise InputError(f"quantity < 1 for {r.get(idk)}")
        out.append({"id": r[idk].strip(), "file": (r.get(fk) or "").strip() if fk else "", "description": (r.get(dk) or r[idk]).strip(), "quantity": q})
    return out


def validate(parts_dir: Path, drawing_pdf: Path, bom_csv: Path) -> dict:
    parts_dir = Path(parts_dir).resolve()
    errors, warnings = [], []
    for p, what in ((parts_dir, "parts folder"), (Path(drawing_pdf), "drawing PDF"), (Path(bom_csv), "BOM")):
        if not Path(p).exists():
            errors.append(f"{what} not found: {p}")
    if errors:
        raise InputError("; ".join(errors))
    bom = read_bom(Path(bom_csv))
    ids = [b["id"] for b in bom]
    if len(set(ids)) != len(ids):
        errors.append("duplicate ids in the BOM")
    files = {}
    for b in bom:
        cand = parts_dir / b["file"] if b["file"] else next((q for q in parts_dir.iterdir() if q.stem == b["id"] and q.suffix.lower() in EXTS), None)
        if cand is None or not Path(cand).is_file():
            errors.append(f"no STEP file for {b['id']}")
            continue
        cand = Path(cand)
        if cand.is_symlink() or parts_dir not in cand.resolve().parents:
            errors.append(f"{cand.name}: symlink or outside the parts folder")
            continue
        if cand.suffix.lower() not in EXTS:
            errors.append(f"{cand.name}: not a STEP file")
            continue
        if cand.stat().st_size == 0:
            errors.append(f"{cand.name}: empty file")
            continue
        files[b["id"]] = cand
    n_occ = sum(b["quantity"] for b in bom)
    if n_occ > MAX_OCC:
        errors.append(f"{n_occ} component instances (maximum {MAX_OCC})")
    if n_occ < MIN_OCC:
        warnings.append(f"only {n_occ} component instances")
    if n_occ > 25:
        warnings.append("more than 25 instances: allowed, but slower")
    unlisted = sorted(q.name for q in parts_dir.iterdir() if q.suffix.lower() in EXTS and q not in files.values())
    if unlisted:
        warnings.append(f"STEP files not in the BOM (ignored): {unlisted}")
    if str(drawing_pdf).lower().endswith(".pdf") is False:
        errors.append("the drawing is not a PDF")
    if errors:
        raise InputError("; ".join(errors))
    return {"bom": bom, "files": {k: str(v) for k, v in files.items()}, "occurrences": n_occ, "warnings": warnings,
            "hashes": {"drawing": sha256_file(Path(drawing_pdf)), "bom": sha256_file(Path(bom_csv)), **{k: sha256_file(v) for k, v in files.items()}}}


def occurrences(bom: list[dict]) -> dict[str, dict]:
    occs = {}
    for i, b in enumerate(bom):
        for k in range(b["quantity"]):
            oid = b["id"] if b["quantity"] == 1 else f"{b['id']}#{k + 1}"
            occs[oid] = {"part_id": b["id"], "name": b["description"] if b["quantity"] == 1 else f"{b['description']} {k + 1}", "bom_index": i, "quantity_index": k}
    return occs
