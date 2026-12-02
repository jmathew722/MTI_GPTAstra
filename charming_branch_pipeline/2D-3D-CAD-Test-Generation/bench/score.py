"""Benchmark scorer CLI (spec 2026-10-24): score a pipeline run against the signed answer keys.

    python -m bench.score RUN_DIR [--parts P ...] [--keys-dir DIR] [--no-sw] [--config FILE]

Per part folder RUN_DIR/<part>/: the generated part (generated.step, or *_ir.SLDPRT exported to
it through SolidWorks when the STEP is missing or older), the CadQuery reference
(reference.step), the extraction JSON and ir_report.json. Writes RUN_DIR/scores.json and
RUN_DIR/report.html.

Each part also gets an MTI practices score (spec 2026-10-25, 2b), a separate column that is never
blended into the geometry score. Its SLDPRT checks read the feature tree, cached as
<part>/feature_tree.json; the tree is read through SolidWorks in the same pass as the STEP
exports. --no-sw uses a cached tree when there is one, otherwise those checks are "not checked".

Exit codes: 0 ok; 1 some part errored (an error row, never a silent 0); 2 config / no parts;
3 SolidWorks needed for an export but unavailable (checked before anything is scored).
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from bench import blame as blame_mod
from bench import config, keygen, keysfrom, practices, report, score_config, sw_tasks, sw_tree
from bench.features import Feature, Key
from bench.scoring import PartScore, add_extras, score_part

GENERATED = "generated.step"
REFERENCE = "reference.step"


def read_step(step: Path, *, units: str, part: str) -> tuple[Key, list[Feature], int]:
    """-> (key of every solid, [], solid count). Every body is read into one key (spec 2026-11-09
    item 4: combined envelope, matching across all bodies); the middle element, once the other
    bodies' features scored as extras, is kept empty so callers need not change."""
    import cadquery as cq
    vals = cq.importers.importStep(str(step)).vals()
    solids = [s for v in vals for s in (v.Solids() if hasattr(v, "Solids") else [v])]
    if not solids:
        raise ValueError(f"{Path(step).name}: no solid in the STEP file")
    key = keygen.extract(cq.Compound.makeCompound(solids), units=units, part=part, source=Path(step).name)
    return key, [], len(solids)


def _json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except (OSError, ValueError):
        return {}


_EXTRACTION_PATH = re.compile(r"(\S+_extraction\.json)\s*$")


def find_extraction(d: Path, ir: dict) -> Optional[Path]:
    """The part's extraction JSON: in the run folder, else the path ir_report.json "extraction"
    names ("reused output\\...\\P_extraction.json", "extracted with ... -> <path>"), resolved
    against the run folder's ancestors, the working directory and the code root."""
    found = sorted(d.glob("*_extraction.json"))
    if found:
        return found[0]
    m = _EXTRACTION_PATH.search(str((ir or {}).get("extraction") or ""))
    if not m:
        return None
    rel = Path(m.group(1).replace("\\", "/"))
    if rel.is_absolute():
        return rel if rel.is_file() else None
    for base in [*Path(d).resolve().parents, Path.cwd(), config.CODE_ROOT]:
        if (base / rel).is_file():
            return base / rel
    return None


def _sldprt(d: Path) -> Optional[Path]:
    found = sorted(d.glob("*_ir.SLDPRT"))
    return found[0] if found else None


def _empty(key: Key) -> Key:
    return Key(part=key.part, units=key.units, source="(none)", envelope=[], features=[])


def _no_generated_stage(ir: dict, plan: dict, typ: str) -> tuple[str, str]:
    """No generated part: blame the stage that failed (from ir_report.json / plan.json): no
    plan -> planner; a skipped plan feature that could be this row -> cadquery; else solidworks."""
    err = f" ({ir['error']})" if ir.get("error") else ""
    if not plan and not ir.get("planned"):
        return "planner", "no plan" + err
    sk = blame_mod.compatible_skips(typ, ir.get("cq_skipped") or {}, plan)
    if sk:
        stage, reason = blame_mod.skip_blame(sk)
        return stage, reason + err
    return "solidworks", "no SolidWorks part" + err


