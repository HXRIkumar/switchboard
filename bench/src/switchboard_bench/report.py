"""Compare finished runs: pass^k with intervals, cost, and what the guard did.

uv run python -m switchboard_bench.report dev-single dev-guarded
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable

from switchboard_bench.run import DATA, WORK, save_name
from switchboard_bench.splits import DOMAINS
from switchboard_bench.stats import interval, paired_difference, pass_hat_k


def load(name: str, domains: Iterable[str] = DOMAINS) -> list[dict]:
    rows = []
    for d in domains:
        folder = DATA / "simulations" / save_name(name, d)
        results = json.loads((folder / "results.json").read_text())
        sims = results.get("simulations") or [json.loads(p.read_text()) for p in sorted((folder / "simulations").glob("*.json"))]
        rows += [{**s, "domain": d} for s in sims]
    return rows


def attempts(rows: list[dict]) -> dict[str, list[bool]]:
    """Attempts that never finished for technical reasons say nothing about the agent. They are left out here and counted in the report."""
    out = defaultdict(list)
    for s in rows:
        if s.get("termination_reason") == "infrastructure_error":
            continue
        out[f"{s['domain']}/{s['task_id']}"].append(((s.get("reward_info") or {}).get("reward") or 0) >= 1)
    return dict(out)


def tools_of(domains: Iterable[str]) -> dict[str, dict]:
    from tau2.registry import registry

    return {d: {t.name: t.params for t in registry.get_env_constructor(d)().get_tools()} for d in domains}


def valid_calls(rows: list[dict], tools: dict[str, dict]) -> tuple[int, int]:
    """How many tool calls name a real tool and give it every detail in the right type, and how many there are.

    A call that the shop turns down, such as one for an order that does not exist, is still a valid call.
    """
    from pydantic import ValidationError

    good = total = 0
    for r in rows:
        for m in r["messages"]:
            if m["role"] != "assistant":
                continue
            total += "<tool_call" in (m.get("content") or "")  # so garbled that it was taken for text
            for call in m.get("tool_calls") or []:
                total += 1
                details = tools[r["domain"]].get(call["name"])
                if details is None or set(call["arguments"]) - set(details.model_fields):
                    continue
                try:
                    details.model_validate_json(json.dumps(call["arguments"]), strict=True)
                    good += 1
                except ValidationError:
                    pass
    return good, total


def main(names: list[str]) -> None:
    runs = {n: load(n) for n in names}
    spend = defaultdict(float)
    for line in (WORK / "spend.jsonl").read_text().splitlines():
        row = json.loads(line)
        spend[row["run"]] += row["usd"]
    for n, rows in runs.items():
        by_task = attempts(rows)
        trials = min(map(len, by_task.values()))
        print(f"\n{n}: {len(by_task)} tasks, {len(rows)} conversations, ${spend[n]:.3f} (${spend[n] / len(rows):.4f} each, everything included)")
        for k in [k for k in (1, 2, 4, 8) if k <= trials]:
            low, high = interval(by_task, k)
            parts = "  ".join(f"{d} {pass_hat_k({t: a for t, a in by_task.items() if t.startswith(d)}, k):.0%}" for d in DOMAINS)
            print(f"  pass^{k} {pass_hat_k(by_task, k):.1%} ({low:.0%} to {high:.0%})   {parts}")
        if broken := sum(s.get("termination_reason") == "infrastructure_error" for s in rows):
            print(f"  WARNING: {broken} attempts broke for technical reasons and are missing above. Run again to fill them in before quoting this.")
        print("  ended:", dict(Counter(str(s.get("termination_reason")) for s in rows)))
        events = [
            (e["source"], s) for s in rows for m in s.get("messages") or [] for e in ((m.get("raw_data") or {}).get("guard") or {}).get("events", [])
        ]
        if events:
            print("  calls held back:", dict(Counter(source for source, _ in events)), "in", len({s["id"] for _, s in events}), "conversations")
    if len(names) == 2:
        a, b = (attempts(runs[n]) for n in names)
        diff, low, high = paired_difference(b, a, 1)
        print(f"\n{names[1]} minus {names[0]}, pass^1 on the same tasks: {diff:+.1%} ({low:+.1%} to {high:+.1%})")


if __name__ == "__main__":
    main(sys.argv[1:])
