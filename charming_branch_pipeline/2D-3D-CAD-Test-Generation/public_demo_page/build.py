"""Build the shareable public demo page (NIST parts only) from saved run files.

    python -I public_demo_page/build.py [--parts DIR] [--preview DIR] [--out DIR] [--prefer-prev] [--data-dir CASE=DIR ...]
    python -I public_demo_page/zoomify.py      # zoom viewer + standalone HTML with every image inlined

The public data lives outside the repo: PUBLIC_DEMO_ROOT (default ../../public-demo-data/nist from
the repo root). The page and its images are written there (<root>/demo_page/site), never into the
repo. The iNDustry Labs logos are read from <root>/logos (copied from the brand kit, not committed).

Reads <parts>/<CASE>/{public_source,ground_truth,ir_report}.json, <parts>/mti_score.json and
images; writes <out>/index.html and <out>/img/*. No SolidWorks, no API calls. A NIST model
render missing from the preview folder is drawn from ground_truth.step (cadquery + matplotlib).
"""
from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import sys
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get("PUBLIC_DEMO_ROOT", CODE.parents[1] / "public-demo-data" / "nist"))
SITE = ROOT / "demo_page" / "site"
LOGOS = ROOT / "logos"
CASES = ["MTC_PLATE", "MTC_COVER", "MTC_BOX", "FTC08", "CTC01", "CTC05", "CTC04"]
NIST_RENDER = {"CTC01": "nist_ctc_01_asme1_rd", "CTC04": "nist_ctc_04_asme1_rd", "CTC05": "nist_ctc_05_asme1_rd",
               "FTC08": "nist_ftc_08_asme1_rc"}
LABEL = {"MTC_PLATE": "Machined plate", "MTC_COVER": "Machined cover", "MTC_BOX": "Machined box",
         "FTC08": "Fully toleranced test case 8", "CTC01": "Combined test case 1",
         "CTC05": "Combined test case 5", "CTC04": "Combined test case 4"}
LONG_EDGE = 1400
PREV = "_prev_2026-11-11"


def jload(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_image(src: Path, dst: Path) -> bool:
    from PIL import Image
    if not src.exists():
        return False
    im = Image.open(src).convert("RGB")
    im.thumbnail((LONG_EDGE, LONG_EDGE))
    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst, "PNG", optimize=True)
    return True


