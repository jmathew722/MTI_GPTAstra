"""Pipeline glue for the material upgrade: pick catalogs -> resolve -> (compiler assigns) -> verify, cost, appearance, persist.

Material work never fails a geometry build.  Every step here is wrapped so that an error becomes a recorded ``review`` item and the part
is still produced (unless the user explicitly sets the strict release policy, which only blocks *release*, not the geometry file).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from pipeline.materials import catalog as cat
from pipeline.materials import mass as massmod, native, resolver
from pipeline.materials.extraction import MaterialExtraction, normalize, validate_citations

log = logging.getLogger(__name__)

SETTINGS_ENV = "SOLIDFLOW_MATERIAL_SETTINGS"       # path of the JSON the UI/server writes: {"catalog_path", "use_demo", "use_standard", "strict"}
OVERRIDE_FILE = "material_override.json"           # written next to a part's outputs by the review UI
FILES = ("material_resolution.json", "material_native.json", "appearance.json")
LEGACY_FILES = ("material_costing.json",)          # written by builds before 2026-12; never read for prices any more
NEUTRAL = {"color": "#9AA0A8", "metalness": 0.2, "roughness": 0.6}


def load_settings() -> dict:
    s = {"catalog_path": "", "use_demo": True, "use_standard": True, "strict": False}
    p = os.environ.get(SETTINGS_ENV)
    if p and Path(p).is_file():
        try:
            s.update({k: v for k, v in json.loads(Path(p).read_text(encoding="utf-8")).items() if k in s})
        except (OSError, json.JSONDecodeError) as e:
            log.warning("Ignoring unreadable material settings %s: %s", p, e)
    return s


def build_catalogs(settings: Optional[dict] = None, native_dir: Optional[Path] = None) -> dict:
    """{"company", "demo", "standard", "warnings"}; the demo catalog is linked to its project-owned native database when SOLIDWORKS is installed."""
    s = settings or load_settings()
    out: dict = {"company": None, "demo": None, "standard": None, "warnings": []}
    if s.get("catalog_path"):
        try:
            out["company"] = cat.load_folder(Path(s["catalog_path"]))
            out["warnings"] += out["company"].errors
        except cat.CatalogError as e:
            out["warnings"].append(f"Company material library not usable ({e}); falling back to the demo catalog.")
    if out["company"] is None:
        try:
            out["company"] = cat.load_mti_library(native_dir or _native_dir())
        except cat.CatalogError as e:
            out["warnings"].append(f"MTI material library not usable ({e}).")
    if out["company"] is None or s.get("use_demo", True):
        try:
            out["demo"] = cat.load_demo()
            try:
                native.link_demo_records(out["demo"], native.build_demo_database(native_dir or _native_dir(), out["demo"]))
            except native.NativeMaterialError as e:
                out["warnings"].append(f"Demo materials cannot be assigned natively: {e}")
        except cat.CatalogError as e:
            out["warnings"].append(f"Demo catalog unavailable: {e}")
    if s.get("use_standard", True):
        try:
            out["standard"] = cat.load_standard()
        except cat.CatalogError as e:
            out["warnings"].append(f"Installed SOLIDWORKS material library not readable: {e}")
    return out


def _native_dir() -> Path:
    base = os.environ.get("MCAGENT_DATA") or str(Path.home() / ".mti-2d-3d")
    return Path(base) / "materials"


def read_override(out: Path) -> Optional[dict]:
    p = Path(out) / OVERRIDE_FILE
    if p.is_file():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) and d.get("material_id") else None
        except (OSError, json.JSONDecodeError):
            return None
    return None


def _atomic_write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    os.replace(tmp, path)


def resolve_for_part(raw_extraction: dict, out: Path, *, page_texts: Optional[dict] = None, settings: Optional[dict] = None,
                     catalogs: Optional[dict] = None) -> dict:
    """Resolve the part's material from its extraction dict and write ``material_resolution.json``. Never raises."""
    out = Path(out)
    try:
        me_raw = raw_extraction.get("material_extraction")
        me = MaterialExtraction.model_validate(me_raw) if me_raw else None
        legacy = str(raw_extraction.get("material") or "")
        me = normalize(me, legacy)
        if page_texts:
            me = validate_citations(me, page_texts)
        cs = catalogs or build_catalogs(settings)
        res = resolver.resolve(me, company=cs["company"], demo=cs["demo"], standard=cs["standard"], override=read_override(out))
        res["catalog_warnings"] = cs["warnings"]
        res["strict_release"] = bool((settings or load_settings()).get("strict"))
    except Exception as e:      # noqa: BLE001 - recorded, geometry continues
        log.warning("Material resolution failed: %s", e)
        res = {"status": "unmatched", "assignable": False, "chosen": None, "label": "Material resolution failed", "review_required": True,
               "review_reasons": [f"{type(e).__name__}: {e}"], "drawing": {"status": "unreadable"}, "catalogs": []}
    try:
        out.mkdir(parents=True, exist_ok=True)
        _atomic_write(out / "material_resolution.json", res)
    except OSError as e:
        log.warning("Could not write material_resolution.json: %s", e)
    return res