def _part_result(ps: PartScore, bl: dict, ref: Optional[PartScore]) -> dict:
    pose = ps.pose
    return {"part": ps.part, "score": ps.score, "exact": ps.exact, "error": None,
            "reference_score": ref.score if ref else None,
            "rows": [asdict(r) for r in ps.rows], "extras": [asdict(e) for e in ps.extras],
            "blame": {k: asdict(b) for k, b in bl.items()}, "drawing_only": list(ps.drawing_only),
            "pose_rotation": pose.R.tolist() if pose is not None else None,
            "pose_translation": pose.t.tolist() if pose is not None else None}


def practices_result(tree: Optional[list], ir: dict, plan: dict, cfg, note: str = "") -> dict:
    out = asdict(practices.check_part(tree, ir, plan, cfg))
    if note:
        out["note"] = note
    return out


def score_one(part: str, d: Path, key: Key, generated: Optional[Path], cfg,
              tree: Optional[list] = None, tree_note: str = "") -> tuple[dict, PartScore, dict]:
    ir = _json(d / "ir_report.json")
    plan = _json(d / "plan.json")
    try:
        prac = practices_result(tree, ir, plan, cfg, tree_note)
    except Exception as e:                   # practices never cost the part its geometry score
        prac = {"score": None, "rows": [], "checked": False, "note": f"practices failed: {type(e).__name__}: {e}"}
    ext_path = find_extraction(d, ir)
    ref_step = d / REFERENCE
    ref = None
    if ref_step.is_file():
        rk, rothers, _ = read_step(ref_step, units=key.units, part=part)
        ref = add_extras(score_part(key, rk, cfg), rothers, key, cfg)
    if generated is None:
        ps = score_part(key, _empty(key), cfg)
        bl = {}
        for r in ps.rows:
            stage, reason = _no_generated_stage(ir, plan, r.type)
            r.blame, r.reason = stage, reason
            bl[r.feature_id] = blame_mod.Blame(stage, reason, r.points_lost)
        ps.score, ps.exact = 0.0, False
        res = _part_result(ps, bl, ref)
        res["generated"] = None
        res["extraction_found"] = ext_path is not None
        res["unresolved"] = blame_mod.unresolved_features(ir, plan)
        res["practices"] = prac
        return res, ps, bl
    gk, others, n = read_step(generated, units=key.units, part=part)
    ps = add_extras(score_part(key, gk, cfg), others, key, cfg)
    cq_ps = ref if ref is not None else score_part(key, _empty(key), cfg)
    bl = blame_mod.blame_part(ps, cq_ps, key, _json(ext_path) if ext_path else {}, ir, cfg, plan=plan)
    res = _part_result(ps, bl, ref)
    res["generated"] = generated.name
    res["extraction_found"] = ext_path is not None
    res["unresolved"] = blame_mod.unresolved_features(ir, plan)
    res["practices"] = prac
    if n > 1:
        res["multi_body"] = n
    return res, ps, bl


NOT_SCORED_NO_KEY = "not scored (no key)"
NOT_SCORED_UNSIGNED = "not scored (unsigned key)"
NOT_SCORED_NEEDS_SW = "not scored (needs SolidWorks export)"
KEY_KINDS = ("human", "auto", "model-only")
DRAWING_CHECKED = ("human", "auto")
NOT_PART_DIRS = {"usage"}          # run-level folders that sit next to the part folders


def key_kind(key: Optional[Key]) -> Optional[str]:
    """The key's sign-off kind: "human" | "auto" | "model-only", else None."""
    kind = ((key.signoff if key is not None else None) or {}).get("kind")
    return kind if kind in KEY_KINDS else None


def _mean(xs: list) -> Optional[float]:
    return statistics.fmean(xs) if xs else None


def summarise(results: list, scored: list) -> dict:
    ok = [r for r in results if not r.get("error") and r.get("score") is not None]
    scores = [r["score"] for r in ok]
    prac = [r["practices"]["score"] for r in ok if (r.get("practices") or {}).get("score") is not None]
    checked = [r["score"] for r in ok if r.get("key_kind") in DRAWING_CHECKED]
    model_only = [r["score"] for r in ok if r.get("key_kind") == "model-only"]
    return {"n_scored": len(ok),
            "mean": _mean(scores),
            "median": statistics.median(scores) if scores else None,
            "exact_rate": (sum(1 for r in ok if r["exact"]) / len(ok)) if ok else None,
            "practices_mean": _mean(prac),                                  # separate; never blended
            "n_drawing_checked": len(checked), "mean_drawing_checked": _mean(checked),
            "n_model_only": len(model_only), "mean_model_only": _mean(model_only),
            "n_not_scored": sum(1 for r in results if r.get("status")),
            "errors": [r["part"] for r in results if r.get("error")],
            "rollup": blame_mod.rollup(scored)}


