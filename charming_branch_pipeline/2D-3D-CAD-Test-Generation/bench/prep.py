"""Benchmark prep CLI (spec 2026-10-23). Resumable; every step logs one line per part.

    python -m bench.prep copy --source "<MTI Example Drawings folder>"
    python -m bench.prep pdf | dxf | step | keys | check | link | review | status
    python -m bench.prep profile [--source "<MTI Example Drawings folder>"]
    python -m bench.prep signoff A050071E --by smcanuff
    python -m bench.prep rechamfer     (one-off: planar chamfers in signed keys, keeps sign-offs)
    python -m bench.prep recheck       (re-run the cross-check on existing keys; keeps resolutions,
                                        overrides and sign-offs, adds new flags open; 2026-11-30)
    python -m bench.prep keys-from <folder> [--out DIR] [--parts ...] [--no-sw] [--units mm]
                                   [--review-list FILE]   (keys for any part folder, spec 2026-11-09)
    python -m bench.prep signoff --root <MTI_BENCH_DATA>/audit --parts SB12006 --by NAME

Options: --parts P1 P2 ... (default: all format-dev + held-out MTI parts), --force.
--root DIR: work on keys outside the benchmark (e.g. the keys-from output); signoff, accept,
status and review only, and any part folder with a key.json is a valid part.

keys-from: <folder>/<part>/ holds MTI's model (*.SLDPRT, ground_truth.step, *.step) and drawing
(*.DWG, *.DXF, *.PDF), maybe in a source/ subfolder; the folder is only read. Output (default
<MTI_BENCH_DATA>/audit/<part>/): reference.step, drawing.dxf / drawing.pdf, key.json, review.html.
A DWG/DXF drawing is cross-checked and signed like the benchmark parts (auto, or flags for a
person); a PDF-only part gets a "model-only" key (keygen alone) that `signoff` promotes after a
person has compared it with the drawing. SolidWorks is used only to export a SLDPRT with no STEP.

A step whose output already exists is skipped unless --force. `check` and `review` always
run (they are cheap and must follow the latest key). A failed part is logged and the batch
goes on; the exit code is 1 when any part failed, 2 for a configuration error, 3 when
SolidWorks is not reachable.

`check` regenerates the key from reference.step every time (so relabels from an earlier
cross-check can never carry over), copies over the resolutions a person already wrote for
flags that are still the same, and never touches a human-signed key unless --force.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from bench import config, crosscheck, dxfread, keygen, keysfrom, oda, profile, split, sw_tasks
from bench.features import MODEL_DRAWING_MISMATCH, Key
from bench.review import flag_line, render

MANIFEST = Path(__file__).resolve().parent / "manifest.yaml"
LOG_NAME = "prep_log.jsonl"
OLD_PLANS = config.CODE_ROOT / "output" / "ir_runs"

Output = Optional[Callable[[Path], Path]]
StepFn = Callable[[str, Path], Optional[str]]


# ---- the resumable loop --------------------------------------------------------------------

def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def log_line(log: Path, step: str, part: str, status: str, tool: str = "") -> None:
    rec = {"time": _now(), "step": step, "part": part, "status": status, "tool": tool}
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")


def run_step(step: str, parts: list[str], root: Path, output: Output, fn: StepFn, log: Path,
             force: bool, tool: str = "") -> dict[str, str]:
    """Run fn(part, root/part) for each part. Skipped when output(dir) exists (unless force;
    output=None means never skip). fn may return a status string (e.g. "skipped: ...").
    Exceptions become "failed: Type: msg" and the loop goes on. On any failure, including
    Ctrl-C, output(dir) is removed so a partial file is never skipped as done next time;
    KeyboardInterrupt / SystemExit are logged and then re-raised."""
    res: dict[str, str] = {}
    for part in parts:
        d = Path(root) / part
        d.mkdir(parents=True, exist_ok=True)
        stop: Optional[BaseException] = None
        if output is not None and output(d).exists() and not force:
            status = "skipped"
        else:
            try:
                status = fn(part, d) or "ok"
            except BaseException as e:  # noqa: BLE001 - one bad part must not stop the batch
                status = f"failed: {type(e).__name__}: {e}"[:300]
                if output is not None:
                    output(d).unlink(missing_ok=True)
                if not isinstance(e, Exception):
                    stop = e
        res[part] = status
        log_line(log, step, part, status, tool)
        print(f"{step:8} {part:10} {status}")
        if stop is not None:
            raise stop
    return res


# ---- context --------------------------------------------------------------------------------

@dataclass
class Ctx:
    root: Path
    args: argparse.Namespace
    manifest: dict
    parts: list[str]
    app: Any = None
    oda_cmd: list[str] = field(default_factory=list)

    @property
    def log(self) -> Path:
        return self.root / LOG_NAME

    def units(self, part: str) -> str:
        m = split.mti_entries(self.manifest)
        return next(e.get("units", "inch") for e in m["dev"] + m["held_out"] if e["part"] == part)

    def source_file(self, part: str, which: str) -> Path:
        """The copy in root/source/<part>/ of the pair's DWG ("dwg") or SLDPRT ("model")."""
        p = self.root / "source" / part / Path(getattr(split.pair(part), which)).name
        if not p.is_file():
            raise FileNotFoundError(f"{p} missing; run `copy` first")
        return p

    def run(self, step: str, output: Output, fn: StepFn, tool: str = "", root: Optional[Path] = None) -> int:
        res = run_step(step, self.parts, root or self.root, output, fn, self.log, self.args.force,
                       f"{tool} | bench@{_version()}" if tool else f"bench@{_version()}")
        failed = [p for p, s in res.items() if s.startswith("failed")]
        if failed:
            print(f"{step}: {len(failed)} of {len(res)} part(s) failed: {' '.join(failed)}")
        return 1 if failed else 0


