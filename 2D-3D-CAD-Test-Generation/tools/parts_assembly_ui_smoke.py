"""End-to-end smoke test of the Parts -> Assembly UI backend, against a RUNNING Solid Flow UI server (no hidden state, standard library only).

    python tools/parts_assembly_ui_smoke.py --base http://127.0.0.1:8200 --level 3 [--worker solidworks|mock] [--no-recording] [--timeout 1500]

Submits the packaged benchmark inputs exactly as the page does (multipart: parts, drawing, BOM), polls the job to a terminal state, then checks:
  state VERIFIED, every required gate true, only the base fixed (result.full_definition), 0 interference, and that EVERY registered artifact downloads with
  the registered size (and, when the manifest carries one, the registered sha256). Exits 0 only when all of that holds; a mock-worker job is reported as
  PREVIEW and never passes as a verification. Reads only Input_Parts / Assembly_Drawing / BOM (never Evaluator_Only).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "SolidFlow_Assembly_Tests" / "Benchmarks"
REQUIRED_GATES = ("completeness", "full_definition", "interference", "exploded_view", "exports")


def _multipart(fields: dict, files: list[tuple[str, Path, str]]) -> tuple[bytes, str]:
    b = uuid.uuid4().hex
    out = bytearray()
    for k, v in fields.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    for name, path, ctype in files:
        out += f'--{b}\r\nContent-Disposition: form-data; name="{name}"; filename="{path.name}"\r\nContent-Type: {ctype}\r\n\r\n'.encode() + path.read_bytes() + b"\r\n"
    out += f"--{b}--\r\n".encode()
    return bytes(out), f"multipart/form-data; boundary={b}"


def _get(url: str, timeout: float = 30):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read(), r.headers.get("content-type", "")


def _json(url: str, timeout: float = 30):
    return json.loads(_get(url, timeout)[0].decode("utf-8"))


def evaluate(job: dict, downloads: list[dict]) -> list[tuple[str, bool, str]]:
    """Pure check of a finished job and its artifact downloads -> [(name, ok, detail)]."""
    r = job.get("result") or {}
    gates = r.get("gates") or {}
    fd = r.get("full_definition") or {}
    checks = [("state VERIFIED", job.get("state") == "VERIFIED", str(job.get("state")))]
    for g in REQUIRED_GATES:
        checks.append((f"gate {g}", gates.get(g) is True, str(gates.get(g))))
    if "recording" in gates and gates.get("recording") is not None:
        checks.append(("gate recording", gates.get("recording") is True, str(gates.get("recording"))))
    checks.append(("full definition: not fully constrained is empty", fd.get("pass") is True and not fd.get("not_fully_constrained"), json.dumps(fd.get("not_fully_constrained"))))
    checks.append(("exactly one fixed component (the base)", len(fd.get("fixed_components") or []) == 1, json.dumps(fd.get("fixed_components"))))
    checks.append(("0 unintended interference", r.get("interference_count") == 0, str(r.get("interference_count"))))
    bad = [d for d in downloads if not d["ok"]]
    checks.append((f"{len(downloads)} registered artifacts download intact", bool(downloads) and not bad, ", ".join(d["id"] + ": " + d["detail"] for d in bad[:4])))
    return checks


def run(base: str, level: int, worker: str, recording: bool, timeout: float) -> int:
    bench = ROOT / f"Level_{level}"
    files = [("parts", p, "application/octet-stream") for p in sorted((bench / "Input_Parts").glob("*.step"))]
    files += [("drawing", bench / "Assembly_Drawing" / "Assembly.pdf", "application/pdf"), ("bom", bench / "BOM" / "components.csv", "text/csv")]
    body, ctype = _multipart({"level": level, "worker": worker, "recording": str(recording).lower(), "exploded": "true", "max_cost_usd": 2, "note": "ui-smoke"}, files)
    req = urllib.request.Request(base + "/api/parts-assembly/jobs", data=body, headers={"Content-Type": ctype}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            sub = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        print("SUBMIT REFUSED:", e.code, e.read().decode()[:300]); return 2
    jid = sub["job_id"]; print("job", jid, "state", sub["state"], "(idempotent: an identical active job already existed)" if sub.get("idempotent") else "")
    t0, last = time.time(), None
    while time.time() - t0 < timeout:
        j = _json(f"{base}/api/parts-assembly/jobs/{jid}")
        e = j.get("last_event") or {}
        line = f"{j['state']:9s} {e.get('stage')}: {(e.get('message') or '')[:80]}"
        if line != last:
            print(f"[{int(time.time() - t0):4d}s] {line}", flush=True); last = line
        if j["state"] in ("VERIFIED", "FAILED", "CANCELLED", "REVIEW_REQUIRED"):
            break
        if (j.get("stalled_s") or 0) >= 240:
            print(f"STALLED {j['stalled_s']} s with no event: SolidWorks may be waiting on a dialog"); return 3
        time.sleep(10)
    else:
        print("TIMEOUT"); return 3
    arts = _json(f"{base}/api/parts-assembly/jobs/{jid}/artifacts").get("artifacts", [])
    downloads = []
    for a in arts:
        if not a.get("available", True):
            continue
        try:
            data, _ = _get(f"{base}/api/parts-assembly/jobs/{jid}/artifacts/" + "/".join(urllib.parse.quote(p, safe="") for p in a["id"].split("/")), timeout=120)
            ok = (a.get("size") is None or len(data) == a["size"]) and (not a.get("sha256") or hashlib.sha256(data).hexdigest() == a["sha256"])
            downloads.append({"id": a["id"], "ok": ok, "detail": f"{len(data)} bytes vs registered {a.get('size')}"})
        except Exception as ex:      # noqa: BLE001
            downloads.append({"id": a["id"], "ok": False, "detail": f"{type(ex).__name__}: {ex}"})
    checks = evaluate(j, downloads)
    for name, ok, detail in checks:
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  [{detail}]"))
    r = j.get("result") or {}
    print(f"elapsed {round((r.get('elapsed_ms') or 0) / 1000)} s, API cost ${(r.get('run_cost') or {}).get('usd')}")
    if worker == "mock":
        print("PREVIEW: the mock worker runs no CAD; this is never a verification"); return 4
    return 0 if all(ok for _, ok, _ in checks) else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8200"); ap.add_argument("--level", type=int, choices=(3, 4), default=3)
    ap.add_argument("--worker", choices=("solidworks", "mock"), default="solidworks"); ap.add_argument("--no-recording", action="store_true")
    ap.add_argument("--timeout", type=float, default=1500)
    a = ap.parse_args(argv)
    return run(a.base.rstrip("/"), a.level, a.worker, not a.no_recording, a.timeout)


if __name__ == "__main__":
    sys.exit(main())
