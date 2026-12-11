"""Stage 3: assembly-drawing evidence. Text and page images are read with PyMuPDF; the configured OpenAI model (config/models.json) turns them into TYPED
evidence records (budget-guarded, token-tracked); a deterministic text parser supplies the same record types so the run never depends on one source.

Every record: id, page, bbox (page coordinates of the source text, when found), kind, subject, target, axis, face, value, unit, text, confidence, source.
Kinds: coordinate (a face/centre of a component at an axis value), distance (min gap between two components), contact (subject seats on target),
inside, gap (a spanned dimension), note. Nothing here knows a benchmark: names come from the BOM, numbers from the drawing."""
from __future__ import annotations

import base64
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from .solver import Relation, name_match, resolve

TOOL_NAME = "submit_drawing_evidence"
KINDS = ["coordinate", "distance", "contact", "inside", "gap", "direction", "note"]


def read_pdf(pdf: Path, render_dir: Path | None = None, zoom: float = 1.6) -> list[dict]:
    import fitz
    pages = []
    doc = fitz.open(str(pdf))
    for i, p in enumerate(doc):
        rec = {"page": i + 1, "width": p.rect.width, "height": p.rect.height, "text": p.get_text(), "image": None}
        if render_dir is not None:
            render_dir.mkdir(parents=True, exist_ok=True)
            out = render_dir / f"drawing_page_{i + 1}.png"
            p.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).save(str(out))
            rec["image"] = str(out)
        pages.append(rec)
    return pages


def _bbox(pdf: Path, page_no: int, snippet: str) -> list[float] | None:
    try:
        import fitz
        p = fitz.open(str(pdf))[page_no - 1]
        r = p.search_for(snippet.strip()[:60])
        return [round(v, 1) for v in (r[0].x0, r[0].y0, r[0].x1, r[0].y1)] if r else None
    except Exception:      # noqa: BLE001
        return None


# ------------------------------------------------------------------ deterministic parser
FACE_WORDS = {"bottom": "bottom", "underside": "bottom", "top": "top", "center": "center", "centre": "center", "datum": "bottom"}


def regex_evidence(pages: list[dict], bom: list[dict]) -> list[dict]:
    recs: list[dict] = []
    for pg in pages:
        text = pg["text"]
        last_subject, last_family = None, None
        for clause in re.split(r"[;\n]|(?<=[a-z0-9])\.(?=\s|$)", text):
            c = clause.strip()
            if not c:
                continue
            # coordinates: "<Name> <face> [datum] <A> = <v>[, <B> = <v>]" ; the name may be inherited from the previous clause
            m = re.match(r"^(?:(?P<name>[A-Za-z][A-Za-z\- ]*?)\s+)?(?P<face>bottom|underside|top|center|centre)(?:\s+datum)?\s+(?P<rest>[XYZ]\s*=.*)$", c, re.I)
            if m:
                name = (m.group("name") or last_subject or "").strip()
                if name.lower() in ("both", "four"):
                    name = ""
                if name:
                    last_subject = name
                    for ax, val in re.findall(r"([XYZ])\s*=\s*([+\-]?\d+(?:\.\d+)?)", m.group("rest")):
                        recs.append({"page": pg["page"], "kind": "coordinate", "subject": name, "face": FACE_WORDS[m.group("face").lower()], "axis": ax.upper(),
                                     "value": float(val), "unit": "mm", "text": c, "confidence": 0.9, "source": "text-parser"})
                    continue
            m2 = re.search(r"([A-Za-z][A-Za-z\- ]*?)\s+center\s+X\s*=\s*([+\-]?\d+(?:\.\d+)?)", c, re.I)
            if m2:
                last_subject = m2.group(1).strip()
            m = re.search(r"(?:span|spans)\s+(\d+(?:\.\d+)?)\s+between", c, re.I)
            if m:
                subj = re.match(r"^(?:four|two|three|\d+)?\s*([A-Za-z\- ]+?)s?\s+span", c, re.I)
                recs.append({"page": pg["page"], "kind": "gap", "subject": (subj.group(1) if subj else "").strip(), "value": float(m.group(1)), "unit": "mm", "text": c,
                             "confidence": 0.85, "source": "text-parser"})
            fam = re.match(r"^([A-Za-z]+)[\- ]bolt", c, re.I)
            if fam:
                last_family = fam.group(1)
            for sm in re.finditer(r"([A-Za-z][A-Za-z\- ]*?)\s+(?:heads?\s+)?seats?\s+(on|below|above)\s*([A-Za-z][A-Za-z ]*)?", c, re.I):
                subj = sm.group(1).strip().replace("-", " ")
                rel = sm.group(2).lower()
                tgt = (sm.group(3) or "").strip()
                if re.fullmatch(r"nuts?", subj, re.I) and last_family:
                    subj = f"{last_family} nut"
                recs.append({"page": pg["page"], "kind": "contact", "subject": subj, "target": tgt, "relation": rel, "text": c, "confidence": 0.8, "source": "text-parser"})
    for i, r in enumerate(recs):
        r["id"] = f"E{i + 1:03d}"
    return recs


