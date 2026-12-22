"""Writes the benchmark's results into the main README: `python -m switchboard_bench.readme`.

The table is generated from bench/results/test.json, never typed, so the README cannot claim a number
nobody measured. `--check` fails if the README is out of date, which CI runs.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = ROOT.parent / "README.md"
BASE, OURS = "test-single", "test-guarded"
DOMAINS = {"retail": "Retail", "airline": "Airline", "telecom": "Telecom"}


def score(s: dict) -> str:
    low, high = s["interval"]
    return f"{s['value']:.1%} ({low:.0%} to {high:.0%})"


def points(d: list[float]) -> str:
    value, low, high = (100 * v for v in d)
    return f"{value:+.1f} points ({low:+.1f} to {high:+.1f})"


def render(results: dict) -> str:
    base, ours = results["runs"][BASE], results["runs"][OURS]
    difference = results["differences"][f"{OURS} minus {BASE}"]
    trials = max(map(int, ours["pass_hat"]))
    gave_up = {n: sum(c.get("gave_up", 0) for c in r["failures"].values()) for n, r in (("base", base), ("ours", ours))}
    failed = {n: sum(sum(map(Counter, r["failures"].values()), Counter()).values()) for n, r in (("base", base), ("ours", ours))}
    agent = {"base": base["usd_by_part"]["agent"], "ours": ours["usd_by_part"]["agent"]}  # without the simulated customer and the graders
    rows = [
        f"{ours['tasks']} tasks neither agent had seen, {trials} attempts each. Ranges are 95% intervals.",
        "",
        "| | Single agent | **Switchboard** | Difference |",
        "| --- | ---: | ---: | ---: |",
        f"| **Solved** (pass^1) | {score(base['pass_hat']['1'])} | **{score(ours['pass_hat']['1'])}** | {points(difference['1'])} |",
    ]
    for k in sorted(map(int, ours["pass_hat"])):
        if k > 1 and k in {2, trials}:
            name = f"Solved {k} times out of {k}" if k == trials else f"Solved {k} times in a row"
            rows.append(
                f"| {name} (pass^{k}) | {score(base['pass_hat'][str(k)])} | **{score(ours['pass_hat'][str(k)])}** | {points(difference[str(k)])} |"
            )
    for d, name in DOMAINS.items():
        a, b = (r["pass_hat_by_domain"][d]["1"]["value"] for r in (base, ours))
        rows.append(f"| {name}, pass^1 | {a:.1%} | {b:.1%} | {100 * (b - a):+.1f} points |")
    rows += [
        f"| Failed by handing over to a person | {gave_up['base']} of {failed['base']} failures | {gave_up['ours']} of {failed['ours']} failures | |",
        f"| Model cost of the agent, per conversation | ${agent['base']:.4f} | ${agent['ours']:.4f} | {agent['ours'] / agent['base']:.1f}x |",
    ]
    if ours["commit"] and ours["commit"] == base["commit"]:
        rows += ["", f"Run once, at commit [`{ours['commit'][:7]}`](https://github.com/HXRIkumar/switchboard/tree/{ours['commit']})."]
    broken = base["broken"] + ours["broken"]
    if broken:
        rows += ["", f"{broken} attempts broke for technical reasons and are left out."]
    return "\n".join(rows)


def main() -> None:
    results = json.loads((ROOT / "results" / "test.json").read_text())
    text = README.read_text()
    updated, n = re.subn(r"(<!-- BENCH:START -->).*?(<!-- BENCH:END -->)", lambda m: f"{m[1]}\n{render(results)}\n{m[2]}", text, flags=re.S)
    if n != 1:
        sys.exit("the README needs exactly one BENCH section")
    if "--check" in sys.argv:
        sys.exit("The README's benchmark results are out of date. Run: python -m switchboard_bench.readme" if updated != text else 0)
    README.write_text(updated)


if __name__ == "__main__":
    main()