_VERSION: Optional[str] = None


def _version() -> str:
    global _VERSION
    if _VERSION is None:
        try:
            r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=config.CODE_ROOT,
                               capture_output=True, text=True, timeout=10)
            _VERSION = r.stdout.strip() or "unknown"
        except Exception:  # noqa: BLE001
            _VERSION = "unknown"
    return _VERSION


# ---- steps ----------------------------------------------------------------------------------

def _within(a: Path, b: Path) -> bool:
    a, b = a.resolve(), b.resolve()
    return a == b or b in a.parents


def step_copy(ctx: Ctx) -> int:
    src = ctx.args.source
    if src is None or not Path(src).is_dir():
        print(f"copy: --source must be the MTI dataset folder (got {src!r})")
        return 2
    src = Path(src)
    if _within(src, ctx.root):
        print(f"copy: --source {src} is inside the data root {ctx.root}; refusing")
        return 2

    def fn(part: str, d: Path) -> None:
        pr = split.pair(part)
        files = [src / split.DWG_ROOT / pr.dwg, src / split.MODEL_ROOT / pr.model]
        for f in files:
            if not f.is_file():
                raise FileNotFoundError(f"not in the dataset: {f}")
        for f in files:
            dest = d / f.name
            if dest.resolve() == f.resolve():
                raise RuntimeError(f"refusing to copy {f} onto itself")
            shutil.copy2(f, dest)          # read-only use of the MTI original

    return ctx.run("copy", lambda d: d / Path(split.pair(d.name).model).name, fn, "shutil.copy2",
                   root=ctx.root / "source")


def _sw(ctx: Ctx, work: Callable[[Any, str, Path], None]) -> StepFn:
    """Wrap a SolidWorks step: reconnect before the next part after any failure (the COM
    connection drops after idle periods on this machine)."""
    def fn(part: str, d: Path) -> None:
        if ctx.app is None:
            ctx.app = sw_tasks.connect()
        try:
            work(ctx.app, part, d)
        except Exception:
            ctx.app = None
            raise
    return fn


def step_pdf(ctx: Ctx) -> int:
    return ctx.run("pdf", lambda d: d / "drawing.pdf",
                   _sw(ctx, lambda app, p, d: sw_tasks.dwg_to_pdf(app, ctx.source_file(p, "dwg"), d / "drawing.pdf")),
                   "SolidWorks COM")


def step_step(ctx: Ctx) -> int:
    return ctx.run("step", lambda d: d / "reference.step",
                   _sw(ctx, lambda app, p, d: sw_tasks.sldprt_to_step(
                       app, ctx.source_file(p, "model"), d / "reference.step", d / "model.png")),
                   "SolidWorks COM")


def step_dxf(ctx: Ctx) -> int:
    def fn(part: str, d: Path) -> None:
        oda.convert(ctx.source_file(part, "dwg"), d / "drawing.dxf", cmd=ctx.oda_cmd)
    return ctx.run("dxf", lambda d: d / "drawing.dxf", fn, f"ODA {Path(ctx.oda_cmd[0]).parent.name}")


def step_keys(ctx: Ctx) -> int:
    def fn(part: str, d: Path) -> None:
        keygen.from_step(d / "reference.step", units=ctx.units(part), part=part).save(d / "key.json")
    return ctx.run("keys", lambda d: d / "key.json", fn, "bench.keygen")


def _hand_edited(old: Key, raw: list[dict], checked: Key) -> bool:
    """True when old's features match neither the fresh keygen output (an untouched `keys`
    result) nor the fresh cross-checked key (an untouched `check` result; relabelling is
    idempotent, so a re-check of an untouched key compares equal)."""
    def bare(fs: list[dict]) -> list[dict]:          # links/tol come from `link`, not from an edit
        return [{k: v for k, v in f.items() if k not in ("tol", "links")} for f in fs]

    have = bare([asdict(f) for f in old.features])
    return have != bare(raw) and have != bare([asdict(f) for f in checked.features])


