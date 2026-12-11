"""Independent verification of an assembly run: the SolidWorks result against the independent analysis (solver, BOM, reference interference).

Every check names what was EXPECTED (from the IR and the independent analysis), what was OBSERVED (from the reopened native assembly), the tolerance, and the status
(pass | fail | unknown | not_applicable) with a severity (critical | major | minor | info). ``unknown`` is never a pass: a critical unknown makes the score provisional.
A mock run (no CAD) observes nothing native, so its native checks are ``unknown`` and the run can never earn a definitive result.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict, field
from typing import Optional

from pipeline.assembly import bom as B
from pipeline.assembly import interference as I
from pipeline.assembly import solver as S
from pipeline.assembly.base import WorkerResult
from pipeline.assembly.schema import AssemblyIR

RUBRIC_VERSION = "assembly-rubric/1"
POS_TOL_MM = 0.05
ROT_TOL_RAD = 1e-3
MATE_TOL_MM = 1e-3
NATIVE_STATUS_CLASS = {"fully_constrained": "fixed_or_full", "under_constrained": "free", "over_constrained": "over", "unknown": "unknown",
                       "no_solution": "bad", "invalid_solution": "bad", "autosolve_off": "unknown"}
SOLVER_STATUS_CLASS = {"fixed": "fixed_or_full", "fully_constrained": "fixed_or_full", "under_constrained": "free", "intended_motion": "free", "over_constrained": "over"}


@dataclass
class Check:
    id: str
    entity: str
    expected: object
    observed: object
    units: str = ""
    tol: Optional[float] = None
    status: str = "unknown"
    severity: str = "major"
    evidence: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _chk(cid, entity, expected, observed, status, severity="major", units="", tol=None, evidence="") -> Check:
    return Check(cid, entity, expected, observed, units, tol, status, severity, evidence)


def build_checks(ir: AssemblyIR, sol: S.SolveResult, ref_interference: Optional[list], res: WorkerResult, withheld: list[str]) -> list[Check]:
    checks: list[Check] = []
    native = res.kind == "solidworks"
    # ---- independent analysis facts (always evaluated)
    checks.append(_chk("solver.converged", ir.assembly_id, True, bool(sol.converged), "pass" if sol.converged else "fail", "critical",
                       evidence="the independent solver satisfies every applicable mate" if sol.converged else "; ".join(sol.notes) or "not converged"))
    for mid in sol.conflicts:
        checks.append(_chk(f"mate.{mid}.conflict", mid, "flagged", "flagged", "pass", "info", evidence=sol.mates[mid].note))
    for mid in sol.redundant:
        checks.append(_chk(f"mate.{mid}.redundant", mid, "flagged", "flagged", "pass", "info", evidence=sol.mates[mid].note))

    # ---- native checks
    unk = lambda cid, ent, exp, sev="critical", ev="": _chk(cid, ent, exp, None, "unknown", sev, evidence=ev or "no native assembly was built (mock worker)")   # noqa: E731
    if not native:
        for c in ir.components:
            checks.append(unk(f"component.{c.id}.resolved", c.id, "file present"))
        for i in ir.instances:
            checks.append(unk(f"placement.{i.id}", i.id, "native pose equals the solved pose"))
        for m in ir.mates:
            if m.type != "fixed":
                checks.append(unk(f"mate.{m.id}.native", m.id, "added and holding"))
        checks.append(unk("bom.quantities", ir.assembly_id, "native BOM equals the IR BOM"))
        checks.append(unk("native.reopened", ir.assembly_id, "the saved assembly reopens"))
        if ref_interference is not None:
            bad = [f"{r.a}/{r.b}" for r in I.unintended(ref_interference)]
            checks.append(_chk("interference.reference", ir.assembly_id, "none unintended", ", ".join(bad) or "none", "pass" if not bad else "fail", "major",
                               evidence="reference solids (CadQuery) at the solved poses"))
        return checks

    nat = res.native or {}
    used = {i.component for i in ir.instances}
    for cid in sorted(used):
        info = res.components.get(cid)
        ok = bool(info and info.get("path"))
        checks.append(_chk(f"component.{cid}.resolved", cid, "file present", "present" if ok else "missing", "pass" if ok else "fail", "critical",
                           evidence=(info or {}).get("note", "")))
    # reopened
    top = len(ir.instances)
    checks.append(_chk("native.reopened", ir.assembly_id, True, bool(nat.get("reopened")), "pass" if nat.get("reopened") else "fail", "critical"))
    checks.append(_chk("native.components", ir.assembly_id, top, nat.get("components"), "pass" if nat.get("components") == top else "fail", "critical",
                       evidence="top-level components in the reopened SLDASM"))
    added = sum(1 for m in res.mates if m.get("status") == "added")
    expected_mates = sum(1 for m in ir.mates if m.type != "fixed" and m.id not in withheld and m.b is not None)
    checks.append(_chk("native.mates", ir.assembly_id, expected_mates, nat.get("mates"), "pass" if nat.get("mates") == expected_mates else "fail", "major",
                       evidence="mate features in the reopened SLDASM"))
    # BOM
    exp_bom = {r["component"]: r["quantity"] for r in B.bom(ir) if r["kind"] != "subassembly"} if ir.bom_policy.subassemblies != "rolled_up" else B.quantities(B.bom(ir))
    exp_top = {}
    for i in ir.instances:
        exp_top[i.component] = exp_top.get(i.component, 0) + 1
    got = {r["component"]: r["quantity"] for r in res.bom_native}
    for cid, q in sorted(exp_top.items()):
        checks.append(_chk(f"bom.{cid}", cid, q, got.get(cid), "pass" if got.get(cid) == q else "fail", "critical", units="pcs", evidence="top-level quantity in the reopened assembly"))
    # placement, mates, constraint status
    for i in ir.instances:
        rec = res.instances.get(i.id) or {}
        d, r = rec.get("delta_mm"), rec.get("delta_rad")
        ok = d is not None and d <= POS_TOL_MM and (r or 0.0) <= ROT_TOL_RAD
        checks.append(_chk(f"placement.{i.id}", i.id, "0 mm / 0 rad", None if d is None else f"{d:.4g} mm / {r:.3g} rad", "pass" if ok else "fail", "critical", "mm", POS_TOL_MM,
                           evidence="native pose minus the independent solver's pose"))
        sc = NATIVE_STATUS_CLASS.get(rec.get("native_status", "unknown"), "unknown")
        ec = SOLVER_STATUS_CLASS.get(sol.instances[i.id].status, "unknown")
        # a mate withheld because it conflicts is by design not in the native model: compare only when nothing was withheld for this instance
        if sc == ec:
            st = "pass"
        else:
            st = "fail"
        checks.append(_chk(f"constraint.{i.id}", i.id, f"{sol.instances[i.id].status} ({ec})", f"{rec.get('native_status')} ({sc})", st, "major",
                           evidence="independent degrees-of-freedom analysis vs IComponent2.GetConstrainedStatus"))
    for m in ir.mates:
        if m.type == "fixed" or m.b is None:
            continue
        rec = next((x for x in res.mates if x["id"] == m.id), None)
        if m.id in withheld:
            checks.append(_chk(f"mate.{m.id}.native", m.id, "withheld", "withheld", "pass", "info", evidence="not added natively: the independent solver proved it conflicts with earlier mates"))
            continue
        if rec is None:
            checks.append(_chk(f"mate.{m.id}.native", m.id, "added and holding", None, "unknown", "critical", evidence="the worker recorded nothing for this mate"))
            continue
        ok = rec.get("status") == "added" and (rec.get("residual_mm") is not None and rec["residual_mm"] <= MATE_TOL_MM)
        checks.append(_chk(f"mate.{m.id}.native", m.id, "added, residual 0", f"{rec.get('status')}, residual {rec.get('residual_mm')}", "pass" if ok else "fail", "critical", "mm", MATE_TOL_MM,
                           evidence=rec.get("note") or ("distance sign flipped" if rec.get("flipped") else "")))
    # interference
    nat_int = res.interference
    if ref_interference is None:
        checks.append(_chk("interference", ir.assembly_id, "none unintended", None, "unknown", "major", evidence="no reference solids to compare with"))
    elif not nat_int or nat_int.get("count") is None:
        checks.append(_chk("interference", ir.assembly_id, "none unintended", None, "unknown", "major", evidence=(nat_int or {}).get("error", "native interference check unavailable")))
    else:
        name_to_inst = {v["native_name"]: k for k, v in res.instances.items()}
        allow = {frozenset((a.a, a.b)): a for a in ir.contact_policy}
        nat_bad = []
        for p in nat_int["pairs"]:
            ids = [name_to_inst.get(n, n) for n in p["components"]]
            pol = allow.get(frozenset(ids))
            vol = p["volume_mm3"]
            if pol is not None and pol.kind == "press_fit" and vol <= pol.max_overlap_mm3 + 1e-6:
                continue
            nat_bad.append("/".join(sorted(ids)))
        ref_bad = sorted("/".join(sorted((r.a, r.b))) for r in I.unintended(ref_interference))
        nat_bad = sorted(nat_bad)
        checks.append(_chk("interference", ir.assembly_id, ref_bad or "none", nat_bad or "none", "pass" if ref_bad == nat_bad else "fail", "major",
                           evidence="unintended overlaps: reference solids vs SolidWorks' interference manager (documented contact / press fit allowances applied to both)"))
    if getattr(res, "drawing", None):
        from pipeline.assembly.drawing_export import drawing_checks
        checks += drawing_checks(ir, res)
    return checks


def evaluate(checks: list[Check], force_provisional: bool = False) -> dict:
    sev_w = {"critical": 5, "major": 3, "minor": 1, "info": 0}
    app = [c for c in checks if c.status != "not_applicable" and c.severity != "info"]
    passed = [c for c in app if c.status == "pass"]
    failed = [c for c in app if c.status == "fail"]
    unknown = [c for c in app if c.status == "unknown"]
    crit_failed = [c for c in failed if c.severity == "critical"]
    crit_unknown = [c for c in unknown if c.severity == "critical"]
    wt = sum(sev_w[c.severity] for c in app)
    wp = sum(sev_w[c.severity] for c in passed)
    score = round(100.0 * wp / wt, 1) if wt else None
    provisional = bool(crit_unknown or force_provisional)
    return {"rubric_version": RUBRIC_VERSION, "score": None if (provisional and not wt) else (None if crit_unknown or force_provisional else score), "evaluated_score": score,
            "provisional": provisional, "coverage": {"evaluated": len(app) - len(unknown), "total": len(app)},
            "critical_failed": [c.id for c in crit_failed], "failed": [c.id for c in failed], "unknown": [c.id for c in unknown]}


def final_state(summary: dict, checks: list[Check]) -> tuple[str, list[str]]:
    reasons: list[str] = []
    if summary["critical_failed"]:
        reasons.append("critical check(s) failed: " + ", ".join(summary["critical_failed"][:6]))
        return "failed", reasons
    if summary["failed"]:
        reasons.append("check(s) failed: " + ", ".join(summary["failed"][:6]))
    if summary["unknown"]:
        reasons.append("unverified: " + ", ".join(summary["unknown"][:6]))
    return ("completed_with_warnings" if reasons else "completed"), reasons
