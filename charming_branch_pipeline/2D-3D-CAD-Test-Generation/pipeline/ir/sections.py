"""Cross-sections of weldment structural-member profiles (spec 2026-11-29-structural-members-design.md).

The CadQuery reference sweeps each member's cross-section along its layout line, so it needs the
section geometry SolidWorks' profile file draws. This is a small deterministic table for the sizes
we support; no library file is read (``.sldlfp`` files are compressed SolidWorks documents).

**Tube corner radii (how they were derived).** SolidWorks' ANSI inch ``square tube`` 3 x 3 x 0.25,
measured live on 2026-11-29 (E046): every member's volume / length = **2.5890 in2**. Sharp corners
would give 3*3 - 2.5*2.5 = 2.75 in2. A rounded rectangle of sides a x b and corner radius r has area
a*b - (4 - pi)*r^2, so the tube is

    area = w*h - (4 - pi)*ro^2 - [(w - 2t)(h - 2t) - (4 - pi)*ri^2]

and 2.75 - 2.5890 = 0.1610 = (4 - pi)(ro^2 - ri^2) needs ro^2 - ri^2 = 0.18756. The usual
structural-tube convention, outer radius 2t and inner radius t (concentric corner arcs, as in
AISC's HSS design radii), gives ro^2 - ri^2 = 0.25 - 0.0625 = 0.1875: area **2.589049 in2**,
0.002 % from the measured 2.5890. The same rule (ro = 2t, ri = t) is used for every tube size.

**What is verified.** Only square tube 3 x 3 x 0.25 has been measured. The other square sizes are
the bundled ones (2 x 2, 4 x 4 x 0.25) with the same rule. The rectangular-tube sizes below are
ASSUMED to exist in SolidWorks' bundled ``rectangular tube.sldlfp`` and to use the same radii: the
SolidWorks compiler checks the size against ``ISldWorks.GetConfigurationNames`` before inserting,
and each member's volume against this table, so a wrong entry fails loudly, never silently.

**Orientation.** ``w`` (the first printed number) lies in the layout plane, across the member's
line; ``h`` (the second) runs along the layout plane's normal. The section is centered on the line
(the live frame: rails 1.5 in inside a 3 in tube's outline gave a 27 x 21 x 3 in box).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Optional

# Shapes SolidWorks ships per standard (C:\ProgramData\SolidWorks\SOLIDWORKS 2025\weldment profiles).
# A profile outside this list has no file to insert: a plan finding, never a guess.
BUNDLED_SHAPES: dict[str, tuple[str, ...]] = {
    "ansi inch": ("square tube", "rectangular tube", "pipe", "angle iron", "c channel", "s section"),
}


@dataclass(frozen=True)
class Section:
    """A rectangular/square tube section (drawing units of the standard: inches for ANSI inch)."""
    w: float          # across the line, in the layout plane
    h: float          # along the layout plane's normal
    t: float          # wall
    ro: float         # outer corner radius
    ri: float         # inner corner radius
    verified: bool = False   # measured live in SolidWorks

    @property
    def area(self) -> float:
        k = 4 - math.pi
        return (self.w * self.h - k * self.ro ** 2) - ((self.w - 2 * self.t) * (self.h - 2 * self.t) - k * self.ri ** 2)


def _tube(w: float, h: float, t: float, verified: bool = False) -> Section:
    return Section(w, h, t, ro=2 * t, ri=t, verified=verified)


# (standard, shape, size as SolidWorks names the configuration) -> section
SECTIONS: dict[tuple[str, str, str], Section] = {
    ("ansi inch", "square tube", "2 x 2 x 0.25"): _tube(2, 2, 0.25),
    ("ansi inch", "square tube", "3 x 3 x 0.25"): _tube(3, 3, 0.25, verified=True),   # 2.5890 in2, live
    ("ansi inch", "square tube", "4 x 4 x 0.25"): _tube(4, 4, 0.25),
    # the bundled rectangular tube offers exactly these three (GetConfigurationNames, live
    # 2026-11-29); 6 x 4 is not in it (MTI's TR6x4x0.5 comes from MTI's own library)
    ("ansi inch", "rectangular tube", "3 x 2 x 0.25"): _tube(3, 2, 0.25),
    ("ansi inch", "rectangular tube", "4 x 2 x 0.25"): _tube(4, 2, 0.25),
    ("ansi inch", "rectangular tube", "4 x 3 x 0.25"): _tube(4, 3, 0.25),
}


def norm(text: str) -> str:
    """Case and spacing as SolidWorks writes them: "3X3X.25" -> "3 x 3 x 0.25"."""
    s = re.sub(r"\s+", " ", str(text).strip().lower())
    s = re.sub(r"\s*[x×]\s*", " x ", s)
    return re.sub(r"(?<![\d])\.(\d)", r"0.\1", s)


def known_shape(standard: str, shape: str) -> bool:
    return norm(shape) in BUNDLED_SHAPES.get(norm(standard), ())


def section(standard: str, shape: str, size: str) -> Optional[Section]:
    return SECTIONS.get((norm(standard), norm(shape), norm(size)))


def in_units(sec: Optional[Section], units: str) -> Optional[Section]:
    """The section in the plan's units (the table is in inches: ANSI inch)."""
    if sec is None or units == "inch":
        return sec
    k = 25.4
    return Section(sec.w * k, sec.h * k, sec.t * k, sec.ro * k, sec.ri * k, sec.verified)


def supported(standard: str, shape: str) -> list[str]:
    s, p = norm(standard), norm(shape)
    return [k[2] for k in SECTIONS if k[0] == s and k[1] == p]
