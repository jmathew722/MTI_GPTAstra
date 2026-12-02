"""The API's view of one run revision, built only from the manifest, the IR and the saved reports
(never from a part run, never from memory). See docs/weldments/API.md for the shape."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from pipeline.weldments import scoring
from pipeline.weldments.store import RunStore, StoreError

URL = "/api/weldments/runs/{run}/artifacts/{aid}?revision={rev}"


def _artifact_view(run_id: str, rev: int, a: dict) -> dict:
    return {"id": a["id"], "kind": a["kind"], "name": a["name"], "size": a["size"], "sha256": a["sha256"],
            "url": URL.format(run=run_id, aid=a["id"], rev=rev), "final": bool(a.get("final")), "preview": bool(a.get("preview")),
            "meta": a.get("meta") or {}}


def snapshot(store: RunStore, run_id: str, revision: Optional[int] = None, worker_info: Optional[dict] = None) -> dict:
    revs = store.revisions(run_id)
    if not revs:
        raise StoreError(f"no such run {run_id}")
    rev = revisions_pick(revs, revision)
    man = store.manifest(run_id, rev)
    rd = store.rev_dir(run_id, rev)
    ir = None
    ip = rd / "ir" / "weldment_ir.json"
    if ip.is_file():
        try:
            ir = json.loads(ip.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            ir = None
    mstate = {}
    sp = rd / "members" / "state.json"
    if sp.is_file():
        try:
            mstate = json.loads(sp.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            mstate = {}
    previews = {a["id"][len("member-"):]: a for a in man["artifacts"] if a["kind"] == "member_preview"}
    members = []
    defs = {m["id"]: m for m in (ir or {}).get("members", [])}
    units = (ir or {}).get("units")
    for ins in (ir or {}).get("instances", []):
        d = defs.get(ins["member_id"], {})
        prof = d.get("profile") or {}
        length = None
        if ins.get("start") and ins.get("end"):
            length = round(sum((a - b) ** 2 for a, b in zip(ins["start"], ins["end"])) ** 0.5, 4)
        stt = mstate.get(ins["instance_id"], {})
        members.append({"id": ins["member_id"], "instance_id": ins["instance_id"],
                        "profile": f"{prof.get('shape', '')}" if prof else None, "size": prof.get("size"),
                        "standard": prof.get("standard"), "material": d.get("material") or None, "length": length, "units": units,
                        "status": stt.get("status") or ("pending" if man["state"] in ("queued", "running", "needs_input") else "not_built"),
                        "note": stt.get("note", ""), "evidence": ins.get("evidence") or d.get("evidence"),
                        "preview_url": (f"/api/weldments/runs/{run_id}/members/{ins['instance_id']}.stl?revision={rev}"
                                        if ins["instance_id"] in previews else None)})
    joints = []
    checks = (man.get("validation") or {}).get("checks") or []
    for j in (ir or {}).get("joints", []):
        jc = [c for c in checks if c["id"].startswith(f"JNT-{j['id']}-")]
        status = "unverified" if not jc else ("fail" if any(c["status"] == "fail" for c in jc) else
                                              ("unknown" if any(c["status"] == "unknown" for c in jc) else "pass"))
        joints.append({"id": j["id"], "a": j["a"], "b": j["b"], "type": j["type"], "weld": j.get("weld"), "status": status,
                       "evidence": j.get("evidence")})
    cut = []
    cp = rd / "cut_list" / "cut_list.json"
    if cp.is_file():
        try:
            cut = json.loads(cp.read_text(encoding="utf-8")).get("groups", [])
        except json.JSONDecodeError:
            cut = []
    val = man.get("validation") or {}
    summ = val.get("summary") or {}
    validation = {"checks": checks, "coverage": summ.get("coverage"), "score": summ.get("score"),
                  "provisional": summ.get("provisional", True if not summ else False),
                  "provisional_score": summ.get("provisional_score"), "critical_failed": summ.get("critical_failed", []),
                  "critical_unknown": summ.get("critical_unknown", []), "rubric_version": summ.get("rubric_version", scoring.RUBRIC_VERSION),
                  "categories": summ.get("categories", [])}
    elapsed = man.get("elapsed_s", 0.0)
    if man["state"] == "running" and man.get("started_at"):
        try:
            t0 = datetime.fromisoformat(man["started_at"])
            elapsed = round((datetime.now(timezone.utc) - t0).total_seconds(), 1)
        except ValueError:
            pass
    eta = None
    stages = man["stages"]
    prog = man.get("progress")
    wk = dict(worker_info or {})
    wk.setdefault("kind", man["worker"]["kind"])
    return {"run_id": run_id, "revision": rev, "latest_revision": revs[-1], "revisions": revs, "state": man["state"],
            "sealed": bool(man.get("sealed")), "superseded_by": man.get("superseded_by"), "base_revision": man.get("base_revision"),
            "source_name": man["source_name"], "source_sha256": man["source_sha256"], "pages": man.get("pages", 0),
            "stages": [{"id": s["id"], "label": s["label"], "status": s["status"], "weight": s["weight"]} for s in stages],
            "progress": prog, "elapsed_s": elapsed, "eta_s": eta, "cost": man.get("cost"),
            "members": members, "joints": joints, "cut_list": cut, "validation": validation,
            "needs_input": [{"field_path": u["field_path"], "question": u["question"], "evidence": u.get("evidence")}
                            for u in man.get("needs_input", [])],
            "artifacts": [_artifact_view(run_id, rev, a) for a in man["artifacts"]],
            "worker": wk, "native": man.get("native"), "units": units, "warnings": man.get("warnings", []),
            "error": man.get("error"), "sequence": man.get("sequence", 0), "reused_from": man.get("reused_from"),
            "invalidated": man.get("invalidated", []), "created_at": man["created_at"], "updated_at": man["updated_at"],
            "assembly_id": (ir or {}).get("assembly_id"), "ir_available": ir is not None}


def revisions_pick(revs: list[int], revision: Optional[int]) -> int:
    if revision is None:
        return revs[-1]
    if revision not in revs:
        raise StoreError(f"no revision {revision}")
    return revision


def summary_row(store: RunStore, run_id: str) -> dict | None:
    revs = store.revisions(run_id)
    if not revs:
        return None
    man = store.manifest(run_id, revs[-1])
    cost = (man.get("cost") or {}).get("actual_usd")
    return {"run_id": run_id, "revision": revs[-1], "source_name": man["source_name"], "state": man["state"],
            "created_at": man["created_at"], "member_count": man.get("member_count"), "score": man.get("score"),
            "cost_usd": cost, "worker": man["worker"]["kind"]}
