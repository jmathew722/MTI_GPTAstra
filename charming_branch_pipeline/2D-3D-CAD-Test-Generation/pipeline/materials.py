"""Material assignment: printed MATERIAL text -> a SolidWorks library entry -> the part.

Spec: docs/superpowers/specs/2026-11-29-material-assignment-design.md (Track 4).

* :func:`normalize` turns printed text ("4140 P.H.T. [R/C 28-34]", "1018 C.R.S.", "T.S.- A2")
  into a lookup key ("4140", "1018 CRS", "A2") and keeps heat-treat / hardness / gauge text
  as a note. Deterministic: no model call.
* :func:`lookup` finds the key in MTI's mapping (``config/mti/materials.local.json``,
  gitignored, ``MTI_MATERIALS_PATH`` overrides; MTI-confidential), then in :data:`GENERIC`,
  which maps to names in SolidWorks' standard "SolidWorks Materials" library (read from
  SolidWorks 2025's ``solidworks materials.sldmat``). Grades that library lacks map to a
  stated stand-in (``substitute``), reported as a finding.
* Unmapped text, "SEE NOTE" and alternatives ("4130 OR 8630") are a ``material_unmapped``
  finding and no material: never a guess (CLAUDE.md rule 6), never a blocked part.
* :func:`assign_in_solidworks` sets the material on an open part (and per member body on a
  weldment), reads it back and checks the mass changed. It never raises.

Reports never print MTI's database name: an MTI-table result is labelled "MTI library".

Live check on an existing part (SolidWorks already running; no API cost)::

    python -m pipeline.materials assign <part.sldprt> --material "AISI 1020" [--member A="A36"] [--save-as <copy.sldprt>]
    python -m pipeline.materials lookup "4140 P.H.T. [R/C 28-34]" "#7 GA. SHEET STEEL"
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Optional

from pipeline.ir.model import Finding

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "config" / "mti" / "materials.local.json"
SW_DATABASE = "SolidWorks Materials"   # the standard library, as MTI's models read it back (survey)
MTI_LABEL = "MTI library"
SEE_NOTE = "SEE NOTE"

# swBodyMaterialApplicationError_e (SolidWorks constants type library 33): NoError is 1, not 0.
BODY_MATERIAL_NO_ERROR = 1

# --------------------------------------------------------------------------- #
# generic table: SolidWorks' standard library ("SolidWorks Materials")
# --------------------------------------------------------------------------- #
# Every name below was read from SolidWorks 2025's ``solidworks materials.sldmat`` on the dev
# machine (2026-11-29). ``substitute``: the printed grade is not in that library; the entry is
# the stated stand-in (density within ~2 %: steel 7700-7900 kg/m^3), and a finding says so.
# (printed variants, name, substitute, reason)
_GENERIC_ROWS: list[tuple[tuple[str, ...], str, bool, str]] = [
    (("1020",), "AISI 1020", False, ""),
    (("1020 CRS",), "AISI 1020 Steel, Cold Rolled", False, ""),
    (("1010", "1010 HRS"), "AISI 1010 Steel, hot rolled bar", False, ""),
    (("1015",), "AISI 1015 Steel, Cold Drawn (SS)", False, ""),
    (("1035",), "AISI 1035 Steel (SS)", False, ""),
    (("1045",), "AISI 1045 Steel, cold drawn", False, ""),
    (("4130",), "AISI 4130 Steel, normalized at 870C", False, "condition not printed: the normalized entry"),
    (("4340",), "AISI 4340 Steel, normalized", False, "condition not printed: the normalized entry"),
    (("A36",), "ASTM A36 Steel", False, ""),
    (("A2",), "AISI Type A2 Tool Steel", False, ""),
    (("304", "304 STAINLESS"), "AISI 304", False, ""),
    (("6061",), "6061 Alloy", False, ""),
    (("6061 T6",), "6061-T6 (SS)", False, ""),
    (("DUCTILE IRON",), "Ductile Iron", False, ""),
    (("GRAY CAST IRON", "GREY CAST IRON"), "Gray Cast Iron", False, ""),
    (("BRASS",), "Brass", False, ""),
    # stand-ins: not in SolidWorks' standard library
    (("1018",), "AISI 1020", True, "no AISI 1018 in SolidWorks Materials: the nearest plain-carbon grade"),
    (("1018 CRS", "CRS"), "AISI 1020 Steel, Cold Rolled", True,
     "no AISI 1018 / cold-rolled 1018 in SolidWorks Materials: cold-rolled 1020"),
    (("HRS", "1018 HRS", "1020 HRS"), "Plain Carbon Steel", True, "hot-rolled steel, grade not in the library"),
    (("MILD STEEL",), "Plain Carbon Steel", True, "mild steel: SolidWorks' plain carbon steel"),
    (("4140", "4150", "8620", "4140 ALLOY"), "Alloy Steel", True,
     "grade not in SolidWorks Materials: SolidWorks' generic alloy steel"),
    (("SHEET STEEL", "STEEL SHEET"), "1023 Carbon Steel Sheet (SS)", True,
     "sheet steel, grade not printed: SolidWorks' carbon steel sheet"),
]


@dataclass(frozen=True)
class Material:
    printed: str
    key: str
    database: str
    name: str
    source: str               # "mti" | "generic"
    substitute: bool = False
    reason: str = ""
    note: str = ""            # heat treatment / hardness / gauge, as printed
    placeholder: bool = False  # a library entry standing for "SEE NOTE", "PURCHASED", ...

    @property
    def label(self) -> str:
        """For reports: never MTI's database name."""
        return f"{self.name} ({MTI_LABEL if self.source == 'mti' else self.database})"