def step_check(ctx: Ctx) -> int:
    def fn(part: str, d: Path) -> str:
        path = d / "key.json"
        old = Key.load(path) if path.is_file() else None
        if old and (old.signoff or {}).get("kind") == "human" and not ctx.args.force:
            return "skipped: human sign-off kept (--force re-checks and clears it)"
        if not (d / "reference.step").is_file():
            raise FileNotFoundError(f"{d / 'reference.step'} missing; run `step` first")
        key = keygen.from_step(d / "reference.step", units=ctx.units(part), part=part)
        raw = [asdict(f) for f in key.features]
        drawing = dxfread.read(d / "drawing.dxf")
        flags = crosscheck.check(key, drawing)
        if old and not ctx.args.force and _hand_edited(old, raw, key):
            return "skipped: key.json hand-edited since last check (--force discards edits)"
        kept = {(f.kind, f.detail, f.feature): f.resolution for f in (old.flags if old else []) if f.resolution}
        for f in flags:
            f.resolution = kept.get((f.kind, f.detail, f.feature))
        key.flags, key.signoff = flags, None
        # a person's overrides are not feature edits: keep them, except those aimed at a feature
        # id the rebuilt key no longer has (reported in the step status / prep log)
        ids = {f.id for f in key.features}
        key.overrides = [o for o in (old.overrides if old else []) if "feature" not in o or o["feature"] in ids]
        dropped = sorted({o["feature"] for o in (old.overrides if old else [])
                          if "feature" in o and o["feature"] not in ids})
        n_dropped = len(old.overrides) - len(key.overrides) if old else 0
        crosscheck.link(key, drawing)                          # the rebuilt features need their links / tol
        crosscheck.sign_auto(key, f"bench.crosscheck@{_version()}")
        key.save(path)
        warn = (f"; WARNING dropped {n_dropped} override(s) for missing feature(s) {', '.join(dropped)}"
                if n_dropped else "")
        return (f"ok: {len(flags)} flag(s), {len(key.open_flags())} open, "
                f"{'auto-signed' if key.signed else 'needs a person'}{warn}")
    return ctx.run("check", None, fn, "bench.crosscheck")


def recheck_key(key: Key, drawing) -> list:
    """Cross-check an existing key again (after the checks grew) without rebuilding it: flags the
    key already has keep their resolutions; new flags are appended open; flags the check no longer
    raises are kept (they record decisions). Features, overrides and sign-off are untouched (a hole
    relabel by a TAP callout is idempotent on the same drawing). -> the new flags."""
    fresh = crosscheck.check(key, drawing)
    have = {(f.kind, f.detail, f.feature) for f in key.flags}
    new = [f for f in fresh if (f.kind, f.detail, f.feature) not in have]
    key.flags += new
    return new


def step_recheck(ctx: Ctx) -> int:
    """`recheck` (2026-11-30): re-run the cross-check on existing keys, keeping every resolution,
    override and sign-off; only new flags are added (open). Resolve them, then `accept` or a person."""
    def fn(part: str, d: Path) -> str:
        path = d / "key.json"
        if not path.is_file():
            raise FileNotFoundError(f"{path} missing; run `keys` and `check` first")
        key = Key.load(path)
        new = recheck_key(key, dxfread.read(d / "drawing.dxf"))
        if new:
            key.save(path)
        return f"ok: {len(new)} new flag(s)" + (": " + "; ".join(f"{f.kind}: {f.detail}" for f in new) if new else "")
    return ctx.run("recheck", None, fn, "bench.crosscheck (recheck)")


def step_link(ctx: Ctx) -> int:
    """Record each key feature's drawing values and tolerances (crosscheck.link). Runs on
    human-signed keys too: it only writes `tol` / `links`, never flags, sign-off or geometry."""
    def fn(part: str, d: Path) -> str:
        path = d / "key.json"
        if not path.is_file():
            raise FileNotFoundError(f"{path} missing; run `keys` and `check` first")
        key = Key.load(path)
        crosscheck.link(key, dxfread.read(d / "drawing.dxf"))
        key.save(path)
        return f"ok: {sum(1 for f in key.features if f.links)} features linked"
    return ctx.run("link", None, fn, "bench.crosscheck.link")


def _bare(f) -> dict:
    """A feature's fields without what `link` writes (tol / links)."""
    return {k: v for k, v in asdict(f).items() if k not in ("tol", "links")}


def _same_plane(a, b) -> bool:
    return (a.normal is not None and b.normal is not None and a.offset is not None and b.offset is not None
            and all(abs(x - y) < 1e-9 for x, y in zip(a.normal, b.normal)) and abs(a.offset - b.offset) < 1e-9)


