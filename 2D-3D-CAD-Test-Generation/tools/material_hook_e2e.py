"""3D -> 2D material hook (M03) against REAL SOLIDWORKS: existing material kept, conflict reported, explicit override applied on a COPY.

    PYTHONUTF8=1 python tools/material_hook_e2e.py --src-part <part.SLDPRT built with an MTI grade> --out <dir>

Needs MTI USA Materials.sldmat (config/mti/ or $MTI_MATERIALS_PATH). The source part is never opened for writing (its SHA-256 is
checked before and after); every write goes to a copy under --out. Nothing here makes an API call.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE))


def sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src-part", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--existing-expected", default="", help="material name the source part is known to carry (checked)")
    a = ap.parse_args()
    from pipeline.ir_pipeline import connect_sw
    from pipeline.materials import native, runner

    sw = connect_sw()
    app = sw[0] if isinstance(sw, tuple) else sw
    cs = runner.build_catalogs(native_dir=a.out / "matdb")
    if cs["company"] is None or cs["company"].catalog_id != "mti-usa":
        print("BLOCKED: the MTI library is not available", cs["warnings"])
        return 2
    a.out.mkdir(parents=True, exist_ok=True)
    before = sha(a.src_part)
    rows = []

    def copy(name: str) -> Path:
        d = a.out / name
        d.mkdir(parents=True, exist_ok=True)
        dst = d / f"{a.src_part.stem}__{name}{a.src_part.suffix}"      # unique titles: SolidWorks resolves references by NAME, so a copy named like another open part can be pinned by it
        shutil.copyfile(a.src_part, dst)
        return dst

    # what the source part carries (read from a copy: the source stays untouched)
    probe = copy("probe")
    ro = native.reopen_and_read(app, probe, cs["company"].records[0].sw_database)
    existing = {"name": (ro.get("material") or {}).get("name"), "database": (ro.get("material") or {}).get("database")}
    rows.append({"case": "read existing material", "existing": existing, "opened": ro.get("opened"), "errors": ro.get("errors")})
    if a.existing_expected and existing["name"] != a.existing_expected:
        rows[-1]["error"] = f"expected {a.existing_expected!r}"

    # 1. reference drawing agrees -> kept, nothing written
    c1 = copy("keep")
    r1 = runner.apply_to_output_copy(app, c1, a.out / "keep", existing=existing, reference_text=existing["name"], catalogs=cs, authorize_write=True)
    rows.append({"case": "reference agrees: existing kept", "status": r1["resolution"]["status"], "native": r1["native"], "copy_sha_unchanged": sha(c1) == before})

    # 2. reference drawing says something else -> conflict, nothing written
    other = "6061-T6" if existing["name"] != "6061-T6" else "AISI 1018"
    c2 = copy("conflict")
    r2 = runner.apply_to_output_copy(app, c2, a.out / "conflict", existing=existing, reference_text=other, catalogs=cs, authorize_write=True)
    rows.append({"case": "reference disagrees: conflict reported", "status": r2["resolution"]["status"], "reasons": r2["resolution"].get("review_reasons"),
                 "native": r2["native"], "copy_sha_unchanged": sha(c2) == before})

    # 3. explicit override -> assigned on the COPY, saved, reopened and read back; source untouched
    target = next(r for r in cs["company"].records if r.label == other)
    c3 = copy("override")
    r3 = runner.apply_to_output_copy(app, c3, a.out / "override", existing=None, reference_text="", catalogs=cs, authorize_write=True,
                                     override={"material_id": target.id, "reason": "M03 hook test: explicit replacement on the output copy", "user": "qa"})
    n3 = r3["native"] or {}
    rows.append({"case": "explicit override on the copy", "status": r3["resolution"]["status"], "selection_source": r3["resolution"].get("selection_source"),
                 "native_status": n3.get("status"), "reopen_verified": n3.get("reopen_verified"), "readback": (n3.get("reopen") or {}).get("material"),
                 "mass_kg": (n3.get("mass") or {}).get("mass_kg"), "bodies": n3.get("bodies"), "errors": n3.get("errors"),
                 "copy_changed": sha(c3) != before})

    # 4. a non-MTI existing material is preserved (no override): simulated with the name SOLIDWORKS' own library uses
    r4 = runner.apply_to_output_copy(app, copy("foreign"), a.out / "foreign", existing={"name": "Plain Carbon Steel", "database": "SOLIDWORKS Materials"},
                                     reference_text="", catalogs=cs, authorize_write=True)
    rows.append({"case": "non-MTI existing material preserved", "status": r4["resolution"]["status"], "native": r4["native"]})

    after = sha(a.src_part)
    rep = {"source": a.src_part.name, "source_sha256_before": before, "source_sha256_after": after, "source_untouched": before == after, "cases": rows}
    (a.out / "material_hook_report.json").write_text(json.dumps(rep, indent=2, default=str), encoding="utf-8")
    print(json.dumps(rep, indent=2, default=str))
    return 0 if rep["source_untouched"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
