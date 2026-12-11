"""Run / revision store for weldment runs.

    <root>/weldments/<run-id>/rev-001/{manifest.json, input, extraction, ir, members, native, mesh,
                                       cut_list, validation, logs}

- Run ids are deterministic: ``w-<sha256(source)[:8]>-<NNN>`` (NNN counts runs of that source).
- A revision is never overwritten once it reaches a terminal state (``seal``); a correction or a
  retry creates the next revision.
- ``manifest.json`` is written atomically (temp file + ``os.replace``) and holds only RELATIVE
  paths, each artifact with ``sha256`` and ``size``. Nothing is advertised until it is registered.
- Events are appended to ``logs/events.jsonl`` with a per-revision sequence number, so a reader in
  another process (the API) can replay from any ``seq``.
- Every path that comes from outside goes through :func:`safe_join`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

SUBDIRS = ("input", "extraction", "ir", "members", "native", "mesh", "cut_list", "validation", "logs")
TERMINAL = ("completed", "completed_with_warnings", "failed", "cancelled")
ACTIVE = ("queued", "running", "needs_input")
RUN_ID = re.compile(r"^w-[0-9a-f]{8}-\d{3}$")
REV = re.compile(r"^rev-(\d{3})$")

STAGES = (("import", "Import", 5), ("extract", "Extract drawing", 20), ("ir", "Weldment plan", 10),
          ("members", "Generate members", 20), ("assemble", "Assemble and trim", 15),
          ("native_save", "Save native model", 15), ("verify", "Verify", 10), ("publish", "Publish", 5))

_lock = threading.RLock()


class StoreError(Exception):
    pass


class RevisionSealed(StoreError):
    """The revision reached a terminal state; it is history and is never rewritten."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_join(base: Path, rel: str) -> Path:
    """``base / rel`` only if it stays inside ``base`` (no traversal, no absolute path, no drive)."""
    if not rel or "\x00" in rel or rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel):
        raise StoreError(f"unsafe path {rel!r}")
    p = (base / rel).resolve()
    b = base.resolve()
    if p != b and b not in p.parents:
        raise StoreError(f"path escapes the revision: {rel!r}")
    return p


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}-{threading.get_ident()}")
    tmp.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    for attempt in range(8):                      # Windows: a reader may hold the file for a moment
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05 * (attempt + 1))
    os.replace(tmp, path)


def new_manifest(run_id: str, revision: int, source_name: str, source_sha: str, worker: str, options: dict,
                 run_type: str = "weldment", stages: tuple = STAGES) -> dict:
    return {
        "manifest_version": 1, "run_type": run_type, "run_id": run_id, "revision": revision,
        "base_revision": None, "created_at": now(), "updated_at": now(), "source_name": source_name,
        "source_sha256": source_sha, "pages": 0, "state": "queued", "worker": {"kind": worker},
        "options": options, "stages": [{"id": i, "label": l, "weight": w, "status": "pending"} for i, l, w in stages],
        "progress": 0.0, "started_at": None, "finished_at": None, "elapsed_s": 0.0,
        "cost": {"actual_usd": None, "estimated_usd": None, "rate_date": None},
        "artifacts": [], "native": None, "validation": None, "needs_input": [], "warnings": [],
        "error": None, "sequence": 0, "units": None, "member_count": None, "score": None,
        "invalidated": [], "reused_from": None,
    }