def rechamfered(old: Key, new: Key) -> tuple[list[str], list[str]]:
    """Compare a stored key with a fresh (cross-checked) keygen of the same reference.
    -> (ids of features that are a pocket_step in `old` and a planar chamfer of the same plane in
    `new`, every other difference as text). Migrate only when the second list is empty."""
    if [f.id for f in old.features] != [f.id for f in new.features]:
        return [], [f"feature ids differ ({len(old.features)} stored vs {len(new.features)} regenerated)"]
    ids, other = [], []
    for a, b in zip(old.features, new.features):
        if a.type == "pocket_step" and b.type == "chamfer" and _same_plane(a, b):
            ids.append(a.id)
            continue
        fa, fb = _bare(a), _bare(b)
        diff = [k for k in fa if fa[k] != fb[k]]
        if diff:
            other.append(f"{a.id} {a.type}->{b.type} {','.join(diff)}")
    return ids, other


def step_rechamfer(ctx: Ctx) -> int:
    """One-off migration (2026-11-09): keygen now types a narrow oblique band along an edge as a
    planar `chamfer` (it was a pocket_step). Re-run keygen (+ the cross-check relabels) and, when
    the only differences are such reclassifications of the same faces, replace those features in
    place (same ids), keeping flags, resolutions, sign-off and overrides; overrides aimed at a
    reclassified feature are dropped (reported). Any other difference: the key is left alone."""
    def fn(part: str, d: Path) -> str:
        path = d / "key.json"
        if not path.is_file():
            raise FileNotFoundError(f"{path} missing; run `keys` and `check` first")
        old = Key.load(path)
        new = keygen.from_step(d / "reference.step", units=ctx.units(part), part=part)
        drawing = dxfread.read(d / "drawing.dxf")
        crosscheck.check(new, drawing)                       # relabels only; its flags are not used
        ids, other = rechamfered(old, new)
        if other:
            return f"skipped: key differs beyond planar chamfers: {'; '.join(other)}"[:300]
        if not ids:
            return "unchanged"
        fresh = {f.id: f for f in new.features}
        old.features = [fresh[f.id] if f.id in ids else f for f in old.features]
        dropped = [o for o in old.overrides if o.get("feature") in ids]
        old.overrides = [o for o in old.overrides if o.get("feature") not in ids]
        flagged = sorted({f.feature for f in old.flags if f.feature in ids})
        crosscheck.link(old, drawing)
        old.save(path)
        msg = f"migrated ({len(ids)} face{'s' if len(ids) != 1 else ''}: {', '.join(ids)} pocket_step -> chamfer)"
        if dropped:
            msg += (f"; WARNING dropped {len(dropped)} override(s) for reclassified "
                    f"{', '.join(sorted({o['feature'] for o in dropped}))}")
        if flagged:
            msg += f"; NOTE flags still name reclassified {', '.join(flagged)}"
        return msg
    return ctx.run("rechamfer", None, fn, "bench.keygen planar chamfers")


def _drawing_png(pdf: Path, png: Path, force: bool) -> None:
    """Page 1 of drawing.pdf as a PNG (long edge ~1600 px), redone when the PDF is newer."""
    if not pdf.is_file() or (png.is_file() and not force and png.stat().st_mtime >= pdf.stat().st_mtime):
        return
    import pymupdf
    with pymupdf.open(pdf) as doc:
        page = doc[0]
        zoom = min(4.0, 1600 / max(page.rect.width, page.rect.height))
        page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(str(png))


def step_review(ctx: Ctx) -> int:
    def fn(part: str, d: Path) -> None:
        key = Key.load(d / "key.json")
        png = d / "drawing.png"
        _drawing_png(d / "drawing.pdf", png, ctx.args.force)
        (d / "review.html").write_text(render(key, png, d / "model.png"), encoding="utf-8")
    return ctx.run("review", None, fn, "bench.review")


def _keys(root: Path, entries: list[dict]) -> tuple[list[Key], list[str]]:
    keys, missing = [], []
    for e in entries:
        p = root / e["part"] / "key.json"
        if p.is_file():
            keys.append(Key.load(p))
        else:
            missing.append(e["part"])
    return keys, missing


def step_profile(ctx: Ctx) -> int:
    src = ctx.args.source
    if src is not None and not Path(src).is_dir():
        print(f"profile: --source {src!r} is not a folder")
        return 2
    m = split.mti_entries(ctx.manifest)
    dev_keys, miss_dev = _keys(ctx.root, m["dev"])
    held_keys, miss_held = _keys(ctx.root, m["held_out"])
    old: dict[str, int] = {}
    for e in ctx.manifest["splits"].get("dev") or []:
        plan = OLD_PLANS / e["part"] / "plan.json"
        if e.get("source") != "mti_bench" and plan.is_file():
            for t, n in profile.plan_type_counts(json.loads(plan.read_text(encoding="utf-8"))["plan"]).items():
                old[t] = old.get(t, 0) + n
    archive = profile.archive_keyword_counts(Path(src)) if src else {}
    dev, held = profile.type_counts(dev_keys), profile.type_counts(held_keys)
    flags = profile.bias_flags(dev, held)
    out = ctx.root / "profile.html"
    out.write_text(profile.render_html(dev, held, old, archive, flags), encoding="utf-8")
    unsigned = sum(1 for k in dev_keys + held_keys if not k.signed)
    status = f"ok: {len(flags)} bias flag(s), {len(dev_keys) + len(held_keys)} key(s), {unsigned} unsigned"
    if miss_dev or miss_held:
        status += f", no key: {' '.join(miss_dev + miss_held)}"
    log_line(ctx.log, "profile", "*", status, f"bench.profile | bench@{_version()}")
    print(f"profile: {out}")
    for f in flags:
        print(f"  bias flag: {f}")
    print(status)
    return 0