# ------------------------------------------------------------------ OpenAI (configured model)
SYSTEM = """You read the assembly drawing of a mechanical assembly and return TYPED evidence by calling submit_drawing_evidence exactly once.
You are given the drawing text (page by page), the bill of materials (id, description, quantity) and the page image. Rules:
- Use ONLY facts printed on the drawing. Never invent a number, a part, or a relation. If the drawing gives no dimensions, return no coordinate/distance records.
- subject/target are component descriptions exactly as they appear in the BOM (or a BOM id). One record per stated fact.
- kind 'coordinate': a face or centre of a component at an axis value (face: bottom|top|center; axis X|Y|Z; value in mm, signed).
- kind 'distance': the gap between two components (value mm). kind 'contact': subject seats on / touches target. kind 'inside': subject is inside a bore of target.
- kind 'direction': 'above'/'below' statements. kind 'note': assumptions or clocking statements worth recording.
- Keep the printed sentence in 'text'. confidence 0..1."""


def _tool() -> dict:
    return {"name": TOOL_NAME, "description": "Submit the typed drawing evidence.", "input_schema": {
        "type": "object", "properties": {"records": {"type": "array", "items": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": KINDS}, "subject": {"type": "string"}, "target": {"type": "string"}, "axis": {"type": "string"},
            "face": {"type": "string"}, "value": {"type": "number"}, "unit": {"type": "string"}, "page": {"type": "integer"}, "text": {"type": "string"},
            "confidence": {"type": "number"}}, "required": ["kind", "text"]}}}, "required": ["records"]}}


def model_id() -> tuple[str, dict]:
    cfg = json.loads((Path(__file__).resolve().parents[2] / "config" / "models.json").read_text(encoding="utf-8"))
    return cfg["planner"]["openai"], cfg.get("planner_settings", {}).get("openai", {})