class RunStore:
    # A run type is its own store (repo rule): a subclass changes these and nothing else.
    DIR_NAME = "weldments"
    PREFIX = "w"
    RUN_ID_RE = RUN_ID
    SUBDIRS_ = SUBDIRS
    STAGES_ = STAGES
    RUN_TYPE = "weldment"

    def __init__(self, root: Path | str):
        self.root = Path(root).resolve()
        self.base = self.root / self.DIR_NAME
        self.base.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- run ids
    def run_dir(self, run_id: str) -> Path:
        if not self.RUN_ID_RE.match(run_id or ""):
            raise StoreError(f"bad run id {run_id!r}")
        return self.base / run_id

    def rev_dir(self, run_id: str, revision: int) -> Path:
        return self.run_dir(run_id) / f"rev-{int(revision):03d}"

    def new_run_id(self, source_sha: str) -> str:
        with _lock:
            n = 1 + sum(1 for p in self.base.glob(f"{self.PREFIX}-{source_sha[:8]}-*") if p.is_dir())
            while (self.base / f"{self.PREFIX}-{source_sha[:8]}-{n:03d}").exists():
                n += 1
            return f"{self.PREFIX}-{source_sha[:8]}-{n:03d}"

    def revisions(self, run_id: str) -> list[int]:
        d = self.run_dir(run_id)
        if not d.is_dir():
            return []
        return sorted(int(m.group(1)) for p in d.iterdir() if p.is_dir() and (m := REV.match(p.name)))

    def runs(self) -> list[str]:
        return sorted((p.name for p in self.base.iterdir() if p.is_dir() and self.RUN_ID_RE.match(p.name)), reverse=True)

    # ---------------------------------------------------------------- create
    def create_run(self, source_path: Path | None, source_name: str, worker: str, options: dict,
                   source_bytes: bytes | None = None) -> tuple[str, int]:
        data = source_bytes if source_bytes is not None else (Path(source_path).read_bytes() if source_path else b"")
        sha = hashlib.sha256(data).hexdigest()
        with _lock:
            run_id = self.new_run_id(sha)
            rd = self.rev_dir(run_id, 1)
            self._make_dirs(rd)
            name = re.sub(r"[^A-Za-z0-9._ -]", "_", source_name or "drawing")[:120] or "drawing"
            (rd / "input" / name).write_bytes(data)
            man = new_manifest(run_id, 1, name, sha, worker, options, self.RUN_TYPE, self.STAGES_)
            self.write_manifest(run_id, 1, man)
            self.register(run_id, 1, "source", f"input/{name}", producer="import", id="source")
            return run_id, 1

    def new_revision(self, run_id: str, base_revision: int, *, copy: Iterable[str] = ("input", "extraction", "ir"),
                     reason: str = "") -> int:
        """The next revision, seeded from ``base_revision``. The base is left exactly as it was."""
        with _lock:
            revs = self.revisions(run_id)
            if base_revision not in revs:
                raise StoreError(f"no revision {base_revision} of {run_id}")
            n = revs[-1] + 1
            src, dst = self.rev_dir(run_id, base_revision), self.rev_dir(run_id, n)
            self._make_dirs(dst)
            base = self.manifest(run_id, base_revision)
            man = new_manifest(run_id, n, base["source_name"], base["source_sha256"], base["worker"]["kind"],
                               dict(base.get("options") or {}), self.RUN_TYPE, self.STAGES_)
            man["base_revision"] = base_revision
            man["pages"] = base.get("pages", 0)
            man["units"] = base.get("units")
            man["cost"] = {"actual_usd": None, "estimated_usd": None, "rate_date": base["cost"].get("rate_date")}
            self.write_manifest(run_id, n, man)
            for sub in copy:
                if (src / sub).is_dir():
                    for f in (src / sub).rglob("*"):
                        if f.is_file():
                            t = dst / f.relative_to(src)
                            t.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(f, t)
            for a in base["artifacts"]:
                if a["path"].split("/")[0] in set(copy):
                    self.register(run_id, n, a["kind"], a["path"], producer=a.get("producer", ""),
                                  final=a.get("final", False), preview=a.get("preview", False), id=a["id"],
                                  meta=a.get("meta"))
            if reason:
                self.update(run_id, n, warnings=[f"revision {n}: {reason}"])
            return n

    def _make_dirs(self, rd: Path) -> None:
        for s in self.SUBDIRS_:
            (rd / s).mkdir(parents=True, exist_ok=True)

    # -------------------------------------------------------------- manifest
    def manifest_path(self, run_id: str, revision: int) -> Path:
        return self.rev_dir(run_id, revision) / "manifest.json"

    def manifest(self, run_id: str, revision: int) -> dict:
        p = self.manifest_path(run_id, revision)
        if not p.is_file():
            raise StoreError(f"no manifest for {run_id} rev {revision}")
        last: Exception | None = None
        for attempt in range(6):
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, PermissionError, OSError) as e:    # mid-replace on Windows
                last = e
                time.sleep(0.05)
        raise StoreError(f"manifest unreadable: {last}")

    def write_manifest(self, run_id: str, revision: int, man: dict) -> None:
        man["updated_at"] = now()
        atomic_write_json(self.manifest_path(run_id, revision), man)

    def update(self, run_id: str, revision: int, **fields: Any) -> dict:
        """Merge fields into the manifest. A sealed (terminal, published) revision refuses it."""
        with _lock:
            man = self.manifest(run_id, revision)
            if man.get("sealed"):
                raise RevisionSealed(f"{run_id} rev {revision} is {man['state']} and sealed")
            for k, v in fields.items():
                if k == "warnings":
                    man["warnings"] = list(dict.fromkeys(man.get("warnings", []) + list(v)))
                else:
                    man[k] = v
            self.write_manifest(run_id, revision, man)
            return man

    def set_stage(self, run_id: str, revision: int, stage: str, status: str) -> None:
        with _lock:
            man = self.manifest(run_id, revision)
            if man.get("sealed"):
                raise RevisionSealed(f"{run_id} rev {revision} is sealed")
            for s in man["stages"]:
                if s["id"] == stage:
                    s["status"] = status
            man["progress"] = max(man.get("progress", 0.0), self.progress_of(man["stages"]))
            self.write_manifest(run_id, revision, man)

    @staticmethod
    def progress_of(stages: list[dict]) -> float:
        total = sum(s["weight"] for s in stages)
        done = sum(s["weight"] for s in stages if s["status"] in ("passed", "skipped"))
        return round(min(done / total, 0.99), 4) if total else 0.0       # never 100 % before publication

    def seal(self, run_id: str, revision: int, state: str) -> dict:
        if state not in TERMINAL:
            raise StoreError(f"{state} is not terminal")
        with _lock:
            man = self.manifest(run_id, revision)
            man["state"], man["sealed"], man["finished_at"] = state, True, now()
            if state in ("completed", "completed_with_warnings"):
                man["progress"] = 1.0
            self.write_manifest(run_id, revision, man)
            return man

    def supersede(self, run_id: str, revision: int, by: int) -> None:
        """A paused (needs_input) revision replaced by a corrected one: kept as history, never rewritten."""
        with _lock:
            man = self.manifest(run_id, revision)
            man["sealed"], man["superseded_by"] = True, by
            self.write_manifest(run_id, revision, man)

    # ------------------------------------------------------------- artifacts
    def register(self, run_id: str, revision: int, kind: str, rel: str, *, producer: str = "", final: bool = False,
                 preview: bool = False, id: str | None = None, meta: dict | None = None) -> dict:
        with _lock:
            rd = self.rev_dir(run_id, revision)
            p = safe_join(rd, rel)
            if not p.is_file():
                raise StoreError(f"cannot register missing file {rel}")
            man = self.manifest(run_id, revision)
            if man.get("sealed"):
                raise RevisionSealed(f"{run_id} rev {revision} is sealed")
            aid = id or re.sub(r"[^A-Za-z0-9_.-]", "_", f"{kind}-{Path(rel).stem}")[:60]
            entry = {"id": aid, "kind": kind, "name": p.name, "path": rel.replace("\\", "/"),
                     "size": p.stat().st_size, "sha256": sha256_file(p), "final": bool(final), "preview": bool(preview),
                     "producer": producer, "created_at": now(), "meta": meta or {}}
            man["artifacts"] = [a for a in man["artifacts"] if a["id"] != aid] + [entry]
            self.write_manifest(run_id, revision, man)
            return entry

    def artifact(self, run_id: str, revision: int, artifact_id: str) -> tuple[dict, Path]:
        man = self.manifest(run_id, revision)
        a = next((a for a in man["artifacts"] if a["id"] == artifact_id), None)
        if a is None:
            raise StoreError(f"unknown artifact {artifact_id!r}")
        p = safe_join(self.rev_dir(run_id, revision), a["path"])
        if not p.is_file():
            raise StoreError("artifact file is missing")
        return a, p

    def verify_artifacts(self, run_id: str, revision: int) -> list[str]:
        """Registered files whose hash no longer matches (tamper / stale detection)."""
        bad = []
        rd = self.rev_dir(run_id, revision)
        for a in self.manifest(run_id, revision)["artifacts"]:
            p = rd / a["path"]
            if not p.is_file() or sha256_file(p) != a["sha256"]:
                bad.append(a["id"])
        return bad

    # ---------------------------------------------------------------- events
    def events_path(self, run_id: str, revision: int) -> Path:
        return self.rev_dir(run_id, revision) / "logs" / "events.jsonl"

    def emit(self, run_id: str, revision: int, *, stage: str = "", status: str = "", state: str = "",
             message: str = "", member_id: str | None = None, progress: dict | None = None,
             artifact_ids: list[str] | None = None, cost: float | None = None) -> dict:
        with _lock:
            man = self.manifest(run_id, revision)
            seq = int(man.get("sequence", 0)) + 1
            ev = {"run_id": run_id, "revision": revision, "seq": seq, "ts": now(), "stage": stage, "status": status,
                  "state": state or man["state"], "member_id": member_id, "progress": progress,
                  "message": _sanitize(message), "artifact_ids": artifact_ids or [],
                  "cost": {"actual_usd": cost if cost is not None else man["cost"].get("actual_usd")}}
            ep = self.events_path(run_id, revision)
            ep.parent.mkdir(parents=True, exist_ok=True)
            with open(ep, "a", encoding="utf-8") as f:
                f.write(json.dumps(ev) + "\n")
            man["sequence"] = seq
            self.write_manifest(run_id, revision, man)       # sequence is bookkeeping: allowed after sealing
            return ev

    def events(self, run_id: str, revision: int, since: int = 0) -> list[dict]:
        ep = self.events_path(run_id, revision)
        if not ep.is_file():
            return []
        out = []
        for line in ep.read_text(encoding="utf-8").splitlines():
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev["seq"] > since:
                out.append(ev)
        return out

    # ----------------------------------------------------------- cancellation
    def cancel_flag(self, run_id: str, revision: int) -> Path:
        return self.rev_dir(run_id, revision) / "logs" / "cancel.flag"

    def request_cancel(self, run_id: str, revision: int) -> None:
        f = self.cancel_flag(run_id, revision)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(now(), encoding="utf-8")

    def cancel_requested(self, run_id: str, revision: int) -> bool:
        return self.cancel_flag(run_id, revision).exists()


_SECRET = re.compile(r"(sk-[A-Za-z0-9_-]{8,}|api[_-]?key\s*[=:]\s*\S+|[A-Za-z]:\\Users\\[^\\\s]+)", re.I)


def _sanitize(msg: str) -> str:
    """Event / log text never carries a key or a user-profile path."""
    return _SECRET.sub("<redacted>", str(msg))[:600]