def _last_key_step(log: Path, part: str) -> Optional[str]:
    """'keys', 'check', 'keys-from' or 'recheck': whichever last wrote this part's key.json (per prep_log.jsonl)."""
    last = None
    if log.is_file():
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue                     # a half-written line (interrupted run)
            if not isinstance(r, dict) or not {"part", "step", "status"} <= r.keys():
                continue
            if r["part"] == part and r["step"] in ("keys", "check", "keys-from", "recheck") and r["status"].startswith("ok"):
                last = r["step"]
    return last


def step_signoff(ctx: Ctx) -> int:
    """Human sign-off of each part in ctx.parts (the positional part or --parts). A key from
    `check` or `keys-from` qualifies; a model-only key becomes human-signed ("promoted_from")."""
    by, code = ctx.args.by, 0
    for part in ctx.parts:
        code = max(code, _signoff_one(ctx, part, by))
    return code


def _signoff_one(ctx: Ctx, part: str, by: str) -> int:
    path = ctx.root / part / "key.json"
    if not path.is_file():
        print(f"signoff: {path} missing; run `keys` and `check` first")
        return 1
    if not ctx.log.is_file():
        print(f"signoff: {ctx.log} is missing, so the key's history is unknown; "
              f"run `check` first (python -m bench.prep check --parts {part})")
        return 1
    if _last_key_step(ctx.log, part) not in ("check", "keys-from", "recheck"):
        print(f"signoff: {part}'s key.json has not been cross-checked; run `check --parts {part}` first")
        return 1
    key = Key.load(path)
    was = (key.signoff or {}).get("kind")
    if not crosscheck.sign_human(key, by):
        print(f"signoff: {part} has {len(key.open_flags())} open flag(s); write a resolution on each in {path}:")
        for i, f in enumerate(key.flags, 1):
            if not f.resolution:
                print(f"  {flag_line(i, f)}")
        return 1
    if was == "model-only":
        key.signoff["promoted_from"] = "model-only"
    key.save(path)
    note = " (promoted from model-only)" if was == "model-only" else ""
    log_line(ctx.log, "signoff", part, f"ok: human by {by}{note}", f"bench@{_version()}")
    print(f"signoff: {part} signed by {by}{note}")
    return 0


def drawing_wins_resolution(kind: str, detail: str, by: str, date: str) -> str:
    """Resolution text for the "drawing is ground truth" policy (user decision 2026-10-24):
    keep the pair, record the difference, and score against the drawing. The scorer reads the
    prefix: `drawing-wins` = score the drawing's value; `drawing-silent` = the drawing doesn't
    state this model detail, so don't score it."""
    if kind == "unexplained_key_value":
        rule = "drawing-silent: model detail not stated on the drawing; do not score it"
    elif kind == "unexplained_position":
        rule = "drawing-silent: the drawing does not locate this feature; do not score its position"
    else:                                   # drawing values, counts, units, unparsed threads
        rule = "drawing-wins: score against the drawing, not the model"
    return f"{rule} ({detail}) [policy, {by} {date}]"


def drawing_only_resolution(detail: str, why: str, by: str, date: str) -> str:
    """Resolution for a drawing value the policy cannot tie to the key unambiguously (a TYP callout
    whose edges nobody can count, two candidate overall sizes...): `drawing-only` = listed with the
    part's score, never scored, until a person writes an explicit override."""
    return f"drawing-only: {why} ({detail}) [{by} {date}]"


def amend_signoff(key: Key, by: str, date: str, n: int) -> None:
    """Sign a key whose open flags were just resolved. A human sign-off is kept and records the
    amendment; any other (auto, none) becomes a human sign-off by `by`, keeping the old one."""
    if key.signoff and key.signoff.get("kind") == "human":
        key.signoff.setdefault("amended", []).append({"by": by, "date": date, "flags_resolved": n})
        return
    previous = key.signoff
    if crosscheck.sign_human(key, by) and previous:
        key.signoff["previous"] = previous


