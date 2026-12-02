"""Part mass from a verified material (no prices: material cost estimation was removed in the 2026-12 upgrade).

mass = volume x density.  Unknown / unverified density or a missing volume => the mass is *unavailable*, never 0.  A native mass
(SOLIDWORKS CreateMassProperty2) is authoritative and the density x volume figure is the cross-check.
"""
from __future__ import annotations

from typing import Optional

MASS_TOLERANCE = 0.005     # 0.5 %: native mass vs density x volume


def _pos(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and x > 0


def mass_info(*, volume_m3: Optional[float], density_kg_m3: Optional[float], native_mass_kg: Optional[float] = None,
              density_verified: bool = False) -> dict:
    out: dict = {"available": False, "reason": None, "mass_kg": None, "volume_m3": volume_m3, "density_kg_m3": density_kg_m3,
                 "source": None, "warnings": []}
    if not _pos(density_kg_m3):
        out["reason"] = "No material density is known, so the mass cannot be computed."
        return out
    if not density_verified:
        out["reason"] = "The material is not verified on the native part, so the mass is unavailable."
        return out
    if not _pos(volume_m3):
        out["reason"] = "The part volume is unknown or zero, so the mass cannot be computed."
        return out
    calc = volume_m3 * density_kg_m3
    out.update(available=True, mass_kg=calc, source="density_x_volume")
    if _pos(native_mass_kg):
        if abs(native_mass_kg - calc) / calc > MASS_TOLERANCE:
            out["warnings"].append(f"Native mass {native_mass_kg:.4f} kg differs from density x volume {calc:.4f} kg by more than "
                                   f"{MASS_TOLERANCE:.1%}.")
        out.update(mass_kg=native_mass_kg, source="solidworks_mass_properties", cross_check_kg=calc)
    return out
