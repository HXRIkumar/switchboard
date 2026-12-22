"""Turns practice conversations into a round of reinforcement learning.

    uv run python -m switchboard_bench.practice rl-0 --out .work/rl-0.jsonl --next .work/tasks-1.json

The model attempts each training task several times. What it learns from is not whether an attempt went well,
but whether it went better or worse than its other attempts at the same task. A task that always goes the same
way teaches nothing, so it is left out of the batch and comes up less often in the next round.

Credit goes to single changes, not only to whole conversations. A customer with three requests may get two of them
right. Punishing all of it for the third would teach the model to doubt what it did well.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from switchboard_bench.guard import is_guarded
from switchboard_bench.report import load
from switchboard_bench.run import DATA, save_name
from switchboard_bench.sft import example, name
from switchboard_bench.splits import DOMAINS, task_ids

PARTIAL = 0.4  # the most an attempt can earn that did not solve the problem
WHOLE = 0.5  # the share of the credit that is for the whole conversation. The rest is for each expected change by itself
MAX_ATTEMPTS = 6  # learned from for one task, so that no task fills the batch
RECORDS = ("order_id", "reservation_id", "user_id")  # what a change is about
TRANSFER = "transfer_to_human_agents"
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


def same(one: dict, other: dict) -> bool:
    """Equal arguments. Items that are returned or swapped together may be listed in any order."""

    def plain(arguments: dict) -> str:
        rest = {k: v for k, v in arguments.items() if k not in ("item_ids", "new_item_ids")}
        items, new = arguments.get("item_ids") or [], arguments.get("new_item_ids")
        return json.dumps([rest, sorted(zip(items, new, strict=False)) if new else sorted(items)], sort_keys=True)

    return plain(one) == plain(other)


def about(arguments: dict) -> str | None:
    return next((arguments[k] for k in RECORDS if k in arguments), None)


def changes(sim: dict) -> list[tuple[int, str, dict]]:
    """What the agent changed: with which of its messages, by which tool, with which arguments. Refused calls changed nothing."""
    refused = {m.get("id") for m in sim["messages"] if m["role"] == "tool" and m.get("error")}
    calls = [(i, c) for i, m in enumerate(m for m in sim["messages"] if m["role"] == "assistant") for c in m.get("tool_calls") or []]
    return [(i, c["name"], c["arguments"]) for i, c in calls if is_guarded(c["name"]) and c["name"] != TRANSFER and c["id"] not in refused]


def outcomes(sim: dict) -> tuple[list[tuple[bool, int | None]], list[int]]:
    """For each expected change: was it made, and which message made it or got it wrong. Then the messages with changes nobody expected."""
    checks = [c for c in (sim.get("reward_info") or {}).get("action_checks") or [] if c.get("tool_type") == "write"]
    checks = [c for c in checks if c["action"].get("requestor", "assistant") == "assistant"]
    solved, left = worth(sim) >= 1, changes(sim)
    found: list[tuple[bool, int | None] | None] = [None] * len(checks)
    for k, c in enumerate(checks):  # first what is exactly right, so that a wrong call is not taken for it
        if hit := next((x for x in left if x[1] == c["action"]["name"] and same(x[2], c["action"]["arguments"])), None):
            found[k] = (True, hit[0])
            left.remove(hit)
    for k, c in enumerate(checks):
        if found[k] is None:
            hit = next((x for x in left if x[1] == c["action"]["name"] and about(x[2]) == about(c["action"]["arguments"])), None)
            found[k] = (solved or bool(c["action_match"]), hit[0] if hit else None)
            if hit:
                left.remove(hit)
    return found, [] if solved else [i for i, _, _ in left]


def credit(attempts: list[dict]) -> list[list[float]]:
    """A weight for each message of the agent, in every attempt at one task: above zero for what went better than usual.

    Part of it is the same for the whole conversation. The rest belongs to single changes. Whether an attempt made an expected
    change, compared with how often the others did, counts for the messages that led to it: those since the change before.
    If it never tried, that counts for the messages after its last change. A change nobody expected counts against the messages
    that led to that one.
    """
    solved = [worth(s) for s in attempts]
    results = [outcomes(s) for s in attempts]
    expected = len(results[0][0])
    surprised = [bool(extra) for _, extra in results]
    whole = WHOLE if expected or any(surprised) else 1.0
    weights = []
    for s, value, (found, extra), odd in zip(attempts, solved, results, surprised, strict=True):
        length = sum(m["role"] == "assistant" for m in s["messages"])
        w = [whole * (value - sum(solved) / len(solved))] * length
        ends = sorted({i for i, _, _ in changes(s)})

        def add(amount: float, at: int | None, w=w, ends=ends, length=length) -> None:
            before = [e for e in ends if at is None or e < at]
            start, stop = (before[-1] + 1 if before else 0), (length if at is None else at + 1)
            for i in range(min(start, length - 1), stop):
                w[i] += (1 - whole) * amount

        for k in range(expected):
            made, at = found[k]
            add(made - sum(f[k][0] for f, _ in results) / len(results), at)
        share = sum(surprised) / len(surprised)
        if odd:
            for at in extra:
                add(share - 1, at)
        elif share:
            w[:] = [x + (1 - whole) * share for x in w]
        weights.append([round(x, 4) for x in w])
    return weights


def lessons(sims: list[dict]) -> list[tuple[dict, list[float]]]:
    """The attempts to learn from, with their weights. Attempts of one task stay together."""
    chosen = []
    for attempts in by_task(sims).values():
        weighted = list(zip(attempts, credit(attempts), strict=True))
        if max(abs(x) for _, w in weighted for x in w) > 0.02:
            chosen += weighted[:MAX_ATTEMPTS]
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
    chosen = lessons(sims)
    with a.out.open("w") as f:
        for s, weights in chosen:
            row = example(s, prompts[s["domain"]], tools[s["domain"]])
            f.write(json.dumps({**row, "weights": weights}, ensure_ascii=False) + "\n")
    if a.next:
        a.next.write_text(json.dumps(next_tasks(sims, a.runs[0])))
    learned = len({(s["domain"], s["task_id"]) for s, _ in chosen})
    print(json.dumps({"runs": a.runs, **summary(sims), "learned_from": len(chosen), "tasks_learned_from": learned}))


if __name__ == "__main__":
    main()
