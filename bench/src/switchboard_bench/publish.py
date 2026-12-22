"""Writes the numbers behind a comparison to bench/results, small enough to commit.

    uv run python -m switchboard_bench.publish test test-single test-guarded

Conversations are not included, only what is needed to compute every published figure again.
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from switchboard_bench.costs import split
from switchboard_bench.failures import classify
from switchboard_bench.report import attempts, load
from switchboard_bench.run import DATA, ROOT, WORK
from switchboard_bench.splits import DOMAINS
from switchboard_bench.stats import interval, paired_difference, pass_hat_k
from switchboard_bench.validity import problem


def valid_calls(rows: list[dict]) -> dict:
    """Tool calls that name a real tool with arguments that match its schema."""
    from tau2.registry import registry

    tools = {d: {t.name: t.openai_schema["function"]["parameters"] for t in registry.get_env_constructor(d)().get_tools()} for d in DOMAINS}
    calls = [(s["domain"], c) for s in rows for m in s["messages"] if m["role"] == "assistant" for c in m.get("tool_calls") or []]
    broken = Counter(p for d, c in calls if (p := problem(c, tools[d])))
    return {"calls": len(calls), "valid": len(calls) - sum(broken.values()), "problems": dict(broken.most_common(10))}


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return round(ordered[int(p * (len(ordered) - 1))], 1)


def measure(name: str) -> dict:
    rows = load(name)
    by_task = attempts(rows)
    trials = min(map(len, by_task.values()))
    spent = sum(r["usd"] for r in map(json.loads, (WORK / "spend.jsonl").read_text().splitlines()) if r["run"] == name)
    tasks = {(d, str(t["id"])): t for d in DOMAINS for t in json.loads((DATA / "tau2/domains" / d / "tasks.json").read_text())}
    failures: dict[str, Counter] = defaultdict(Counter)
    for s in rows:
        if s.get("termination_reason") != "infrastructure_error" and ((s.get("reward_info") or {}).get("reward") or 0) < 1:
            expected = (tasks[s["domain"], str(s["task_id"])].get("evaluation_criteria") or {}).get("actions") or []
            failures[s["domain"]][classify(s, expected)] += 1
    turns = [g["events"] for s in rows for m in s["messages"] if (g := (m.get("raw_data") or {}).get("guard"))]
    held = Counter(e["source"] for events in turns for e in events)
    ks = [k for k in (1, 2, 3, 4, 8) if k <= trials]

    def scores(selected: dict[str, list[bool]]) -> dict:
        return {str(k): {"value": pass_hat_k(selected, k), "interval": interval(selected, k)} for k in ks}

    commit = WORK / f"{name}.commit"
    return {
        "commit": commit.read_text() if commit.exists() else None,
        "tasks": len(by_task),
        "conversations": len(rows),
        "broken": sum(s.get("termination_reason") == "infrastructure_error" for s in rows),
        "usd_per_conversation": round(spent / len(rows), 5),
        "usd_by_part": split(name),
        "seconds": {"p50": percentile([s["duration"] for s in rows], 0.5), "p95": percentile([s["duration"] for s in rows], 0.95)},
        "pass_hat": scores(by_task),
        "pass_hat_by_domain": {d: scores({t: a for t, a in by_task.items() if t.startswith(f"{d}/")}) for d in DOMAINS},
        "failures": {d: dict(c) for d, c in failures.items()},
        "calls_held_back": dict(held),
        "turns": {"all": len(turns), "sent_as_first_written": sum(not events for events in turns)},
        "tool_calls": valid_calls(rows),
        "attempts": by_task,
    }


def main(label: str, names: list[str]) -> None:
    out: dict = {"runs": {n: measure(n) for n in names}, "differences": {}}
    base = out["runs"][names[0]]["attempts"]
    for n in names[1:]:
        ours = out["runs"][n]["attempts"]
        shared = [k for k in (1, 2, 3, 4, 8) if k <= min(map(len, [*base.values(), *ours.values()]))]
        out["differences"][f"{n} minus {names[0]}"] = {str(k): paired_difference(ours, base, k) for k in shared}
    path: Path = ROOT / "results" / f"{label}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, indent=1) + "\n")
    for n, r in out["runs"].items():
        print(
            n,
            {k: f"{v['value']:.1%}" for k, v in r["pass_hat"].items()},
            f"${r['usd_per_conversation']}",
            r["seconds"],
            "failures",
            dict(sum(map(Counter, r["failures"].values()), Counter())),
        )
    for n, d in out["differences"].items():
        print(n, {k: "{:+.1%} ({:+.1%} to {:+.1%})".format(*v) for k, v in d.items()})


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
