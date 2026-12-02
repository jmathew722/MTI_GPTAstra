"""Narrated weldment demo (public, no client data): a tube frame built with SolidWorks' Weldments
toolset, each member verified, and the cut list SolidWorks makes from it.

    python weldment_demo.py                 # 27 x 21 in frame of 3 x 3 x .25 square tube, one cross bar
    python weldment_demo.py --pace 1.5 --cross-bars 2 --no-pause
    python demo_record.py --script weldment_demo.py --video output/demo_videos/weldment_frame.mp4

Phase 1 of the weldment track (spec docs/superpowers/specs/2026-11-29-structural-members-design.md):
the frame's layout is given here; next it comes from the drawing through the Feature IR. Profiles
come from SolidWorks' bundled ANSI inch library. $0: no API calls. Windows + SolidWorks.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

ROOT = Path(__file__).resolve().parent
console = Console()
STEPS = 4


def step(n: int, title: str, blurb: str) -> None:
    console.print()
    console.print(Panel(f"[bold]{title}[/bold]\n[dim]{blurb}[/dim]", title=f"Step {n} of {STEPS}",
                        title_align="left", border_style="cyan"))


def pause(args) -> None:
    if not args.no_pause:
        console.input("[dim]press Enter to continue[/dim]")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--length", type=float, default=27.0, help="outside length, in")
    ap.add_argument("--width", type=float, default=21.0, help="outside width, in")
    ap.add_argument("--tube", default="3 x 3 x 0.25", help="square-tube size in the bundled library")
    ap.add_argument("--cross-bars", type=int, default=1)
    ap.add_argument("--pace", type=float, default=1.5, help="seconds between members")
    ap.add_argument("--no-pause", action="store_true")
    ap.add_argument("--hold", type=float, default=0.0, help="seconds to keep the final screen up (recordings)")
    ap.add_argument("--arrange", action="store_true", help="recordings: the part's window left and in front")
    args = ap.parse_args()

    import logging
    logging.disable(logging.WARNING)
    from pipeline.ir_pipeline import connect_sw
    from pipeline.weldment_members import build_members, frame_layout, profile_path, sizes

    tube = float(args.tube.split("x")[0])
    layout = frame_layout(args.length, args.width, tube, args.cross_bars)
    profile = profile_path("ansi inch", "square tube")

    console.print(Panel(f"[bold]Weldment demo[/bold] · {args.length:g} x {args.width:g} in tube frame · "
                        f"[bold green]$0[/bold green] (no AI calls in this demo)", border_style="bold blue"))

    step(1, "The frame", "What a weldment drawing gives: members, their profile and size, and how they "
                         "meet. Here the rails run outside to outside and the other members fit between them "
                         "(butt joints, square-cut ends: how MTI builds its tube frames).")
    t = Table(show_header=True, header_style="bold", box=None)
    for c in ("member", "from (in)", "to (in)", "length (in)"):
        t.add_column(c)
    for name, (x1, y1), (x2, y2) in layout:
        t.add_row(name, f"{x1:g}, {y1:g}", f"{x2:g}, {y2:g}", f"{((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5:g}")
    console.print(t)
    console.print(f"  profile: square tube {args.tube} (SolidWorks ANSI inch weldment library)")
    pause(args)

    step(2, "SolidWorks builds it with the Weldments toolset", "A Weldment feature, then one Structural "
                                                              "Member per member on its layout line. Each "
                                                              "member is checked as it lands.")
    with console.status("connecting to SolidWorks..."):
        app, _pmap, template = connect_sw()
        app.Visible = True
        if args.tube not in sizes(app, profile):
            console.print(f"[red]{args.tube} is not in {profile.name}: {sizes(app, profile)}[/red]")
            return 2

    arranged = [False]

    def progress(m):
        mark = "[green]OK[/green]" if m.built else "[red]!![/red]"
        console.print(f"  {mark} {m.name:12s} {m.length_in:6.2f} in   body {m.volume_in3:8.3f} in3   "
                      f"extent {m.extent_in:6.2f} in")
        try:
            doc = app.ActiveDoc
            if args.arrange and not arranged[0]:
                from demo_windows import front_document
                arranged[0] = front_document(doc.GetTitle)
            doc.ClearSelection2(True)
            doc.ShowNamedView2("*Isometric", 7)
            doc.ViewZoomtofit2()
        except Exception:
            pass
        time.sleep(args.pace)

    rep = build_members(app, template, layout, profile, args.tube, progress=progress)
    pause(args)

    step(3, "Verified", "Every member's volume / length must give the same profile area, and every body's "
                        "length must equal its layout line: a wrong joint or a missing member shows here.")
    console.print(f"  profile area {rep.area_in2:.4f} in2, the same on all {len(rep.members)} members"
                  if rep.ok else "  [red]a member failed its check (see the log)[/red]")
    if rep.box_in:
        b = sorted(rep.box_in, reverse=True)
        console.print(f"  frame size {b[0]:g} x {b[1]:g} x {b[2]:g} in "
                      f"(drawing: {args.length:g} x {args.width:g} x {tube:g})")
    pause(args)

    step(4, "The cut list", "SolidWorks groups identical members into cut-list items, with length and "
                            "quantity: what goes to the saw.")
    t = Table(show_header=True, header_style="bold", box=None)
    for c in ("item", "qty", "length (in)", "description"):
        t.add_column(c)
    for it in rep.cut_list:
        p = it["properties"]
        t.add_row(it["folder"].split("<")[-1].rstrip(">") if "<" in it["folder"] else it["folder"],
                  p.get("QUANTITY", str(it["bodies"])), p.get("LENGTH", "-"), p.get("DESCRIPTION", "-"))
    console.print(t)
    total = rep.cut_list[0]["properties"].get("TOTAL LENGTH") if rep.cut_list else None
    if total:
        console.print(f"  total tube: {total} in")
    console.print()
    console.print(Panel(("[bold green]Weldment built in SolidWorks, every member verified[/bold green]"
                         if rep.ok else "[bold red]check the log[/bold red]")
                        + f"\n{len(rep.members)} structural members · {len(rep.cut_list)} cut-list items · "
                          "next: members read from the drawing", border_style="bold green" if rep.ok else "red"))
    time.sleep(args.hold)
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