def step_accept(ctx: Ctx) -> int:
    """Resolve every open flag by the drawing-is-ground-truth policy and sign the key. A key that is
    already human-signed but gained open flags (`recheck`) keeps its sign-off: the flags are resolved
    and the sign-off records the amendment."""
    by = ctx.args.by
    if not by:
        print("accept: needs --by NAME")
        return 2
    failed = 0
    for part in ctx.parts:
        path = ctx.root / part / "key.json"
        if not path.is_file() or _last_key_step(ctx.log, part) not in ("check", "keys-from", "recheck"):
            print(f"accept   {part:10s} skipped: run `check --parts {part}` first")
            failed += 1
            continue
        key = Key.load(path)
        if key.signoff and key.signoff.get("kind") == "human" and not key.open_flags():
            print(f"accept   {part:10s} already signed by {key.signoff.get('by')}")
            continue
        if any(f.kind == MODEL_DRAWING_MISMATCH for f in key.open_flags()):
            # the policy text alone would sign the model's values as the drawing's
            print(f"accept   {part:10s} skipped: model/drawing mismatch needs a person to record the "
                  f"drawing's values (overrides) and resolve the flag")
            failed += 1
            continue
        today = _now()[:10]
        n = 0
        for f in key.open_flags():
            f.resolution = drawing_wins_resolution(f.kind, f.detail, by, today)
            n += 1
        amend_signoff(key, by, today, n)
        key.save(path)
        log_line(ctx.log, "accept", part, f"ok: {n} flag(s) resolved by policy, signed by {by}",
                 f"bench@{_version()}")
        print(f"accept   {part:10s} {n} flag(s) resolved by policy, signed by {by}")
    return 1 if failed else 0


# ---- keys-from: answer keys for any part folder (spec 2026-11-09) -----------------------------

KEYS_FROM_SUBDIR = "audit"
SKIP_SOURCE_DIRS = ("_", ".")          # "_Needs Review" (old revisions), hidden folders


def _source_parts(src: Path) -> list[str]:
    return sorted(p.name for p in src.iterdir() if p.is_dir() and not p.name.startswith(SKIP_SOURCE_DIRS))


def _copy_in(f: Path, dest: Path) -> None:
    """Copy a source file into the output (never onto itself; the source is only read)."""
    if dest.exists() and dest.resolve() == f.resolve():
        raise RuntimeError(f"refusing to copy {f} onto itself")
    shutil.copy2(f, dest)


def _carry_over(old: Optional[Key], key: Key) -> int:
    """A re-made key keeps a person's flag resolutions (same flag) and overrides (feature still
    there). -> number of overrides dropped for vanished features."""
    if old is None:
        return 0
    kept = {(f.kind, f.detail, f.feature): f.resolution for f in old.flags if f.resolution}
    for f in key.flags:
        f.resolution = kept.get((f.kind, f.detail, f.feature))
    ids = {f.id for f in key.features}
    key.overrides = [o for o in old.overrides if "feature" not in o or o["feature"] in ids]
    return len(old.overrides) - len(key.overrides)


def _keys_from_part(ctx: Ctx, src_dir: Path, d: Path, review: dict, get_app, get_oda) -> str:
    part = d.name
    path = d / "key.json"
    old = Key.load(path) if path.is_file() else None
    if old is not None and not ctx.args.force:
        kind = (old.signoff or {}).get("kind") or "unsigned"
        return f"skipped: key.json exists ({kind}; --force re-makes it, keeping resolutions and overrides)"
    found = keysfrom.find_sources(src_dir)
    if found.problems:
        raise ValueError("; ".join(found.problems))
    # reference.step: MTI's model as STEP (copied, or exported from a copy of the SLDPRT)
    ref = d / "reference.step"
    if found.model_is_step:
        _copy_in(found.model, ref)
    elif not (ref.is_file() and ref.stat().st_mtime >= found.model.stat().st_mtime):
        copy = d / "source" / found.model.name
        copy.parent.mkdir(exist_ok=True)
        _copy_in(found.model, copy)
        app = get_app()
        try:
            sw_tasks.sldprt_to_step(app, copy, ref, d / "model.png")
        except Exception:
            ctx.app = None                  # reconnect before the next part (COM drops)
            raise
    # drawing: DXF (copied or converted from the DWG) and/or the PDF
    kind = found.drawing_kind
    if kind == "dxf":
        _copy_in(found.drawing, d / "drawing.dxf")
    elif kind == "dwg":
        oda.convert(found.drawing, d / "drawing.dxf", cmd=get_oda())
    if found.pdf is not None:
        _copy_in(found.pdf, d / "drawing.pdf")

    key = keygen.from_step(ref, units=ctx.args.units, part=part)
    mismatch = keysfrom.mismatch_flag(part, review)
    if kind in ("dxf", "dwg"):
        drawing = dxfread.read(d / "drawing.dxf")
        key.flags = crosscheck.check(key, drawing) + ([mismatch] if mismatch else [])
        dropped = _carry_over(old, key)
        crosscheck.link(key, drawing)
        crosscheck.sign_auto(key, f"bench.crosscheck@{_version()}")
        if key.signed:
            status = f"ok: auto-signed (drawing-checked, {len(key.features)} features)"
        else:
            kinds = sorted({f.kind for f in key.open_flags()})
            status = (f"ok: needs a person: {len(key.open_flags())} open flag(s) ({', '.join(kinds)}); "
                      f"resolve them in key.json, then signoff --root {ctx.root} --parts {part} --by NAME"
                      if kinds else f"ok: needs a person: every flag resolved; signoff --root {ctx.root} "
                                    f"--parts {part} --by NAME")
    else:                                   # a PDF scan: nothing to cross-check by machine
        key.flags = [mismatch] if mismatch else []
        dropped = _carry_over(old, key)
        key.signoff = {"kind": "model-only", "by": f"bench.keygen@{_version()}", "date": _now()[:10]}
        status = (f"ok: model-only ({len(key.features)} features; promote with signoff --by NAME "
                  f"after a look at the drawing)")
    if mismatch is not None:
        status += "; needs review: known model/drawing mismatch"
    if dropped:
        status += f"; WARNING dropped {dropped} override(s) for missing feature(s)"
    key.save(path)
    try:                                    # the review sheet is a convenience: never fail the part
        png = d / "drawing.png"
        try:
            _drawing_png(d / "drawing.pdf", png, ctx.args.force)
        except Exception:                   # noqa: BLE001 - an unreadable PDF: no picture
            png.unlink(missing_ok=True)
        (d / "review.html").write_text(render(key, png if png.is_file() else None, d / "model.png"),
                                       encoding="utf-8")
    except Exception:                       # noqa: BLE001
        pass
    return status