def render_step(step: Path, dst: Path) -> bool:
    """Shaded isometric of a STEP (for parts with no NIST preview render)."""
    if not step.exists():
        return False
    try:
        import cadquery as cq
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import numpy as np
        from mpl_toolkits.mplot3d.art3d import Poly3DCollection
        shape = cq.importers.importStep(str(step)).val()
        verts, tris = shape.tessellate(0.2, 0.3)
        v = np.array([(p.x, p.y, p.z) for p in verts])
        faces = v[np.array(tris)]
        n = np.cross(faces[:, 1] - faces[:, 0], faces[:, 2] - faces[:, 0])
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
        light = np.array([0.4, -0.5, 0.75]); light /= np.linalg.norm(light)
        shade = 0.35 + 0.6 * np.abs(n @ light)
        base = np.array([0.62, 0.66, 0.72])
        fig = plt.figure(figsize=(7, 5.25), dpi=200)
        ax = fig.add_subplot(projection="3d")
        ax.add_collection3d(Poly3DCollection(faces, facecolors=shade[:, None] * base, edgecolors="none"))
        lo, hi = v.min(0), v.max(0)
        ax.set_xlim(lo[0], hi[0]); ax.set_ylim(lo[1], hi[1]); ax.set_zlim(lo[2], hi[2])
        ax.set_box_aspect(hi - lo)
        ax.view_init(elev=28, azim=-55)
        ax.set_axis_off()
        fig.patch.set_facecolor("white")
        dst.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(dst, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        from PIL import Image
        im = Image.open(dst).convert("RGB"); im.thumbnail((LONG_EDGE, LONG_EDGE)); im.save(dst, optimize=True)
        return True
    except Exception as e:  # noqa: BLE001  a missing render must not stop the page
        print(f"  render {step.name}: {type(e).__name__}: {e}", file=sys.stderr)
        return False




def match_stats(ours_step: Path, nist_step: Path):
    """How much of NIST's part we actually built, after aligning ours to it (pipeline.ir.score):
    - holes in place: NIST holes (public_chart.holes) matched by one of ours on the same axis,
      centre within HOLE_POS_MM and largest diameter within HOLE_DIA_REL;
    - machining in place: the share of the material NIST removes from its stock box that ours
      removes too, and the share of ours that NIST removes (extra cuts).
    Replaces counting holes and openings in each model separately: on 2026-11-15 that showed
    "2 of 2 openings" for a cover whose main pocket was not cut."""
    if not ours_step.exists() or not nist_step.exists():
        return None
    import sys
    if str(CODE) not in sys.path:
        sys.path.insert(0, str(CODE))
    import cadquery as cq
    from pipeline.ir.score import aligned, clocked, inter_volume, iou, load_one_solid
    from public_chart import holes
    try:
        a, b = load_one_solid(ours_step), load_one_solid(nist_step)
        v, key = iou(a, b)
        x = aligned(a, b, key) if key else a
        cv, _, x2 = clocked(x, b, base=v) if key else (v, 0, None)
        if x2 is not None and cv > v:
            x = x2
        bb = b.BoundingBox()
        lo = (bb.xmin, bb.ymin, bb.zmin)
        stock = cq.Solid.makeBox(bb.xlen, bb.ylen, bb.zlen, pnt=cq.Vector(*lo))
        # Material both remove = stock - (NIST u ours) = stock - V_nist - V_ours + V(NIST n ours).
        # Only the one intersection, through the scorer's checked inter_volume: booleans on the
        # removed material failed both ways on MTC_BOX (3 060 of 752 156 mm3, then 20% for 97%;
        # 2026-11-16).
        vs, vb, vx = stock.Volume(), b.Volume(), x.Volume()
        rem_n, rem_o = vs - vb, vs - vx
        both = vs - vb - vx + inter_volume(x, b)
        hn = holes(b, 1.0, lo, bb)
        ho = holes(x, 1.0, lo, x.BoundingBox())
    except Exception as e:  # noqa: BLE001
        print(f"  match failed for {ours_step}: {e}")
        return None
    hit = 0
    for h in hn:
        for g in ho:
            cross = {"Z": ("x", "y"), "X": ("y", "z"), "Y": ("x", "z")}[h.axis]   # across the axis
            if (g.axis == h.axis and all(abs(getattr(g, c)[0] - getattr(h, c)[0]) <= HOLE_POS_MM for c in cross)
                    and abs(max(g.diameters) - max(h.diameters)) <= HOLE_DIA_REL * max(h.diameters)):
                hit += 1
                break
    return {"holes": f"{hit} of {len(hn)}",
            "machining": both / max(rem_n, 1e-9),
            "extra": 1 - both / max(rem_o, 1e-9)}


HOLE_POS_MM, HOLE_DIA_REL = 0.5, 0.05
MATCH_MIN = 0.8     # share of NIST's removed material in place before a part counts as matching


def matches(r: dict) -> bool:
    """"Built and verified" means SolidWorks matched our own plan, not NIST's part: a part counts
    only when most of NIST's machining is in place too."""
    m = r.get("match")
    return bool(m) and m["machining"] >= MATCH_MIN


def collect(parts: Path, preview: Path, img: Path, prefer_prev: bool, overrides: dict) -> list[dict]:
    scores = {}   # part -> (row, mtime of the score file)
    for scores_file in (parts / "mti_score.json", parts / "public_score.json"):
        for row in jload(scores_file) or []:
            if "part" in row and "error" not in row:
                scores[row["part"]] = (row, scores_file.stat().st_mtime)
    out = []
    for case in CASES:
        d = parts / case
        data = Path(overrides[case]) if case in overrides else d
        earlier = False
        if case not in overrides and prefer_prev and not (d / "ir_report.json").exists() and (d / PREV / "ir_report.json").exists():
            data, earlier = d / PREV, True
        rep = jload(data / "ir_report.json")
        src = jload(d / "public_source.json") or {}
        gt = jload(d / "ground_truth.json") or {}
        # a score counts only if it was written after this run's report (a re-run makes old scores stale)
        score = jload(data / "score.json")
        if score is None and case in scores and rep is not None:
            row, mtime = scores[case]
            if mtime >= (data / "ir_report.json").stat().st_mtime:
                score = row
        r = {"case": case, "label": LABEL[case], "run": rep is not None, "earlier": earlier or case in overrides,
             "units": src.get("units"), "scale": src.get("scale"), "chart_rows": src.get("chart_rows"),
             "extent_in": src.get("extent_in"), "gt_volume": gt.get("volume_mm3")}
        if rep and not rep.get("planned") and rep.get("sw_ok") is None and not rep.get("error"):
            rep = None   # stopped before a plan existed (an interrupted run): show it as not run
            r["run"] = False
        if rep:
            r.update(planned=rep.get("planned"), questions=len(rep.get("questions") or []),
                     flagged=len(rep.get("flagged") or []), defaults=len(rep.get("defaults") or []),
                     sw_ok=rep.get("sw_ok"), cost=rep.get("cost_usd") or 0.0, error=rep.get("error") or "",
                     volume=rep.get("volume"), question_text=[str(q) for q in (rep.get("questions") or [])][:4])
        if score:
            r["iou"] = max(score.get("iou") or 0, score.get("iou_clocked") or 0)
            r["volume_ratio"] = score.get("volume_ratio")
            r["deviation"] = score.get("deviation_mm")
        elif rep and rep.get("volume") and gt.get("volume_mm3"):
            r["volume_ratio"] = rep["volume"] / gt["volume_mm3"]
        if rep:
            r["match"] = match_stats(data / "reference.step", d / "ground_truth.step")
        imgs = {}
        if save_image(preview / f"{case}_drawing.png", img / f"{case}_drawing.png"):
            imgs["drawing"] = f"img/{case}_drawing.png"
        nist = img / f"{case}_nist.png"
        if (case in NIST_RENDER and save_image(preview / f"{NIST_RENDER[case]}.png", nist)) or \
                (nist.exists() or render_step(d / "ground_truth.step", nist)):
            imgs["nist"] = f"img/{case}_nist.png"
        if save_image(data / f"{case}_ir.png", img / f"{case}_ours.png"):
            imgs["ours"] = f"img/{case}_ours.png"
        r["img"] = imgs
        out.append(r)
    return out


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def fmt(x, nd=3, dash="&ndash;"):
    return dash if x is None else f"{x:.{nd}f}"


CSS = """
:root{
  /* Layout: navy masthead band, then a single reading column of part sheets, each a drawing-to-part strip */
  --gold:#D39F10; --navy:#0C2340; --ink:#302205; --paper:#FFFFFF;
  --bg:var(--paper); --fg:var(--ink); --muted:#6b5f4a; --rule:#e6dfcf; --panel:#faf7ef;
  --band:var(--navy); --band-fg:#ffffff; --accent:var(--gold); --good:#2f6b3a; --warn:#9a5b00;
  --display:"Archivo Black","Arial Black","Helvetica Neue",Arial,sans-serif;
  --body:"EB Garamond",Garamond,Georgia,"Times New Roman",serif;
  --num:"IBM Plex Mono",ui-monospace,Consolas,monospace;
}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){
  --bg:#0a1626; --fg:#efe9dc; --muted:#b8ad97; --rule:#22344f; --panel:#0f1f36;
  --band:#06101d; --band-fg:#ffffff; --accent:#e2b22c; --good:#7cc48a; --warn:#e6a64a; color-scheme:dark}}
:root[data-theme="dark"]{
  --bg:#0a1626; --fg:#efe9dc; --muted:#b8ad97; --rule:#22344f; --panel:#0f1f36;
  --band:#06101d; --band-fg:#ffffff; --accent:#e2b22c; --good:#7cc48a; --warn:#e6a64a; color-scheme:dark}
body{background:var(--bg);color:var(--fg);font-family:var(--body);font-size:19px;line-height:1.5}
.wrap{max-width:1120px;margin:0 auto;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
h1,h2,h3,.eyebrow{font-family:var(--display);text-transform:uppercase;font-weight:400;letter-spacing:.02em;text-wrap:balance;margin:0}
header.band{background:var(--band);color:var(--band-fg);border-bottom:6px solid var(--gold)}
header.band .wrap{padding-block:28px 36px;display:grid;gap:18px}
header .logo{width:220px;max-width:60%;height:auto}
header h1{font-size:clamp(34px,6vw,60px);line-height:1.02}
header p{margin:0;max-width:62ch;font-size:21px;color:#e9e4d8}
header .gold{color:var(--gold)}
section{padding-block:40px}
section+section{border-top:1px solid var(--rule)}
h2{font-size:clamp(22px,3vw,30px);margin-bottom:18px}
.eyebrow{font-size:13px;letter-spacing:.14em;color:var(--accent);margin-bottom:8px}
.steps{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:14px 28px;counter-reset:s}
.steps li{counter-increment:s;display:grid;grid-template-columns:44px 1fr;gap:12px;align-items:start;min-width:0}
.steps li::before{content:counter(s);font-family:var(--display);font-size:22px;color:var(--navy);background:var(--gold);width:40px;height:40px;display:grid;place-items:center}
.steps b{font-family:var(--display);font-weight:400;text-transform:uppercase;font-size:15px;letter-spacing:.04em;display:block}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,200px),1fr));gap:0;border-top:3px solid var(--gold)}
.stat{padding:18px 18px 14px 0;border-bottom:1px solid var(--rule);min-width:0}
.stat .v{font-family:var(--num);font-size:clamp(30px,4vw,42px);font-variant-numeric:tabular-nums;line-height:1.1}
.stat .k{font-size:16px;color:var(--muted)}
.part{padding-block:30px;border-top:1px solid var(--rule);display:grid;gap:16px}
.part-head{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:8px 20px}
.part h3{font-size:24px}
.part .sub{color:var(--muted);font-size:17px}
.pill{font-family:var(--display);text-transform:uppercase;font-size:12px;letter-spacing:.1em;padding:4px 10px;border:1.5px solid currentColor;white-space:nowrap}
.pill.ok{color:var(--good)} .pill.warn{color:var(--warn)} .pill.none{color:var(--muted)}
.strip{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
figure{margin:0;min-width:0;display:grid;gap:6px;align-content:start}
figure .frame{background:#ffffff;border:1px solid var(--rule);aspect-ratio:4/3;display:grid;place-items:center;overflow:hidden}
figure img{max-width:100%;max-height:100%;object-fit:contain;display:block}
figure a{display:contents}
figure .empty{color:#8a8070;font-size:15px;padding:12px;text-align:center}
figcaption{font-family:var(--display);text-transform:uppercase;font-size:12px;letter-spacing:.1em;color:var(--muted)}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,150px),1fr));gap:10px 24px;margin:0}
.facts div{min-width:0}
.facts dt{font-size:15px;color:var(--muted)}
.facts dd{margin:0;font-family:var(--num);font-variant-numeric:tabular-nums;font-size:22px}
.meter{height:8px;background:var(--rule);margin-top:6px;max-width:180px}
.meter span{display:block;height:100%;background:var(--gold)}
.note{font-size:17px;color:var(--muted);max-width:75ch;margin:0}
.notes{display:grid;gap:12px;max-width:72ch}
.notes p{margin:0}
footer{border-top:6px solid var(--gold);background:var(--panel)}
footer .wrap{padding-block:26px 34px;display:flex;flex-wrap:wrap;gap:18px 32px;align-items:center;justify-content:space-between}
footer p{margin:0;max-width:70ch;font-size:16px;color:var(--muted)}
footer .logo{width:200px;height:auto}
.logo-dark{display:none}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]) .logo-light{display:none}:root:not([data-theme="light"]) .logo-dark{display:block}}
:root[data-theme="dark"] .logo-light{display:none}:root[data-theme="dark"] .logo-dark{display:block}
a:focus-visible{outline:3px solid var(--gold);outline-offset:2px}
@media (max-width:640px){.strip{grid-template-columns:minmax(0,1fr)}body{font-size:18px}}
"""


def part_html(r: dict) -> str:
    cap = {"drawing": "Input: generated drawing", "nist": "Answer key: NIST model", "ours": "Output: our SolidWorks part"}
    figs = []
    for k in ("drawing", "nist", "ours"):
        src = r["img"].get(k)
        inner = (f'<a href="{esc(src)}" target="_blank" rel="noopener"><img src="{esc(src)}" alt="{esc(cap[k])}, {esc(r["case"])}" loading="lazy"></a>'
                 if src else f'<div class="empty">{"Not built yet" if k == "ours" else "No image"}</div>')
        figs.append(f'<figure><div class="frame">{inner}</div><figcaption>{esc(cap[k])}</figcaption></figure>')
    if not r["run"]:
        pill = '<span class="pill none">Not run yet</span>'
    elif r.get("sw_ok") and not r.get("error") and not matches(r):
        pill = '<span class="pill warn">Incomplete: main pockets not built</span>'
    elif r.get("sw_ok") and not r.get("error"):
        pill = '<span class="pill ok">Matches NIST</span>'
    else:
        pill = '<span class="pill warn">Needs review</span>'
    if r.get("earlier") and r["run"]:
        pill += ' <span class="pill none">Earlier run</span>'
    size = ""
    if r.get("extent_in"):
        e = r["extent_in"]
        size = (f'{e[0]*25.4:.0f} x {e[1]*25.4:.0f} x {e[2]*25.4:.0f} mm' if r.get("units") == "mm"
                else f'{e[0]:.2f} x {e[1]:.2f} x {e[2]:.2f} in')
    sub = " · ".join(x for x in [r["label"], size, f'drawing scale {r["scale"]}' if r.get("scale") else ""] if x)
    facts = ""
    if r["run"]:
        iou = r.get("iou")
        meter = f'<div class="meter"><span style="width:{max(0, min(1, iou))*100:.0f}%"></span></div>' if iou is not None else ""
        m = r.get("match")
        built = []
        if m:
            built = [("Holes in the right place", m["holes"]),
                     ("Machining in the right place", f"{m['machining'] * 100:.0f}% of NIST's removed material"),
                     ("Extra material removed", f'{m["extra"] * 100:.0f}% of ours')]
        items = [*built, ("Overlap with NIST model", fmt(iou, 3) + meter),
                 ("Volume ratio", fmt(r.get("volume_ratio"), 3)),
                 ("Features planned", esc(r.get("planned", "&ndash;"))),
                 ("Questions for an engineer", esc(r.get("questions", 0))),
                 ("API cost", f'${r.get("cost", 0):.2f}')]
        facts = '<dl class="facts">' + "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in items) + "</dl>"
    else:
        facts = '<p class="note">This part is queued. The drawing and the answer key are ready.</p>'
    extra = ""
    if r.get("error"):
        extra = f'<p class="note">Stopped: {esc(r["error"][:240])}</p>'
    return (f'<article class="part" id="{esc(r["case"].lower())}"><div class="part-head"><div><h3>{esc(r["case"].replace("_", " "))}</h3>'
            f'<div class="sub">{esc(sub)}</div></div><div>{pill}</div></div>'
            f'<div class="strip">{"".join(figs)}</div>{facts}{extra}</article>')


def page(rows: list[dict]) -> str:
    run = [r for r in rows if r["run"]]
    built = [r for r in run if r.get("sw_ok") and not r.get("error") and matches(r)]
    ious = [r["iou"] for r in run if r.get("iou") is not None]
    cost = sum(r.get("cost", 0) or 0 for r in run)
    qs = sum(r.get("questions", 0) or 0 for r in run)
    stats = [(f"{len(built)} of {len(rows)}", f"parts built in SolidWorks with at least {MATCH_MIN:.0%} of NIST's machining in place"),
             (fmt(sum(ious) / len(ious), 2) if ious else "&ndash;", "mean overlap with the NIST model (1.00 is identical)"),
             (f"${cost:.2f}", "total model cost for these runs"),
             (str(qs), "questions raised instead of guessed")]
    low = [r for r in run if r.get("iou") is not None and r["iou"] < 0.7]
    low_txt = ""
    if low:
        low_txt = "<p><b>Lower scores.</b> " + " ".join(
            f'{esc(r["case"].replace("_", " "))} scored {r["iou"]:.2f}'
            + (f', volume ratio {r["volume_ratio"]:.2f}' if r.get("volume_ratio") else "") + "." for r in low) + \
            " Their drawings now give every pocket's exact outline, and the outside steps, feet, sealing groove and holes are built and verified. The large pockets themselves are not cut yet: their outlines mix straight edges and arcs, and the build plan can only hold straight-sided outlines today. The pipeline marks those pockets unsupported rather than approximating them. An outline type with arcs is the next change.</p>"
    steps = [("Read the drawing", "A vision model (GPT-6 Astra) reads every view, dimension, note and hole callout."),
             ("Plan the part", "Each feature gets a face, a datum and a position. Every number traces back to a dimension on the drawing."),
             ("Check before building", "Missing or conflicting dimensions are caught here. Nothing is placed by guesswork."),
             ("Build a reference", "An independent solid model is built from the plan to check the geometry."),
             ("Build in SolidWorks", "Native, editable features with fully defined sketches. Each feature is checked by volume as it is added."),
             ("Hand over questions", "Anything the drawing does not settle goes to an engineer as a specific question.")]
    return f"""<title>Drawing to Part</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo+Black&family=EB+Garamond:ital,wght@0,400;0,600;1,400&family=IBM+Plex+Mono:wght@400;500&display=swap">
<style>{CSS}</style>
<header class="band"><div class="wrap">
<img class="logo" src="img/logo-white.png" alt="iNDustry Labs at Notre Dame">
<div class="eyebrow">AI for manufacturing engineering</div>
<h1>From a 2D drawing to a <span class="gold">verified SolidWorks part</span></h1>
<p>An AI pipeline reads an engineering drawing and builds a parametric SolidWorks model. Reading the dimensions is the easy part. The hard part is putting every feature in the right place, on the right face, measured from the right edge.</p>
</div></header>
<main>
<section><div class="wrap">
<div class="eyebrow">Results on public test parts</div>
<h2>Seven NIST parts, scored against NIST's own models</h2>
<div class="stats">{"".join(f'<div class="stat"><div class="v">{v}</div><div class="k">{k}</div></div>' for v, k in stats)}</div>
<p class="note" style="margin-top:14px">Overlap is the share of material in the same place in both models (intersection over union). 1.00 means the two solids are identical. On a thin plate most of the material is the plate itself, so a part with features missing can still score high. Read it together with the feature counts, which compare holes and openings in our part with NIST's.</p>
</div></section>
<section><div class="wrap">
<div class="eyebrow">How it works</div>
<h2>Six steps, every one checked</h2>
<ol class="steps">{"".join(f"<li><div><b>{t}</b>{d}</div></li>" for t, d in steps)}</ol>
</div></section>
<section><div class="wrap">
<div class="eyebrow">Part by part</div>
<h2>Drawing in, part out</h2>
{"".join(part_html(r) for r in rows)}
</div></section>
<section><div class="wrap">
<div class="eyebrow">What to keep in mind</div>
<h2>About these tests</h2>
<div class="notes">
<p><b>The drawings were generated.</b> NIST publishes these parts as 3D models with annotations, so we produced a standard third-angle drawing from each model in SolidWorks, with its dimensions, hole callouts and a feature location chart. They are cleaner than a scanned shop drawing.</p>
<p><b>The answer key was never shown to the pipeline.</b> It sees only the drawing. NIST's model is used afterwards to score the result.</p>
{low_txt}
<p><b>Cost.</b> Model cost is per run, for reading the drawing and planning the part. SolidWorks building and checking add no model cost.</p>
</div>
</div></section>
</main>
<footer><div class="wrap">
<p>Test models: NIST MBE PMI validation and conformance test models and NIST SMS Test Bed, public domain. Acknowledgement to NIST; no endorsement implied.</p>
<div><img class="logo logo-light" src="img/logo-blue.png" alt="iNDustry Labs at Notre Dame"><img class="logo logo-dark" src="img/logo-white.png" alt="iNDustry Labs at Notre Dame"></div>
</div></footer>
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--parts", type=Path, default=ROOT / "parts")
    ap.add_argument("--preview", type=Path, default=ROOT / "preview")
    ap.add_argument("--out", type=Path, default=SITE)
    ap.add_argument("--prefer-prev", action="store_true", help=f"use {PREV} when a part has no ir_report.json")
    ap.add_argument("--data-dir", action="append", default=[], metavar="CASE=DIR")
    a = ap.parse_args()
    overrides = dict(x.split("=", 1) for x in a.data_dir)
    img = a.out / "img"
    img.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(LOGOS / "horizontal-simple-white.png", img / "logo-white.png")
    shutil.copyfile(LOGOS / "horizontal-simple-blue.png", img / "logo-blue.png")
    rows = collect(a.parts, a.preview, img, a.prefer_prev, overrides)
    (a.out / "index.html").write_text(page(rows), encoding="utf-8")
    total = sum(p.stat().st_size for p in a.out.rglob("*") if p.is_file())
    for r in rows:
        print(f'{r["case"]:10s} run={r["run"]} earlier={r["earlier"]} iou={r.get("iou")} vr={r.get("volume_ratio")} imgs={sorted(r["img"])}')
    print(f"wrote {a.out / 'index.html'}  total {total / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
