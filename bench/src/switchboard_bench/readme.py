"""Writes the benchmark's results into the README and docs/TRAINING.md: `python -m switchboard_bench.readme`.

The tables are generated from the files in bench/results, never typed, so no page can claim a number nobody
measured. `--check` fails if a page is out of date, which CI runs.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = ROOT.parent / "README.md"
PAGES = (README, ROOT.parent / "docs" / "TRAINING.md")
SMALL = ROOT / "results" / "small-model.json"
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


def share(v: list[float], digits: int = 1) -> str:
    return f"{v[0]:.{digits}%} ({v[1]:.0%} to {v[2]:.0%})"


def chats(small: dict) -> str:
    """How often a model takes the same action as the human agent did, in chats it has never seen."""
    r = small["chats"]
    most = max(m["chats"] for m in r.values())
    rows = [
        f"{most:,} chats nobody trained on, {max(m['actions'] for m in r.values()):,} actions. Ranges are 95% intervals.",
        "",
        "| | Right action | Right action and details |",
        "| --- | ---: | ---: |",
    ]
    best = max(r, key=lambda m: (r[m]["chats"] == most, r[m]["both"][0]))
    for name, m in sorted(r.items(), key=lambda x: x[1]["both"][0]):
        note = "" if m["chats"] == most else f", on {m['chats']} of the chats"
        cells = [name + note, share(m["action"]), share(m["both"])]
        rows.append("| " + " | ".join(f"**{c}**" if name == best else c for c in cells) + " |")
    return "\n".join([*rows, "", chat_gaps(small)])


def chat_gaps(small: dict) -> str:
    rows = ["Action and details, compared on the same chats:", ""]
    for name, m in small["chats"].items():
        for k, v in m.items():
            if k.startswith("both minus ") and " trained" in name:
                other = k.removeprefix("both minus ")
                near = f". If small slips in spelling and punctuation are forgiven: {points(m[f'close minus {other}'])}" if "GPT" in other else ""
                rows.append(f"- {name} against {other}: {points(v)}{near}")
    return "\n".join(rows)


def alone(small: dict) -> str:
    """How much the small model could do without a person looking first."""
    s = small["sure"]
    return "\n".join(
        [
            "| In the test chats | |",
            "| --- | ---: |",
            f"| Actions it is sure about, and does alone | {share(s['alone'])} |",
            f"| **Right, when it is sure** | **{share(s['right_when_sure'])}** |",
            f"| Right, when it is not sure and a person should look first | {share(s['right_when_unsure'])} |",
        ]
    )


def whole_system(small: dict) -> str:
    """The small model inside the full system, with what a conversation costs when the GPU is busy."""
    s, load = small["system"], small["load"]
    gpu = load["usd_per_hour"] / max(r["conversations_per_hour"] for r in load["conversations"])
    ours, theirs = s["small"], s["large"]
    cost = ours["usd_large_model"] + gpu
    return "\n".join(
        [
            f"{s['tasks']} test tasks that both have done. Ranges are 95% intervals.",
            "",
            "| Who acts | GPT-6 Luna | **4B, untrained** |",
            "| --- | ---: | ---: |",
            f"| Solved | {share(theirs['solved'])} | **{share(ours['solved'])}** |",
            f"| Turns written by the 4B | | {ours['sent_as_first_written'] / ours['turns']:.1%} |",
            f"| GPT-6 Luna, per conversation | ${theirs['usd_large_model']:.4f} | ${ours['usd_large_model']:.4f} |",
            f"| GPU, per conversation, when it is busy | | ${gpu:.4f} |",
            f"| **Together** | ${theirs['usd_large_model']:.4f} | **${cost:.4f}** ({cost / theirs['usd_large_model'] - 1:+.0%}) |",
            "",
            f"The difference in solved tasks is {points(s['gap'])}.",
        ]
    )


def under_load(small: dict) -> str:
    load = small["load"]
    rows = [
        "| Users at once | Actions a second | Time per action, half / 95% below | Conversations an hour | Time per turn, half / 95% below | Failed |"
    ]
    rows.append("| ---: | ---: | ---: | ---: | ---: | ---: |")
    for a, c in zip(load["chats"], load["conversations"], strict=True):
        rows.append(
            f"| {a['users']} | {a['answers_per_second']} | {a['p50']} / {a['p95']} s | {c['conversations_per_hour']:,} | {c['p50']} / {c['p95']} s "
            f"| {a['failed'] + c['failed']} of {a['answers'] + c['answers']:,} |"
        )
    return "\n".join(rows)


def agents(group: dict, about: str) -> str:
    """How many tasks a model solves as the whole agent, once and every time."""
    domains = {d: n for d, n in DOMAINS.items() if any(d in m["solved_by_domain"] for m in group.values())}
    rows = [
        about + " Ranges are 95% intervals.",
        "",
        "| | Solved | Solved twice in a row | " + " | ".join(domains.values()) + " | Valid tool calls |",
        "| --- |" + " ---: |" * (3 + len(domains)),
    ]
    best = max(group, key=lambda m: group[m]["solved"]["1"][0])
    for name, m in sorted(group.items(), key=lambda x: x[1]["solved"]["1"][0]):
        twice = share(m["solved"]["2"], 0) if "2" in m["solved"] else "tried once" if set(m["attempts"]) == {"1"} else "not all tried twice"
        calls = m["tool_calls"]
        cells = [
            name,
            share(m["solved"]["1"]),
            twice,
            *(f"{m['solved_by_domain'][d]:.0%}" for d in domains),
            f"{calls['valid'] / calls['calls']:.1%}",
        ]
        rows.append("| " + " | ".join(f"**{c}**" if name == best else c for c in cells) + " |")
    gaps = {n: {k.removeprefix("minus "): v for k, v in m.items() if k.startswith("minus ")} for n, m in group.items() if n.endswith(", trained")}
    if gaps:
        rows += ["", "Compared task by task:", ""]
        rows += [f"- {n} against {other}: {points(v)}" for n, g in gaps.items() for other, v in g.items()]
    return "\n".join(rows)


def blocks() -> dict[str, str]:
    small = json.loads(SMALL.read_text()) if SMALL.exists() else {}
    made = {"BENCH": render(json.loads((ROOT / "results" / "test.json").read_text()))}
    if "chats" in small:
        made |= {"CHATS": chats(small), "CHATGAPS": chat_gaps(small)}
    if "sure" in small:
        s = small["sure"]
        line = f"it does {s['alone'][0]:.0%} of the actions alone, and {s['right_when_sure'][0]:.0%} of those are right. A person looks at the rest."
        made |= {"ALONE": alone(small), "ALONELINE": f"It also knows when it is unsure. With a cut-off that I set on other chats, {line}"}
    if "load" in small:
        made["LOAD"] = under_load(small)
    if "system" in small and "load" in small:
        made["SYSTEM"] = whole_system(small)
    if "exam" in small:
        made["EXAM"] = agents(small["exam"], "100 invented tasks with two to four requests each, from customers that no training conversation had.")
    if "first exam" in small:
        made["FIRSTEXAM"] = agents(
            small["first exam"], "Another 100 tasks of the same kind, which I looked at while I was still changing the training."
        )
    if "test" in small:
        made["SMALLTEST"] = agents(small["test"], "The 100 test tasks of τ²-bench, with the same instructions for every model.")
    return made


def main() -> None:
    made, stale = blocks(), []
    for page in PAGES:
        if not page.exists():
            continue
        text = updated = page.read_text()
        for name in re.findall(r"<!-- (\w+):START -->", text):
            if name in made:
                updated = re.sub(
                    rf"(<!-- {name}:START -->).*?(<!-- {name}:END -->)", lambda m, n=name: f"{m[1]}\n{made[n]}\n{m[2]}", updated, flags=re.S
                )
        if page == README and text.count("<!-- BENCH:START -->") != 1:
            sys.exit("the README needs exactly one BENCH section")
        if updated != text:
            stale.append(page.name)
            if "--check" not in sys.argv:
                page.write_text(updated)
    if "--check" in sys.argv and stale:
        sys.exit(f"The results are out of date in {', '.join(stale)}. Run: python -m switchboard_bench.readme")


if __name__ == "__main__":
    main()
