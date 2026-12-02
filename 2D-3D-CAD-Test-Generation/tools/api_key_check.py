"""C01: prove the configured API key works with ONE minimal, budget-guarded request and record it in the usage ledger.

    PYTHONUTF8=1 python tools/api_key_check.py --out ../outputs/solidflow_upgrade/<run_id>/logs

The key is read by the existing configuration path (``.env`` via python-dotenv, ``OPENAI_API_KEY``) and is NEVER printed, logged or
written: the report holds only the provider, model, token usage, cost and a redacted error class. The call goes through the same
adapter as extraction (forced tool call, ``record_completion``, ``budget.preflight`` / ``budget.charge``), so the row appears in
``<out>/usage/usage_ledger.jsonl`` priced from ``config/pricing.json``. A failed call (401, 429, ...) is reported as BLOCKED.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TOOL = {"name": "ping", "description": "Reply by calling this tool once.",
        "input_schema": {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}}


def _redact(text: str) -> str:
    """No key material can survive: anything that looks like a token is masked, then the text is cut."""
    t = re.sub(r"(sk-[A-Za-z0-9_\-]{6,}|[A-Za-z0-9_\-]{32,})", "[redacted]", str(text))
    return t[:300]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    from pipeline import budget, extractor              # importing the extractor runs load_dotenv()
    from pipeline.planner import pinned
    from pipeline.token_tracker import LEDGER_NAME, TokenTracker, record_completion, scope

    provider = extractor._provider()
    model, _settings = pinned(provider) if provider == "openai" else (extractor.DEFAULT_MODELS[provider], {})
    out = a.out
    out.mkdir(parents=True, exist_ok=True)
    report = {"case": "C01", "provider": provider, "model": model, "status": "BLOCKED", "key_present": None, "usage": None,
              "cost_usd": None, "price_config": "config/pricing.json", "ledger": str(Path("usage") / LEDGER_NAME), "error": None}
    import os
    report["key_present"] = bool(os.getenv("OPENAI_API_KEY") or os.getenv("OPEN_API_KEY")) if provider == "openai" else bool(os.getenv("ANTHROPIC_API_KEY"))
    tracker = TokenTracker(out / "usage" / LEDGER_NAME)
    messages = [{"role": "user", "content": "Call the ping tool with ok=true."}]
    system = "You are a connectivity check. Call the ping tool exactly once."
    t0 = time.time()
    try:
        client = extractor._build_client(max_retries=0)
        budget.preflight(provider, model, budget.estimate_input_tokens(system, messages), 64)
        with tracker.activate(), scope(part="api_key_check"):
            resp = client.messages.create(model=model, max_tokens=64, system=system, messages=messages, tools=[TOOL],
                                          tool_choice={"type": "tool", "name": "ping"})
            rec = record_completion(resp, model=model, provider=provider, role="other", latency_ms=(time.time() - t0) * 1000)
        cost = budget.charge(resp, provider, model, role="other", part="api_key_check")
        report.update(status="PASS", usage={"input_tokens": rec.input_tokens, "output_tokens": rec.output_tokens,
                                            "cache_read_tokens": rec.cache_read_tokens, "calls": 1},
                      cost_usd=rec.cost_usd, budget_charge_usd=round(cost, 6), priced=rec.priced, latency_s=round(time.time() - t0, 2))
    except budget.BudgetExceeded as e:
        report.update(error=f"BudgetExceeded: {_redact(e)}")
    except Exception as e:      # noqa: BLE001 - the report names the class and a redacted message, never a key
        report.update(error=f"{type(e).__name__}: {_redact(e)}")
    (out / "api_key_check.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
