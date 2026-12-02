"""Record a demo as a video: ffmpeg captures the screen while demo.py replays a part.

    python demo_record.py --part SB18966 --from ./output --video output/demo_videos/SB18966.mp4

demo.py runs unattended (--no-pause, --pace) in its own console window, so the recording shows
the narration and SolidWorks building the part. Arrange the two windows side by side first; the
whole desktop is recorded unless --window names one window title. REPLAY only: no API calls, $0.
Needs ffmpeg (FFMPEG env var, or on PATH). Windows only.

Videos of MTI parts are MTI data: keep them out of git (output/ is local).
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def ffmpeg_exe() -> str:
    exe = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if not exe:
        raise SystemExit("ffmpeg not found: install it (winget install Gyan.FFmpeg) or set FFMPEG")
    return exe


def ffmpeg_args(exe: str, video: Path, fps: int, window: str | None) -> list[str]:
    """gdigrab capture of the desktop (or one window by title), H.264, playable everywhere."""
    src = ["-i", f"title={window}"] if window else ["-i", "desktop"]
    return [exe, "-y", "-loglevel", "error", "-f", "gdigrab", "-framerate", str(fps), "-draw_mouse", "0",
            *src, "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "23", "-pix_fmt", "yuv420p", str(video)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--part", help="demo.py: the part to replay")
    ap.add_argument("--script", default="demo.py", help="the demo to record (demo.py or weldment_demo.py)")
    ap.add_argument("--from", dest="src", type=Path, default=ROOT / "output")
    ap.add_argument("--video", type=Path, required=True)
    ap.add_argument("--pace", type=float, default=1.0, help="seconds between SolidWorks features")
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--window", help="record only this window title (default: the whole desktop)")
    ap.add_argument("--lead", type=float, default=2.0, help="seconds recorded before and after the demo")
    ap.add_argument("--hold", type=float, default=8.0, help="seconds the demo keeps its final screen up")
    args = ap.parse_args()

    args.video.parent.mkdir(parents=True, exist_ok=True)
    arrange = os.name == "nt" and not args.window
    if arrange:
        from demo_windows import top_windows
        before = top_windows()
    else:
        before = {}
    rec = subprocess.Popen(ffmpeg_args(ffmpeg_exe(), args.video, args.fps, args.window), stdin=subprocess.PIPE)
    try:
        time.sleep(args.lead)
        env = dict(os.environ, PYTHONUTF8="1")
        if args.script == "demo.py":
            if not args.part:
                raise SystemExit("--part is required for demo.py")
            demo = [sys.executable, str(ROOT / "demo.py"), "--part", args.part, "--from", str(args.src),
                    "--no-pause", "--show-drawing", "--pace", str(args.pace), "--hold", str(args.hold)]
            demo += ["--arrange"] if not args.window else []
        else:
            demo = [sys.executable, str(ROOT / args.script), "--no-pause", "--pace", str(args.pace),
                    "--hold", str(args.hold)] + (["--arrange"] if not args.window else [])
        flags = subprocess.CREATE_NEW_CONSOLE if os.name == "nt" else 0
        proc = subprocess.Popen(demo, cwd=ROOT, env=env, creationflags=flags)
        if arrange:
            from demo_windows import dock_new_window
            print(f"narration console docked on the right: {dock_new_window(before)}")
        code = proc.wait()
        time.sleep(args.lead)
    finally:
        try:
            rec.communicate(b"q", timeout=30)   # ffmpeg finishes the file cleanly on "q"
        except subprocess.TimeoutExpired:
            rec.kill()
    size = args.video.stat().st_size / 1e6 if args.video.exists() else 0
    print(f"demo exit {code}; video {args.video} ({size:.1f} MB)")
    return code


if __name__ == "__main__":
    sys.exit(main())