# --------------------------------------------------------------------------- #
# normalizer
# --------------------------------------------------------------------------- #
_NOTE_PATTERNS = [
    r"\b(?:R\s*/\s*C|HRC|RC|ROCKWELL\s*C?)\s*\d+(?:\s*[-–]\s*\d+)?",          # hardness
    r"\bP\.?\s*H\.?\s*T\b\.?",                                                 # pre-heat-treated
    r"\bPRE[- ]?HARD(?:ENED)?\b",
    r"\bHEAT[- ]?TREAT(?:ED|MENT)?\b",
    r"\bH\.\s*T\.",
    r"\b(?:NORMALI[SZ]ED?|ANNEALED|STRESS[- ]RELIEVED?|CASE[- ]HARDEN(?:ED)?|CARBURI[SZ]ED?"
    r"|THRU[- ]HARDEN(?:ED)?|HARDENED|QUENCHED(?:\s*(?:&|AND)\s*TEMPERED)?|Q\s*&\s*T)\b",
    r"#\s*\d+\s*GA(?:UGE)?\b\.?|\b\d+\s*GA(?:UGE)?\b\.?",                    # sheet gauge
    r"\bHT\b",                                                                 # "HT 4140" = heat treated
]
_ABBREV = [
    (r"\bC\.\s*R\.\s*S\b\.?|\bCOLD[- ]ROLLED(?:\s+STEEL)?\b|\bCRS\b", " CRS "),
    (r"\bH\.\s*R\.\s*S\b\.?|\bHOT[- ]ROLLED(?:\s+STEEL)?\b|\bHRS\b", " HRS "),
    (r"\bM\.\s*S\b\.?", " MILD STEEL "),
    (r"\bT\.\s*S\b\.?", " TOOL STEEL "),
    (r"\bSTL\b\.?", " STEEL "),
    (r"\bA\.\s*I\.\s*S\.\s*I\b\.?|\bS\.\s*A\.\s*E\b\.?", " "),
    (r"\b(?:AISI|SAE|ASTM|UNS)\b", " "),
    (r"\bC(\d{4})\b", r" \1 "),            # C1020 = 1020
    (r"\bE-?(\d{4,5})\b", r" \1 "),        # E-52100 (electric-furnace prefix) = 52100
    (r"\bA-\s*(\d{2,3})\b", r" A\1 "),     # A-500 = A500 (ASTM designations)
]
_GRADE = re.compile(r"^(?:\d{3,5}|A\d{1,3})$")
# words that name the stock shape, not the material: "1020 TUBE" is 1020 (SB18966's item C)
_FILLER_WITH_GRADE = {"STEEL", "TOOL", "BAR", "TYPE", "GRADE", "GR",
                      "TUBE", "TUBING", "PLATE", "PL", "ROUND", "RD", "FLAT", "STOCK", "SHEET", "BILLET"}


