#!/usr/bin/env python3
"""Survey MTI's own models for materials and weldment features ($0, read-only).

Answers, from MTI's SLDPRTs themselves, the two questions the 2026-11-24 plan needs before
material assignment and weldment features can be built:

- **Materials:** the material name and material database (``.sldmat``) on each part, and on
  each body of a multi-body part.
- **Weldments:** which weldment feature types MTI uses (Weldment, Structural Member, Trim/Extend,
  End Cap, ...), the profile file each structural member uses (its path shows where MTI's
  weldment profile library lives), and the cut-list folders with their properties.

For every part folder given, opens ``<out>/<part>/source/*.SLDPRT`` (a downloaded COPY; the
Google Drive original is never touched), reads, and closes it. Nothing is saved to the model.

    python mti_survey.py --out ./output SB18966 SB18461 A05051E ...
    python mti_survey.py --out ./output --all          # every <out>/<part>/source/*.SLDPRT

Writes ``<out>/_mti_survey/survey.json`` (one row per part) and ``summary.json`` (materials,
databases, feature types, profile paths, counted). Both hold MTI information: local only,
never commit (gitignored).

WINDOWS + SOLIDWORKS ONLY. Open models only in a SolidWorks session that is already up (E025).

Every SolidWorks call here is a read. The members used beyond ``mti_groundtruth.py``
(``GetMaterialPropertyName2``, ``IBody2.GetMaterialPropertyName``, ``IFeature.GetDefinition``,
``IStructuralMemberFeatureData.WeldmentProfilePath``, ``IFeature.CustomPropertyManager``,
``ICustomPropertyManager.GetNames``/``Get6``) are not yet verified live (rule 1): each is wrapped,
and a failure is recorded in the row's ``errors`` instead of stopping the survey. Fix or replace
any member that fails, and log it in the error log, before the builder relies on it.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from mti_groundtruth import OPEN_SILENT_READONLY, SW_DOC_PART

# Feature type names (IFeature.GetTypeName2) of interest. "seen" = in the live trees of MTI's
# weldment models (survey 2026-11-24: A06496E, SB12108, SB18461, SB18956, SB18966); "?" = expected,
# not seen yet (none of those models has one). The survey's raw `feature_types` list is the truth.
WELDMENT_TYPES = {
    "WeldmentFeature": "weldment",            # seen (5)
    "WeldMemberFeat": "structural member",    # seen (SB18956)
    "EndCap": "end cap",                      # seen (SB18956); not "EndCapFeat"
    "CutListFolder": "cut list folder",       # seen (4)
    "WeldBeadFeat": "weld bead",              # seen (A06496E; MTI: generally avoid)
    "CosmeticWeldCutList": "weld folder",     # seen (SB18966): the cosmetic welds' cut-list folder
    "WeldCornerFeat": "trim/extend",          # ?
    "GussetFeat": "gusset",                   # ? (MTI: generally avoid)
    "WeldmentTableFeat": "weldment table",    # ?
    "SubWeldFolder": "cut list folder",       # ?
}


def _call(errors: list[str], what: str, fn):
    """Run one unverified read; record a failure instead of raising."""
    try:
        return fn()
    except Exception as e:  # unverified COM member: keep surveying
        errors.append(f"{what}: {type(e).__name__}: {e}"[:200])
        return None


def _name_and_db(res) -> tuple[str, str]:
    """``GetMaterialPropertyName2`` returns the name and the database by reference; pywin32 gives
    a (name, database) tuple, late binding sometimes only the name."""
    if isinstance(res, tuple):
        return (str(res[0] or ""), str(res[1] or "") if len(res) > 1 else "")
    return (str(res or ""), "")


def _props(errors: list[str], feat) -> dict[str, str]:
    """Cut-list folder properties (``ICustomPropertyManager``): name -> resolved value."""
    from pipeline.solidworks_builder import typed
    # typed: late-bound GetNames / Get6 failed on every cut list (verified live 2026-11-24, E044)
    mgr = _call(errors, "CustomPropertyManager",
                lambda: typed(feat.CustomPropertyManager, "ICustomPropertyManager"))
    if mgr is None:
        return {}
    names = _call(errors, "GetNames", lambda: mgr.GetNames()) or ()
    out: dict[str, str] = {}
    for n in names:
        res = _call(errors, f"Get6({n})", lambda n=n: mgr.Get6(n, False))
        if isinstance(res, tuple) and len(res) >= 3:
            out[str(n)] = str(res[2] or res[1] or "")   # (ret, value, resolved, ...)
    return out


def survey(app, model: Path) -> dict:
    from pipeline.solidworks_builder import _g, typed
    path = str(model.resolve())
    res = typed(app, "ISldWorks").OpenDoc6(path, SW_DOC_PART, OPEN_SILENT_READONLY, "", 0, 0)
    doc = res[0] if isinstance(res, tuple) else res
    if doc is None and isinstance(res, tuple) and res[1] == 65536:   # already open
        doc = app.GetOpenDocumentByName(path)
    if doc is None:
        return {"model": model.name, "error": f"could not open: {res}"}
    from win32com.client.dynamic import Dispatch
    doc = Dispatch(doc._oleobj_)
    errors: list[str] = []
    try:
        row: dict = {"model": model.name, "errors": errors}
        config = str(_call(errors, "ConfigurationManager", lambda: doc.ConfigurationManager.ActiveConfiguration.Name) or "")
        row["configuration"] = config
        # IPartDoc, typed: the late-bound call on the model failed on every part (the database
        # is an out-parameter; verified live 2026-11-24, E044)
        part = typed(doc, "IPartDoc")
        row["material"], row["material_db"] = _name_and_db(
            _call(errors, "GetMaterialPropertyName2", lambda: part.GetMaterialPropertyName2(config)))
        bodies = part.GetBodies2(0, False) or ()
        row["bodies"] = []
        for b in bodies:
            # an empty name: the body uses the part's material
            name, db = _name_and_db(_call(errors, "IBody2.GetMaterialPropertyName",
                                          lambda b=b: typed(b, "IBody2").GetMaterialPropertyName(config)))
            row["bodies"].append({"name": str(_call(errors, "IBody2.Name", lambda b=b: b.Name) or ""),
                                  "material": name, "material_db": db})
        types, members, cutlists = [], [], []
        f = _g(doc, "FirstFeature")
        while f is not None:
            tf = typed(f, "IFeature")
            t = tf.GetTypeName2()
            types.append(t)
            if t == "WeldMemberFeat":
                # IStructuralMemberFeatureData has no Standard / Type (sldworks.tlb): they are the
                # profile path's folders, <library>\<standard>\<type>\<size>.sldlfp (E044)
                data = _call(errors, "GetDefinition",
                             lambda tf=tf: typed(tf.GetDefinition(), "IStructuralMemberFeatureData"))
                path = str(_call(errors, "WeldmentProfilePath", lambda: data.WeldmentProfilePath) or "") if data else ""
                bits = path.replace("\\", "/").split("/")
                members.append({
                    "feature": tf.Name,
                    "profile_path": path,
                    "standard": bits[-3] if len(bits) >= 3 else "",
                    "type": bits[-2] if len(bits) >= 2 else "",
                    "size": bits[-1].rsplit(".", 1)[0] if path else "",
                    "corner_treatment": _call(errors, "CornerTreatmentType", lambda: data.CornerTreatmentType) if data else None,
                    "transfer_material": _call(errors, "TransferMaterial", lambda: data.TransferMaterial) if data else None,
                })
            elif t in ("CutListFolder", "SubWeldFolder"):
                cutlists.append({"folder": tf.Name, "properties": _props(errors, Dispatch(f._oleobj_))})
            f = tf.GetNextFeature()
        row["feature_types"] = types
        row["weldment_features"] = sorted({WELDMENT_TYPES[t] for t in types if t in WELDMENT_TYPES})
        row["structural_members"] = members
        row["cut_lists"] = cutlists
        return row
    finally:
        app.CloseDoc(_g(doc, "GetTitle"))


def summarize(rows: list[dict]) -> dict:
    """Counts across the survey: what MTI uses, and where its libraries live. Pure Python."""
    materials: Counter = Counter()
    databases: Counter = Counter()
    weld_types: Counter = Counter()
    profile_dirs: Counter = Counter()
    profiles: Counter = Counter()
    corners: Counter = Counter()
    cutlist_props: Counter = Counter()
    errors: Counter = Counter()
    for r in rows:
        mats = {(b.get("material") or "", b.get("material_db") or "") for b in r.get("bodies", [])}
        mats.add((r.get("material") or "", r.get("material_db") or ""))
        for name, db in mats:
            if name:
                materials[name] += 1
            if db:
                databases[db] += 1
        weld_types.update(r.get("weldment_features", []))
        for m in r.get("structural_members", []):
            p = (m.get("profile_path") or "").replace("\\", "/")
            if p:
                profile_dirs[p.rsplit("/", 2)[0] if p.count("/") >= 2 else p] += 1
                profiles["/".join(x for x in (m.get("standard"), m.get("type"), m.get("size")) if x)] += 1
            if m.get("corner_treatment") is not None:
                corners[str(m["corner_treatment"])] += 1
        for c in r.get("cut_lists", []):
            cutlist_props.update(c.get("properties", {}).keys())
        for e in r.get("errors", []):
            errors[e.split(":", 1)[0]] += 1
    return {
        "models": len(rows),
        "parts": len({r.get("part") for r in rows}),
        "parts_with_material": sum(1 for r in rows if r.get("material")),
        "weldment_parts": sum(1 for r in rows if r.get("weldment_features")),
        "materials": dict(materials.most_common()),
        "material_databases": dict(databases.most_common()),
        "weldment_feature_types": dict(weld_types.most_common()),
        "profile_library_dirs": dict(profile_dirs.most_common()),
        "member_profiles": dict(profiles.most_common()),
        "member_corner_treatments": dict(corners.most_common()),   # swSolidCornerType_e values
        "cut_list_properties": dict(cutlist_props.most_common()),
        "unverified_call_failures": dict(errors.most_common()),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("parts", nargs="*")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--all", action="store_true", help="every <out>/<part>/source with a SLDPRT")
    args = ap.parse_args()
    parts = list(args.parts)
    if args.all:
        parts += sorted(p.parent.parent.name for p in args.out.glob("*/source/*.[Ss][Ll][Dd][Pp][Rr][Tt]"))
    parts = list(dict.fromkeys(parts))
    if not parts:
        ap.error("give part names or --all")
    from pipeline.solidworks_builder import connect_to_solidworks
    app = connect_to_solidworks()
    rows = []
    for part in parts:
        src = args.out / part / "source"
        # one list: on Windows the two patterns match the same files (each model was surveyed twice)
        models = sorted({m.resolve() for m in [*src.glob("*.SLDPRT"), *src.glob("*.sldprt")]})
        if not models:
            print(f"{part}: no SLDPRT in {src}")
            continue
        for model in models:   # family folders hold several models
            try:
                row = survey(app, model)
            except Exception as e:  # one bad model must not stop the survey
                row = {"model": model.name, "error": f"{type(e).__name__}: {e}"[:300]}
            row["part"] = part
            rows.append(row)
            print(json.dumps({k: row.get(k) for k in ("part", "model", "material", "material_db", "weldment_features", "error")}))
    dest = args.out / "_mti_survey"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "survey.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    summary = summarize(rows)
    (dest / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
