"""Puts everything measured about the small models into bench/results/small-model.json, from which the README is written.

    uv run python -m switchboard_bench.small --chats .work/chats-test-*.json --exam exam-luna exam-2b ... --test test-prompt test-2b-base ...

The runs are named on the command line, and what each one is comes from NAMES. The first model of each group is the one to beat.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from switchboard_bench.humans import compare
from switchboard_bench.report import attempts, load
from switchboard_bench.run import DATA, ROOT, WORK, save_name
from switchboard_bench.splits import DOMAINS
from switchboard_bench.stats import interval, paired_difference, pass_hat_k

NAMES = {
    "exam-luna": "GPT-6 Luna",
    "exam-2b": "2B, untrained",
    "exam-4b": "4B, untrained",
    "exam-2b-trained": "2B, trained",
    "exam-4b-trained": "4B, trained",
    "test-prompt": "GPT-6 Luna",
    "test-2b-base": "2B, untrained",
    "test-2b-trained": "2B, trained",
    "test-4b-base": "4B, untrained",
    "test-4b-trained": "4B, trained",
}


def runs(names: list[str]) -> dict:
    """pass^k with intervals for every run, and its difference to the untrained model of the same size and to the first run."""
    tried = {n: attempts(load(n, [d for d in DOMAINS if (DATA / "simulations" / save_name(n, d) / "results.json").exists()])) for n in names}
    out = {}
    for n, tasks in tried.items():
        least = min(map(len, tasks.values()))
        by_domain = {d: {t: a for t, a in tasks.items() if t.startswith(f"{d}/")} for d in DOMAINS}
        commit = WORK / f"{n}.commit"
        out[NAMES[n]] = {
            "run": n,
            "commit": commit.read_text() if commit.exists() else None,
            "tasks": len(tasks),
            "attempts": dict(Counter(map(len, tasks.values()))),
            "solved": {str(k): [pass_hat_k(tasks, k), *interval(tasks, k)] for k in range(1, least + 1)},
            "solved_by_domain": {d: pass_hat_k(a, 1) for d, a in by_domain.items() if a},
        }
        for other in dict.fromkeys([n.replace("-trained", "") if "exam" in n else n.replace("-trained", "-base"), names[0]]):
            if other != n and other in tried:
                shared = {t for t in tasks if t in tried[other]}
                pair = [{t: a for t, a in x.items() if t in shared} for x in (tasks, tried[other])]
                out[NAMES[n]][f"minus {NAMES[other]}"] = list(paired_difference(*pair, 1))
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--chats", type=Path, nargs="*", default=[])
    p.add_argument("--exam", nargs="*", default=[])
    p.add_argument("--test", nargs="*", default=[])
    p.add_argument("--facts", type=Path, help="how the models were trained: a JSON file that is copied in")
    a = p.parse_args()
    path = ROOT / "results" / "small-model.json"
    result = json.loads(path.read_text()) if path.exists() else {}
    if a.chats:
        result["chats"] = compare(a.chats)
    if a.exam:
        result["exam"] = runs(a.exam)
    if a.test:
        result["test"] = runs(a.test)
    if a.facts:
        result["training"] = json.loads(a.facts.read_text())
    path.write_text(json.dumps(result, indent=1) + "\n")
    for group in ("exam", "test"):
        for name, r in result.get(group, {}).items():
            gaps = {k: "{:+.1%} ({:+.1%} to {:+.1%})".format(*v) for k, v in r.items() if k.startswith("minus")}
            print(group, name, {k: "{:.1%} ({:.0%} to {:.0%})".format(*v) for k, v in r["solved"].items()}, gaps)


if __name__ == "__main__":
    main()
