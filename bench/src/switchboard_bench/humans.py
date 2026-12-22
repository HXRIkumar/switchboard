"""Real support chats between people: does a model take the same actions as the human agent did?

    make chats                                                                 fetches the chats (ABCD, MIT licence)
    uv run python -m switchboard_bench.humans prepare --out .work/chats         writes train.jsonl and test.jsonl
    uv run python -m switchboard_bench.humans score .work/chats/test.jsonl --api-base http://localhost:8000/v1 --model served

ABCD (https://github.com/asappresearch/abcd) holds 10,042 chats in which one person plays a customer of a clothes shop, and another,
trained on the shop's rulebook, helps them and works in the shop's system at the same time. At each point where the person
did something in the system, the model reads the chat so far and has to choose the action and its details. The earlier
actions it sees are always the person's, so one mistake does not lead to the next.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import json
import os
import random
import re
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHATS = ROOT / ".work" / "abcd"

SYSTEM = """You are an experienced support agent of AcmeBrands, an online clothes shop. While you chat with a customer, you also work in the shop's system. You are shown a chat up to the point where the agent does something in the system. Say which action comes next, and with which details.

ACTIONS, with the details each one can take:
{actions}

VALUES. Some details can only be one of these:
{values}

RULEBOOK. The actions that belong to each kind of problem, in their usual order:
{rules}

Take names, ids, emails, amounts and addresses from the chat, in lower case. Give only the details that the chat provides, in the order of the list. An action without details has an empty list.
Answer with JSON only: {{"action": "<name>", "values": ["<detail>", ...]}}"""
QUESTION = "\n\n[The agent now does something in the system. Which action, with which details?]"


def rulebook(folder: Path) -> str:
    ontology, kb = json.loads((folder / "ontology.json").read_text()), json.loads((folder / "kb.json").read_text())
    actions = {name: slots for group in ontology["actions"].values() for name, slots in group.items()}
    values = {k: v for k, v in ontology["values"]["enumerable"].items() if k not in ("customer_name", "security_answer")}
    return SYSTEM.format(
        actions="\n".join(f"- {name}" + (f": {', '.join(slots)}" if slots else "") for name, slots in actions.items()),
        values="\n".join(f"- {name}: {', '.join(v)}" for name, v in values.items()),
        rules="\n".join(f"- {name}: {' > '.join(steps)}" for name, steps in kb.items()),
    )


def conversation(chat: dict, system: str) -> dict | None:
    """One chat as questions and answers: what was said since the last action, then the action that the person took."""
    messages, lines = [{"role": "system", "content": system}], []
    for (speaker, text), turn in zip(chat["original"], chat["delexed"], strict=True):
        if speaker != "action":
            lines.append(f"{speaker}: {text}")
            continue
        _, _, action, values, _ = turn["targets"]
        messages.append({"role": "user", "content": ("\n".join(lines) or "(nothing was said since then)") + QUESTION})
        messages.append({"role": "assistant", "content": json.dumps({"action": action, "values": values})})
        lines = []
    return {"id": f"abcd/{chat['convo_id']}/0", "tools": None, "messages": messages} if len(messages) > 1 else None


def prepare(folder: Path, out: Path, train: int) -> None:
    chats = json.loads(gzip.decompress((folder / "abcd_v1.1.json.gz").read_bytes()))
    system = rulebook(folder)
    out.mkdir(parents=True, exist_ok=True)
    for split, count in (("train", train), ("dev", 200), ("test", None)):
        rows = [r for c in chats[split] if (r := conversation(c, system))]
        random.Random(0).shuffle(rows)  # so that the first ones are a fair sample
        (out / f"{split}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows[:count]))
        print(split, len(rows[:count]), "chats,", sum(len(r["messages"]) // 2 for r in rows[:count]), "actions")


def plain(value: object) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().lower()


def read(answer: str) -> tuple[str, list[str]]:
    """The action and details in an answer, or nothing if it is not readable."""
    found = re.search(r"\{.*\}", answer, re.DOTALL)
    try:
        got = json.loads(found.group(0)) if found else {}
    except ValueError:
        return "", []
    values = got.get("values") if isinstance(got, dict) else None
    values = list(values.values()) if isinstance(values, dict) else values if isinstance(values, list) else [values] if values else []
    return plain(got.get("action", "")) if isinstance(got, dict) else "", [plain(v) for v in values if v not in (None, "")]


def ask(a: argparse.Namespace, messages: list[dict]) -> tuple[str, dict]:
    body = {"model": a.model, "messages": messages, "max_tokens": 200}
    if a.effort:
        body = {"model": a.model, "messages": messages, "reasoning_effort": a.effort}
    else:
        body |= {"temperature": 0, "chat_template_kwargs": {"enable_thinking": False}}
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {os.environ.get(a.key_env, 'none')}"}
    for attempt in range(6):
        try:
            with urllib.request.urlopen(
                urllib.request.Request(f"{a.api_base}/chat/completions", json.dumps(body).encode(), headers), timeout=180
            ) as r:
                got = json.loads(r.read())
            return got["choices"][0]["message"]["content"] or "", got.get("usage") or {}
        except OSError:
            if attempt == 5:
                raise
            time.sleep(2**attempt)
    raise AssertionError


def score(a: argparse.Namespace) -> None:
    rows = [json.loads(line) for line in a.file.open()][: a.limit]
    points = [(r["id"], i, r["messages"][:i], r["messages"][i]["content"]) for r in rows for i in range(2, len(r["messages"]), 2)]
    with concurrent.futures.ThreadPoolExecutor(a.parallel) as pool:
        answers = list(pool.map(lambda p: ask(a, p[2]), points))
    results = []
    for (chat, i, _, right), (answer, _) in zip(points, answers, strict=True):
        (action, values), (theirs, details) = read(right), read(answer)
        results.append(
            {
                "chat": chat,
                "step": i // 2,
                "right": [action, values],
                "answer": [theirs, details],
                "action": action == theirs,
                "both": action == theirs and values == details,
            }
        )
    n = len(results)
    used = {k: sum(u.get(k) or 0 for _, u in answers) for k in ("prompt_tokens", "completion_tokens")}
    cached = sum(((u.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0 for _, u in answers)
    facts = {
        "model": a.name or a.model,
        "chats": len(rows),
        "points": n,
        "action": sum(r["action"] for r in results) / n,
        "both": sum(r["both"] for r in results) / n,
    }
    facts |= {"unreadable": sum(not r["answer"][0] for r in results), **used, "cached_tokens": cached}
    print(json.dumps(facts))
    if a.out:
        a.out.write_text(json.dumps({**facts, "results": results}))


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="what", required=True)
    q = sub.add_parser("prepare")
    q.add_argument("--chats", type=Path, default=CHATS)
    q.add_argument("--out", type=Path, required=True)
    q.add_argument("--train", type=int, default=4000, help="chats to learn from, of 8,034")
    q = sub.add_parser("score")
    q.add_argument("file", type=Path)
    q.add_argument("--api-base", required=True)
    q.add_argument("--model", required=True)
    q.add_argument("--name", default="")
    q.add_argument("--key-env", default="BENCH_API_KEY")
    q.add_argument("--effort", default="", help="for reasoning models, instead of a temperature")
    q.add_argument("--limit", type=int)
    q.add_argument("--parallel", type=int, default=48)
    q.add_argument("--out", type=Path)
    a = p.parse_args()
    if a.what == "prepare":
        prepare(a.chats, a.out, a.train)
    else:
        score(a)


if __name__ == "__main__":
    main()
