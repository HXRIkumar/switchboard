"""Turns solved teacher conversations into training data for the small model.

    uv run python -m switchboard_bench.sft teacher teacher27 --out .work/sft.jsonl

The runs of several teachers can be combined. One line per conversation: the tools, and the messages as the agent saw them. Notes about calls that
were held back are left out, so the student sees only the decision that stood.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from switchboard_bench.agent import INSTRUCTIONS, alternatives
from switchboard_bench.guard import is_guarded, unseen_identifiers
from switchboard_bench.invent import for_exam
from switchboard_bench.report import load
from switchboard_bench.run import DATA, save_name
from switchboard_bench.splits import DOMAINS, task_ids

MAX_PER_TASK = 4  # so that easy tasks, which are solved every time, do not crowd out the others
USER_ID = re.compile(r"\b[a-z]+_[a-z]+_\d{3,5}\b")  # as in mei_davis_8935
GIVEN_AWAY = re.compile(r"answer.key|\bthe key\b|new colleague", re.IGNORECASE)  # a coached agent that talks about what it was told


def name(sim: dict) -> str:
    return f"{sim['domain']}/{sim['task_id']}/{sim['run']}-{sim['trial']}"


def guesses(messages: list[dict]) -> list[int]:
    """Which of the agent's messages are the first to name the item or flight that it then chose, with fewer than two others next to it.

    A teacher with the answers knows which one is right. The student does not, and a choice that comes out of nowhere can only teach it
    to guess. So it reads these messages as part of the conversation, but is not trained on them.
    """
    calls = [c["function"]["arguments"] for m in messages if m["role"] == "assistant" for c in m.get("tool_calls", [])]
    chosen = {i for a in calls for i in a.get("new_item_ids") or []} | {
        f["flight_number"] for a in calls for f in a.get("flights") or [] if isinstance(f, dict) and "flight_number" in f
    }
    offered, found, turn = [], [], -1
    for m in messages:
        if m["role"] == "tool":
            offered.append(alternatives(m["content"]))
        if m["role"] != "assistant":
            continue
        turn += 1
        for pick in [c for c in chosen if c in m["content"]]:
            chosen.remove(pick)
            others = {o for group in offered if pick in group for o in group} - {pick}
            if sum(o in m["content"] for o in others) < min(2, len(others)):
                found.append(turn)
    return sorted(set(found))


def example(sim: dict, system_prompt: str, tools: list[dict]) -> dict:
    messages = [{"role": "system", "content": system_prompt}]
    for m in sim["messages"]:
        if m["role"] == "assistant":
            calls = [{"type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}} for c in m.get("tool_calls") or []]
            messages.append({"role": "assistant", "content": m.get("content") or "", **({"tool_calls": calls} if calls else {})})
        elif m["role"] == "user" and m.get("content"):  # the customer's own tool calls are invisible to the agent
            messages.append({"role": "user", "content": m["content"]})
        elif m["role"] == "tool" and m.get("requestor", "assistant") == "assistant":
            messages.append({"role": "tool", "content": m.get("content") or ""})
    while messages[-1]["role"] != "assistant":  # nothing to learn after the agent's last word
        messages.pop()
    return {"id": name(sim), "domain": sim["domain"], "tools": tools, "messages": messages, "guesses": guesses(messages)}


def honest(sim: dict) -> bool:
    """The agent never mentions the answers it was given, and never uses an identifier before it was looked up or said."""
    seen: list[str] = []
    for m in sim["messages"]:
        if m["role"] == "assistant":
            if GIVEN_AWAY.search(m.get("content") or ""):
                return False
            if any(unseen_identifiers(c["arguments"], seen) for c in m.get("tool_calls") or [] if is_guarded(c["name"])):
                return False
        elif m.get("content"):
            seen.append(m["content"])
    return True


def customers(sim: dict) -> set[str]:
    """Whose records the conversation was about."""
    return set(USER_ID.findall(json.dumps(sim["messages"])))


def select(sims: list[dict], allowed: dict[str, set[str]]) -> list[dict]:
    """Solved conversations on training tasks, at most a few per task, in an order fixed by a hash."""
    taken: Counter = Counter()
    chosen = []
    for s in sorted(sims, key=lambda s: hashlib.sha256(name(s).encode()).hexdigest()):
        key = (s["domain"], str(s["task_id"]))
        if key[1] not in allowed[key[0]] and not key[1].startswith("new-"):  # those are invented, see invent.py
            raise ValueError(f"{key} is not a training task")
        solved = ((s.get("reward_info") or {}).get("reward") or 0) >= 1
        if solved and taken[key] < MAX_PER_TASK and honest(s) and not any(map(for_exam, customers(s))):
            taken[key] += 1
            chosen.append(s)
    return chosen


def main() -> None:
    from tau2.registry import registry

    p = argparse.ArgumentParser()
    p.add_argument("runs", nargs="+")
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    there = {run: [d for d in DOMAINS if (DATA / "simulations" / save_name(run, d) / "results.json").exists()] for run in a.runs}
    sims = [{**s, "run": run} for run in a.runs for s in load(run, there[run])]
    chosen = select(sims, {d: set(task_ids(DATA, d, "train")) for d in DOMAINS})
    environments = {d: registry.get_env_constructor(d)() for d in DOMAINS}
    prompts = {d: INSTRUCTIONS.format(policy=e.get_policy()) for d, e in environments.items()}
    tools = {d: [t.openai_schema for t in e.get_tools()] for d, e in environments.items()}
    rows = [example(s, prompts[s["domain"]], tools[s["domain"]]) for s in chosen]
    a.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    print(f"{sum(len(r['guesses']) for r in rows)} messages name a choice without showing others, and are not learned from")
    print(f"{len(chosen)} of {len(sims)} conversations kept:", dict(Counter(f"{s['run']} {s['domain']}" for s in chosen)))


if __name__ == "__main__":
    main()
