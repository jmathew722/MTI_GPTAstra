"""Live, narrated demo: a 2D drawing becomes a verified SolidWorks part.

Walks an audience through the Feature-IR pipeline one step at a time, pausing for
the presenter between steps, while SolidWorks builds the part on screen:

    1 the drawing  ->  2 what the model read  ->  3 the build plan (numbers traced to
    drawing dimensions)  ->  4 Gate 1 checks  ->  5 CadQuery reference  ->  6 SolidWorks,
    feature by feature, each verified  ->  7 the benchmark score (bench.score, when the part has an
    answer key)  ->  8 summary: questions it refused to guess, cost.

Modes:
    python demo.py                      # REPLAY (default): saved Astra extraction + plan. Free, no network.
    python demo.py --live               # Astra plans the part fresh in front of the room (~$0.2-0.5)
    python demo.py --part A040911E      # pick a dev part (default SB11033)
    python demo.py --part 2N2664 --from <output dir>   # an MTI audit part (drawing in <dir>/<part>/source)
    python demo.py --part MTC_PLATE --from <public-demo-data/nist/parts>   # a public (NIST) part:
                                        # no client data on screen; scored against NIST's model
    python demo.py ... --iou            # also show IoU vs MTI's model (ground_truth.step): a secondary
                                        # diagnostic, not the score
    python demo.py --no-pause --pace 0  # unattended rehearsal

Windows + SolidWorks for step 6 (use --no-solidworks to stop after the reference).

The score is bench.score's (spec 2026-11-09): geometry 0-100 against the part's signed answer key
(MTI_BENCH_DATA), exactness, the separate MTI practices score, and the features that lost points
with the pipeline stage to blame. A part without a key is "not scored (no answer key)".
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Optional

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

ROOT = Path(__file__).resolve().parent
console = Console()
STEPS = 7   # 8 when there is a score step (an answer key, or MTI's model)


def show_members(part_dir: Path) -> None:
    """A weldment, member by member, against MTI's own model (pipeline/ir/member_score.py):
    each of our bodies matched to one of MTI's by size, volume and position."""
    try:
        from pipeline.ir.member_score import score_part_dir
        with console.status("matching each member to MTI's model..."):
            res = score_part_dir(part_dir)
    except Exception as e:  # never stop a demo over a score
        console.print(f"  [dim]members not compared: {e}[/dim]")
        return
    if "error" in res:
        console.print(f"  [dim]members not compared: {res['error']}[/dim]")
        return
    ok = res["matched"] == res["bodies_mti"] and not res["extra"]
    color = "green" if ok else "yellow"
    console.print(f"  [bold {color}]{res['matched']} of {res['bodies_mti']} members match MTI's model[/bold {color}]"
                  f" · missing {res['missing']} · extra {res['extra']} · whole-part overlap (IoU) {res['iou']}")
    t = Table(show_header=True, header_style="bold", box=None)
    for c in ("member", "ours (mm)", "MTI's (mm)", "volume ratio"):
        t.add_column(c)
    for m in res.get("rows", []):
        if m.get("status") != "matched":
            continue
        t.add_row(str(m.get("ours", "")), " x ".join(f"{v:g}" for v in m.get("ours_size_mm", [])),
                  " x ".join(f"{v:g}" for v in m.get("mti_size_mm", [])), f"{m.get('volume_ratio', 0):.3f}")
    console.print(t)


def show_cut_list(app, plan) -> None:
    """A weldment's cut list as SolidWorks made it: one row per item (identical bodies), with the
    drawing's rough-size table beside it. Read back from the part (pipeline/cut_list.py)."""
    from pipeline.cut_list import read_cut_list, update_cut_list
    try:
        doc = app.ActiveDoc
        update_cut_list(doc)
        items = read_cut_list(doc)
    except Exception as e:  # never stop a demo over a readback
        console.print(f"  [dim]cut list not read: {e}[/dim]")
        return
    console.print(f"  [bold]Weldment cut list[/bold] ({len(items)} item(s), {len(plan.members)} member(s) "
                  "in the drawing's table):")
    t = Table(show_header=True, header_style="bold", box=None)
    for c in ("item", "bodies", "properties"):
        t.add_column(c)
    for it in items:
        props = ", ".join(f"{k}={v}" for k, v in it["properties"].items() if v)[:80]
        t.add_row(it["folder"], "?" if it["bodies"] is None else str(it["bodies"]), props or "[dim]-[/dim]")
    console.print(t)
    rows = [f"{m.id} x{m.qty} {m.size} {m.material}".strip() for m in plan.members]
    if rows:
        console.print("  [dim]drawing's table: " + " · ".join(rows)[:160] + "[/dim]")