def first_clause(text: str) -> str:
    """The material itself out of an extracted sentence: the text before the first ';' or ','
    ("4140 STL.; heat treat to R/C 36-40" -> "4140 STL."), without a leading "Detail 1:" (a
    multi-detail sheet prints the part's own detail first). Line breaks are spaces."""
    s = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "")).strip()
    s = re.sub(r"^DETAIL\s*\d+\s*:\s*", "", s, flags=re.I)
    # a comma before GR / GRADE / TYPE / CLASS belongs to the material ("ASTM A500, GR C")
    s = re.split(r";|,(?!\s*(?:GR|GRADE|TYPE|CLASS)\b)|\.\s+(?=DETAIL\b)", s, maxsplit=1, flags=re.I)[0]
    return re.sub(r"\([^)]*\)?", " ", s).strip()    # "(visible parts-list entries ..." is commentary


def normalize(text: str) -> tuple[str, str]:
    """(key, note). The key is what the tables are looked up by, built from the first clause
    (:func:`first_clause`); the note keeps the heat treatment, hardness or gauge text found in
    the whole text, as printed. The grade comes first ("CRS 1018" = "1018 CRS")."""
    full = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "").upper()).strip()
    if not full:
        return "", ""
    s = first_clause(full).upper()
    if re.search(r"\bSEE\s+NOTE", s):
        return SEE_NOTE, ""
    notes: list[str] = []
    rest = full
    for pat in _NOTE_PATTERNS:   # each match leaves the text, so "P.H.T." is not also "H.T."
        for m in re.finditer(pat, rest):
            notes.append(m.group(0).strip())
        rest = re.sub(pat, " ", rest)
        s = re.sub(pat, " ", s)
    for pat, rep in _ABBREV:
        s = re.sub(pat, rep, s)
    tokens = re.sub(r"[^\w&]+", " ", s).split()
    if any(_GRADE.match(t) for t in tokens):
        tokens = [t for t in tokens if t not in _FILLER_WITH_GRADE]
        i = next(i for i, t in enumerate(tokens) if _GRADE.match(t))   # "CRS 1018" -> "1018 CRS"
        tokens = tokens[i:] + tokens[:i]
    return " ".join(tokens), "; ".join(notes)


def loose(text: str) -> str:
    """The whole printed text, compared loosely: case, punctuation and spacing ignored, STL = STEEL.
    Used to match a library entry's full name ("4140 P.H.T. [R/C 28-34]", "#10 GA. SHEET STL.")
    before the normalizer strips its condition into a note."""
    s = unicodedata.normalize("NFKC", text or "").upper()
    s = re.sub(r"\bSTL\b\.?", " STEEL ", s)
    return " ".join(re.sub(r"[^\w]+", " ", s).replace("_", " ").split())


# --------------------------------------------------------------------------- #
# tables
# --------------------------------------------------------------------------- #
# A local hit: (database, name, substitute, reason, placeholder)
Hit = tuple[str, str, bool, str, bool]


def local_path() -> Path:
    return Path(os.getenv("MTI_MATERIALS_PATH") or DEFAULT_PATH)


@lru_cache(maxsize=4)
def _load_local(path_str: str) -> tuple[dict[str, Hit], dict[str, Hit]]:
    """``{"database": "...", "entries": [{"match": [...], "exact": [...], "name": "...",
    "database"?, "substitute"?, "reason"?, "placeholder"?}]}`` -> (by normalized key, by
    :func:`loose` full text). ``match`` strings go in both; ``exact`` strings only in the second
    (an entry whose name carries a condition, an alternative or a placeholder must not take over
    the base grade's key). Empty when the file is absent."""
    p = Path(path_str)
    if not p.is_file():
        return {}, {}
    data = json.loads(p.read_text(encoding="utf-8"))
    keys: dict[str, Hit] = {}
    exact: dict[str, Hit] = {}
    for e in data.get("entries", []):
        db = e.get("database") or data.get("database") or SW_DATABASE
        hit: Hit = (db, e["name"], bool(e.get("substitute", False)), e.get("reason", ""),
                    bool(e.get("placeholder", False)))
        for printed in e.get("match", []):
            key = normalize(printed)[0]
            if key:
                keys[key] = hit
            if loose(printed):
                exact.setdefault(loose(printed), hit)
        for printed in e.get("exact", []):
            if loose(printed):
                exact.setdefault(loose(printed), hit)
    return keys, exact


def local_table() -> dict[str, Hit]:
    return _load_local(str(local_path()))[0]


def local_exact() -> dict[str, Hit]:
    return _load_local(str(local_path()))[1]


