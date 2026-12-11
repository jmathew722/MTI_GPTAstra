"""Structural profile registry for weldments (spec 04): what a profile is, whether this build can build it, and how it is oriented.

Source of truth: ``pipeline.ir.sections`` (the sections this build can build and check) plus the shapes SOLIDWORKS ships per standard (``BUNDLED_SHAPES``). A profile that is
bundled but has no reference cross-section here is LISTED and marked ``buildable: false`` (it pauses a run for input, never silently replaced by the nearest size).

Orientation (verified live, ``pipeline/ir/sections.py``): ``w`` (the first printed size) lies in the layout plane across the member's line; ``h`` runs along the plane's normal;
the section is centred on the line. ``roll_deg`` 0 / 90 swaps them. Mass per length is only reported with an EXPLICIT density (a catalogue record or a user value): a material
name alone never yields a mass.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict
from typing import Optional

from pipeline.ir import sections as S

IN_MM = 25.4


@dataclass(frozen=True)
class ProfileEntry:
    id: str
    standard: str
    shape: str
    size: str
    buildable: bool
    verified: bool                 # section area measured live in SOLIDWORKS
    w_in: Optional[float] = None
    h_in: Optional[float] = None
    t_in: Optional[float] = None
    ro_in: Optional[float] = None
    ri_in: Optional[float] = None
    area_in2: Optional[float] = None
    note: str = ""

    def as_dict(self, units: str = "inch") -> dict:
        k = IN_MM if units == "mm" else 1.0
        a = k * k
        d = asdict(self)
        for f in ("w_in", "h_in", "t_in", "ro_in", "ri_in"):
            d[f.replace("_in", "")] = None if d[f] is None else round(d[f] * k, 6)
            del d[f]
        d["area"] = None if d.pop("area_in2") is None else round(self.area_in2 * a, 6)
        d["units"] = units
        return d


def _pid(standard: str, shape: str, size: str) -> str:
    return "|".join(S.norm(x).replace(" ", "_") for x in (standard, shape, size))


def catalog() -> list[ProfileEntry]:
    out: list[ProfileEntry] = []
    seen_shapes: set[tuple[str, str]] = set()
    for (std, shape, size), sec in S.SECTIONS.items():
        seen_shapes.add((std, shape))
        out.append(ProfileEntry(_pid(std, shape, size), std, shape, size, True, bool(sec.verified), sec.w, sec.h, sec.t, sec.ro, sec.ri, round(sec.area, 6),
                                note="measured live (area)" if sec.verified else "same corner-radius rule as the measured 3 x 3 x 0.25; checked by volume at build"))
    for std, shapes in S.BUNDLED_SHAPES.items():
        for shape in shapes:
            if (std, shape) in seen_shapes:
                continue
            out.append(ProfileEntry(_pid(std, shape, ""), std, shape, "", False, False,
                                    note="bundled by SOLIDWORKS but this build has no reference cross-section for it: a run that needs it pauses for input"))
    return out


def entry(standard: str, shape: str, size: str) -> Optional[ProfileEntry]:
    pid = _pid(standard, shape, size)
    return next((e for e in catalog() if e.id == pid), None)


def resolve(ref) -> tuple[Optional[ProfileEntry], str]:
    """(entry, reason). ``ref`` has ``.standard`` ``.shape`` ``.size`` (a ProfileRef). A profile that is not buildable returns the library entry (if any) and the reason."""
    if ref is None:
        return None, "no profile given"
    e = entry(ref.standard, ref.shape, ref.size)
    if e is not None and e.buildable:
        return e, ""
    if not S.known_shape(ref.standard, ref.shape):
        return None, f"shape {ref.shape!r} is not in SOLIDWORKS' {ref.standard!r} library"
    return e, f"{ref.shape} {ref.size!r} has no reference cross-section in this build (buildable sizes: {', '.join(S.supported(ref.standard, ref.shape)) or 'none'})"


def mass_per_length_kg_m(e: ProfileEntry, density_kg_m3: Optional[float]) -> Optional[float]:
    """kg per metre of straight profile, or None when the density or the section is unknown (never 0)."""
    if density_kg_m3 is None or e.area_in2 is None:
        return None
    area_m2 = e.area_in2 * (IN_MM / 1000.0) ** 2
    return area_m2 * float(density_kg_m3)


def section_dims(e: ProfileEntry, units: str, roll_deg: float = 0.0) -> tuple[float, float]:
    """(width in the layout plane, height along its normal) for a roll of 0 or 90 degrees (the only rolls the build supports)."""
    k = IN_MM if units == "mm" else 1.0
    w, h = (e.w_in or 0.0) * k, (e.h_in or 0.0) * k
    r = round(roll_deg) % 180
    return (h, w) if r == 90 else (w, h)


def catalog_json(units: str = "inch") -> dict:
    ents = catalog()
    return {"units": units, "standards": sorted({e.standard for e in ents}),
            "shapes": sorted({(e.standard, e.shape) for e in ents}), "profiles": [e.as_dict(units) for e in ents],
            "orientation": "w lies in the layout plane across the member's line, h along the plane's normal; the section is centred on the line; roll 0 or 90 degrees",
            "mass": "reported only with an explicit density (catalogue record or user value)"}