def _category(status: str) -> str:
    if status.startswith("failed"):
        return "failed"
    if status.startswith("skipped"):
        return "skipped"
    for c in ("model-only", "auto-signed", "needs a person"):
        if c in status:
            return c
    return "other"


def step_keys_from(ctx: Ctx) -> int:
    src = Path(ctx.args.part) if ctx.args.part else None
    if src is None or not src.is_dir():
        print(f"keys-from: give the source folder (<folder>/<part>/ with a model and a drawing); "
              f"got {ctx.args.part!r}")
        return 2
    if _within(ctx.root, src) or _within(src, ctx.root):
        print(f"keys-from: --out {ctx.root} and the source {src} overlap; the source is never written. "
              f"Choose an output folder outside it.")
        return 2
    try:
        review = keysfrom.load_review_list(Path(ctx.args.review_list) if ctx.args.review_list else None)
    except (OSError, ValueError) as e:
        print(f"keys-from: --review-list: {e}")
        return 2
    available = _source_parts(src)
    unknown = [p for p in (ctx.args.parts or []) if p not in available]
    if unknown:
        print(f"unknown part(s): {' '.join(unknown)}\nfolders in {src}: {' '.join(available)}")
        return 2
    ctx.parts = list(ctx.args.parts or available)
    ctx.root.mkdir(parents=True, exist_ok=True)

    def get_app():
        if not ctx.args.sw:
            raise RuntimeError("the model is a SLDPRT with no STEP and --no-sw was given (SolidWorks exports it)")
        if ctx.app is None:
            ctx.app = sw_tasks.connect()
        return ctx.app

    oda_cmd: list = []

    def get_oda():
        if not oda_cmd:
            exe = config.oda_converter(required=False)
            if exe is None:
                raise RuntimeError(f"the drawing is a DWG and {config.ODA_ENV} is not set (ODA converts it to DXF)")
            oda_cmd.append(str(exe))
        return list(oda_cmd)

    res = run_step("keys-from", ctx.parts, ctx.root, None,
                   lambda part, d: _keys_from_part(ctx, src / part, d, review, get_app, get_oda),
                   ctx.log, ctx.args.force, f"bench.keygen + bench.crosscheck | bench@{_version()}")
    groups: dict[str, list[str]] = {}
    for part, status in res.items():
        groups.setdefault(_category(status), []).append(part)
    print(f"keys-from: {len(res)} part(s) -> {ctx.root}")
    for c in ("model-only", "auto-signed", "needs a person", "skipped", "failed", "other"):
        if groups.get(c):
            print(f"  {c:15} {len(groups[c]):3}  {' '.join(groups[c])}")
    flagged = [p for p in res if p in review and not res[p].startswith(("failed", "skipped"))]
    if flagged:
        print(f"  needs review (known model/drawing mismatch, flagged): {' '.join(flagged)}")
    return 1 if groups.get("failed") else 0


STATUS_FILES = (("pdf", "drawing.pdf"), ("dxf", "drawing.dxf"), ("step", "reference.step"),
                ("key", "key.json"), ("review", "review.html"))


def step_status(ctx: Ctx) -> int:
    head = f"{'part':10} " + " ".join(f"{n:>6}" for n, _ in STATUS_FILES) + f" {'flags':>5} {'open':>5}  signed"
    print(head)
    print("-" * len(head))
    for part in ctx.parts:
        d = ctx.root / part
        cells = " ".join(f"{'yes' if (d / f).is_file() else '-':>6}" for _, f in STATUS_FILES)
        n = n_open = "-"
        signed = "-"
        if (d / "key.json").is_file():
            try:
                k = Key.load(d / "key.json")
                n, n_open = str(len(k.flags)), str(len(k.open_flags()))
                if k.signed:
                    signed = f"{k.signoff['kind']} ({k.signoff.get('by', '')}, {k.signoff.get('date', '')})"
            except Exception as e:  # noqa: BLE001
                signed = f"unreadable key: {type(e).__name__}"
        print(f"{part:10} {cells} {n:>5} {n_open:>5}  {signed}")
    return 0