def _sha(path) -> Optional[str]:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest() if path and Path(path).is_file() else None
    except OSError:
        return None


def appearance_for(resolution: dict, verification: Optional[dict], stl: Optional[Path], run_id: str = "", config: str = "") -> dict:
    """Viewer appearance. Verified assignment -> the record's swatch colour (or its labelled class fallback); anything else -> neutral
    grey labelled a preview. Never derived from UI colour: the material must be verified on the native part first."""
    ch = resolution.get("chosen") or {}
    verified = bool(verification and verification.get("status") == "assigned_verified")
    sha = _sha(stl)
    app = ch.get("appearance") or {}
    use = verified and bool(app.get("color"))
    swatch = ch.get("swatch") or {}
    fallback = bool(use and (swatch.get("fallback") or app.get("source") == "class_fallback"))
    if use and fallback:
        caption = "This MTI record has no swatch colour: a neutral colour for its material class is shown (appearance only)."
    elif use:
        caption = "Colour from the material's own swatch (appearance only, not a finish specification)."
    else:
        caption = "Preview only: the material is not verified on the native part, so the model is shown in neutral grey."
    return {"schema_version": 2, "artifact": Path(stl).name if stl else None, "artifact_sha256": sha, "job_id": run_id, "configuration": config,
            "material_id": ch.get("material_id") if verified else None, "material_label": ch.get("label") if verified else None,
            "status": "assigned_verified" if verified else (resolution.get("status") or "unmatched"), "verified": verified,
            "color": app["color"] if use else NEUTRAL["color"], "metalness": app["metalness"] if use else NEUTRAL["metalness"],
            "roughness": app["roughness"] if use else NEUTRAL["roughness"], "transparency": app.get("transparency", 0.0) if use else 0.0,
            "source": ("swatch" if not fallback else "class_fallback") if use else "neutral", "fallback": fallback,
            "optical": swatch.get("optical") if use else {}, "shaders": (swatch.get("shaders") or [])[:6] if use else [],
            "caption": caption, "per_body": None}


def write_sidecar(stl: Path, resolution: dict, verification: Optional[dict], native_file: Optional[Path], config: str = "",
                  units: str = "unspecified (STL is unitless)", per_body: Optional[list] = None) -> Optional[Path]:
    """``<model>.material.json`` next to the STL, bound to the STL's SHA-256 and the native file's, so a stale or swapped STL is detected.
    Returns the sidecar path (None without an STL)."""
    stl = Path(stl) if stl else None
    if stl is None or not stl.is_file():
        return None
    ch = resolution.get("chosen") or {}
    ver = verification or {}
    verified = ver.get("status") == "assigned_verified"
    appr = appearance_for(resolution, verification, stl, config=config)
    db = ch.get("sw_database")
    side = {
        "schema_version": 1, "kind": "solidflow.material_sidecar",
        "stl": {"name": stl.name, "sha256": _sha(stl), "bytes": stl.stat().st_size, "units": units},
        "native": {"name": Path(native_file).name if native_file else None, "sha256": _sha(native_file), "configuration": config},
        "material": {"verified": verified, "status": appr["status"], "name": ch.get("sw_material_name") if verified else None,
                     "label": ch.get("label") if verified else None, "classification": ch.get("classification") if verified else None,
                     "catalog_id": ch.get("catalog_id"), "database_sha256": ch.get("catalog_sha256"),
                     "database_name": Path(db).name if db else None, "density_kg_m3": ch.get("density_kg_m3") if verified else None,
                     "selection_source": resolution.get("selection_source"),
                     "readback": {"after_assign": ver.get("actual"), "after_reopen": (ver.get("reopen") or {}).get("material"),
                                  "reopen_verified": bool(ver.get("reopen_verified")), "mass_kg": (ver.get("mass") or {}).get("mass_kg")}},
        "appearance": {k: appr[k] for k in ("color", "metalness", "roughness", "transparency", "source", "fallback", "optical", "shaders", "caption")},
        "per_body": per_body,
        "note": "STL carries geometry only. This sidecar is the material record; the colour is an appearance approximation of the swatch.",
    }
    out = stl.with_suffix(".material.json")
    _atomic_write(out, side)
    return out