def generic_table() -> dict[str, tuple[str, str, bool, str]]:
    out: dict[str, tuple[str, str, bool, str]] = {}
    for variants, name, sub, reason in _GENERIC_ROWS:
        for v in variants:
            out[normalize(v)[0]] = (SW_DATABASE, name, sub, reason)
    return out


GENERIC = generic_table()


def lookup(text: str) -> Optional[Material]:
    """The library entry for printed text. Order: an MTI entry whose full name is the printed
    text (:func:`loose`; the entry's name carries any condition, so no note), MTI's table by
    normalized key, then the generic one. An alternative ("4130 OR 8630") or "SEE NOTE" maps only
    to an MTI entry of exactly that name (MTI's own practice); otherwise None, as for unmapped or
    empty text."""
    key, note = normalize(text)
    if not key:
        return None
    exact = local_exact()
    hit = exact.get(loose(text))
    if hit:   # the whole text is the entry's name: the entry carries any condition, so no note
        db, name, sub, reason, placeholder = hit
        return Material(text, key, db, name, "mti", sub, reason, "", placeholder)
    hit = exact.get(loose(first_clause(text)))
    if hit:   # "4140; heat treat R/C 40-45": the entry is the first clause, the rest stays a note
        db, name, sub, reason, placeholder = hit
        return Material(text, key, db, name, "mti", sub, reason, note, placeholder)
    hit = local_table().get(key) if key != SEE_NOTE else None
    if hit:   # an alternative ("4130 OR 8630 STEEL") lands here only if MTI's library has it
        db, name, sub, reason, placeholder = hit
        return Material(text, key, db, name, "mti", sub, reason, note, placeholder)
    if key == SEE_NOTE or re.search(r"\bOR\b", key):
        return None
    hit4 = GENERIC.get(key)
    if hit4:
        db, name, sub, reason = hit4
        return Material(text, key, db, name, "generic", sub, reason, note)
    grade = key.split()[0]
    if grade != key and _GRADE.match(grade):   # "1020 FOR WELDED DETAILS A": the grade it starts with
        m = lookup(grade)
        if m is not None:
            extra = f"read as {grade}; the rest of {first_clause(text)!r} is not a material"
            return Material(text, key, m.database, m.name, m.source, m.substitute, m.reason,
                            "; ".join(x for x in (note, extra) if x), m.placeholder)
    return None


def resolve(text: str, where: str = "part", feature: str = "") -> tuple[Optional[Material], list[Finding]]:
    """lookup() plus its advisory findings. Empty text gives no finding here (``mti_material``
    in the MTI review covers a part without a material)."""
    if not (text or "").strip():
        return None, []
    mat = lookup(text)
    key = normalize(text)[0]
    if mat is None:
        why = ("the drawing says SEE NOTE: read the note and set the material by hand" if key == SEE_NOTE
               else "it names alternatives: the engineer picks one" if re.search(r"\bOR\b", key)
               else "not in the material table: add it, or set the material by hand")
        return None, [Finding(severity="warning", code="material_unmapped", feature=feature,
                              message=f"{where} material {text!r} is not assigned: {why}")]
    out: list[Finding] = []
    if mat.placeholder:
        out.append(Finding(severity="warning", code="material_placeholder", feature=feature,
                           message=f"{where} material {text!r} -> {mat.label}: the library's placeholder "
                                   "entry, as in MTI's own models; the real material is in the note or "
                                   "stock list: check it"))
    if mat.substitute:
        out.append(Finding(severity="info", code="material_substitute", feature=feature,
                           message=f"{where} material {text!r} -> {mat.label}: stand-in ({mat.reason})"))
    if mat.note:
        out.append(Finding(severity="info", code="material_note", feature=feature,
                           message=f"{where} material {text!r}: {mat.note!r} kept as a note; "
                                   f"assigned the base grade {mat.label}"))
    return mat, out


def plan_findings(plan) -> list[Finding]:
    """Mapping findings for a BuildPlan's part material and each weldment member's MAT'L."""
    out = resolve(getattr(plan, "material", ""), "part")[1]
    for m in getattr(plan, "members", []) or []:
        out += resolve(m.material, f"member {m.id}", m.id)[1]
    return out


