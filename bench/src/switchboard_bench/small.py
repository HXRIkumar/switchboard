"""Puts everything measured about the small models into bench/results/small-model.json, from which the README is written.

    uv run python -m switchboard_bench.small --chats luna.json 2b.json ... --exam final-luna final-2b ... --test test-prompt test-2b-base ...
    uv run python -m switchboard_bench.small --curve 0=2b.json 1000=2b-1000.json ... --rival luna.json

The runs are named on the command line, and what each one is comes from NAMES. The first model of each group is the one to beat.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from switchboard_bench.humans import compare
from switchboard_bench.publish import valid_calls
from switchboard_bench.report import attempts, load
from switchboard_bench.run import DATA, ROOT, WORK, save_name
from switchboard_bench.splits import DOMAINS
from switchboard_bench.stats import interval, paired_difference, pass_hat_k
from switchboard_bench.sure import measure

NAMES = {
    "final-luna": "GPT-6 Luna",
    "final-2b": "2B, untrained",
    "final-4b": "4B, untrained",
    "final-2b-trained": "2B, trained",
    "final-4b-trained": "4B, trained",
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


ONE_STEP = {"2B trained": "2B untrained", "2B trained, 1.3 GB on a MacBook": "2B trained"}  # what the training did, and what the compression did


def runs(names: list[str]) -> dict:
    """pass^k with intervals for every run, and its difference to the untrained model of the same size and to the first run."""
    held = {n: load(n, [d for d in DOMAINS if (DATA / "simulations" / save_name(n, d) / "results.json").exists()]) for n in names}
    tried = {n: attempts(rows) for n, rows in held.items()}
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
            "tool_calls": valid_calls(held[n]),
        }
        for other in dict.fromkeys([n.replace("-trained", ""), n.replace("-trained", "-base"), names[0]]):
            if other != n and other in tried:
                shared = {t for t in tasks if t in tried[other]}
                pair = [{t: a for t, a in x.items() if t in shared} for x in (tasks, tried[other])]
                out[NAMES[n]][f"minus {NAMES[other]}"] = list(paired_difference(*pair, 1))
    return out


def system(small: str, large: str) -> dict:
    """The full system with a small model acting against the same system with the large one, on the tasks that both have done."""
    held = {n: [s for s in load(n) if s.get("termination_reason") != "infrastructure_error"] for n in (small, large)}
    tried = {n: attempts(rows) for n, rows in held.items()}
    shared = set(tried[small]) & set(tried[large])
    out: dict = {"tasks": len(shared), "gap": list(paired_difference(*({t: tried[n][t] for t in shared} for n in (small, large)), 1))}
    for role, n in (("small", small), ("large", large)):
        rows = [s for s in held[n] if f"{s['domain']}/{s['task_id']}" in shared]
        said = [m for s in rows for m in s["messages"] if m["role"] == "assistant"]
        turns = [g["events"] for m in said if (g := (m.get("raw_data") or {}).get("guard"))]
        tasks = {t: tried[n][t] for t in shared}
        out[role] = {
            "conversations": len(rows),
            "solved": [pass_hat_k(tasks, 1), *interval(tasks, 1)],
            "turns": len(turns),
            "sent_as_first_written": sum(not events for events in turns),
            "usd_large_model": sum(m.get("cost") or 0 for m in said) / len(rows),
        }
    return out


def curve(files: list[str], rival: Path) -> dict:
    """The score on the development chats by how many chats a model learned from, next to the best that a larger model did there."""
    models = dict(sorted((int(n), next(iter(compare([Path(f)]).values()))) for n, f in (x.split("=", 1) for x in files)))
    ((name, best),) = compare([rival]).items()
    chats = {m["chats"] for m in [*models.values(), best]}
    if len(chats) != 1:
        raise ValueError(f"not scored on the same chats: {chats}")
    return {"chats": chats.pop(), "rival": name, "rival_score": best["both"], "models": {n: m["both"] for n, m in models.items()}}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--chats", type=Path, nargs="*", default=[])
    p.add_argument("--exam", nargs="*", default=[], help="the final exam, which every model takes once")
    p.add_argument("--first-exam", nargs="*", default=[], help="the one that was used to decide how to go on")
    p.add_argument("--test", nargs="*", default=[])
    p.add_argument("--curve", nargs="*", default=[], help="NUMBER=FILE: what the model scored that learned from this number of chats")
    p.add_argument("--rival", type=Path, help="for the curve: the larger model's file")
    p.add_argument("--sure", type=Path, nargs=2, metavar=("DEVELOPMENT", "TEST"), help="answers with their confidence: the first set the cut-off")
    p.add_argument("--system", nargs=2, metavar=("SMALL", "LARGE"), help="runs of the full system, with a small and with the large model acting")
    p.add_argument("--load", type=Path, help="a JSON file with the load test")
    p.add_argument("--facts", type=Path, help="how the models were trained: a JSON file that is copied in")
    a = p.parse_args()
    path = ROOT / "results" / "small-model.json"
    result = json.loads(path.read_text()) if path.exists() else {}
    if a.chats:
        result["chats"] = compare(a.chats)
        by_model = {json.loads(f.read_text())["model"]: f for f in a.chats}
        for name, before in ONE_STEP.items():
            if name in by_model and before in by_model:
                gaps = compare([by_model[before], by_model[name]])[name]
                own = result["chats"][name]
                larger = {k: v for k, v in own.items() if " minus " in k and name == "2B trained"}
                step = {k: v for k, v in gaps.items() if " minus " in k}
                result["chats"][name] = {**{k: v for k, v in own.items() if " minus " not in k}, **step, **larger}
    if a.curve:
        result["curve"] = curve(a.curve, a.rival)
    if a.exam:
        result["exam"] = runs(a.exam)
    if a.sure:
        result["sure"] = measure(*a.sure)
    if a.first_exam:
        result["first exam"] = runs(a.first_exam)
    if a.test:
        result["test"] = runs(a.test)
    if a.system:
        result["system"] = system(*a.system)
    if a.load:
        result["load"] = json.loads(a.load.read_text())
    if a.facts:
        result["training"] = json.loads(a.facts.read_text())
    path.write_text(json.dumps(result, indent=1) + "\n")
    for group in ("first exam", "exam", "test"):
        for name, r in result.get(group, {}).items():
            gaps = {k: "{:+.1%} ({:+.1%} to {:+.1%})".format(*v) for k, v in r.items() if k.startswith("minus")}
            print(group, name, {k: "{:.1%} ({:.0%} to {:.0%})".format(*v) for k, v in r["solved"].items()}, gaps)


if __name__ == "__main__":
    main()
