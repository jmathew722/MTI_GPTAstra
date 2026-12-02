"""Revisioned corrections.

A correction is a list of structured patches against the Weldment IR of one revision:

    {"path": "instances[RAIL-1].end[0]", "old": 13.5, "new": 14.0, "unit": "inch",
     "rationale": "dimension on sheet 1", "evidence": {...}}

- ``base_revision`` must be the latest revision (optimistic concurrency): otherwise
  :class:`StaleRevision` (HTTP 409).
- ``old`` must equal the current value, so a patch can't silently overwrite something it did not see.
- The patched IR is validated by the schema; an invalid result is rejected whole (nothing is written).
- A new revision is created and the old one is left byte-for-byte as it was. A revision paused in
  ``needs_input`` is sealed as history (``superseded_by``).
- Downstream invalidation: a patch that only touches weld records or expectations cannot change the
  geometry, so the native model and mesh are carried over (dependency safety is stated, hash-checked)
  and only ``verify`` / ``publish`` re-run. Any patch that touches geometry, profiles, units or the
  member list forces a FULL rebuild. Unknown paths force a full rebuild.
- A correction can never mark a failing check passed: checks are recomputed from the evidence.
"""
from __future__ import annotations

import copy
import json
import re
import shutil
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from pipeline.weldments.schema import WeldmentIR, load_ir
from pipeline.weldments.store import RunStore, StoreError, now


class StaleRevision(StoreError):
    def __init__(self, base: int, latest: int):
        super().__init__(f"revision {base} is not the latest ({latest}); reload and re-apply")
        self.latest = latest


class PatchError(StoreError):
    pass


_TOKEN = re.compile(r"([A-Za-z_]\w*)(?:\[([^\]]+)\])?")
KEY_FIELDS = {"members": "id", "instances": "instance_id", "joints": "id"}
# paths whose change cannot alter the native geometry: weld records, evidence, expectations, notes
SAFE_PREFIXES = ("joints", "expected", "unknowns", "warnings")


def parse_path(path: str) -> list[tuple[str, str | int | None]]:
    out: list[tuple[str, str | int | None]] = []
    for part in path.split("."):
        # a.b[0][1] form: name[key][index]
        m = re.match(r"^([A-Za-z_]\w*)((?:\[[^\]]+\])*)$", part)
        if not m:
            raise PatchError(f"bad path segment {part!r} in {path!r}")
        out.append((m.group(1), None))
        for key in re.findall(r"\[([^\]]+)\]", m.group(2)):
            out.append(("", int(key) if key.lstrip("-").isdigit() and out[-1][0] not in KEY_FIELDS else key))
    return out


def _locate(doc: Any, path: str):
    """(container, key) for the final element of ``path`` in the plain-dict IR."""
    toks = parse_path(path)
    cur = doc
    name = None
    for i, (n, k) in enumerate(toks):
        last = i == len(toks) - 1
        if n:
            name = n
            if last:
                if not isinstance(cur, dict) or n not in cur:
                    raise PatchError(f"unknown field {path!r}")
                return cur, n
            if not isinstance(cur, dict) or n not in cur:
                raise PatchError(f"unknown field {n!r} in {path!r}")
            cur = cur[n]
        else:
            if isinstance(cur, list) and isinstance(k, str):
                kf = KEY_FIELDS.get(name or "")
                idx = next((j for j, e in enumerate(cur) if isinstance(e, dict) and kf and e.get(kf) == k), None)
                if idx is None:
                    raise PatchError(f"no element {k!r} in {name}")
            elif isinstance(cur, list):
                idx = k
                if not -len(cur) <= idx < len(cur):
                    raise PatchError(f"index {k} out of range in {path!r}")
            else:
                raise PatchError(f"{path!r}: cannot index {type(cur).__name__}")
            if last:
                return cur, idx
            cur = cur[idx]
    raise PatchError(f"empty path {path!r}")


def apply_patches(ir: WeldmentIR, patches: list[dict]) -> tuple[WeldmentIR, list[dict]]:
    """The patched IR (validated) and the audit rows. Nothing is mutated on failure."""
    if not patches:
        raise PatchError("no patches")
    doc = json.loads(ir.model_dump_json())
    audit: list[dict] = []
    for p in patches:
        for req in ("path", "new"):
            if req not in p:
                raise PatchError(f"a patch needs {req!r}")
        cont, key = _locate(doc, p["path"])
        cur = cont[key]
        if "old" in p and _norm(p["old"]) != _norm(cur):
            raise PatchError(f"{p['path']}: old value {p['old']!r} does not match the current value {cur!r}")
        if p.get("unit") and ir.units and p["unit"] not in (ir.units, "") and p["path"] != "units":
            raise PatchError(f"{p['path']}: unit {p['unit']!r} differs from the IR's {ir.units!r}; convert explicitly")
        cont[key] = p["new"]
        audit.append({"path": p["path"], "old": cur, "new": p["new"], "unit": p.get("unit", ""), "rationale": p.get("rationale", ""),
                      "evidence": p.get("evidence"), "at": now(), "source": "user_correction"})
    doc["overrides"] = list(doc.get("overrides", [])) + audit
    try:
        return load_ir(doc), audit
    except (ValidationError, ValueError) as e:
        raise PatchError(f"the patched plan is invalid: {str(e)[:300]}") from e


