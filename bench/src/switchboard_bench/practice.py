"""Turns practice conversations into a round of reinforcement learning.

    uv run python -m switchboard_bench.practice rl-0 --out .work/rl-0.jsonl --next .work/tasks-1.json

The model attempts each training task several times. What it learns from is not whether an attempt went well,
but whether it went better or worse than its other attempts at the same task. A task that always goes the same
way teaches nothing, so it is left out of the batch and comes up less often in the next round.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from switchboard_bench.report import load
from switchboard_bench.run import DATA, save_name
from switchboard_bench.sft import example, name
from switchboard_bench.splits import DOMAINS, task_ids

PARTIAL = 0.4  # the most an attempt can earn that did not solve the problem
MAX_EACH = 2  # attempts kept above and below a task's average, so that no task fills the batch
SOLVED_AGAIN = 0.25  # share of the always solved tasks that is practised again, to notice if they get worse
TECHNICAL = {"infrastructure_error", "timeout"}  # these say something about the servers, not about the model


def mend_shop() -> None:
    """Repairs a bug in τ²-bench's shop, for practice only.

    When several items of a pending order are swapped in one call, modify_pending_order_items gives all of them the price and
    options of the last one, because it uses a variable left over from an earlier loop. So the same swaps listed in another order
    leave another record, and a right answer counts as wrong. Practice would then reward the order of a list. In the development
    and test runs the shop is left as it is, because every agent has been measured with it.
    """
    from tau2.domains.retail.tools import RetailTools

    original = RetailTools.modify_pending_order_items
    if hasattr(original, "__wrapped__") and getattr(original, "mended", False):
        return

    @functools.wraps(original)
    def modify_pending_order_items(self, order_id, item_ids, new_item_ids, payment_method_id):
        order = original(self, order_id, item_ids, new_item_ids, payment_method_id)
        for item in order.items:
            if item.item_id in new_item_ids:
                variant = self._get_variant(item.product_id, item.item_id)
                item.price, item.options = variant.price, variant.options
        return order

    modify_pending_order_items.mended = True
    RetailTools.modify_pending_order_items = modify_pending_order_items


def worth(sim: dict) -> float:
    """1 if the benchmark counts the problem as solved, otherwise a little for each expected change that was made."""
    info = sim.get("reward_info") or {}
    if (info.get("reward") or 0) >= 1:
        return 1.0
    changes = [c["action_match"] for c in info.get("action_checks") or [] if c.get("tool_type") == "write"]
    return PARTIAL * sum(changes) / len(changes) if changes else 0.0


def by_task(sims: list[dict]) -> dict[tuple[str, str], list[dict]]:
    tasks = defaultdict(list)
    for s in sorted(sims, key=lambda s: hashlib.sha256(name(s).encode()).hexdigest()):
        if s.get("termination_reason") not in TECHNICAL:
            tasks[(s["domain"], str(s["task_id"]))].append(s)
    return dict(tasks)


def advantages(sims: list[dict]) -> list[tuple[dict, float]]:
    """Attempts with how far each is above or below its task's average. Attempts of one task stay together.

    Where only some attempts of one side are kept, they count for those left out, so each task still sums to zero.
    """
    chosen = []
    for attempts in by_task(sims).values():
        average = sum(map(worth, attempts)) / len(attempts)
        for side in ([s for s in attempts if worth(s) > average], [s for s in attempts if worth(s) < average]):
            total = sum(worth(s) - average for s in side)
            kept = side[:MAX_EACH]
            share = sum(worth(s) - average for s in kept)
            chosen += [(s, (worth(s) - average) * total / share) for s in kept]
    return chosen


def next_tasks(sims: list[dict], seed: str) -> dict[str, list[str]]:
    """Every task that did not always go well, and some of those that did."""
    wanted = defaultdict(list)
    for (domain, task), attempts in by_task(sims).items():
        draw = int(hashlib.sha256(f"{seed}/{domain}/{task}".encode()).hexdigest(), 16) % 1000 / 1000
        if draw < SOLVED_AGAIN or any(worth(s) < 1 for s in attempts):
            wanted[domain].append(task)
    return dict(wanted)


def summary(sims: list[dict]) -> dict:
    tasks = by_task(sims)
    solved = {k: [worth(s) >= 1 for s in v] for k, v in tasks.items()}
    return {
        "attempts": sum(map(len, tasks.values())),
        "solved": round(sum(map(sum, solved.values())) / max(1, sum(map(len, solved.values()))), 4),
        "tasks": Counter("always" if all(v) else "never" if not any(v) else "sometimes" for v in solved.values()),
        "left_out": len(sims) - sum(map(len, tasks.values())),
    }


def main() -> None:
    from tau2.registry import registry

    from switchboard_bench.agent import INSTRUCTIONS

    p = argparse.ArgumentParser()
    p.add_argument("runs", nargs="+", help="runs of the same version of the model")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--next", type=Path, help="where to write the tasks for the next round")
    a = p.parse_args()
    sims = []
    for run in a.runs:
        there = [d for d in DOMAINS if (DATA / "simulations" / save_name(run, d) / "results.json").exists()]
        sims += [{**s, "run": run} for s in load(run, there)]
    allowed = {d: set(task_ids(DATA, d, "train")) for d in DOMAINS}
    strangers = {(s["domain"], s["task_id"]) for s in sims if str(s["task_id"]) not in allowed[s["domain"]]}
    if strangers := {(d, t) for d, t in strangers if not str(t).startswith("new-")}:  # those are invented, see invent.py
        raise ValueError(f"not training tasks: {sorted(strangers)}")
    environments = {d: registry.get_env_constructor(d)() for d in {s["domain"] for s in sims}}
    prompts = {d: INSTRUCTIONS.format(policy=e.get_policy()) for d, e in environments.items()}
    tools = {d: [t.openai_schema for t in e.get_tools()] for d, e in environments.items()}
    chosen = advantages(sims)
    with a.out.open("w") as f:
        for s, advantage in chosen:
            row = example(s, prompts[s["domain"]], tools[s["domain"]])
            f.write(json.dumps({**row, "advantage": round(advantage, 4)}, ensure_ascii=False) + "\n")
    if a.next:
        a.next.write_text(json.dumps(next_tasks(sims, a.runs[0])))
    learned = len({(s["domain"], s["task_id"]) for s, _ in chosen})
    print(json.dumps({"runs": a.runs, **summary(sims), "learned_from": len(chosen), "tasks_learned_from": learned}))


if __name__ == "__main__":
    main()
