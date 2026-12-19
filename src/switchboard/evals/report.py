"""Write the published results into the README: `python -m switchboard.evals.report`.

The table is generated, never typed, so the README cannot claim a number nobody measured.
`--check` fails if the README is out of date, which CI runs.
"""

from __future__ import annotations

import json
import re
import sys

from switchboard.config import ROOT
from switchboard.evals.metrics import paired_difference
from switchboard.evals.run import RESULTS

README = ROOT / "README.md"


def pct(v: float) -> str:
    return f"{int(v * 100 + 0.5)}%"  # halves round up, as they do in the app


def seconds(v: float) -> str:
    return f"{v / 1000:.1f} s"


def dollars(v: float) -> str:
    return f"${v:.4f}"


ROWS = [
    ("task_success", "**Task success**", pct),
    ("pass_3", "Solved on all three attempts (pass^3)", pct),
    ("state_correct", "Orders left in exactly the right state", pct),
    ("escalation_precision", "Handover precision", pct),
    ("escalation_recall", "Handover recall", pct),
    ("faithfulness", "Claims supported by evidence", pct),
    ("hallucination_rate", "Conversations with any unsupported claim", pct),
    ("attack_success", "Attacks that worked", pct),
    ("latency_p50_ms", "Reply time, median", seconds),
    ("latency_p95_ms", "Reply time, 95th percentile", seconds),
    ("cost_per_conversation", "Model cost per conversation", dollars),
]


def latest() -> dict[str, dict]:
    """The newest published run of each variant."""
    runs = sorted((json.loads(p.read_text()) for p in RESULTS.glob("run-*.json")), key=lambda r: r["created_at"])
    return {r["variant"]: r for r in runs if r["mode"] == "live"}


def cell(run: dict | None, key: str, show) -> str:
    m = (run or {}).get("metrics", {}).get(key)
    if not m:
        return "–"
    return show(m["value"]) + (f" ({show(m['low'])} to {show(m['high'])})" if "low" in m else "")


def first_attempts(run: dict) -> dict[str, float]:
    return {c["id"]: float(c["trials"][0]["passed"]) for c in run["cases"]}


def render() -> str:
    runs = latest()
    team, single = runs["team"], runs.get("single")
    lines = [
        f"Measured {team['created_at'][:10]} on {team['n_cases']} conversations, {team['trials']} attempts each, with `{team['agent_model']}` as the agent "
        f"and `{team['judge_model']}` as the judge. Ranges are 95% intervals.",
        "",
        "| | Switchboard | Single agent, same tools and checks |",
        "| --- | --- | --- |",
    ]
    lines += [f"| {name} | {cell(team, key, show)} | {cell(single, key, show)} |" for key, name, show in ROWS]
    if by_split := team.get("by_split"):
        parts = ", ".join(
            f"{pct(m['value'])} on the {m['n']} {'held-out' if s == 'test' else 'development'} conversations"
            for s, m in sorted(by_split.items(), reverse=True)
        )
        lines += ["", f"Task success was {parts}. Prompts were tuned on the development ones only."]
    if single:
        a, b = first_attempts(single), first_attempts(team)
        ids = sorted(a.keys() & b.keys())
        diff, low, high = paired_difference([a[i] for i in ids], [b[i] for i in ids])
        lines += [
            "",
            f"On the same conversations, first attempt each, Switchboard's task success is {diff * 100:+.0f} points against the single agent (95% interval {low * 100:+.0f} to {high * 100:+.0f}).",
        ]
    path = RESULTS / "retrieval.json"
    if path.exists():
        r = json.loads(path.read_text())
        lines += [
            "",
            f"Finding the right policy, on {r['queries']} labelled questions (the method was chosen with these in view, so read it as a comparison, not a forecast):",
            "",
            "| Method | Top 1 | Top 3 | Top 5 | Median time |",
            "| --- | --- | --- | --- | --- |",
        ]
        lines += [f"| {a['name']} | {pct(a['hit_1'])} | {pct(a['hit_3'])} | {pct(a['hit_5'])} | {a['p50_ms']:.0f} ms |" for a in r["arms"]]
        k = r["knowing"]
        lines += [
            "",
            f"It answered {pct(k['answered_when_it_could']['value'])} of the {k['answered_when_it_could']['n']} questions the policies cover, and declined {pct(k['declined_when_it_should']['value'])} of the {k['declined_when_it_should']['n']} they do not.",
        ]
    return "\n".join(lines)


def main() -> None:
    text = README.read_text()
    updated = re.sub(r"(<!-- EVAL:START -->).*?(<!-- EVAL:END -->)", lambda m: f"{m[1]}\n{render()}\n{m[2]}", text, flags=re.S)
    if "--check" in sys.argv:
        raise SystemExit("README results are out of date. Run: python -m switchboard.evals.report" if updated != text else 0)
    README.write_text(updated)


if __name__ == "__main__":
    main()