def with_drawing_material(plan, drawing_material: str):
    """The plan with ``material`` filled from the extraction when the planner left it empty, or
    replaced by it when both name the same grade and only the drawing's text carries the heat
    treatment (A05051E: plan "4140", drawing "4140; HEAT TREAT R/C 40-45"). A plan that names
    another grade keeps its own."""
    drawn = (drawing_material or "").strip()
    own = (getattr(plan, "material", "") or "").strip()
    if not drawn:
        return plan
    if own:
        (k_own, n_own), (k_drawn, n_drawn) = normalize(own), normalize(drawn)
        if not (k_own == k_drawn and n_drawn and not n_own):
            return plan
    return plan.model_copy(update={"material": drawn})


# --------------------------------------------------------------------------- #
# SolidWorks
# --------------------------------------------------------------------------- #
@dataclass
class BodyMaterial:
    body: str
    member: str
    printed: str
    material: str = ""
    status: str = ""          # assigned | unmapped | failed
    readback: str = ""
    note: str = ""


@dataclass
class MaterialReport:
    status: str = "none"      # assigned | unmapped | none | failed (never fails the build)
    printed: str = ""
    material: str = ""        # label: name (database or "MTI library")
    source: str = ""
    substitute: bool = False
    note: str = ""
    config: str = ""
    readback: str = ""
    mass_before_kg: Optional[float] = None
    mass_after_kg: Optional[float] = None
    mass_changed: Optional[bool] = None
    bodies: list[BodyMaterial] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    def summary(self) -> str:
        s = f"material: {self.status}"
        if self.material:
            s += f" {self.material}"
        if self.bodies:
            done = sum(1 for b in self.bodies if b.status == "assigned")
            s += f"; bodies {done}/{len(self.bodies)}"
        if self.mass_changed is not None:
            s += f"; mass {self.mass_before_kg:.4g} -> {self.mass_after_kg:.4g} kg"
        return s + (f" ({self.note})" if self.note else "")


def _name_db(res) -> tuple[str, str]:
    """Out-parameter reads come back as (name, database); late binding may give just the name."""
    if isinstance(res, (tuple, list)):
        return str(res[0] or ""), (str(res[1] or "") if len(res) > 1 else "")
    return str(res or ""), ""


def _db_same(a: str, b: str) -> bool:
    """A database reads back as a name or a full .sldmat path."""
    stem = lambda s: Path(s.replace("\\", "/")).stem.casefold() if s else ""   # noqa: E731
    return not a or stem(a) == stem(b)


def _reads_back(res, mat: Material) -> tuple[bool, str]:
    name, db = _name_db(res)
    return name.casefold() == mat.name.casefold() and _db_same(db, mat.database), name


def member_of(body_name: str, member_ids) -> str:
    """The member a body belongs to, from the cut-list names the compiler gives member bodies
    (``member_body_name``: "A", or "B-1", "B-2" for a quantity)."""
    for mid in member_ids:
        if body_name == mid or re.fullmatch(re.escape(mid) + r"-\d+", body_name or ""):
            return mid
    return ""


def part_mass_kg(doc, typed_fn) -> Optional[float]:
    """IModelDocExtension.GetMassProperties2(Accuracy, out Status, UseSelected): index 5 = mass
    (kg). Keyword arguments: the out parameter sits between the two inputs."""
    ext = typed_fn(doc.Extension, "IModelDocExtension")
    try:   # IModelDocExtension.CreateMassProperty -> IMassProperty.Mass (sldworks.tlb; live 2026-11-29:
        # GetMassProperties2 returned nothing usable through pywin32, so it is only the fallback)
        return float(typed_fn(ext.CreateMassProperty(), "IMassProperty").Mass)
    except Exception:  # noqa: BLE001
        pass
    try:
        r = ext.GetMassProperties2(Accuracy=1, UseSelected=False)
        arr = r[0] if isinstance(r, tuple) and len(r) == 2 and isinstance(r[0], (tuple, list)) else r
        return float(arr[5])
    except Exception:  # noqa: BLE001
        return None


