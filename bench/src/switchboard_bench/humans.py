"""Support chats between two people, one of them playing the customer: does a model take the same actions as the human agent did?

    make chats                                                                 fetches the chats (ABCD, MIT licence)
    uv run python -m switchboard_bench.humans prepare --out .work/chats         writes train.jsonl and test.jsonl
    uv run python -m switchboard_bench.humans score .work/chats/test.jsonl --api-base http://localhost:8000/v1 --model served --out a.json
    uv run python -m switchboard_bench.humans compare a.json b.json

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
import math
import os
import random
import re
import time
import urllib.request
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

from switchboard_bench.meter import PRICES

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
NOT_COUNTED = {"select-faq"}  # its details are numbers in a list of answers that the rulebook does not show, so nobody could know them
MEASURES = ("action", "both", "close")  # the right action; and the same details; and details that are the same or nearly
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


def judge(right: tuple[str, list[str]], answer: tuple[str, list[str]]) -> tuple[bool, bool]:
    """Is it the action that the person took, and with the same details? They typed them into boxes in no fixed order, so the order
    does not count."""
    same = right[0] == answer[0]
    return same, same and (right[0] in NOT_COUNTED or sorted(right[1]) == sorted(answer[1]))


def alike(a: str, b: str) -> bool:
    """The same detail, written a little differently: other punctuation, 49 for 49.00, or a slip in a word. Digits have to be right."""
    amounts = [re.fullmatch(r"\$?(\d{1,5}(?:\.\d{1,2})?)", x) for x in (a, b)]
    if all(amounts):
        return float(amounts[0][1]) == float(amounts[1][1])
    x, y = (re.sub(r"[\W_]", "", x) for x in (a, b))
    return x == y or (not re.search(r"\d", x + y) and SequenceMatcher(None, x, y).ratio() >= 0.85)


def close(right: tuple[str, list[str]], answer: tuple[str, list[str]]) -> bool:
    """The strict judge marks a model down for writing a name properly that the customer had misspelled. This one does not."""
    if right[0] != answer[0] or right[0] in NOT_COUNTED:
        return right[0] == answer[0]
    left = list(answer[1])
    for value in right[1]:
        found = next((v for v in left if alike(value, v)), None)
        if found is None:
            return False
        left.remove(found)
    return not left


def ask(a: argparse.Namespace, messages: list[dict]) -> tuple[str, dict, float, float | None]:
    """The answer, what it used, how long it took, and how sure the model was: the probability it gave to its answer as a whole."""
    body = {"model": a.model, "messages": messages, "max_tokens": 200}
    if a.effort:
        body = {"model": a.model, "messages": messages, "reasoning_effort": a.effort}
    else:
        body |= {"temperature": 0, "logprobs": True, "chat_template_kwargs": {"enable_thinking": False}}
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {os.environ.get(a.key_env, 'none')}"}
    for attempt in range(6):
        began = time.monotonic()
        try:
            with urllib.request.urlopen(
                urllib.request.Request(f"{a.api_base}/chat/completions", json.dumps(body).encode(), headers), timeout=180
            ) as r:
                got = json.loads(r.read())
            choice = got["choices"][0]
            words = (choice.get("logprobs") or {}).get("content")
            sure = math.exp(sum(w["logprob"] for w in words)) if words else None
            return choice["message"]["content"] or "", got.get("usage") or {}, time.monotonic() - began, sure
        except OSError as e:
            if attempt == 5:
                raise
            time.sleep((10 if getattr(e, "code", 0) == 429 else 1) * (attempt + 1) * random.uniform(1, 2))  # 429: too many tokens a minute
    raise AssertionError


def price(model: str, usage: dict[str, int]) -> float:
    """USD at list prices, or nothing for a model we serve ourselves."""
    if model not in PRICES:
        return 0.0
    fresh, cached, output = PRICES[model]
    return ((usage["prompt_tokens"] - usage["cached_tokens"]) * fresh + usage["cached_tokens"] * cached + usage["completion_tokens"] * output) / 1e6


def examples(file: Path, count: int) -> str:
    """Whole chats with the right answers, for a model that is not trained: the fair way to show it how this shop works.
    Each one is picked to show as many actions as possible that the ones before did not, from ordinary chats: a few of the
    recorded ones are nonsense, and those have either hardly any text or very many actions."""
    chats = [json.loads(line)["messages"] for line in file.open()]
    chats = [c for c in chats if 3 <= len(c) // 2 <= 6 and 1000 <= sum(len(m["content"]) for m in c[1:]) <= 3000]
    actions = [{read(m["content"])[0] for m in chat if m["role"] == "assistant"} for chat in chats]
    seen: set[str] = set()
    picked = []
    for _ in range(count):
        best = max(range(len(chats)), key=lambda i: (len(actions[i] - seen), len(actions[i]), -i) if i not in picked else (-1, 0, 0))
        picked.append(best)
        seen |= actions[best]
    shown = []
    for n, i in enumerate(picked, 1):
        turns = "\n".join(m["content"] if m["role"] == "assistant" else m["content"].replace(QUESTION, "") for m in chats[i][1:])
        shown.append(f"--- Example {n} ---\n{turns}")
    return "\n\nEXAMPLES. Past chats, with what the agent did in the system at each point:\n\n" + "\n\n".join(shown)


def score(a: argparse.Namespace) -> None:
    rows = [json.loads(line) for line in a.file.open()][: a.limit]
    if a.examples:
        shown = examples(a.examples_from, a.examples)
        for r in rows:
            r["messages"][0] = {"role": "system", "content": r["messages"][0]["content"] + shown}
    points = [(r["id"], i, r["messages"][:i], r["messages"][i]["content"]) for r in rows for i in range(2, len(r["messages"]), 2)]
    with concurrent.futures.ThreadPoolExecutor(a.parallel) as pool:
        answers = list(pool.map(lambda p: ask(a, p[2]), points))
    results = []
    for (chat, i, _, right), (answer, _, seconds, sure) in zip(points, answers, strict=True):
        (action, values), (theirs, details) = read(right), read(answer)
        same, both = judge((action, values), (theirs, details))
        results.append(
            {
                "chat": chat,
                "step": i // 2,
                "right": [action, values],
                "answer": [theirs, details],
                "action": same,
                "both": both,
                "seconds": round(seconds, 3),
                "sure": sure,
            }
        )
    used = {k: sum(u.get(k) or 0 for _, u, *_ in answers) for k in ("prompt_tokens", "completion_tokens")}
    used["cached_tokens"] = sum((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0 for _, u, *_ in answers)
    usd = price(a.model, used)
    facts = {
        "model": a.name or a.model,
        "chats": len(rows),
        "points": len(results),
        "seconds_p50": sorted(r["seconds"] for r in results)[len(results) // 2],
        "unreadable": sum(not r["answer"][0] for r in results),
        **used,
        "usd": round(usd, 4),
    }
    if usd:
        with (ROOT / ".work" / "spend.jsonl").open("a") as f:
            f.write(
                json.dumps({"t": int(time.time()), "run": f"chats-{a.name or a.model}", "model": a.model, "usd": usd, "tokens": sum(used.values())})
                + "\n"
            )
    if a.out:
        a.out.write_text(json.dumps({**facts, "results": results}))
    print(json.dumps({**facts, **{k: round(sum(r[k] for r in results) / len(results), 4) for k in ("action", "both")}}))


def share(chats: dict[str, list[bool]], names: list[str]) -> float:
    picked = [x for n in names for x in chats[n]]
    return sum(picked) / len(picked)


def compare(files: list[Path], draws: int = 5000) -> dict:
    """Shares with 95% intervals, and each model against the first one on the chats that both answered. Whole chats are drawn,
    because the actions in one chat are not independent of each other."""
    runs = {}
    for f in files:
        got = json.loads(f.read_text())
        runs[got["model"]] = {k: defaultdict(list) for k in MEASURES}
        for r in got["results"]:
            for k, good in zip(MEASURES, (*judge(r["right"], r["answer"]), close(r["right"], r["answer"])), strict=True):
                runs[got["model"]][k][r["chat"]].append(good)
    first, out = next(iter(runs)), {}
    for name, run in runs.items():
        out[name] = {"chats": len(run["both"]), "actions": sum(map(len, run["both"].values()))}
        for k in MEASURES:
            rng, names = random.Random(0), sorted(run[k])
            sample = sorted(share(run[k], rng.choices(names, k=len(names))) for _ in range(draws))
            out[name][k] = [share(run[k], names), sample[int(0.025 * draws)], sample[int(0.975 * draws)]]
            if name != first:
                both, base = sorted(set(run[k]) & set(runs[first][k])), runs[first][k]
                rng, gaps = random.Random(0), []
                for _ in range(draws):
                    drawn = rng.choices(both, k=len(both))
                    gaps.append(share(run[k], drawn) - share(base, drawn))
                gaps.sort()
                out[name][f"{k} minus {first}"] = [share(run[k], both) - share(base, both), gaps[int(0.025 * draws)], gaps[int(0.975 * draws)]]
    return out


def words(chat: dict) -> list[str]:
    said = " ".join(m["content"].split("[The agent now")[0] for m in chat["messages"] if m["role"] == "user")
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"\s+", " ", said.lower())).split()


def seen_before(train: Path, test: Path, run: int = 12) -> dict[str, float]:
    """For each test chat, how much of it also occurs in a training chat, in runs of twelve words. The agents have stock sentences,
    so some of it always does. A chat that is mostly made of them says less about the model."""
    known = set()
    for line in train.open():
        w = words(json.loads(line))
        known.update(" ".join(w[i : i + run]) for i in range(len(w) - run + 1))
    shares = {}
    for line in test.open():
        chat = json.loads(line)
        w = words(chat)
        runs = [" ".join(w[i : i + run]) for i in range(len(w) - run + 1)]
        shares[chat["id"]] = sum(r in known for r in runs) / max(1, len(runs))
    return shares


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
    q.add_argument("--examples", type=int, default=0, help="show this many training chats with their answers in the prompt")
    q.add_argument("--examples-from", type=Path, help="train.jsonl")
    q.add_argument("--limit", type=int)
    q.add_argument("--parallel", type=int, default=48)
    q.add_argument("--out", type=Path)
    q = sub.add_parser("compare")
    q.add_argument("files", type=Path, nargs="+", help="what score wrote with --out. The first model is the one to beat")
    q = sub.add_parser("overlap")
    q.add_argument("train", type=Path)
    q.add_argument("test", type=Path)
    q.add_argument("files", type=Path, nargs="+", help="what score wrote with --out")
    a = p.parse_args()
    if a.what == "overlap":
        shares = seen_before(a.train, a.test)
        fresh = {c for c, s in shares.items() if s <= 0.2}
        print(f"{len(shares) - len(fresh)} of {len(shares)} test chats share more than a fifth of their text with training chats")
        for f in a.files:
            got = json.loads(f.read_text())
            good = [(r["chat"] in fresh, judge(r["right"], r["answer"])[1]) for r in got["results"]]
            print(
                f"{got['model']}: {sum(g for _, g in good) / len(good):.1%} on all, {sum(g for f, g in good if f) / sum(f for f, _ in good):.1%} without them"
            )
    elif a.what == "prepare":
        prepare(a.chats, a.out, a.train)
    elif a.what == "score":
        score(a)
    else:
        for name, r in compare(a.files).items():
            print(f"{name}: {r['chats']} chats, {r['actions']} actions")
            for k, v in r.items():
                if isinstance(v, list):
                    print("   {:<34} {:+.1%} ({:+.1%} to {:+.1%})".format(k, *v))


if __name__ == "__main__":
    main()
