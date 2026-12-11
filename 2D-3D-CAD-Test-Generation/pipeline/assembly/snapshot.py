"""API view of an assembly run revision (docs/assembly/API.md): manifest + IR + analysis + worker result + validation, assembled for the UI."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from pipeline.assembly.store import AssemblyRunStore


def _read(p: Path) -> Optional[dict | list]:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def summary_row(store: AssemblyRunStore, run_id: str) -> Optional[dict]:
    revs = store.revisions(run_id)
    if not revs:
        return None
    man = store.manifest(run_id, revs[-1])
    return {"run_id": run_id, "revision": revs[-1], "source_name": man["source_name"], "state": man["state"], "created_at": man["created_at"], "member_count": man.get("member_count"),
            "score": man.get("score"), "cost_usd": (man.get("cost") or {}).get("actual_usd"), "worker": man["worker"]["kind"]}


def snapshot(store: AssemblyRunStore, run_id: str, rev: int, worker_info: Optional[dict] = None) -> dict:
    man = store.manifest(run_id, rev)
    rd = store.rev_dir(run_id, rev)
    ir = _read(rd / "ir" / "assembly_ir.json") or {}
    analysis = _read(rd / "validation" / "analysis.json") or {}
    findings = _read(rd / "validation" / "findings.json") or []
    wres = _read(rd / "logs" / "worker_result.json") or {}
    val = _read(rd / "validation" / "validation_report.json") or {}
    items = _read(rd / "logs" / "items.json") or {}
    solve = (analysis.get("solve") or {})
    inst_status = solve.get("instances") or {}
    mate_status = solve.get("mates") or {}
    native_inst = wres.get("instances") or {}
    native_mates = {m["id"]: m for m in (wres.get("mates") or [])}
    comps = {c["id"]: c for c in ir.get("components", [])}
    instances = []
    for i in ir.get("instances", []):
        ni = native_inst.get(i["id"], {})
        ss = inst_status.get(i["id"], {})
        instances.append({"id": i["id"], "component": i["component"], "name": (comps.get(i["component"]) or {}).get("name") or i["component"], "config": i.get("config") or (comps.get(i["component"]) or {}).get("config", ""),
                          "fixed": bool(i.get("fixed")), "pose": i.get("pose"), "pose_solved": (solve.get("poses") or {}).get(i["id"]), "solver": {"dof": ss.get("dof"), "status": ss.get("status"), "translational": ss.get("translational"),
                                                                                                                        "rotational": ss.get("rotational"), "allowed": ss.get("allowed")},
                          "native": {"name": ni.get("native_name"), "status": ni.get("native_status"), "delta_mm": ni.get("delta_mm"), "delta_rad": ni.get("delta_rad")} if ni else None,
                          "state": (items.get(i["id"]) or {}).get("status")})
    mates = []
    for m in ir.get("mates", []):
        ms = mate_status.get(m["id"], {})
        nm = native_mates.get(m["id"], {})
        mates.append({"id": m["id"], "type": m["type"], "a": m["a"], "b": m.get("b"), "align": m.get("align"), "offset_mm": m.get("offset_mm"), "angle_rad": m.get("angle_rad"),
                      "solver": {"status": ms.get("status"), "removes_dof": ms.get("removes_dof"), "note": ms.get("note", "")},
                      "native": {"status": nm.get("status"), "residual_mm": nm.get("residual_mm"), "flipped": nm.get("flipped"), "note": nm.get("note", "")} if nm else None})
    components = [{"id": c["id"], "name": c.get("name") or c["id"], "source_kind": c.get("source_kind"), "config": c.get("config"), "configs": c.get("configs", []), "path": c.get("path", ""),
                   "references": [{"id": r["id"], "kind": r["kind"]} for r in c.get("references", [])],
                   "built": (wres.get("components") or {}).get(c["id"])} for c in ir.get("components", [])]
    arts = []
    for a in man.get("artifacts", []):
        arts.append({"id": a["id"], "kind": a["kind"], "name": a["name"], "size": a["size"], "sha256": a["sha256"], "final": bool(a.get("final")), "preview": bool(a.get("preview")),
                     "url": f"/api/assemblies/runs/{run_id}/artifacts/{a['id']}?revision={rev}"})
    revs = store.revisions(run_id)
    return {"run_id": run_id, "revision": rev, "latest_revision": revs[-1], "revisions": revs, "state": man["state"], "source_name": man["source_name"], "source_sha256": man["source_sha256"],
            "stages": [{k: s[k] for k in ("id", "label", "status", "weight")} for s in man["stages"]], "progress": man.get("progress"), "elapsed_s": man.get("elapsed_s"),
            "cost": man.get("cost"), "assembly_id": ir.get("assembly_id"), "components": components, "instances": instances, "mates": mates,
            "analysis": {"converged": solve.get("converged"), "dof_total": solve.get("dof_total"), "fully_constrained": solve.get("fully_constrained"), "conflicts": solve.get("conflicts", []),
                         "redundant": solve.get("redundant", []), "residual": solve.get("residual"), "notes": solve.get("notes", [])},
            "findings": findings, "bom": analysis.get("bom") or [], "bom_native": wres.get("bom_native") or [],
            "interference": {"reference": analysis.get("interference_reference"), "unintended": analysis.get("interference_unintended"), "native": wres.get("interference")},
            "validation": {"checks": val.get("checks", []), "summary": val.get("summary"), "state": val.get("state"), "reasons": val.get("reasons", [])},
            "needs_input": man.get("needs_input", []), "artifacts": arts, "worker": worker_info or {"kind": man["worker"]["kind"]}, "native": man.get("native"),
            "warnings": man.get("warnings", []), "error": man.get("error"), "overrides": man.get("overrides", []), "sequence": man.get("sequence", 0), "items": items}