def assign_in_solidworks(doc, part_text: str, member_texts: Optional[dict[str, str]] = None,
                         typed_fn: Optional[Callable[[Any, str], Any]] = None) -> MaterialReport:
    """Set the part material (``IPartDoc.SetMaterialPropertyName2``), then verify: it reads back
    (``GetMaterialPropertyName2``, E044) and the mass changes. On a weldment the part material is
    every cut-list item's MATERIAL (verified live 2026-11-29), which is MTI's practice (one material
    per weldment). ``IBody2.SetMaterialProperty`` returns NoError but changes nothing (no mass
    change, cut list unchanged, empty readback; E047), so it is not called: a member whose MAT'L
    differs from the part is reported (``material_per_member``), never a failed build. With no part
    material, members that all print the same one give it. Never raises."""
    if typed_fn is None:
        from pipeline.solidworks_builder import typed as typed_fn   # lazy: Windows + SolidWorks only
    member_texts = {k: v for k, v in (member_texts or {}).items() if (v or "").strip()}
    rep = MaterialReport(printed=part_text or "")
    mat, finds = resolve(part_text, "part")
    member_mats: dict[str, Optional[Material]] = {}
    for mid, text in member_texts.items():
        member_mats[mid], f = resolve(text, f"member {mid}", mid)
        finds += f
    rep.findings = [f"[{f.code}] {f.message}" for f in finds]
    if mat is None:   # no title-block material: one MAT'L shared by every member is the part's
        known = {m.label: m for m in member_mats.values() if m is not None}
        if len(known) == 1:   # members that print SEE NOTE etc. stay reported as unmapped
            mat = next(iter(known.values()))
            rep.findings.append(f"[material_note] part material from the members' MAT'L: {mat.label}")
    if mat is not None:
        rep.material, rep.source, rep.substitute, rep.note = mat.label, mat.source, mat.substitute, mat.note
    if mat is None and not any(member_mats.values()):
        rep.status = "unmapped" if (part_text or "").strip() or member_texts else "none"
        return rep
    try:
        rep.config = str(doc.ConfigurationManager.ActiveConfiguration.Name or "")
        rep.mass_before_kg = part_mass_kg(doc, typed_fn)
        ok = True
        if mat is not None:
            part = typed_fn(doc, "IPartDoc")
            part.SetMaterialPropertyName2(rep.config, mat.database, mat.name)
            same, rep.readback = _reads_back(part.GetMaterialPropertyName2(rep.config), mat)
            if not same:
                ok = False
                rep.note = (rep.note + "; " if rep.note else "") + f"part reads back {rep.readback!r}"
        if member_texts:
            seen: set[str] = set()
            for b in doc.GetBodies2(0, False) or ():
                bname = str(getattr(b, "Name", "") or "")
                mid = member_of(bname, member_texts)
                if not mid:
                    continue
                seen.add(mid)
                bm = member_mats.get(mid)
                row = BodyMaterial(bname, mid, member_texts[mid])
                rep.bodies.append(row)
                if bm is None:
                    row.status, row.note = "unmapped", "keeps the part material"
                    continue
                row.material = bm.label
                if mat is not None and bm.label == mat.label:
                    row.status, row.note = "assigned", "the part material"
                    continue
                # a different material per body cannot be applied through the API (E047)
                row.status, row.note = "not applied", f"part material {mat.label if mat else 'none'} applies (E047)"
                msg = (f"[material_per_member] member {mid} prints {member_texts[mid]!r} "
                       f"({bm.label}), unlike the part: not applied (E047)")
                if msg not in rep.findings:
                    rep.findings.append(msg)
            for mid in sorted(set(member_texts) - seen):
                rep.findings.append(f"[material_unmapped] member {mid}: no body named {mid} or {mid}-n "
                                    "to assign its material to")
        rep.mass_after_kg = part_mass_kg(doc, typed_fn)
        if rep.mass_before_kg is not None and rep.mass_after_kg is not None:
            rep.mass_changed = abs(rep.mass_after_kg - rep.mass_before_kg) > 1e-6 * max(abs(rep.mass_before_kg), 1e-9)
            if not rep.mass_changed:
                rep.note = (rep.note + "; " if rep.note else "") + "mass unchanged (same density as before?)"
        rep.status = ("assigned" if ok else "failed") if mat is not None else "unmapped"
    except Exception as e:  # noqa: BLE001
        rep.status = "failed"
        rep.note = (rep.note + "; " if rep.note else "") + f"{type(e).__name__}: {e}"[:300]
    return rep


def assign_plan_material(doc, plan, typed_fn=None) -> MaterialReport:
    """The plan's part material and, on a weldment, each member's MAT'L."""
    members = {m.id: m.material for m in getattr(plan, "members", []) or []} if getattr(plan, "weldment", False) else {}
    return assign_in_solidworks(doc, getattr(plan, "material", ""), members, typed_fn)


