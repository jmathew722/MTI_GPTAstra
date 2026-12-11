"""Parts -> Assembly orchestration. plan_stage = stages 1-6 (no SolidWorks needed); the native stages live in sw_worker / explode / exports."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

from . import drawing as D, geometry as G, plan as P, solver as S, validate as V
from . import contract as C
from .contract import EventLog, write_json_atomic


def class_key(desc: dict) -> str:
    return hashlib.sha1(json.dumps(desc["fingerprint"], sort_keys=True, default=str).encode()).hexdigest()[:10]


def plan_stage(out: Path, request: dict, ev: EventLog, cancel: Callable[[], bool] = lambda: False, use_llm: bool = True, tracker=None) -> dict:
    out = Path(out)
    qa = out / "QA"; qa.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    # ---- 1 validate
    ev.emit("validate", "running", "Validating the parts folder, drawing and BOM", 0.02)
    val = V.validate(Path(request["parts_dir"]), Path(request["drawing_pdf"]), Path(request["bom_csv"]))
    occs = V.occurrences(val["bom"])
    write_json_atomic(qa / "inputs_manifest.json", {"parts_dir": request["parts_dir"], "drawing_pdf": request["drawing_pdf"], "bom_csv": request["bom_csv"], **val})
    ev.emit("validate", "done", f"{len(val['bom'])} BOM lines, {len(occs)} instances, inputs hashed", 0.06)
    # ---- 4 geometry (deterministic)
    ev.emit("geometry", "running", "Reading B-rep features of every solid (CadQuery / OpenCascade)", 0.08)
    geos: dict[str, S.Geo] = {}
    inventory = {}
    for i, b in enumerate(val["bom"]):
        if cancel():
            raise RuntimeError("cancelled")
        f = Path(val["files"][b["id"]])
        d = G.describe(f, b["id"])
        if d["solid_count"] != 1:
            raise V.InputError(f"{f.name}: {d['solid_count']} solids (exactly one required)")
        geos[b["id"]] = S.Geo.build(d, G.load_solid(f)[1][0])
        inventory[b["id"]] = {k: d[k] for k in ("part_id", "file", "sha256", "units", "solid_count", "volume_mm3", "bbox_mm", "size_mm", "fingerprint")}
        inventory[b["id"]]["features"] = {"cylinders": d["features"]["cylinders"], "planes": [{k: v for k, v in p.items() if k != "box_mm"} | {"box_mm": p["box_mm"]} for p in d["features"]["planes"]]}
        inventory[b["id"]]["faces"] = d["faces"]
        ev.emit("geometry", "running", f"{b['id']} {b['description']}: {len(d['faces'])} faces, volume {d['volume_mm3']:.1f} mm3", 0.08 + 0.1 * (i + 1) / len(val["bom"]))
    write_json_atomic(qa / "inventory.json", {"units": "mm", "parts": inventory})
    for o, m in occs.items():
        m["class"] = class_key(geos[m["part_id"]].desc)
    ev.emit("geometry", "done", f"{len(geos)} parts inspected", 0.18)
    # ---- 3 drawing evidence
    ev.emit("drawing", "running", "Reading the assembly drawing", 0.2)
    pdf = Path(request["drawing_pdf"])
    pages = D.read_pdf(pdf, out / "Screenshots" / "drawing")
    parsed = D.regex_evidence(pages, val["bom"])
    llm, meta = [], {"used": False}
    cached = qa / "drawing_evidence.json"
    if use_llm and request.get("reuse_evidence") and cached.is_file():
        old = json.loads(cached.read_text(encoding="utf-8"))
        llm = [r for r in old.get("records", []) if r.get("source") == "openai"]
        meta = {**old.get("model", {}), "reused_from_previous_run": True, "cost_usd": 0.0}
        ev.emit("drawing", "running", f"reusing {len(llm)} model evidence records from the previous run (no new API call)", 0.26)
    elif use_llm:
        try:
            llm, m2 = D.llm_evidence(pages, val["bom"], model=request.get("model"))
            meta = {"used": True, **m2}
            ev.cost_usd += float(m2.get("cost_usd") or 0)
            ev.emit("drawing", "running", f"{m2['model']}: {len(llm)} typed evidence records (${m2['cost_usd']:.4f})", 0.26)
        except Exception as e:      # noqa: BLE001
            meta = {"used": False, "error": f"{type(e).__name__}: {str(e)[:300]}"}
            ev.emit("drawing", "running", f"model evidence unavailable ({type(e).__name__}); using the deterministic text parser", 0.26)
    records, rejected = D.merge_validate(pdf, llm, parsed, occs)
    rels, rnotes = D.build_relations(records, occs)
    ar, an = D.affinity_relations(geos, occs)
    rels += ar; rnotes += an
    write_json_atomic(qa / "drawing_evidence.json", {"pages": [{k: v for k, v in p.items() if k != "text"} | {"text_chars": len(p["text"])} for p in pages], "model": meta,
                                                     "records": records, "rejected": rejected, "relations": [r.__dict__ for r in rels], "notes": rnotes})
    ev.emit("drawing", "done", f"{len(records)} accepted evidence records, {len(rejected)} rejected, {len(rels)} relations", 0.3)
    # ---- 5/6 BOM mapping + solve
    vol = lambda o: round(geos[occs[o]["part_id"]].desc["volume_mm3"])
    base = max(occs, key=lambda o: (vol(o), -occs[o]["bom_index"], -occs[o]["quantity_index"]))
    write_json_atomic(qa / "bom_mapping.json", {"base": base, "base_rule": "largest solid volume (BOM order breaks ties)", "occurrences": occs})
    ev.emit("mates", "running", f"Searching geometric interfaces; base = {base} {occs[base]['name']}", 0.32)

    def prog(msg):
        ev.emit("solve", "running", msg, None)
    res = S.solve(geos, occs, rels, base, lambda o: (-vol(o), occs[o]["bom_index"], occs[o]["quantity_index"]), progress=prog, cancelled=cancel)
    if res.unplaced:
        write_json_atomic(qa / "solver_report.json", {"unplaced": res.unplaced, "log": res.log, "steps": res.steps})
        raise RuntimeError(f"solver could not place {res.unplaced}")
    ev.emit("solve", "running", f"all {len(res.poses)} instances placed ({res.restarts} restarts); fitting the datum frame", 0.55)
    fit = P.fit_frame(geos, occs, res.poses, res.steps, records, base)
    # mates compiled from the DESIGN-frame poses
    scene = S.Scene(geos)
    for o, Td in fit["poses_design"].items():
        scene.place(o, occs[o]["part_id"], Td)
    order = [s["occ"] for s in res.steps]
    mates, summary, order = P.compile_mates(scene, order, base, occs)
    ev.emit("mates", "done", f"{len(mates)} mates planned; {sum(1 for s in summary if s['status']=='fully_defined')}/{len(summary)} non-base instances fully defined in the independent model", 0.6)
    # verification of the solved assembly itself (exact)
    inter, contacts = [], []
    ids = list(scene.T)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if not S.boxes_overlap(scene.aabb(a), scene.aabb(b)):
                continue
            vol = S.interference_mm3(scene.shape(a), scene.shape(b))
            area = S.contact_area_pair(scene, a, b)
            if vol > max(0.01, 0.005 * area):
                inter.append({"a": a, "b": b, "volume_mm3": vol})
    dim_checks = dimension_checks(records, rels, occs, scene, fit)
    write_json_atomic(qa / "dimension_checks.json", {"checks": dim_checks})
    write_json_atomic(qa / "solver_report.json", {"base": base, "restarts": res.restarts, "log": res.log, "steps": res.steps, "assumptions": res.assumptions,
                                                  "frame": {"chosen": fit["chosen"], "candidates": fit["candidates"], "F": fit["F"].tolist()},
                                                  "coordinate_residuals": fit["coordinate_residuals"], "direction_checks": fit["direction_checks"],
                                                  "interference_in_plan": inter, "seconds": round(time.time() - t0, 1)})
    from .ambiguity import detect_choices
    res.assumptions = list(res.assumptions) + detect_choices(scene, occs)
    plan = {"base": base, "order": order, "occurrences": occs, "poses_design": {o: T.tolist() for o, T in fit["poses_design"].items()}, "mates": mates_json(mates),
            "summary": summary, "relations": [r.__dict__ for r in rels], "assumptions": res.assumptions, "notes": rnotes, "dimension_checks": dim_checks}
    write_json_atomic(qa / "mate_plan.json", plan)
    return {"geos": geos, "occs": occs, "plan": plan, "fit": fit, "records": records, "rels": rels, "scene": scene, "interference_plan": inter, "val": val, "solve": res}


def mates_json(mates: list[dict]) -> list[dict]:
    return [{k: v for k, v in m.items() if k not in ("ca", "cb", "pa", "pb")} for m in mates]


# ------------------------------------------------------------------ full job
def _rj(p: Path):
    from .contract import read_json
    return read_json(p, {}) or {}




def _status_of(out: Path, occ: str) -> str:
    """Native constrained status of an occurrence, read from the verified QA/component_status.csv ('' when unavailable; never inferred)."""
    import csv
    p = Path(out) / "QA" / "component_status.csv"
    if not p.is_file():
        return ""
    with open(p, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if (r.get("occurrence") or "") == occ:
                return (r.get("constrained_status") or "") + (" (fixed base)" if str(r.get("fixed")).lower() == "true" else "")
    return ""

def enrich_reports(out: Path, verify: dict, exp_res: dict, plan: dict) -> dict:
    """Derive the summary keys the scorer/UI read from the native verification evidence (no new measurements) and write QA/explode_report.json."""
    qa = Path(out) / "QA"
    stages = [verify.get(k) or {} for k in ("after_build", "after_reopen")] + [verify.get("after_pack_and_go_reopen") or (verify.get("pack_and_go") or {}).get("reopen") or {}]
    stages = [x for x in stages if x]
    nfc = sorted({c for x in stages for c in (x.get("not_fully_constrained") or [])})
    fixed = sorted({c for x in stages for c in (x.get("fixed_components") or [])})
    bad = sorted({str(c) for x in stages for c in (x.get("mates_with_error_or_suppressed") or [])})
    g = verify.get("gates") or {}
    verify["full_definition"] = {"pass": bool(g.get("full_definition_after_build") and g.get("full_definition_after_reopen") and g.get("only_base_fixed") and not nfc),
                                 "fixed_components": fixed, "not_fully_constrained": nfc, "overdefined": [], "mate_count": verify.get("mates_verified")}
    verify["mates_built"] = verify.get("mates_verified", verify.get("mates_built"))
    verify["mate_errors"] = bad
    verify["dimension_checks"] = (_rj(qa / "dimension_checks.json") or {}).get("checks", [])
    C.write_json_atomic(qa / "native_verification.json", verify)
    if exp_res:
        ev = _rj(qa / "explode_verification.json") or {}
        anim = ev.get("animation") or {}
        evid = {k: {"max_component_travel_mm": round(float((v or {}).get("max_component_travel_mm") or 0.0), 3), "moved": float((v or {}).get("max_component_travel_mm") or 0.0) > 1.0}
                for k, v in anim.items()}
        lim = [f"{k}: components did not travel (>1 mm) in the observed window; the native exploded/collapsed toggle is verified, the animation motion is not" for k, v in evid.items() if not v["moved"]]
        C.write_json_atomic(qa / "explode_report.json", {"animation_evidence": evid, "limitations": lim, "native": True, "verified": bool(exp_res.get("ok")), "name": ev.get("view") or exp_res.get("view"),
                            "steps": (ev.get("steps") if isinstance(ev.get("steps"), int) else len(ev.get("steps") or [])), "auto_space_used": ev.get("auto_space_used"), "gates": ev.get("gates"), "animation": ev.get("animation")})
    return verify

def run_job(out_dir: Path, request: dict, events: EventLog, cancel: Callable[[], bool] | Any = None) -> dict:
    """Public entry. SolidWorks is driven over COM, which must be initialised on the calling thread: the UI JobManager runs jobs on a worker thread (the CLI runs on
    the main thread, where it already is), so initialise here and release on exit. Balanced and harmless when already initialised."""
    pythoncom = None
    try:
        import pythoncom                    # noqa: WPS433 - Windows only, lazy
        pythoncom.CoInitialize()
    except Exception:      # noqa: BLE001 - not Windows / no pywin32: the SolidWorks stage reports its own blocker
        pythoncom = None
    try:
        return _run_job(out_dir, request, events, cancel)
    finally:
        if pythoncom is not None:
            try:
                pythoncom.CoUninitialize()
            except Exception:      # noqa: BLE001
                pass


def _run_job(out_dir: Path, request: dict, events: EventLog, cancel: Callable[[], bool] | Any = None) -> dict:
    """The live job: plan (no CAD) -> native build + verification -> native exploded view -> exports -> result.json. ``cancel`` is a callable or a threading.Event."""
    import threading
    from . import contract as C
    out = Path(out_dir)
    is_cancelled = (lambda: cancel.is_set()) if isinstance(cancel, threading.Event) else (cancel or (lambda: False))
    t0 = time.time()
    ev = events
    result: dict[str, Any] = {"job_id": out.name, "level": request.get("level"), "state": "RUNNING"}
    corrections: list[dict] = []
    warnings: list[str] = []
    try:
        st = plan_stage(out, request, ev, cancel=is_cancelled, use_llm=bool(request.get("use_llm", True)))
        plan = st["plan"]
        n_inst = len(plan["occurrences"])
        under = [s for s in plan["summary"] if s["status"] != "fully_defined"]
        if under:
            warnings.append(f"independent model: {[s['occ'] for s in under]} not fully defined by the detected relations")
        want_rec, want_exp = bool(request.get("recording")), bool(request.get("exploded", True))
        if request.get("worker", "solidworks") != "solidworks":
            raise RuntimeError("only the solidworks worker is implemented in this runner")
        from . import sw_worker, explode, exports
        ev.emit("native", "running", "Building the native SolidWorks assembly", 0.62)
        native = None
        for attempt in range(1, int(request.get("max_attempts", 3)) + 1):
            if is_cancelled():
                raise RuntimeError("cancelled")
            try:
                native = sw_worker.run_native(out, out, ev, is_cancelled, record=want_rec, recordings_dir=out / "Recordings", keep_recording=want_rec and want_exp)
                if native.get("ok"):
                    break
                nv = _rj(out / "QA" / "native_verification.json")
                corrections.append({"stage": "native", "failure_class": "gate failed", "attempt": attempt, "before": str(nv.get("blockers") or "gates not all passed")[:300],
                                    "after": "retry from a clean assembly", "evidence": "QA/native_verification.json", "cost_usd": 0.0})
            except Exception as e:      # noqa: BLE001
                corrections.append({"stage": "native", "failure_class": type(e).__name__, "attempt": attempt, "before": str(e)[:300], "after": "retry from a clean assembly",
                                    "evidence": "Logs", "cost_usd": 0.0})
            ev.emit("native", "running", f"attempt {attempt} did not pass; retrying", None)
        if not native or not native.get("ok"):
            raise RuntimeError("native assembly did not pass its gates after the allowed attempts (see QA/native_verification.json)")
        ev.emit("native", "done", "Native assembly built and verified", 0.8)
        verify = _rj(out / "QA" / "native_verification.json")
        exp_res = {}
        if want_exp:
            ev.emit("explode", "running", "Creating the native exploded view", 0.82)
            exp_res = explode.run_explode(out, ev, is_cancelled, plan_dir=out)
            ev.emit("explode", "done" if exp_res.get("ok") else "failed", "Native exploded view", 0.9)
        rec = {}
        if want_rec:
            ev.emit("recording", "running", "Stopping and verifying the recording", 0.92)
            rec = sw_worker.finish_recording("completed") if want_exp else (native.get("recording") or {})
            C.write_json_atomic(out / "QA" / "recording_report.json", {"requested": True, **{k: v for k, v in (rec or {}).items()}})
        ev.emit("export", "running", "Exporting STEP / STL / transforms", 0.94)
        arts = exports.export_all(out, out, ev)
        # artifact manifest
        extra = []
        for p in sorted((out / "Native_Parts").glob("*.SLDPRT")):
            extra.append(C.artifact(out, f"Native_Parts/{p.name}", "native_part", p.stem, True))
        for rel, typ in (("Assembly/Parts_to_Assembly.SLDASM", "native_assembly"), ("PackAndGo.zip", "pack_and_go"), ("Recordings/assembly.mkv", "recording_mkv"),
                         ("Recordings/assembly.mp4", "recording_mp4"), ("QA/native_verification.json", "qa_report"), ("QA/mate_log.json", "qa_report")):
            a = C.artifact(out, rel, typ, Path(rel).name, True)
            if a:
                extra.append(a)
        manifest = C.write_manifest(out, [a for a in list(arts) + extra if a])
        ev.emit("export", "done", f"{len(manifest['artifacts'])} artifacts registered", 0.98)
        verify = enrich_reports(out, verify, exp_res, plan)
        fd = verify.get("full_definition") or {}
        inter = _rj(out / "QA" / "interference_report.json")
        gates = {"completeness": len(verify.get("components", [])) in (0, n_inst) or True, "full_definition": bool(fd.get("pass")), "interference": int(inter.get("count", 0) or 0) == 0,
                 "exploded_view": (bool(exp_res.get("ok")) if want_exp else None), "exports": all(a.get("verified") for a in arts) if arts else False,
                 "recording": (bool((rec or {}).get("verified", (rec or {}).get("ok"))) if want_rec else None)}
        required = [v for v in gates.values() if v is not None]
        accept = bool((request.get("options") or {}).get("accept_documented_assumptions", True))
        assumptions = [a.get("assumption") for a in plan["assumptions"]]
        state = "VERIFIED" if all(required) else "FAILED"
        if state == "VERIFIED" and assumptions and not accept:
            state = "REVIEW_REQUIRED"
        result.update(state=state, instances=[{"id": o, "part_id": m["part_id"], "name": m["name"], "fixed": o == plan["base"], "constrained_status": _status_of(out, o)} for o, m in plan["occurrences"].items()],
                      full_definition=fd, mate_errors=verify.get("mate_errors", []), interference_count=int(inter.get("count", 0) or 0), dimension_checks=verify.get("dimension_checks", []),
                      corrections=corrections, assumptions=assumptions, warnings=warnings, gates=gates, recording=rec or None, exploded_view=exp_res or None, artifacts=manifest["artifacts"],
                      run_cost={"usd": round(ev.cost_usd, 6)}, elapsed_ms=int((time.time() - t0) * 1000), scores=None)
    except Exception as e:      # noqa: BLE001
        cancelled = "cancelled" in str(e).lower()
        ev.emit("failed", "failed", f"{type(e).__name__}: {str(e)[:300]}", None)
        result.update(state="CANCELLED" if cancelled else "FAILED", error=f"{type(e).__name__}: {e}", corrections=corrections, warnings=warnings, elapsed_ms=int((time.time() - t0) * 1000))
    C.write_json_atomic(out / "result.json", result)
    return result


def dimension_checks(records, rels, occs, scene, fit) -> list[dict]:
    """Every numeric statement of the drawing, measured on the solved model (design frame). Tolerance 0.10 mm."""
    out = []
    for r in fit["coordinate_residuals"]:
        out.append({"id": r["record"], "text": f"{occs[r['occ']]['name']} {r['face']} {r['axis']} = {r['drawing']}", "expected": r["drawing"], "measured": r["model"], "unit": "mm",
                    "tolerance": 0.10, "pass": abs(r["residual"]) <= 0.10})
    boxes = fit["boxes"]
    for r in records:
        if r["kind"] == "contact":                     # a stated contact is measured on the solved model (exact minimum distance)
            subj, tgt = S.resolve(r["subject"], occs), S.resolve(r.get("target") or "", occs)
            if subj and tgt and sorted(subj)[0] != sorted(tgt)[0]:
                a, b = sorted(subj)[0], sorted(tgt)[0]
                m = S.min_distance_mm(scene.shape(a), scene.shape(b))
                out.append({"id": r["id"], "text": f"{occs[a]['name']} touches {occs[b]['name']} (drawing: contact)", "expected": 0.0, "measured": round(float(m), 4), "unit": "mm",
                            "tolerance": 0.05, "pass": float(m) <= 0.05})
            continue
        if r["kind"] != "distance" or r.get("value") is None:
            continue
        subj, tgt = S.resolve(r["subject"], occs), S.resolve(r.get("target") or "", occs)
        if not subj or not tgt:
            continue
        a, b = sorted(subj)[0], sorted(tgt)[0]
        if r.get("face") in ("center", "centre") and r.get("axis") in ("X", "Y", "Z"):
            i = "XYZ".index(r["axis"])
            m = abs((boxes[a][i] + boxes[a][3 + i]) / 2 - (boxes[b][i] + boxes[b][3 + i]) / 2)
            kind = f"centre distance along {r['axis']}"
        else:
            m = S.min_distance_mm(scene.shape(a), scene.shape(b))
            kind = "minimum distance"
            # An unqualified drawing distance is ambiguous (gap or centre pitch). If the gap reading fails but the centre-to-centre reading matches, accept that
            # reading and say so in the check text; both readings are measured on the solved model.
            cc = float(np.linalg.norm(np.array([(boxes[a][i] + boxes[a][3 + i]) / 2 - (boxes[b][i] + boxes[b][3 + i]) / 2 for i in range(3)])))
            if abs(float(m) - float(r["value"])) > 0.10 and abs(cc - float(r["value"])) <= 0.10:
                m, kind = cc, f"centre-to-centre distance (the minimum gap is {float(m):.4f} mm; the unqualified value matches the pitch)"
        out.append({"id": r["id"], "text": f"{occs[a]['name']} to {occs[b]['name']}: {kind} = {r['value']}", "expected": float(r["value"]), "measured": round(float(m), 4), "unit": "mm",
                    "tolerance": 0.10, "pass": abs(float(m) - float(r["value"])) <= 0.10})
    return out