def _load_env():
    env = Path(__file__).resolve().parents[2] / ".env"
    if env.is_file():
        for ln in env.read_text(encoding="utf-8").splitlines():
            if "=" in ln and not ln.lstrip().startswith("#"):
                k, v = ln.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def llm_evidence(pages: list[dict], bom: list[dict], model: str | None = None, client: Any = None, part: str = "assembly") -> tuple[list[dict], dict]:
    """One schema-constrained call. Returns (records, meta). Raises on budget / API failure (caller falls back to the text parser)."""
    from pipeline import budget
    from pipeline.token_tracker import record_completion
    _load_env()
    mid, settings = model_id()
    model = model or mid
    key = os.getenv("OPENAI_API_KEY") or os.getenv("OPEN_API_KEY")
    if client is None:
        if not key:
            raise EnvironmentError("OPENAI_API_KEY not set")
        from pipeline.openai_adapter import OpenAIAnthropicShim
        client = OpenAIAnthropicShim(key, 3)
    content: list[dict] = []
    for pg in pages[:1]:
        if pg.get("image") and Path(pg["image"]).is_file():
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(Path(pg["image"]).read_bytes()).decode()}})
    bom_txt = "\n".join(f"{b['id']}  {b['description']}  x{b['quantity']}" for b in bom)
    body = "\n\n".join(f"--- page {p['page']} ---\n{p['text']}" for p in pages)
    content.append({"type": "text", "text": f"BILL OF MATERIALS\n{bom_txt}\n\nDRAWING TEXT\n{body}\n\nCall {TOOL_NAME} now."})
    messages = [{"role": "user", "content": content}]
    max_tokens = min(int(settings.get("max_tokens", 16000)), 4000)
    budget.preflight("openai", model, budget.estimate_input_tokens(SYSTEM, messages), max_tokens)
    t0 = time.perf_counter()
    response = client.messages.create(model=model, max_tokens=max_tokens, system=SYSTEM, messages=messages, tools=[_tool()], tool_choice={"type": "tool", "name": TOOL_NAME})
    ms = (time.perf_counter() - t0) * 1000
    record_completion(response, model=model, provider="openai", role="other", latency_ms=ms)
    cost = budget.charge(response, "openai", model, role="other", part=part)
    recs: list[dict] = []
    for blk in getattr(response, "content", []) or []:
        if getattr(blk, "type", None) == "tool_use" and getattr(blk, "name", None) == TOOL_NAME:
            recs = list((blk.input or {}).get("records") or [])
    return recs, {"model": model, "latency_ms": round(ms), "cost_usd": cost, "records": len(recs)}


# ------------------------------------------------------------------ merge, validate, derive relations
def merge_validate(pdf: Path, llm: list[dict], parsed: list[dict], occs: dict[str, dict]) -> tuple[list[dict], list[dict]]:
    """Typed records with BOM-resolvable subjects. Returns (accepted, rejected-with-reason)."""
    acc, rej, seen = [], [], set()
    for src in (llm, parsed):
        for r in src:
            r = dict(r)
            r.setdefault("source", "openai" if src is llm else "text-parser")
            r.setdefault("page", 1)
            kind = r.get("kind")
            if kind not in KINDS:
                rej.append({**r, "reason": "unknown kind"}); continue
            subj = r.get("subject") or ""
            if kind != "note" and subj and not resolve(subj, occs):
                rej.append({**r, "reason": f"subject '{subj}' matches no BOM component"}); continue
            if r.get("target") and not resolve(r["target"], occs):
                if r.get("relation") in ("below", "above"):
                    pass
                else:
                    rej.append({**r, "reason": f"target '{r['target']}' matches no BOM component"}); continue
            if kind == "coordinate" and (r.get("axis") not in ("X", "Y", "Z") or r.get("value") is None):
                rej.append({**r, "reason": "coordinate without axis/value"}); continue
            key = (kind, (subj or "").lower(), (r.get("target") or "").lower(), r.get("axis"), r.get("face"), r.get("value"))
            if key in seen:
                continue
            seen.add(key)
            r["bbox"] = r.get("bbox") or _bbox(pdf, int(r.get("page") or 1), (r.get("text") or "")[:50])
            acc.append(r)
    for i, r in enumerate(acc):
        r["id"] = f"E{i + 1:03d}"
    return acc, rej


def below_above_target(word: str, occs: dict[str, dict]) -> str | None:
    """'seat below' with no target: the component whose BOM description carries a matching qualifier (lower/bottom/base for below, upper/top for above)."""
    quals = {"below": {"lower", "bottom", "base"}, "above": {"upper", "top"}}[word]
    hits = [m["name"] for o, m in occs.items() if quals & {t.lower() for t in re.findall(r"[A-Za-z]+", m["name"])} and not re.search(r"bolt|nut|screw|washer|shaft|pin", m["name"], re.I)]
    return hits[0] if hits else None


