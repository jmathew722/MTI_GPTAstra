"""Summarise a v9 acceptance run: outputs/solidflow_upgrade/<run_id>/drawings/<case>/summary.json -> reports/summary.{json,md}.

    python tools/v9_report.py final [baseline]      # a second id adds a before/after comparison
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "outputs" / "solidflow_upgrade"


def load(run_id: str) -> dict:
    out = {}
    for f in sorted((ROOT / run_id / "drawings").glob("*/summary.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        for p in d["parts"]:
            rep = p.get("replication") or {}
            m = rep.get("metrics") or {}
            nv = m.get("notes_verbatim") or {}
            out[f.parent.name] = {
                "part": p["part"], "job_state": p["state"], "status": rep.get("status"), "reason": rep.get("reason"), "error": p.get("error"),
                "view_center_dev_mm_max": (m.get("view_center_dev_mm") or {}).get("max"), "anchor_dev_mm_max": (m.get("annotation_anchor_dev_mm") or {}).get("max"),
                "notes_verbatim": f"{nv.get('matched')}/{nv.get('total')}", "unintended_clipping": m.get("unintended_clipping"), "source_clipped_items": m.get("source_clipped_items"),
                "placeholder_notes": m.get("placeholder_notes"), "critical_mismatches": m.get("critical_mismatches"),
                "issue_kinds": dict(Counter(i["kind"] for i in rep.get("issues", []))), "sheets": len(rep.get("sheets") or []) or None,
                "inputs_unchanged": d.get("inputs_unchanged"), "wall_s": d.get("wall_s"), "api_usd": round(d.get("budget_after", 0) - d.get("budget_before", 0), 4)}
    return out


def main(argv: list[str]) -> int:
    run = argv[0]
    cur = load(run)
    base = load(argv[1]) if len(argv) > 1 else {}
    rep = ROOT / run / "reports"
    rep.mkdir(parents=True, exist_ok=True)
    (rep / "summary.json").write_text(json.dumps({"run": run, "cases": cur, "baseline": base}, indent=2), encoding="utf-8")
    lines = [f"# 3D -> 2D fidelity run `{run}`", "", "| case | part | status | views dev max mm | notes verbatim | clipping (own / source) | critical | placeholders | inputs unchanged | API $ |", "|---|---|---|---|---|---|---|---|---|---|"]
    for k, v in cur.items():
        lines.append(f"| {k} | {v['part']} | {v['status'] or v['job_state']} | {v['view_center_dev_mm_max']} | {v['notes_verbatim']} | {v['unintended_clipping']} / {v['source_clipped_items']} | "
                     f"{v['critical_mismatches']} | {v['placeholder_notes']} | {v['inputs_unchanged']} | {v['api_usd']} |")
    if base:
        lines += ["", f"## Before (`{argv[1]}`)", "", "| case | status | views dev max mm | notes verbatim | clipping | critical |", "|---|---|---|---|---|---|"]
        for k, v in base.items():
            lines.append(f"| {k} | {v['status'] or v['job_state']} | {v['view_center_dev_mm_max']} | {v['notes_verbatim']} | {v['unintended_clipping']} | {v['critical_mismatches']} |")
    lines += ["", "## Reasons", ""] + [f"* **{k}**: {v['reason'] or v['error']}" for k, v in cur.items()]
    (rep / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