def enabled() -> bool:
    return os.getenv("MTI_ASSIGN_MATERIAL", "1").strip() not in ("0", "false", "no", "off")


# --------------------------------------------------------------------------- #
# MTI's material database (.sldmat) -> the local table
# --------------------------------------------------------------------------- #
# Library entries that stand for "look elsewhere" rather than a material (MTI prints these and
# assigns the entry of the same name; survey 2026-11-24: 2 models use "SEE NOTE").
_PLACEHOLDER = re.compile(r"^\s*(?:SEE\b|PURCHASED\b|PUR\b\.?|DEFAULT\s*$)", re.I)
# Printed forms that name a library entry without its exact text. Generic knowledge (rolling
# condition does not change the grade or its density); applied only when that entry exists.
_ALIASES: dict[str, tuple[str, ...]] = {
    "AISI 1018": ("1018 CRS", "1018 HRS"),
    "AISI 1020": ("1020 CRS", "1020 HRS"),
}
SLDMAT_ENV = "MTI_SLDMAT_PATH"


def default_sldmat() -> Optional[Path]:
    """``MTI_SLDMAT_PATH``, else the one ``.sldmat`` in ``config/mti/`` (gitignored)."""
    if os.getenv(SLDMAT_ENV):
        return Path(os.environ[SLDMAT_ENV])
    found = sorted(DEFAULT_PATH.parent.glob("*.sldmat"))
    return found[0] if len(found) == 1 else None


def read_sldmat(path: Path) -> list[dict[str, Any]]:
    """Every material in a SolidWorks material database, in file order:
    ``{"name", "classification", "density"}`` (density in kg/m^3 or None). The file is UTF-16 XML;
    ElementTree reads its encoding from the declaration."""
    import xml.etree.ElementTree as ET
    root = ET.parse(str(path)).getroot()
    out: list[dict[str, Any]] = []
    for c in root.iter("classification"):
        for m in c.findall("material"):
            d = m.find("physicalproperties/DENS")
            try:
                dens = float(d.get("value")) if d is not None else None
            except (TypeError, ValueError):
                dens = None
            out.append({"name": m.get("name") or "", "classification": c.get("name") or "", "density": dens})
    return out