def apply_to_output_copy(sw_app, sldprt_copy, out_dir: Path, *, existing: Optional[dict] = None, reference_text: str = "",
                         override: Optional[dict] = None, settings: Optional[dict] = None, catalogs: Optional[dict] = None,
                         authorize_write: bool = False) -> dict:
    """The 3D->2D hook (spec 03): resolve the material of an EXISTING part and, when authorised, assign it on an output COPY.

    * ``existing`` = the material read from the source part ({"name","database"}); with a reference drawing's ``reference_text`` a
      mismatch is a ``conflict`` (reported, nothing changed);
    * a non-MTI existing material is preserved (``not_in_library``) unless an explicit ``override`` is given;
    * ``sldprt_copy`` must be an output COPY: the source part is never opened for writing here.
    Writes material_resolution.json / material_native.json in ``out_dir`` and returns {"resolution", "native"}."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cs = catalogs or build_catalogs(settings)
    me = normalize(None, str(reference_text or ""))
    res = resolver.resolve(me, company=cs["company"], demo=cs["demo"], standard=cs["standard"], override=override, existing_native=existing)
    res["catalog_warnings"] = cs["warnings"]
    ver = None
    if authorize_write and res.get("assignable") and (res.get("chosen") or {}).get("sw_database") and res.get("selection_source") != "existing_native":
        ver = native.apply_on_copy(sw_app, sldprt_copy, res["chosen"])
    _atomic_write(out_dir / "material_resolution.json", res)
    _atomic_write(out_dir / "material_native.json", ver or {"status": res.get("status"), "note": "No native material step ran."})
    return {"resolution": res, "native": ver}


def finalize(out: Path, resolution: Optional[dict], sw_report, *, run_id: str = "", settings: Optional[dict] = None, sw_app=None) -> dict:
    """After the build: write the native verification, mass, appearance and STL sidecar files and fold the final status back into the
    resolution. Returns the summary stored in ir_report.json. Never raises."""
    out = Path(out)
    try:
        if resolution is None:
            return {}
        ver = getattr(sw_report, "material", None) if sw_report is not None else None
        status = resolution.get("status")
        if ver and ver.get("status") in ("assigned_verified", "assignment_failed"):
            status = ver["status"]
        if ver and ver.get("status") == "assigned_verified" and sw_app is not None and getattr(sw_report, "sldprt", None):
            # the spec's close/reopen proof: read the material back from the SAVED file
            ch0 = resolution.get("chosen") or {}
            ro = native.reopen_and_read(sw_app, sw_report.sldprt, ch0.get("sw_database"))
            ver["reopen"] = ro
            name = (ro.get("material") or {}).get("name")
            if not ro.get("opened") or name != ch0.get("sw_material_name"):
                ver["status"] = status = "assignment_failed"
                ver.setdefault("errors", []).append(f"the saved file does not carry the material after reopening (read back {name!r})")
            else:
                ver["reopen_verified"] = True
        resolution = dict(resolution, status=status)
        _atomic_write(out / "material_resolution.json", resolution)
        _atomic_write(out / "material_native.json", ver or {"status": status, "note": "No native material step ran."})
        ch = resolution.get("chosen") or {}
        verified = bool(ver and ver.get("status") == "assigned_verified")
        nm = (ver or {}).get("mass") or {}
        mi = massmod.mass_info(volume_m3=getattr(sw_report, "volume_m3", None), density_kg_m3=(ver or {}).get("density_kg_m3") or ch.get("density_kg_m3"),
                               native_mass_kg=nm.get("mass_kg"), density_verified=verified)
        stl = Path(sw_report.stl) if sw_report is not None and getattr(sw_report, "stl", None) else None
        cfg = (ver or {}).get("config") or ""
        _atomic_write(out / "appearance.json", appearance_for(resolution, ver, stl, run_id, cfg))
        side = write_sidecar(stl, resolution, ver, getattr(sw_report, "sldprt", None), cfg) if stl else None
        return {"status": status, "label": resolution.get("label"), "material_id": ch.get("material_id") if verified else None,
                "selection_source": resolution.get("selection_source"), "review_required": bool(resolution.get("review_required")) or (
                    ch and not verified), "mass_kg": mi.get("mass_kg"), "mass_available": bool(mi.get("available")),
                "sidecar": side.name if side else None, "files": list(FILES)}
    except Exception as e:      # noqa: BLE001
        log.warning("Material finalize failed: %s", e)
        return {"status": "assignment_failed", "error": f"{type(e).__name__}: {e}"}


def load_summary(part_dir: Path) -> dict:
    """What the UI shows for a part: the four JSON files that exist, plus a compact header. Missing files are simply absent."""
    part_dir = Path(part_dir)
    out: dict = {}
    for name, key in (("material_resolution.json", "resolution"), ("material_native.json", "native"), ("appearance.json", "appearance")):
        p = part_dir / name
        if p.is_file():
            try:
                out[key] = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                out[key] = None
    return out
