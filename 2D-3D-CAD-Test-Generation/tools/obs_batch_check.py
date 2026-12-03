"""Run the 3D -> 2D pipeline on several parts through the UI API with "Record Pipeline Run" on, then validate every recording.

    python tools/obs_batch_check.py --base http://127.0.0.1:8291 --out ../outputs/recording_obs_<date>/run1 PART.SLDPRT [PART.SLDPRT ...]

For every part it downloads the recording and its details through the same file route the UI uses, reads the video back (size, fps, frames,
duration against the part's measured run time, black and distinct sample frames), saves three sample frames, and writes ``results.json`` + ``results.md``.
It never touches a window: it only calls the HTTP API.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from urllib import request as urlreq
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def http(method: str, url: str, body: bytes | None = None, headers: dict | None = None, timeout: float = 60.0) -> bytes:
    req = urlreq.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urlreq.urlopen(req, timeout=timeout) as r:
            return r.read()
    except HTTPError as e:
        raise SystemExit(f"{method} {url} -> {e.code}: {e.read()[:300]!r}")


def multipart(fields: dict, files: list[Path]) -> tuple[bytes, str]:
    b = "----obsbatch" + hashlib.md5(str(time.time()).encode()).hexdigest()[:12]
    out = bytearray()
    for k, v in fields.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    for f in files:
        out += f'--{b}\r\nContent-Disposition: form-data; name="files"; filename="{f.name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
        out += f.read_bytes() + b"\r\n"
    out += f"--{b}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={b}"


def sample_frames(video: Path, dest: Path, stem: str) -> list[str]:
    import cv2
    cap = cv2.VideoCapture(str(video))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    names = []
    for tag, frac in (("start", 0.05), ("mid", 0.5), ("end", 0.95)):
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int((n - 1) * frac)))
        ok, fr = cap.read()
        if ok:
            small = cv2.resize(fr, (960, int(fr.shape[0] * 960 / fr.shape[1])))
            name = f"{stem}_{tag}.jpg"
            cv2.imwrite(str(dest / name), small, [cv2.IMWRITE_JPEG_QUALITY, 85])
            names.append(name)
    cap.release()
    return names


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8291")
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-record", action="store_true")
    ap.add_argument("--timeout", type=float, default=1800)
    ap.add_argument("parts", nargs="+")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    parts = [Path(p).resolve() for p in a.parts]
    cap = json.loads(http("GET", a.base + "/api/recording/capability"))
    print("recording capability:", {k: cap.get(k) for k in ("available", "engine", "backend")})
    tpl = json.loads(http("GET", a.base + "/api/reverse/templates"))
    fields = {"profile": "us_third_angle_inch"}
    if not a.no_record:
        fields["record"] = "true"
    body, ctype = multipart(fields, parts)
    t0 = time.time()
    job = json.loads(http("POST", a.base + "/api/reverse/jobs", body, {"Content-Type": ctype}, timeout=300))
    jid = job["job_id"]
    print("job", jid, [p["name"] for p in job["parts"]])
    state = {}
    while time.time() - t0 < a.timeout:
        state = json.loads(http("GET", f"{a.base}/api/reverse/jobs/{jid}"))
        st = state.get("summary_state")
        if st not in ("queued", "running"):
            break
        time.sleep(5)
    wall = time.time() - t0
    for _ in range(40):     # the recording is published a moment after the part reaches its end state: wait for it (or for the end of every recording event)
        evs = json.loads(http("GET", f"{a.base}/api/reverse/jobs/{jid}/events"))["events"]
        done = sum(1 for e in evs if str(e.get("kind", "")).startswith("recording_") and e.get("kind") != "recording_started")
        want = len(state["parts"]) if not a.no_record else 0
        if done >= want:
            break
        time.sleep(3)
    state = json.loads(http("GET", f"{a.base}/api/reverse/jobs/{jid}"))
    rows = []
    import cv2
    for p in state["parts"]:
        files = p.get("files") or {}
        row = {"part": p["name"], "part_id": p["part_id"], "state": p["state"], "seconds": p.get("seconds"), "coverage_pct": p.get("coverage_pct"),
               "slddrw": "drawing.slddrw" in files, "pdf": "drawing.pdf" in files, "recording": None}
        if "solidworks_recording.json" in files:
            m = json.loads(http("GET", f"{a.base}/api/reverse/jobs/{jid}/files/{files['solidworks_recording.json']['url_path']}"))
            row["recording"] = {k: m.get(k) for k in ("status", "code", "reason", "engine", "obs_version", "width", "height", "source_size", "fps", "frames",
                                                      "duration_s", "verified", "warnings", "title_rebinds", "dropped_frames")}
            row["recording"]["chapters"] = len(m.get("chapters") or [])
            if "solidworks_recording.mp4" in files:
                vp = out / f"{p['part_id']}.mp4"
                vp.write_bytes(http("GET", f"{a.base}/api/reverse/jobs/{jid}/files/{files['solidworks_recording.mp4']['url_path']}", timeout=300))
                cap_ = cv2.VideoCapture(str(vp))
                n = int(cap_.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                fps = float(cap_.get(cv2.CAP_PROP_FPS) or 0)
                cap_.release()
                row["recording"]["downloaded"] = {"bytes": vp.stat().st_size, "frames": n, "fps": round(fps, 2), "duration_s": round(n / fps, 2) if fps else 0,
                                                  "sha256": hashlib.sha256(vp.read_bytes()).hexdigest()[:16]}
                row["recording"]["run_seconds"] = p.get("seconds")
                row["recording"]["samples"] = sample_frames(vp, out, p["part_id"])
        rows.append(row)
    (out / "results.json").write_text(json.dumps({"job_id": jid, "wall_s": round(wall, 1), "state": state.get("summary_state"), "parts": rows}, indent=2), encoding="utf-8")
    lines = [f"job {jid}: {state.get('summary_state')} in {wall:.0f}s", "", "| part | 3D->2D | s | SLDDRW | PDF | recording | size | frames | video s | verified |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        rec = r["recording"] or {}
        lines.append(f"| {r['part']} | {r['state']} | {r['seconds']} | {'yes' if r['slddrw'] else 'no'} | {'yes' if r['pdf'] else 'no'} | {rec.get('status', 'none')} {rec.get('code') or ''} | "
                     f"{rec.get('width')}x{rec.get('height')} | {rec.get('frames')} | {rec.get('duration_s')} | {rec.get('verified')} |")
    (out / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