def _prac_text(r: dict) -> str:
    s = (r.get("practices") or {}).get("score")
    return f"  practices {s:5.1f}" if s is not None else ""


def top_blame(r: dict) -> Optional[str]:
    """The stage that lost the part the most points, or None."""
    by: dict[str, float] = {}
    for b in (r.get("blame") or {}).values():
        pts = b.get("points") or 0.0
        if pts > 0 and b.get("stage"):
            by[b["stage"]] = by.get(b["stage"], 0.0) + pts
    return max(by, key=by.get) if by else None


def top_lost(r: dict, n: int = 3) -> list[dict]:
    """The n key features that lost the most points, with their blame."""
    rows = [x for x in r.get("rows") or [] if (x.get("points_lost") or 0) > 0]
    rows.sort(key=lambda x: -x["points_lost"])
    return [{"feature_id": x["feature_id"], "type": x.get("type"), "points_lost": x["points_lost"],
             "status": x.get("status"), "blame": x.get("blame"), "reason": x.get("reason")} for x in rows[:n]]


def part_line(r: dict) -> str:
    """One compact line per part: geometry, exact, practices, top blame stage (or why not scored)."""
    head = f"{r['part']:<14} "
    if r.get("error"):
        return head + f"ERROR {r['error']}"
    if r.get("status"):
        return head + r["status"]
    tb = top_blame(r)
    return (head + f"geometry {r['score']:5.1f}{'  exact' if r['exact'] else ''}" + _prac_text(r)
            + (f"  top blame {tb}" if tb else "") + (f"  [{r['key_kind']} key]" if r.get("key_kind") else "")
            + ("  WARNING: model/drawing mismatch, needs review" if r.get("warnings") else ""))


def summary_lines(out: dict) -> list[str]:
    lines = [part_line(r) for r in out.get("parts") or []]
    s = out.get("summary") or {}
    if s.get("n_scored"):
        line = f"mean {s['mean']:.1f}  median {s['median']:.1f}  exact {s['exact_rate']:.0%}"
        if s.get("practices_mean") is not None:
            line += f"  practices mean {s['practices_mean']:.1f}"
        if s.get("n_model_only"):
            dc = s.get("mean_drawing_checked")
            line += ((f"  (drawing-checked {dc:.1f} over {s['n_drawing_checked']}" if dc is not None
                      else "  (drawing-checked: none")
                     + f"; model-only {s['mean_model_only']:.1f} over {s['n_model_only']})")
        lines.append(line)
    if out.get("message"):
        lines.append(out["message"])
    return lines


def _late(sw):
    """The caller's SolidWorks app, late-bound (E027: typed wrappers reject the byref VARIANTs)."""
    if hasattr(sw, "_oleobj_"):
        try:
            return sw_tasks._late_bound(sw)
        except Exception:
            return sw
    return sw


def _result(parts: list, summary: Optional[dict], exit_code: int, message: str = "", unsigned=(), no_key=(),
            written: bool = False) -> dict:
    return {"parts": parts, "summary": summary or {}, "exit_code": exit_code, "message": message,
            "skipped_unsigned": list(unsigned), "no_key": list(no_key), "written": written}


def score_run_dir(run_dir: Path, parts: Optional[list[str]] = None, keys_dir: Optional[Path] = None, sw=None,
                  cfg=None, *, no_sw: bool = False, sw_built: bool = True, require_sw: bool = False) -> dict:
    """Score every part folder of a run against its signed answer key; write scores.json and
    report.html in ``run_dir`` (when any part has a key). Never raises.

    ``parts``: part folder names (default: every subfolder but run-level ones such as usage/).
    ``keys_dir``: default MTI_BENCH_DATA (bench.config.data_root, not required).
    ``sw``: an open SolidWorks app to reuse for STEP export and feature-tree reads; given, this
    never connects on its own. ``no_sw``: never use SolidWorks (cached generated.step and
    feature_tree.json only). ``sw_built=False``: the run built no SolidWorks part, so a part with
    nothing generated is "not scored", not a zero. ``require_sw``: SolidWorks needed but
    unreachable -> exit code 3 and nothing written (the CLI); otherwise those parts are "not scored".

    -> {"parts": rows, "summary", "exit_code" (the CLI's codes), "message", "skipped_unsigned",
    "no_key", "written"}. A part row has "score" and "key_kind", or "error", or "status" (not scored).
    """
    try:
        return _score_run_dir(Path(run_dir), parts, keys_dir, sw, cfg, no_sw, sw_built, require_sw)
    except Exception as e:                   # never take a run down
        return _result([], None, 1, f"scoring failed: {type(e).__name__}: {e}")