def table_from_sldmat(path: Path, database: Optional[str] = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """(the ``materials.local.json`` content, a report). ``database`` defaults to the file's stem,
    which is how SolidWorks names a database (MTI's models read theirs back that way).

    An entry's own name always matches it exactly (:func:`loose`). It also takes its normalized
    key ("AISI 1020" -> "1020") unless the name carries a condition ("4140 [ANNEALED]"), names
    alternatives, is a placeholder, or the key is already taken by an earlier entry: those match
    by exact name only, so "4140 P.H.T." printed loosely still lands on the plain 4140."""
    mats = read_sldmat(path)
    db = database or Path(path).stem
    taken: dict[str, str] = {}
    entries: list[dict[str, Any]] = []
    report: dict[str, Any] = {"database": db, "materials": len(mats), "keyed": 0, "exact_only": [],
                              "collisions": [], "placeholders": [], "aliases": []}
    alias_for = {k.casefold(): v for k, v in _ALIASES.items()}
    for m in mats:
        name = m["name"].strip()
        if not name:
            continue
        key, note = normalize(name)
        e: dict[str, Any] = {"name": m["name"]}
        placeholder = bool(_PLACEHOLDER.match(name))
        if placeholder:
            e["placeholder"] = True
            report["placeholders"].append(name)
        gauge = re.match(r"^\s*#?\s*(\d+)\s*GA(?:UGE)?\b", name, re.I)
        if placeholder or note or not key or key == SEE_NOTE:
            e["exact"] = [name]
            if gauge and not placeholder:   # "7 GA. STEEL" printed for library "#7 GA. SHEET STEEL"
                n = gauge.group(1)
                e["exact"] += [f"{n} GA STEEL", f"{n} GA SHEET STEEL", f"{n} GAUGE STEEL", f"{n} GAUGE SHEET STEEL"]
            report["exact_only"].append(name)
        elif key in taken:
            e["exact"] = [name]
            report["collisions"].append({"name": name, "key": key, "kept": taken[key]})
        else:
            taken[key] = name
            e["match"] = [name]
            report["keyed"] += 1
            for alias in alias_for.get(name.casefold(), ()):
                akey = normalize(alias)[0]
                if akey and akey not in taken:
                    taken[akey] = name
                    e["match"].append(alias)
                    report["aliases"].append(f"{alias} -> {name}")
        entries.append(e)
    data = {"_comment": f"Generated by `python -m pipeline.materials build-local` from {Path(path).name}. "
                        "MTI-confidential: never commit. Regenerate instead of editing.",
            "database": db, "entries": entries}
    return data, report


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _assign_cli(path: Path, material: str, members: dict[str, str], save_as: Optional[Path]) -> int:
    import pythoncom  # type: ignore
    import win32com.client  # type: ignore
    from win32com.client.dynamic import Dispatch

    from pipeline.solidworks_builder import _g, typed

    pythoncom.CoInitialize()
    try:   # an already-running session only: opening models right after a launch crashed it (E025)
        app = Dispatch(win32com.client.GetActiveObject("SldWorks.Application"))
    except Exception:  # noqa: BLE001
        print("SolidWorks is not running: start it, wait for it to finish loading, then re-run.")
        return 2
    res = typed(app, "ISldWorks").OpenDoc6(str(path.resolve()), 1, 1, "", 0, 0)   # part, silent
    doc = res[0] if isinstance(res, tuple) else res
    if doc is None:
        print(f"could not open {path}: {res}")
        return 2
    doc = Dispatch(doc._oleobj_)
    try:
        rep = assign_in_solidworks(doc, material, members)
        print(json.dumps(rep.to_dict(), indent=2))
        print(rep.summary())
        if save_as is not None and rep.status == "assigned":
            out = save_as.resolve()
            out.parent.mkdir(parents=True, exist_ok=True)
            doc.SaveAs3(str(out), 0, 1)
            print(f"saved a copy: {out}")
    finally:
        app.CloseDoc(_g(doc, "GetTitle"))   # the original file is never saved
    return 0 if rep.status in ("assigned", "unmapped", "none") else 1


def main(argv: Optional[list[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m pipeline.materials", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    lk = sub.add_parser("lookup", help="map printed material text (no SolidWorks)")
    lk.add_argument("text", nargs="+")
    asg = sub.add_parser("assign", help="assign a material to an existing part in a running SolidWorks")
    asg.add_argument("part", type=Path)
    asg.add_argument("--material", default="", help="part material as printed")
    asg.add_argument("--member", action="append", default=[], metavar="ID=TEXT",
                     help="weldment member material as printed (bodies named ID or ID-n)")
    asg.add_argument("--save-as", type=Path, default=None, help="save a copy here (the original is never saved)")
    bl = sub.add_parser("build-local", help="write the local MTI table from MTI's .sldmat (no SolidWorks)")
    bl.add_argument("--sldmat", type=Path, default=None,
                    help=f"MTI's material database (default: ${SLDMAT_ENV}, else the one .sldmat in config/mti/)")
    bl.add_argument("--out", type=Path, default=None, help="default: MTI_MATERIALS_PATH or config/mti/materials.local.json")
    bl.add_argument("--database", default=None, help="database name as SolidWorks reads it back (default: file stem)")
    a = ap.parse_args(argv)
    if a.cmd == "build-local":
        src = a.sldmat or default_sldmat()
        if src is None or not Path(src).is_file():
            print(f"no .sldmat: pass --sldmat, set {SLDMAT_ENV}, or put exactly one in config/mti/")
            return 2
        data, rep = table_from_sldmat(Path(src), a.database)
        out = a.out or local_path()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        _load_local.cache_clear()
        print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in rep.items()}))
        for c in rep["collisions"]:
            print(f"  same key {c['key']!r}: {c['name']!r} matches by exact name only ({c['kept']!r} keeps the key)")
        print(f"wrote {out}")
        return 0
    if a.cmd == "lookup":
        for t in a.text:
            mat, finds = resolve(t)
            key, note = normalize(t)
            print(json.dumps({"printed": t, "key": key, "note": note,
                              "material": mat.label if mat else None,
                              "substitute": mat.substitute if mat else None,
                              "findings": [f"[{f.code}] {f.message}" for f in finds]}))
        return 0
    members = dict(m.split("=", 1) for m in a.member)
    return _assign_cli(a.part, a.material, members, a.save_as)


if __name__ == "__main__":
    raise SystemExit(main())
