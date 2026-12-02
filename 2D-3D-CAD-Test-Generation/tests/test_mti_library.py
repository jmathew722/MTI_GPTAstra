"""MTI USA Materials.sldmat: catalog import (M01), resolution rules (M04), swatch fallbacks (M06), sidecar binding, no prices.

The library is confidential and gitignored (config/mti/); these tests skip when it is not on the machine, and a synthetic mini-library
covers the parser rules everywhere.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from pipeline.materials import catalog as cat
from pipeline.materials import resolver, runner
from pipeline.materials.extraction import MaterialEvidence, MaterialExtraction

REAL = cat.MTI_LIB_DEFAULT
INPUT_COPY = Path(__file__).resolve().parents[2] / "SolidFlow_Implementation" / "inputs" / cat.MTI_LIB_NAME
LIB_SHA256 = "58f238ca54368371941da287d5b60a0b5d03129b1fa6dc077c05ea0aba4ec515"


def _real() -> Path:
    for p in (REAL, INPUT_COPY):
        if p.is_file():
            return p
    pytest.skip("MTI USA Materials.sldmat is not on this machine (confidential, gitignored)")


def ex(text, status="specified", **kw):
    return MaterialExtraction(status=status, raw_text=text, normalized_candidate=text,
                              evidence=[MaterialEvidence(page=1, region="title_block", quote=text)], **kw)


SYN = """<?xml version="1.0" encoding="UTF-8"?>
<mstns:materials xmlns:mstns="http://www.solidworks.com/sldmaterials" xmlns:sldcolorswatch="http://www.solidworks.com/sldcolorswatch">
<classification name="Steel - Carbon">
<material name="AISI 1018"><swatchcolor RGB="a6a6a4"><sldcolorswatch:Optical Shininess="0.5" Transparency="0"/></swatchcolor>
<physicalproperties><DENS value="7870"/></physicalproperties></material>
<material name="1018/1020"><swatchcolor RGB="a6a6a4"/><physicalproperties><DENS value="7870"/></physicalproperties></material>
<material name="ASTM A36 STEEL"><physicalproperties><DENS value="7850"/></physicalproperties></material>
<material name="PURCHASED"><swatchcolor RGB="c6c6d1"/><physicalproperties><DENS value="7850"/></physicalproperties></material>
<material name="SAE J-525B HYD. TUBING "><physicalproperties><DENS value="7850"/></physicalproperties></material>
<material name="4130 OR 8620"><swatchcolor RGB="c6c6d1"/><physicalproperties><DENS value="7850"/></physicalproperties></material>
</classification>
<classification name="Aluminum">
<material name="6061-T6"><swatchcolor RGB="DDDDE3"/><physicalproperties><DENS value="2700"/></physicalproperties></material>
</classification>
</mstns:materials>
"""


@pytest.fixture()
def syn(tmp_path):
    p = tmp_path / "syn.sldmat"
    p.write_text(SYN, encoding="utf-8")
    return cat.load_sldmat(p, source="company", catalog_id="syn")


# ------------------------------------------------------------------ M01: the real catalog

def test_m01_real_library_counts_names_and_hash():
    p = _real()
    c = cat.load_sldmat(p, source="company", catalog_id="mti-usa")
    assert c.sha256 == LIB_SHA256 == hashlib.sha256(p.read_bytes()).hexdigest()
    assert len(c.records) == 139 and not c.rejected
    assert len({r.classification for r in c.records}) == 11
    names = [r.sw_material_name for r in c.records]
    assert len(set(names)) == 139
    assert "SAE J-525B HYD. TUBING " in names                      # the trailing space is part of the exact name
    inv = json.loads((p.parent / "material_inventory.json").read_text(encoding="utf-8")) if (p.parent / "material_inventory.json").is_file() else None
    if inv:
        assert [m["name"] for cl in inv["classifications"] for m in cl["materials"]] == names     # same order, byte-exact names


def test_m06_the_five_records_without_a_swatch_use_a_labelled_fallback():
    c = cat.load_sldmat(_real(), source="company", catalog_id="mti-usa")
    fb = sorted(r.label for r in c.records if r.swatch["fallback"])
    assert fb == sorted(["ASTM A36 STEEL", "AISI 1144 FATIGUE-PROOF STL", "SAE J-525B HYD. TUBING", "316 STAINLESS STEEL", "Ti-6Al-4V"])
    assert all(r.appearance["source"] == "class_fallback" for r in c.records if r.swatch["fallback"])
    assert all(r.appearance["source"] == "swatch" for r in c.records if not r.swatch["fallback"])


def test_mti_library_loader_uses_env_path_and_installs_a_hash_verified_copy(tmp_path, monkeypatch):
    monkeypatch.setenv(cat.MTI_LIB_ENV, str(_real()))
    c = cat.load_mti_library(tmp_path)
    assert c.catalog_id == "mti-usa" and len(c.records) == 139
    copy = Path(c.records[0].sw_database)
    assert copy.parent.name == "mti" and hashlib.sha256(copy.read_bytes()).hexdigest() == LIB_SHA256     # verbatim bytes
    monkeypatch.setenv(cat.MTI_LIB_ENV, str(tmp_path / "nope.sldmat"))
    assert cat.load_mti_library(tmp_path) is None                  # explicit path wins; no silent fallback


# ------------------------------------------------------------------ parser rules (synthetic, run everywhere)

def test_names_keep_trailing_spaces_but_display_is_stripped(syn):
    r = next(x for x in syn.records if x.label == "SAE J-525B HYD. TUBING")
    assert r.sw_material_name == "SAE J-525B HYD. TUBING " and r.id.endswith("TUBING")
    assert len(syn.records) == 7 and len({x.classification for x in syn.records}) == 2


def test_doctype_and_entities_are_refused(tmp_path):
    p = tmp_path / "evil.sldmat"
    p.write_text('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><materials/>', encoding="utf-8")
    with pytest.raises(cat.CatalogError):
        cat.load_sldmat(p, source="company")


def test_swatch_and_shininess_drive_the_appearance(syn):
    r = next(x for x in syn.records if x.label == "AISI 1018")
    assert r.appearance["color"] == "#A6A6A4" and r.appearance["source"] == "swatch" and r.swatch["optical"]["shininess"] == 0.5
    assert r.appearance["roughness"] == pytest.approx(0.65)
    a36 = next(x for x in syn.records if x.label == "ASTM A36 STEEL")
    assert a36.swatch["fallback"] and a36.appearance["source"] == "class_fallback"


# ------------------------------------------------------------------ M04: no silent substitution

def test_exact_name_matches_and_is_assignable(syn):
    res = resolver.resolve(ex("AISI 1018"), company=syn)
    assert res["status"] == "matched" and res["assignable"] and res["chosen"]["sw_material_name"] == "AISI 1018"
    assert "price_per_kg" not in res["chosen"] and "currency" not in res["chosen"]


@pytest.mark.parametrize("text", ["PURCHASED", "4130 OR 8620"])
def test_placeholders_and_alternatives_need_an_explicit_choice(syn, text):
    res = resolver.resolve(ex(text), company=syn)
    assert res["status"] == "ambiguous" and not res["assignable"] and res["review_required"] and res["needs_confirmation"]["reason"]


def test_a_bare_grade_is_not_fuzzy_matched_to_a_neighbour(syn):
    res = resolver.resolve(ex("1019"), company=syn)
    assert res["status"] == "unmatched" and not res["assignable"] and res["chosen"] is None
    assert all(s["auto_assignable"] is False for s in res["suggestions"])        # suggestions never assign


def test_unknown_material_is_never_replaced_by_generic_steel(syn):
    res = resolver.resolve(ex("UNOBTAINIUM 9000"), company=syn, demo=cat.load_demo())
    assert res["status"] == "unmatched" and res["chosen"] is None and not res["assignable"]


def test_standard_prefix_alias_is_unique(syn):
    assert syn.by_id("syn:AISI 1018").aliases == ["1018"]
    hit = resolver.resolve(ex("1018"), company=syn)             # '1018' IS an approved alias of 'AISI 1018' (not of '1018/1020')
    assert hit["status"] == "matched" and hit["chosen"]["sw_material_name"] == "AISI 1018"
    assert resolver.resolve(ex("SEE NOTE"), company=syn)["status"] == "not_specified"     # a bare note is 'no material', never a grade


def test_explicit_override_of_a_placeholder_is_allowed_and_labelled(syn):
    res = resolver.resolve(ex("SEE NOTE"), company=syn, override={"material_id": "syn:AISI 1018", "reason": "per PO 123", "user": "qa"})
    assert res["status"] == "override_pending" and res["selection_source"] == "manual_override" and res["review_required"]


# ------------------------------------------------------------------ precedence: existing native material (3D -> 2D)

def test_existing_native_material_in_library_is_kept(syn):
    res = resolver.resolve(None, company=syn, existing_native={"name": "6061-T6", "database": "MTI USA Materials"})
    assert res["status"] == "existing_native" and res["chosen"]["sw_material_name"] == "6061-T6" and res["selection_source"] == "existing_native"


def test_existing_native_material_outside_the_library_is_preserved(syn):
    res = resolver.resolve(None, company=syn, existing_native={"name": "Plain Carbon Steel", "database": "SOLIDWORKS Materials"})
    assert res["status"] == "not_in_library" and not res["assignable"] and res["chosen"] is None


def test_existing_native_found_only_in_the_standard_library_is_not_mti_and_is_preserved(syn):
    std = cat.Catalog(catalog_id="sw-standard", source="standard", records=[cat.MaterialRecord(
        id="sw-standard:Plain Carbon Steel", label="Plain Carbon Steel", density_kg_m3=7800, sw_material_name="Plain Carbon Steel", source="standard")])
    res = resolver.resolve(None, company=syn, standard=std, existing_native={"name": "Plain Carbon Steel", "database": "SOLIDWORKS Materials"})
    assert res["status"] == "not_in_library" and res["chosen"] is None and not res["assignable"]


def test_existing_native_vs_reference_drawing_conflict_is_reported_not_resolved(syn):
    res = resolver.resolve(ex("AISI 1018"), company=syn, existing_native={"name": "6061-T6", "database": "x"})
    assert res["status"] == "conflict" and res["review_required"] and not res["assignable"]
    assert "6061-T6" in res["review_reasons"][0] and "AISI 1018" in res["review_reasons"][0]


# ------------------------------------------------------------------ sidecar bound to the STL

def test_sidecar_binds_to_stl_and_native_hashes(syn, tmp_path):
    res = resolver.resolve(ex("AISI 1018"), company=syn)
    stl = tmp_path / "p.stl"
    stl.write_bytes(b"solid x\nendsolid x\n")
    sld = tmp_path / "p.SLDPRT"
    sld.write_bytes(b"native-bytes")
    ver = {"status": "assigned_verified", "actual": {"name": "AISI 1018", "database": "syn"}, "reopen_verified": True,
           "reopen": {"material": {"name": "AISI 1018", "database": "syn"}}, "mass": {"mass_kg": 1.0}, "config": "Default"}
    side = runner.write_sidecar(stl, res, ver, sld, "Default")
    assert side.name == "p.material.json"
    d = json.loads(side.read_text(encoding="utf-8"))
    assert d["stl"]["sha256"] == hashlib.sha256(stl.read_bytes()).hexdigest() and d["native"]["sha256"] == hashlib.sha256(sld.read_bytes()).hexdigest()
    assert d["material"]["name"] == "AISI 1018" and d["material"]["verified"] and d["material"]["readback"]["reopen_verified"]
    assert d["appearance"]["color"] == "#A6A6A4" and d["appearance"]["source"] == "swatch" and not d["appearance"]["fallback"]
    stl.write_bytes(b"solid y\nendsolid y\n")                     # a changed STL no longer matches the sidecar's hash
    assert json.loads(side.read_text(encoding="utf-8"))["stl"]["sha256"] != hashlib.sha256(stl.read_bytes()).hexdigest()


def test_unverified_material_gets_a_neutral_labelled_sidecar(syn, tmp_path):
    res = resolver.resolve(ex("AISI 1018"), company=syn)
    stl = tmp_path / "q.stl"
    stl.write_bytes(b"solid x\nendsolid x\n")
    d = json.loads(runner.write_sidecar(stl, res, {"status": "assignment_failed"}, None).read_text(encoding="utf-8"))
    assert d["material"]["verified"] is False and d["material"]["name"] is None
    assert d["appearance"]["source"] == "neutral" and "not verified" in d["appearance"]["caption"]


def test_fallback_appearance_is_labelled_in_the_sidecar(syn, tmp_path):
    res = resolver.resolve(ex("ASTM A36 STEEL"), company=syn)
    stl = tmp_path / "r.stl"
    stl.write_bytes(b"solid x\nendsolid x\n")
    d = json.loads(runner.write_sidecar(stl, res, {"status": "assigned_verified"}, None).read_text(encoding="utf-8"))
    assert d["appearance"]["fallback"] is True and d["appearance"]["source"] == "class_fallback" and "no swatch" in d["appearance"]["caption"]


# ------------------------------------------------------------------ 3D -> 2D hook without SolidWorks

def test_apply_to_output_copy_reports_conflict_and_never_writes(syn, tmp_path):
    out = runner.apply_to_output_copy(None, tmp_path / "copy.SLDPRT", tmp_path / "o", existing={"name": "6061-T6", "database": "x"},
                                      reference_text="AISI 1018", catalogs={"company": syn, "demo": None, "standard": None, "warnings": []},
                                      authorize_write=True)
    assert out["resolution"]["status"] == "conflict" and out["native"] is None
    assert (tmp_path / "o" / "material_resolution.json").is_file()