def _score_run_dir(run: Path, parts, keys_dir, sw, cfg, no_sw, sw_built, require_sw) -> dict:
    if not run.is_dir():
        return _result([], None, 2, f"{run} is not a directory")
    try:
        cfg = cfg if cfg is not None else score_config.load(None)
    except (OSError, ValueError, KeyError) as e:
        return _result([], None, 2, f"config error: {e}")
    message = ""
    if keys_dir is None:
        try:
            keys_dir = config.data_root(required=False)
        except config.BenchConfigError as e:
            message = str(e)
        if keys_dir is None and not message:
            message = f"no answer keys: {config.DATA_ENV} is not set"
    names = list(parts) if parts else sorted(p.name for p in run.iterdir() if p.is_dir()
                                             and p.name not in NOT_PART_DIRS and not p.name.startswith((".", "_")))
    no_key = [p for p in names if keys_dir is None or not (Path(keys_dir) / p / "key.json").is_file()]
    status: dict[str, str] = {p: NOT_SCORED_NO_KEY for p in no_key}
    if len(no_key) == len(names):
        rows = [{"part": p, "score": None, "exact": False, "error": None, "status": status[p], "key_kind": None}
                for p in names]
        msg = message or (f"no parts with a key in {keys_dir}" if names else f"no part folders in {run}")
        return _result(rows, None, 2, msg, no_key=no_key)

    keys: dict[str, Key] = {}
    kinds: dict[str, Optional[str]] = {}
    warnings: dict[str, list[str]] = {}
    unsigned: list[str] = []
    errors: dict[str, str] = {}
    for p in names:
        if p in status:
            continue
        try:
            k = Key.load(Path(keys_dir) / p / "key.json")
        except Exception as e:               # malformed key: an error row, not a traceback
            errors[p] = f"unreadable key.json: {type(e).__name__}: {e}"
            continue
        kinds[p] = key_kind(k)
        warnings[p] = keysfrom.mismatch_warnings(k)      # a known model-vs-drawing part: scored, with a warning
        if k.signed:
            keys[p] = k
        else:
            unsigned.append(p)
            status[p] = NOT_SCORED_UNSIGNED

    # Where each generated part comes from; SolidWorks exports happen before anything is scored.
    generated: dict[str, Optional[Path]] = {}
    stale_parts: set = set()
    exports: list[tuple[str, Path, Path]] = []
    for p in keys:
        d = run / p
        gen, sld = d / GENERATED, _sldprt(d)
        stale = sld is not None and (not gen.is_file() or gen.stat().st_mtime < sld.stat().st_mtime)
        if stale and not no_sw:
            exports.append((p, sld, gen))
            generated[p] = gen
        elif gen.is_file():
            generated[p] = gen
            if stale:
                stale_parts.add(p)           # no SolidWorks: scored, but the SLDPRT is newer
        elif sld is not None or not sw_built:
            status[p] = NOT_SCORED_NEEDS_SW
        else:
            generated[p] = None
    # Feature trees for the practices score: read in the same SolidWorks pass as the exports.
    sldprts = {p: _sldprt(run / p) for p in keys if p not in errors and p not in status}
    tree_need = [p for p, sld in sldprts.items() if sld is not None and sw_tree.is_stale(run / p, sld)]
    app, sw_note = None, ""
    if sw is not None and not no_sw:
        app = _late(sw)                      # the caller's session: never connect on our own
    elif exports or (tree_need and not no_sw):
        try:
            app = sw_tasks.connect()
        except sw_tasks.SwUnavailable as e:
            if exports and require_sw:
                return _result([], None, 3, f"SolidWorks needed to export {len(exports)} part(s) to STEP: {e}")
            sw_note = f"SolidWorks unavailable, feature tree not read: {e}"   # practices only: not fatal
            message = (message + "; " if message else "") + sw_note
            for p, _, _ in exports:
                status[p] = NOT_SCORED_NEEDS_SW
            exports = []
    for p, sld, gen in exports:
        try:
            sw_tasks.sldprt_to_step(app, sld, gen, gen.with_suffix(".png"))
        except Exception as e:               # one bad part never stops the run
            errors[p] = f"STEP export failed: {type(e).__name__}: {e}"
    trees: dict[str, tuple[Optional[list], str]] = {}
    for p, sld in sldprts.items():
        if p in errors or p in status:
            continue
        if sld is None:
            trees[p] = (None, "no SLDPRT")
            continue
        try:
            tree = sw_tree.cached_tree(run / p, sld, None if no_sw else app)
        except Exception as e:               # a tree read failure never stops the run (practices only)
            trees[p] = (None, f"feature tree read failed: {type(e).__name__}: {e}")
            continue
        note = ""
        if tree is None:
            note = sw_note or "no cached feature tree (no SolidWorks)"
        elif sw_tree.is_stale(run / p, sld):
            note = f"stale {sw_tree.CACHE}: older than the SLDPRT"
        trees[p] = (tree, note)

    results, scored = [], []
    for p in names:
        if p in errors:
            results.append({"part": p, "score": None, "exact": False, "error": errors[p],
                            "key_kind": kinds.get(p)})
            continue
        if p in status:
            results.append({"part": p, "score": None, "exact": False, "error": None, "status": status[p],
                            "key_kind": kinds.get(p)})
            continue
        try:
            tree, tree_note = trees.get(p, (None, ""))
            res, ps, bl = score_one(p, run / p, keys[p], generated[p], cfg, tree, tree_note)
        except Exception as e:               # unreadable STEP etc.: an error row, never a silent 0
            results.append({"part": p, "score": None, "exact": False, "error": f"{type(e).__name__}: {e}",
                            "key_kind": kinds.get(p)})
            continue
        res["key_kind"] = kinds.get(p)
        if warnings.get(p):
            res["warnings"] = warnings[p]
        if p in stale_parts:
            res["stale"] = True
        results.append(res)
        scored.append((ps, bl))

    summary = summarise(results, scored)
    report.write_json(run / "scores.json", results, summary, unsigned, no_key)
    report.write_html(run / "report.html", results, summary, unsigned, no_key)
    code = 1 if summary["errors"] else (0 if summary["n_scored"] else 2)
    return _result(results, summary, code, message, unsigned, no_key, written=True)