def _norm(v: Any) -> Any:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return round(float(v), 9)
    if isinstance(v, (list, tuple)):
        return [_norm(x) for x in v]
    return v


def plan_invalidation(paths: list[str]) -> dict:
    """{"stages": [...], "full_rebuild": bool, "reuse_native": bool} from the patched paths."""
    safe = all(p.split(".")[0].split("[")[0] in SAFE_PREFIXES for p in paths)
    if safe:
        return {"stages": ["verify", "publish"], "full_rebuild": False, "reuse_native": True,
                "reason": "only weld records / expectations changed; the geometry is untouched (dependency safety: the native model and mesh are carried over by hash)"}
    return {"stages": ["ir", "members", "assemble", "native_save", "verify", "publish"], "full_rebuild": True, "reuse_native": False,
            "reason": "geometry, profile, unit or member data changed: full rebuild"}


def correct(store: RunStore, run_id: str, base_revision: int, patches: list[dict]) -> dict:
    """Create the next revision from a correction. Returns {revision, invalidated, full_rebuild, from_stage}."""
    revs = store.revisions(run_id)
    if not revs or base_revision not in revs:
        raise StoreError(f"no revision {base_revision} of {run_id}")
    if base_revision != revs[-1]:
        raise StaleRevision(base_revision, revs[-1])
    base = store.manifest(run_id, base_revision)
    if base["state"] in ("queued", "running"):
        raise StoreError("the revision is still running; cancel it or wait before correcting")
    ir_path = store.rev_dir(run_id, base_revision) / "ir" / "weldment_ir.json"
    if not ir_path.is_file():
        raise PatchError("this revision has no plan to correct yet")
    ir = load_ir(json.loads(ir_path.read_text(encoding="utf-8")))
    new_ir, audit = apply_patches(ir, patches)                 # validated before anything is written
    inv = plan_invalidation([p["path"] for p in patches])
    reuse = inv["reuse_native"] and base["state"] in ("completed", "completed_with_warnings") and \
        (store.rev_dir(run_id, base_revision) / "logs" / "worker_result.json").is_file()
    copy_dirs = ["input", "extraction", "ir"] + (["members", "native", "mesh", "logs"] if reuse else [])
    rev = store.new_revision(run_id, base_revision, copy=copy_dirs, reason=f"correction of revision {base_revision}: "
                             + "; ".join(p["path"] for p in patches)[:200])
    rd = store.rev_dir(run_id, rev)
    (rd / "ir" / "weldment_ir.json").write_text(new_ir.model_dump_json(indent=2), encoding="utf-8")
    store.register(run_id, rev, "ir", "ir/weldment_ir.json", producer="correction", id="ir")
    (rd / "ir" / "corrections.json").write_text(json.dumps({"base_revision": base_revision, "patches": audit,
                                                            "invalidation": inv}, indent=2, default=str), encoding="utf-8")
    store.register(run_id, rev, "ir", "ir/corrections.json", producer="correction", id="corrections")
    for stale in ("events.jsonl", "cancel.flag"):
        (rd / "logs" / stale).unlink(missing_ok=True)
    if reuse:
        (rd / "logs" / "worker_result.json").exists()
        store.update(run_id, rev, reused_from=base_revision)
        for a in store.manifest(run_id, base_revision)["artifacts"]:
            if a["path"].split("/")[0] in ("native", "mesh", "members") and a["id"] not in {x["id"] for x in store.manifest(run_id, rev)["artifacts"]}:
                try:
                    store.register(run_id, rev, a["kind"], a["path"], producer=a.get("producer", ""), final=False,
                                   preview=a.get("preview", False), id=a["id"], meta=a.get("meta"))
                except StoreError:
                    pass
    store.update(run_id, rev, invalidated=inv["stages"], units=new_ir.units, member_count=len(new_ir.instances),
                 needs_input=[])
    if base["state"] == "needs_input":
        store.supersede(run_id, base_revision, rev)
    store.emit(run_id, rev, status="queued", state="queued",
               message=f"correction of revision {base_revision}: {len(patches)} patch(es); {inv['reason']}")
    return {"revision": rev, "invalidated": inv["stages"], "full_rebuild": inv["full_rebuild"],
            "from_stage": "verify" if reuse else "import"}
