"""Bill of materials from an AssemblyIR (deterministic, no CAD).

Quantities are COUNTS of instances (repeated hardware is many instances of one component). Subassemblies follow ``bom_policy.subassemblies``:
``expand`` lists the subassembly line and the parts inside (quantity = instances of the subassembly x the quantity inside), ``rolled_up`` lists the subassembly as one
line only, ``flat`` lists only the leaf parts. Components named in ``bom_policy.exclude_components`` are left out. The same component in two configurations is two lines.
"""
from __future__ import annotations

import csv
import io
from collections import OrderedDict
from typing import Optional

from pipeline.assembly.schema import AssemblyIR


def _walk(root: AssemblyIR, ir: AssemblyIR, mult: int, policy: str, rows: "OrderedDict[tuple, dict]", exclude: set[str], path: str, depth: int = 0,
          _stack: tuple[str, ...] = ()) -> None:
    comps = {c.id: c for c in ir.components}
    for inst in ir.instances:
        c = comps.get(inst.component)
        if c is None or c.id in exclude:
            continue
        cfg = inst.config or c.config or ""
        if c.source_kind != "assembly":
            _add(rows, c, cfg, mult, path, depth)
            continue
        if policy in ("rolled_up", "expand"):                    # 'flat' lists only the leaf parts
            _add(rows, c, cfg, mult, path, depth, level_note="subassembly")
        if policy == "rolled_up":
            continue
        sid = c.subassembly or c.id
        sub = root.subassemblies.get(sid)
        if sub is not None and sid not in _stack:                # a cycle is a validation error; here it just stops
            _walk(root, sub, mult, policy, rows, exclude, f"{path}{inst.id}/", depth + 1, _stack + (sid,))


def _add(rows, c, cfg: str, mult: int, path: str, depth: int, level_note: str = "") -> None:
    key = (c.id, cfg, level_note)
    r = rows.get(key)
    if r is None:
        rows[key] = {"component": c.id, "name": c.name or c.id, "config": cfg, "quantity": mult, "part_number": c.part_number, "material": c.material,
                     "description": c.description, "source": c.path or ("generated" if c.source_kind == "generated" else c.subassembly or ""),
                     "mass_kg": c.mass_kg, "kind": level_note or c.source_kind, "level": depth}
    else:
        r["quantity"] += mult


def bom(ir: AssemblyIR) -> list[dict]:
    """BOM rows: item number, component, name, configuration, quantity, material, part number, source, mass (kg or None). Mass of a line is the part mass x quantity
    only when the part mass is known; an unknown mass stays None (never 0)."""
    rows: "OrderedDict[tuple, dict]" = OrderedDict()
    _walk(ir, ir, 1, ir.bom_policy.subassemblies, rows, set(ir.bom_policy.exclude_components), "")
    out = []
    for n, r in enumerate(rows.values(), 1):
        r = dict(r)
        r["item"] = n
        r["total_mass_kg"] = (r["mass_kg"] * r["quantity"]) if r.get("mass_kg") is not None else None
        out.append(r)
    return out


def quantities(rows: list[dict]) -> dict[str, int]:
    """component id -> quantity (summing configurations), for tests and for comparing with a native BOM."""
    q: dict[str, int] = {}
    for r in rows:
        q[r["component"]] = q.get(r["component"], 0) + int(r["quantity"])
    return q


def to_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    cols = ["item", "component", "name", "config", "quantity", "kind", "part_number", "material", "mass_kg", "total_mass_kg", "source", "description"]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cols})
    return buf.getvalue()