def model_label() -> str:
    """The pinned planner model as people say it: gpt-6.2-astra -> GPT-6.2 Astra."""
    try:
        from pipeline.planner import pinned
        name = pinned("openai")[0]
    except Exception:
        return "GPT Astra"
    parts = name.split("-")
    if not name.startswith("gpt-") or len(parts) < 2:
        return name
    return " ".join(["GPT-" + parts[1]] + [p.capitalize() for p in parts[2:]])


def quiet() -> None:
    """Keep the audience's screen to the narration: pipeline logs show errors only
    (e.g. image-prep 'nearly blank' warnings are routine on scanned sheets)."""
    for name in ("pipeline", ""):
        lg = logging.getLogger(name)
        lg.setLevel(logging.ERROR)
        for h in lg.handlers:
            h.setLevel(logging.ERROR)


def pause(args, msg="press Enter to continue"):
    if not args.no_pause:
        console.input(f"[dim]  >> {msg}[/dim]")


def step(n: int, title: str, blurb: str) -> None:
    console.print()
    console.print(Panel(f"[bold]{title}[/bold]\n[dim]{blurb}[/dim]", title=f"Step {n} of {STEPS}",
                        title_align="left", border_style="cyan"))


def answer_key(part_dir: Path) -> tuple[bool, str]:
    """(public, name of the answer key). A public part (public_demo.py writes public_source.json)
    is shown to other companies, so nothing on screen names a client."""
    public = (part_dir / "public_source.json").exists()
    return public, ("NIST's published model" if public else "MTI's own model")


def summarize(f) -> str:
    """One readable line per plan feature, showing the expressions (the traceability)."""
    k = f.kind
    if k == "revolve":
        st = ", ".join(f"({s.z}, {s.r})" for s in f.outer[:4]) + (" ..." if len(f.outer) > 4 else "")
        return f"turned profile, {len(f.outer)} stations (z, r): {st}"
    if k == "prism":
        p = f.profile
        size = {"rect": lambda: f"{p.w} x {p.h}", "circle": lambda: f"dia {p.d}",
                "slot": lambda: f"slot {p.length} x {p.width}", "polygon": lambda: f"{len(p.points)}-gon",
                "tube": lambda: f"{p.w} x {p.h} wall {p.t}",
                "path": lambda: f"outline of {len(p.segments)} lines/arcs"}.get(p.shape, lambda: "")()
        return f"{f.op} {p.shape} {size} at ({getattr(p, 'u', '-')}, {getattr(p, 'v', '-')}), depth {f.depth}"
    if k == "hole":
        s = f.spec
        extra = f", c'bore {s.cbore_d} x {s.cbore_depth}" if s.cbore_d else (f", depth {s.depth}" if s.depth else "")
        return f"{s.type} hole dia {s.d} at ({f.u}, {f.v}){extra}" + (f"  [{s.thread}]" if s.thread else "")
    if k == "pattern":
        return f"{f.mode} pattern of {f.seed} x {f.count}" + (f", pitch {f.pitch}" if f.mode != "circular" else "")
    if k == "edge_op":
        return f"{f.operation} {f.size} on {len(f.edges)} edge set(s)"
    return k


def answer_keys(part: str) -> Optional[Path]:
    """The answer-key folder (MTI_BENCH_DATA) when it holds a key for ``part``, else None."""
    try:
        from bench import config
        root = config.data_root(required=False)
    except Exception:
        return None
    return root if root is not None and (Path(root) / part / "key.json").is_file() else None


def score_lines(row: Optional[dict]) -> list[str]:
    """Step 7's text for one bench.score part row (None: the part has no answer key)."""
    from bench.score import top_lost
    if row is None:
        return ["not scored (no answer key)"]
    if row.get("error"):
        return [f"[red]not scored: {row['error']}[/red]"]
    if row.get("status"):
        return [row["status"]]
    prac = (row.get("practices") or {}).get("score")
    kind = row.get("key_kind")
    lines = [f"geometry score [bold]{row['score']:.1f}[/bold] / 100 · "
             + ("[bold green]exact[/bold green]" if row.get("exact") else "not exact")
             + f" · MTI practices {f'{prac:.1f}' if prac is not None else 'n/a'} (separate score)"
             + (f" · {kind} answer key" if kind else "")]
    lost = top_lost(row, 3)
    if lost:
        lines.append("features that lost points:")
    for x in lost:
        reason = f": {x['reason']}" if x.get("reason") else ""
        lines.append(f"  {x['feature_id']} ({x['type']}) -{x['points_lost']:.1f} pts, {x['status']}; "
                     f"blame {x['blame'] or '?'}{reason}"[:150])
    return lines