STEPS: dict[str, Callable[[Ctx], int]] = {
    "copy": step_copy, "pdf": step_pdf, "dxf": step_dxf, "step": step_step, "keys": step_keys,
    "check": step_check, "link": step_link, "review": step_review, "profile": step_profile, "signoff": step_signoff,
    "accept": step_accept, "status": step_status, "rechamfer": step_rechamfer, "keys-from": step_keys_from,
    "recheck": step_recheck,
}
ROOT_STEPS = ("signoff", "accept", "status", "review")      # the steps that take --root


# ---- preflight + CLI ------------------------------------------------------------------------

def _preflight(step: str, ctx: Ctx) -> Optional[int]:
    """Stop before touching any part when a tool the step needs is missing."""
    if step in ("pdf", "step"):
        try:
            ctx.app = sw_tasks.connect()
        except sw_tasks.SwUnavailable as e:
            print(f"{step}: {e}")
            return 3
    if step == "dxf":
        ctx.oda_cmd = [str(config.oda_converter())]     # BenchConfigError -> exit 2 in main
    return None


def _load_manifest() -> dict:
    import yaml
    return yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m bench.prep", description=__doc__.split("\n\n")[0])
    ap.add_argument("step", choices=list(STEPS))
    ap.add_argument("part", nargs="?", help="signoff: the part to sign; keys-from: the source folder")
    ap.add_argument("--parts", nargs="+", help="default: all format-dev + held-out MTI parts "
                                               "(keys-from: every part folder in the source)")
    ap.add_argument("--root", type=Path, help="keys outside the benchmark (e.g. <MTI_BENCH_DATA>/audit); "
                                              f"{', '.join(ROOT_STEPS)} only")
    ap.add_argument("--out", type=Path, help="keys-from: output folder (default <MTI_BENCH_DATA>/audit)")
    ap.add_argument("--units", choices=sorted(keygen.MM_PER), default="inch",
                    help="keys-from: the drawings' units (default inch)")
    ap.add_argument("--review-list", help="keys-from: JSON {part: what differs} of more known "
                                          "model-vs-drawing parts (added to bench.keysfrom.REVIEW_LIST)")
    ap.add_argument("--sw", action=argparse.BooleanOptionalAction, default=True,
                    help="keys-from: allow SolidWorks to export a SLDPRT with no STEP (default yes)")
    ap.add_argument("--source", help="MTI dataset folder (copy; optional for profile). Only read.")
    ap.add_argument("--by", help="signoff only: your name")
    ap.add_argument("--force", action="store_true", help="redo existing outputs / re-check human-signed keys")
    return ap


def main(argv: Optional[list[str]] = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)
    if args.step == "keys-from":
        try:
            out = args.out or config.data_root() / KEYS_FROM_SUBDIR
            return step_keys_from(Ctx(root=Path(out), args=args, manifest={}, parts=[]))
        except config.BenchConfigError as e:
            print(f"configuration error: {e} (or give --out DIR)")
            return 2
    if args.step == "signoff" and (not (args.part or args.parts) or not args.by):
        print("signoff needs a part (or --parts) and --by NAME")
        return 2
    if args.root is not None:
        if args.step not in ROOT_STEPS:
            print(f"--root works with {', '.join(ROOT_STEPS)} only (not {args.step})")
            return 2
        if not args.root.is_dir():
            print(f"--root {args.root} is not a folder")
            return 2
        valid = sorted(p.name for p in args.root.iterdir() if (p / "key.json").is_file())
        asked = ([args.part] if args.part else []) + (args.parts or [])
        unknown = [p for p in asked if p not in valid]
        if unknown:
            print(f"unknown part(s): {' '.join(unknown)}\nparts with a key in {args.root}: {' '.join(valid)}")
            return 2
        return STEPS[args.step](Ctx(root=args.root, args=args, manifest={}, parts=asked or valid))
    manifest = _load_manifest()
    valid = split.bench_parts(manifest)
    asked = (([args.part] if args.part else []) + (args.parts or [])) if args.step == "signoff" else (args.parts or [])
    unknown = [p for p in asked if p not in valid]
    if unknown:
        print(f"unknown part(s): {' '.join(unknown)}\nvalid parts: {' '.join(valid)}")
        return 2
    try:
        root = config.data_root()
        ctx = Ctx(root=root, args=args, manifest=manifest, parts=asked or valid)
        stop = _preflight(args.step, ctx)
        if stop is not None:
            return stop
        return STEPS[args.step](ctx)
    except config.BenchConfigError as e:
        print(f"configuration error: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
