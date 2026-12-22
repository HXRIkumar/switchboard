"""What the agent itself costs, apart from the simulated customer and the benchmark's graders.

    uv run python -m switchboard_bench.costs test-guarded

A real deployment has real customers and no grader, so "cheaper" has to be about the rest. The ledger
knows what each run spent and on which model; what the customer used is in the conversations.
"""

from __future__ import annotations

import json
import sys

from switchboard_bench.meter import PRICES
from switchboard_bench.report import load
from switchboard_bench.run import WORK

GRADERS = ("gpt-5.4-mini", "gpt-5.5")


def customer_usd(rows: list[dict], model: str = "gpt-6-luna") -> float:
    fresh_rate, cached_rate, output_rate = PRICES[model]
    total = 0.0
    for s in rows:
        for m in s["messages"]:
            if m["role"] != "user" or not (u := m.get("usage")):
                continue
            details = (((m.get("raw_data") or {}).get("usage") or {}).get("prompt_tokens_details")) or {}
            cached = details.get("cached_tokens") or 0
            total += (u["prompt_tokens"] - cached) * fresh_rate + cached * cached_rate + u["completion_tokens"] * output_rate
    return total / 1e6


def split(name: str) -> dict[str, float]:
    """USD per conversation, by who spent it."""
    rows = load(name)
    ledger = [r for r in map(json.loads, (WORK / "spend.jsonl").read_text().splitlines()) if r["run"] == name]
    graders = sum(r["usd"] for r in ledger if r["model"] in GRADERS)
    customer = customer_usd(rows)
    total = sum(r["usd"] for r in ledger)
    parts = {"agent": total - graders - customer, "customer": customer, "graders": graders, "total": total}
    return {k: round(v / len(rows), 6) for k, v in parts.items()}


if __name__ == "__main__":
    for name in sys.argv[1:]:
        print(name, split(name))