def score_headline(row: Optional[dict]) -> str:
    """The summary panel's one score line."""
    if row is None:
        return "Benchmark score: not scored (no answer key)"
    if row.get("error"):
        return f"Benchmark score: not scored ({str(row['error'])[:80]})"
    if row.get("status"):
        return f"Benchmark score: {row['status']}"
    prac = (row.get("practices") or {}).get("score")
    return (f"Benchmark score: geometry {row['score']:.1f}" + (" (exact)" if row.get("exact") else "")
            + f" · practices {f'{prac:.1f}' if prac is not None else 'n/a'}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--part", default="SB11033")
    ap.add_argument("--live", action="store_true", help="plan with the pinned model now (paid, budget-guarded)")
    ap.add_argument("--no-pause", action="store_true")
    ap.add_argument("--show-drawing", action="store_true", help="open the drawing even with --no-pause (recordings)")
    ap.add_argument("--hold", type=float, default=0.0, help="seconds to keep the final screen up (recordings)")
    ap.add_argument("--arrange", action="store_true", help="recordings: the part's window left and in front")
    ap.add_argument("--pace", type=float, default=1.5, help="seconds between SolidWorks features")
    ap.add_argument("--no-solidworks", action="store_true")
    ap.add_argument("--iou", action="store_true",
                    help="also show IoU vs MTI's model (ground_truth.step): a secondary diagnostic")
    ap.add_argument("--from", dest="src", type=Path, default=ROOT / "output",
                    help="MTI audit part folders (<dir>/<part>/source, plan.json, ground_truth.step)")
    args = ap.parse_args()

    from pipeline import budget
    from pipeline.ir.compile_cadquery import emit_script, run_script
    from pipeline.ir.from_v1 import dims_of, reference_ids
    from pipeline.ir.model import BuildPlan
    from pipeline.ir_pipeline import PartSpec, dev_parts, get_extraction, images_for
    from pipeline.schema import DrawingData
    from run_models import resolve_unknowns
    from pipeline.ir.compile_solidworks import compile_solidworks
    from pipeline.ir_pipeline import connect_sw

    quiet()   # after the imports: each module's logger setup resets the level

    global STEPS
    spec = next((s for s in dev_parts() if s.part == args.part), None)
    saved = ROOT / "output" / "ir_runs" / args.part
    if spec is None:   # an MTI audit part: drawing in <src>/<part>/source, saved run next to it
        saved = args.src / args.part
        pdfs = sorted(p for p in (saved / "source").glob("*") if p.suffix.lower() == ".pdf")
        if not pdfs or not (saved / "plan.json").exists():
            console.print(f"[red]Unknown part {args.part}: no dev part, and no {saved}/source/*.pdf with a "
                          f"saved plan.json. Dev parts: {[s.part for s in dev_parts()]}[/red]")
            return 2
        spec = PartSpec(args.part, pdfs[0])
    gt = saved / "ground_truth.step"   # the reference model, exported by mti_groundtruth.py
    # A public part (public_demo.py) is shown to other companies: no client names on screen. It
    # has no signed bench keys; NIST's own model is its answer key (IoU is its score).
    public, key_name = answer_key(saved)
    if public:   # never map a public part's material through MTI's library (nor show "MTI library")
        os.environ["MTI_MATERIALS_PATH"] = str(saved / "_no_client_materials.json")   # absent: generic table
    keys = None if public else answer_keys(spec.part)
    show_score = keys is not None or gt.exists()
    STEPS = 8 if show_score else 7
    # public parts keep their demo files with the public data, away from the MTI output tree
    out = saved / "demo" if public else ROOT / "output" / "demo" / spec.part
    out.mkdir(parents=True, exist_ok=True)
    t0, spent0 = time.time(), budget.spent_usd()

    console.print(Panel.fit(
        f"[bold]2D drawing -> verified SolidWorks part[/bold]\n"
        f"Part [bold cyan]{spec.part}[/bold cyan] · model {model_label()} · mode "
        f"{'[bold yellow]LIVE[/bold yellow] (plans now)' if args.live else '[bold green]REPLAY[/bold green] (saved plan, free)'}",
        border_style="bold blue"))
    pause(args)

    # 1 -------------------------------------------------------------------------
    step(1, "The drawing", ("A standard drawing made from a public NIST test model" if public else
                            "A scanned engineering drawing") + ": the only input. Full sheet first, then view crops.")
    images = images_for(spec)
    src = spec.views if spec.views.is_file() else spec.views / f"{spec.part}.png"
    console.print(f"  {len(images)} image(s): " + ", ".join(label for label, _, _ in images))
    console.print(f"  [dim]{src}[/dim]")
    drawing_window = None
    if not args.no_pause or args.show_drawing:   # rehearsals stay quiet; meetings and videos show it
        try:
            if args.arrange:   # recordings: a clean window on the left, never the user's own browser
                from demo_windows import show_image_window
                drawing_window = show_image_window(src)
            else:
                os.startfile(str(src))   # noqa: S606 - opens the drawing in the default viewer
        except Exception:
            pass
    pause(args)

    # 2 -------------------------------------------------------------------------
    step(2, f"What {model_label()} read", "Every dimension gets an ID (D001...). The plan may only use these IDs.")
    raw, how = get_extraction(spec, images, out, [saved, ROOT / "output" / "astra_2026-10-04", ROOT / "output" / "ir_runs"])
    resolve_unknowns(raw, spec.part)
    m = DrawingData.model_validate(raw)
    dims, refs = dims_of(m), reference_ids(m)
    t = Table(show_header=True, header_style="bold", box=None)
    for c in ("ID", "value", "what it is"):
        t.add_column(c)
    for d in m.dimensions[:18]:
        unit = "deg" if d.type.value == "angular" else d.unit.value
        t.add_row(d.id, f"{d.value:g} {unit}", (d.applies_to or "").replace("_", " ")[:60])
    console.print(t)
    if len(m.dimensions) > 18:
        console.print(f"  [dim]... {len(m.dimensions) - 18} more[/dim]")
    console.print(f"  [dim]{how}[/dim]")
    pause(args)

    # 3 -------------------------------------------------------------------------
    step(3, "The build plan", "Every coordinate is an expression over drawing dimensions, e.g. 'D001 / 2'. "
                              "Nothing is a free number unless the plan says why.")
    if args.live:
        from pipeline.planner import OpenAIPlanner
        from pipeline.token_tracker import scope
        with console.status(f"[bold yellow]{model_label()} is planning the part from the drawing...[/bold yellow]"), \
                scope(part=spec.part):
            pr = OpenAIPlanner().plan(m, [(label, b64) for label, _, b64 in images], dims, refs)
        if pr.plan is None:
            console.print(f"[red]No plan ({pr.error}). Falling back to the saved plan.[/red]")
            plan = BuildPlan.model_validate(json.loads((saved / "plan.json").read_text(encoding="utf-8"))["plan"])
        else:
            plan = pr.plan
            (out / "plan.json").write_text(json.dumps({"dims": dims, "plan": plan.model_dump(mode="json")}, indent=2),
                                           encoding="utf-8")
    else:
        plan_text = (saved / "plan.json").read_text(encoding="utf-8")
        plan = BuildPlan.model_validate(json.loads(plan_text)["plan"])
        (out / "plan.json").write_text(plan_text, encoding="utf-8")   # bench.score's blame reads it
    from pipeline.ir.defaults import apply_defaults, nominal_fractions
    plan, defaults = apply_defaults(plan, dims)   # documented answers to vague callouts
    from pipeline.ir.order import edge_ops_last   # MTI C4: fillets and chamfers last (E048)
    plan, moved = edge_ops_last(plan)
    if moved:
        defaults.append(f"build order: {', '.join(moved)} moved after the cuts (fillets and chamfers last)")
    dims, fractions = nominal_fractions(plan, dims, raw)
    defaults += fractions
    t = Table(show_header=True, header_style="bold", box=None)
    for c in ("ID", "feature", "status"):
        t.add_column(c)
    for f in plan.features:
        color = {"planned": "green", "unresolved": "yellow", "unsupported": "dim"}[f.status]
        t.add_row(f.id, summarize(f)[:95], f"[{color}]{f.status}[/{color}]")
    console.print(t)
    pause(args)

    # 4 -------------------------------------------------------------------------
    step(4, "Gate 1: deterministic checks", "Unknown dimensions, invented numbers, broken references: rejected "
                                            "before anything is built. Where the drawing leaves a call open, the "
                                            "engineer's decision is shown, never silent.")
    findings = plan.check(dims, refs)
    hard = [f for f in findings if f.severity == "error" and f.code != "unresolved"]
    console.print("  [bold green]PASS[/bold green] - every number traces to the drawing" if not hard
                  else f"  [bold red]REJECT[/bold red] - {[f.message for f in hard]}")
    questions = [f for f in plan.features if f.status == "unresolved"]
    for f in questions:
        console.print(f"  [yellow]? question for an engineer[/yellow] {f.id}: {f.rationale}")
    for d in defaults:
        console.print(f"  [magenta]= default rule[/magenta] {d}")
    for f in [f for f in plan.features if f.status == "planned" and f.decision is not None]:
        d = f.decision
        console.print(f"  [bold blue]> engineer's decision[/bold blue] {f.id}: {d.question[:70]} -> "
                      f"[bold]{d.choice[:70]}[/bold] [dim]({d.basis}, {d.confidence})[/dim]")
    flagged = [f for f in plan.features if f.status == "planned" and f.justification]
    for f in flagged[:3]:
        console.print(f"  [cyan]i flagged for review[/cyan] {f.id}: {f.justification[:110]}")
    if hard:
        return 7
    pause(args)

    # 5 -------------------------------------------------------------------------
    step(5, "Reference model (CadQuery)", "An independent, deterministic build of the plan: the yardstick "
                                          "SolidWorks is checked against. Also exported as STEP.")
    with console.status("building the reference..."):
        cq = run_script(emit_script(plan, dims, strict=False), out)
    fm = cq.feature_map
    bb = fm["bbox"]
    console.print(f"  volume {fm['volume']:.4f} {plan.frame.units}^3 · size "
                  f"{bb[3] - bb[0]:.3f} x {bb[4] - bb[1]:.3f} x {bb[5] - bb[2]:.3f} {plan.frame.units}")
    holes = [h for hs in fm["holes"].values() for h in hs if h["measured"]]
    if holes:
        console.print(f"  {len(holes)} hole(s) measured on the reference solid")
    console.print(f"  [dim]{cq.step_path}[/dim]")
    pause(args, "press Enter to build it in SolidWorks")

    # 6 -------------------------------------------------------------------------
    sw_ok, app = None, None
    if not args.no_solidworks:
        step(6, "SolidWorks builds it, feature by feature", "After every feature the part's volume must match "
                                                           "the reference. A wrong direction is undone and retried.")
        with console.status("connecting to SolidWorks..."):
            app, pmap, template = connect_sw()
            try:
                app.Visible = True
            except Exception:
                pass

        arranged = [False]

        def progress(f, res):
            if args.arrange and not arranged[0]:
                try:
                    from demo_windows import front_document
                    arranged[0] = front_document(app.ActiveDoc.GetTitle)
                    if drawing_window is not None:   # the part takes the drawing's place
                        drawing_window.terminate()
                except Exception:
                    arranged[0] = True
            ok = res.status == "built"
            mark = "[green]OK[/green]" if ok else ("[dim]--[/dim]" if res.status == "skipped" else "[red]!![/red]")
            note = "volume matches reference" if ok else res.status + (f" ({res.note})" if res.note else "")
            console.print(f"  {mark} {f.id:5s} {f.kind:8s} {note}")
            try:
                app.ActiveDoc.ViewZoomtofit2()
            except Exception:
                pass
            time.sleep(args.pace)

        rep = compile_solidworks(app, plan, dims, fm, out, template, pmap, progress=progress,
                                 keep_open=True)   # the audience looks at it
        sw_ok = rep.ok
        console.print(f"  final volume {'matches' if rep.volume_ok else 'DIFFERS'} · size "
                      f"{'matches' if rep.bbox_ok else 'DIFFERS'} · saved {rep.sldprt}")
        if rep.convention == "mti":
            console.print(f"  {'Shop' if public else 'MTI'} conventions: origin {'centered' if rep.origin_ok else 'NOT centered'} on the base "
                          f"body · base sketch on the Top plane · through holes Up To Next")
        if plan.weldment:
            show_cut_list(app, plan)
        pause(args)

    # 7 (an answer key, or MTI's model; a public part: NIST's model) ------------
    row, mti = None, None
    if show_score and public:
        step(7, f"Compared with {key_name}", f"{key_name[0].upper() + key_name[1:]} of this part, never shown to "
             "the pipeline, as the answer key. Aligned, then overlap and surface distance.")
        import cadquery as cqm
        from pipeline.ir.score import aligned, clocked, iou, load_one_solid, surface_deviation
        with console.status(f"comparing with {key_name}..."):
            a = load_one_solid(cq.step_path)   # weldments: one solid each
            b = load_one_solid(gt)
            value, key = iou(a, b)
            c = aligned(a, b, key) if key else None
            cv, _, c = clocked(c, b, base=value) if c is not None else (value, 0.0, None)
            dev = surface_deviation(c, b) if c is not None else None
            mti = (max(value, cv), a.Volume() / b.Volume(), dev)
        console.print(f"  overlap (IoU) [bold]{mti[0]:.4f}[/bold] · volume ratio {mti[1]:.4f}"
                      + (f" · surface distance mean {dev['mean']:.2f} mm, max {dev['max']:.2f} mm" if dev else ""))
        pause(args)
    elif show_score:
        step(7, "Scored against the answer key", "bench.score: every feature of the signed answer key, matched "
             "within tolerance; points lost are blamed on the pipeline stage that lost them.")
        if keys is not None:
            from bench.score import score_run_dir
            with console.status("scoring..."):
                res = score_run_dir(out.parent, [spec.part], keys, sw=app if sw_ok is not None else None,
                                    no_sw=sw_ok is None, sw_built=sw_ok is not None)
            row = next((r for r in res["parts"] if r["part"] == spec.part),
                       {"part": spec.part, "error": res.get("message") or "no result"})
        for line in score_lines(row):
            console.print(f"  {line}")
        if plan.weldment and gt.exists():
            show_members(saved)
        if args.iou and gt.exists():
            from pipeline.ir.score import aligned, clocked, iou, load_one_solid, surface_deviation
            with console.status("comparing with MTI's model..."):
                a = load_one_solid(cq.step_path)   # weldments: one solid each
                b = load_one_solid(gt)
                value, key = iou(a, b)
                c = aligned(a, b, key) if key else None
                cv, _, c = clocked(c, b, base=value) if c is not None else (value, 0.0, None)
                dev = surface_deviation(c, b) if c is not None else None
                mti = (max(value, cv), a.Volume() / b.Volume(), dev)
            console.print(f"  [dim]secondary diagnostic, vs MTI's model: overlap (IoU) {mti[0]:.4f} · "
                          f"volume ratio {mti[1]:.4f}"
                          + (f" · surface distance mean {dev['mean']:.2f} mm, max {dev['max']:.2f} mm"
                             if dev else "") + "[/dim]")
        pause(args)

    # last ------------------------------------------------------------------------
    step(STEPS, "Result", "What a reviewing engineer gets.")
    cost = budget.spent_usd() - spent0
    lines = [
        f"Part [bold]{spec.part}[/bold]: "
        + ("[bold green]built in SolidWorks, every feature verified[/bold green]" if sw_ok
           else "[bold yellow]reference built[/bold yellow]" if sw_ok is None else "[bold red]check the log[/bold red]"),
        f"Features planned: {sum(f.status == 'planned' for f in plan.features)} · questions for an engineer: "
        f"{len(questions)} · values flagged for review: {len(flagged)} · default rules applied: {len(defaults)}",
        *([f"Against {key_name}: overlap {mti[0]:.4f} · volume ratio {mti[1]:.4f}"] if public and mti else []),
        *([score_headline(row)] if show_score and not public else []),
        *([f"IoU vs MTI's model (diagnostic): {mti[0]:.4f} · volume ratio {mti[1]:.4f}"] if mti and not public else []),
        f"Time: {time.time() - t0:.0f} s (including pauses) · API cost this run: ${cost:.2f}"
        + ("" if args.live else " (replay)")
        + ("" if public else f" · budget used ${budget.spent_usd():.2f} of ${budget.cap_usd():.0f}"),
        f"Files: {out}",
    ]
    console.print(Panel("\n".join(lines), border_style="bold green" if sw_ok else "yellow"))
    time.sleep(args.hold)   # recordings: keep the summary on screen
    return 0


if __name__ == "__main__":
    sys.exit(main())