def build_relations(records: list[dict], occs: dict[str, dict]) -> tuple[list[Relation], list[dict]]:
    rels: list[Relation] = []
    notes: list[dict] = []
    n = 0

    def add(kind, subj, tgt, val, ev):
        nonlocal n
        n += 1
        rels.append(Relation(kind, subj, tgt, val, ev, rid=f"R{n:03d}"))

    coords = [r for r in records if r["kind"] == "coordinate"]
    for r in records:
        if r["kind"] == "contact":
            tgt = r.get("target") or ""
            if not tgt and r.get("relation") in ("below", "above"):
                tgt = below_above_target(r["relation"], occs) or ""
                if tgt:
                    notes.append({"type": "assumption", "text": f"'{r['text']}' names no target: '{tgt}' was chosen from the BOM qualifier ({r['relation']} -> lower/upper)", "record": r["id"]})
            if tgt:
                add("contact", r["subject"], tgt, None, r["id"])
        elif r["kind"] == "inside" and r.get("target"):
            add("inside", r["subject"], r["target"], None, r["id"])
        elif r["kind"] == "distance" and r.get("target") and r.get("value") is not None:
            if r.get("face") in ("center", "centre") or re.search(r"pitch|centre|center|spacing", r.get("text") or "", re.I) and r.get("face") != "gap":
                notes.append({"type": "dimension", "text": f"'{r['text'][:80]}': centre/pitch distance {r['value']} mm is checked after solving, not used as a minimum-gap constraint", "record": r["id"]})
            else:
                add("distance", r["subject"], r["target"], float(r["value"]), r["id"])
    # derived: faces of two components at known values on the same axis -> the gap between them (or contact when equal)
    for ax in "XYZ":
        c = [x for x in coords if x["axis"] == ax]
        for a in c:
            for b in c:
                if a is b or a["subject"].lower() == b["subject"].lower():
                    continue
                if a["face"] == "top" and b["face"] == "bottom" and b["value"] >= a["value"] - 1e-9:
                    gap = b["value"] - a["value"]
                    if gap < 1e-9:
                        add("contact", b["subject"], a["subject"], None, f"{a['id']}+{b['id']} (equal faces)")
                    else:
                        add("distance", a["subject"], b["subject"], gap, f"{a['id']}+{b['id']}")
                        for g in [x for x in records if x["kind"] == "gap" and abs(float(x["value"]) - gap) < 1e-6]:
                            add("contact", g["subject"], a["subject"], None, f"{g['id']} (spans the gap)")
                            add("contact", g["subject"], b["subject"], None, f"{g['id']} (spans the gap)")
    return rels, notes


QUALIFIERS = {"lower", "upper", "top", "bottom", "left", "right", "front", "rear", "inner", "outer"}


def affinity_relations(geos: dict, occs: dict[str, dict], start_id: int = 900) -> tuple[list[Relation], list[dict]]:
    """Components whose BOM descriptions share a position qualifier ('Lower shaft', 'Lower flanged hub') belong together: where one has a boss that fits a bore of the other,
    the first must end up inside the second. Recorded as a documented inference from component names, never as drawing dimension evidence."""
    from .solver import compat
    rels, notes = [], []
    n = start_id
    seen = set()
    for a, ma in occs.items():
        qa = QUALIFIERS & {w.lower() for w in re.findall(r"[A-Za-z]+", ma["name"])}
        for b, mb in occs.items():
            if a == b or ma["part_id"] == mb["part_id"]:
                continue
            qb = QUALIFIERS & {w.lower() for w in re.findall(r"[A-Za-z]+", mb["name"])}
            if not (qa & qb):
                continue
            ga, gb = geos[ma["part_id"]], geos[mb["part_id"]]
            fits = any(c1["bore"] is False and c2["bore"] and compat(c1, c2) == "insert" and c1["length_mm" if False else "t1"] - c1["t0"] > 0 for c1 in ga.cyls for c2 in gb.cyls)
            big = ga.desc["volume_mm3"] < gb.desc["volume_mm3"]
            key = (ma["part_id"], mb["part_id"])
            if fits and big and key not in seen:
                seen.add(key)
                n += 1
                rels.append(Relation("inside", ma["name"], mb["name"], None, f"names share '{sorted(qa & qb)[0]}'", rid=f"R{n:03d}"))
                notes.append({"type": "inference", "text": f"'{ma['name']}' is expected inside '{mb['name']}': both descriptions carry the qualifier '{sorted(qa & qb)[0]}' and the first has a boss that fits a bore of the second"})
    return rels, notes
