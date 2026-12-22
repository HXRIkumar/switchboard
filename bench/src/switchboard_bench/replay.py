"""Holds recorded conversations again, many at a time: how long an answer takes, and how many conversations one server can carry.

    uv run python -m switchboard_bench.replay exam-2b-trained dev-2b-trained --url http://localhost:18080/v1 --model support --out load.json

Each user goes through one conversation after another and asks the model for every one of the agent's turns, with the policy, the tools
and all that was said before. The answer is timed and thrown away, and the recorded conversation goes on, so that the work is always
the same. Users do not pause to think or type, so 64 of them stand for many more real ones.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from switchboard_bench.report import load
from switchboard_bench.run import DATA, save_name
from switchboard_bench.splits import DOMAINS


def questions(sim: dict) -> list[list[dict]]:
    """What the agent had in front of it each time that it was its turn. Its first line is a fixed greeting."""
    asked, messages = [], []
    for m in sim["messages"]:
        if m["role"] == "assistant":
            if any(x["role"] == "user" for x in messages):
                asked.append(list(messages))
            calls = [
                {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                for c in m.get("tool_calls") or []
            ]
            messages.append({"role": "assistant", "content": m.get("content") or "", **({"tool_calls": calls} if calls else {})})
        elif m["role"] == "user" and m.get("content"):
            messages.append({"role": "user", "content": m["content"]})
        elif m["role"] == "tool" and m.get("requestor", "assistant") == "assistant":
            messages.append({"role": "tool", "tool_call_id": m["id"], "content": m.get("content") or ""})
    return asked


def ask(a: argparse.Namespace, body: dict) -> tuple[float, str | None, int]:
    request = urllib.request.Request(
        f"{a.url}/chat/completions",
        json.dumps(body).encode(),
        {"Content-Type": "application/json", "Authorization": f"Bearer {os.environ.get('BENCH_API_KEY', 'none')}"},
    )
    start = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=300) as r:
            got = json.load(r)
        said = got["choices"][0]["message"]
        wrong = None if said.get("content") or said.get("tool_calls") else "empty answer"
        return time.monotonic() - start, wrong, got["usage"]["completion_tokens"]
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as e:
        return time.monotonic() - start, f"{type(e).__name__}: {e}"[:200], 0


def summary(users: int, conversations: int, answers: list[tuple[float, str | None, int]], seconds: float) -> dict:
    times = sorted(t for t, wrong, _ in answers if not wrong)
    return {
        "users": users,
        "conversations": conversations,
        "answers": len(answers),
        "failed": sum(wrong is not None for _, wrong, _ in answers),
        "errors": sorted({wrong for _, wrong, _ in answers if wrong})[:5],
        "seconds": round(seconds, 1),
        "p50": round(times[len(times) // 2], 2),
        "p95": round(times[int(0.95 * len(times))], 2),
        "answers_per_second": round(len(times) / seconds, 1),
        "tokens_per_answer": round(sum(n for *_, n in answers) / max(1, len(times)), 1),
        "conversations_per_hour": round(conversations / seconds * 3600),
    }


def main() -> None:
    from tau2.registry import registry

    from switchboard_bench.agent import INSTRUCTIONS

    p = argparse.ArgumentParser()
    p.add_argument("runs", nargs="+", help="whose conversations to hold again")
    p.add_argument("--url", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--users", type=int, nargs="+", default=[1, 8, 32, 64])
    p.add_argument("--each", type=int, default=2, help="conversations per user")
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    sims = [s for n in a.runs for s in load(n, [d for d in DOMAINS if (DATA / "simulations" / save_name(n, d) / "results.json").exists()])]
    sims.sort(key=lambda s: str(s["id"]))  # a mix of domains, always the same
    needed = a.each * sum(a.users)
    if len(sims) < needed:
        raise SystemExit(f"{needed} conversations needed so that none is held twice, {len(sims)} there")
    shops = {d: registry.get_env_constructor(d)() for d in {s["domain"] for s in sims}}
    system = {d: {"role": "system", "content": INSTRUCTIONS.format(policy=e.get_policy())} for d, e in shops.items()}
    tools = {d: [t.openai_schema for t in e.get_tools()] for d, e in shops.items()}

    def hold(sim: dict) -> list[tuple[float, str | None, int]]:
        d = sim["domain"]
        settings = {"model": a.model, "tools": tools[d], "temperature": 0.7, "top_p": 0.8, "max_tokens": 1024}
        settings["chat_template_kwargs"] = {"enable_thinking": False}
        return [ask(a, {**settings, "messages": [system[d], *before]}) for before in questions(sim)]

    levels = []
    for users in a.users:
        part, sims = sims[: users * a.each], sims[users * a.each :]
        start = time.monotonic()
        with concurrent.futures.ThreadPoolExecutor(users) as pool:
            answers = [x for held in pool.map(hold, part) for x in held]
        levels.append(summary(users, len(part), answers, time.monotonic() - start))
        print(json.dumps(levels[-1]), flush=True)
    if a.out:
        a.out.write_text(json.dumps(levels, indent=1) + "\n")


if __name__ == "__main__":
    main()