def score_after_run(run_dir: Path, parts: Optional[list[str]], sw=None, keys_dir: Optional[Path] = None,
                    sw_built: bool = True) -> Optional[dict]:
    """The end-of-run hook (ir_run.py, mti_batch.py): score, print a compact table. Never raises;
    the run's own results and exit code are never touched. ``sw`` None: no SolidWorks is used."""
    try:
        print(f"\n=== bench.score ({run_dir})")
        out = score_run_dir(run_dir, parts, keys_dir, sw, no_sw=sw is None, sw_built=sw_built)
        for line in summary_lines(out):
            print(line)
        if out.get("written"):
            print(f"scores: {Path(run_dir) / 'scores.json'}, {Path(run_dir) / 'report.html'}")
        return out
    except Exception as e:
        print(f"scoring failed (run results kept): {type(e).__name__}: {e}")
        return None


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m bench.score", description=__doc__.split("\n")[0])
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--parts", nargs="+")
    ap.add_argument("--keys-dir", type=Path, help="default: MTI_BENCH_DATA (bench.config.data_root)")
    ap.add_argument("--no-sw", action="store_true", help="never export: use generated.step only")
    ap.add_argument("--config", type=Path, help="score_config override file")
    return ap


def main(argv: Optional[list[str]] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        cfg = score_config.load(args.config)
        keys_dir = args.keys_dir or config.data_root()
    except (config.BenchConfigError, OSError, ValueError, KeyError) as e:
        print(f"config error: {e}")
        return 2
    out = score_run_dir(args.run_dir, args.parts, keys_dir, None, cfg, no_sw=args.no_sw, require_sw=True)
    for line in summary_lines(out):
        print(line)
    if out["skipped_unsigned"]:
        print(f"skipped (unsigned key): {', '.join(out['skipped_unsigned'])}")
    return out["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
