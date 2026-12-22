"""When may the small model act alone, and when should a person look first?

A model that serves answers also knows how likely each word was. The probability of the whole answer says how sure it is. The cut-off
is chosen on the development chats and then used, unchanged, on the test chats.
"""

from __future__ import annotations

import json
import random
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path


def cut_off(answers: list[dict], goal: float) -> float:
    """The lowest confidence for which the answers from there up are right often enough."""
    good, lowest = 0, None
    ordered = sorted(answers, key=lambda r: -r["sure"])
    for n, r in enumerate(ordered, 1):
        good += r["both"]
        if good / n >= goal and (n == len(ordered) or ordered[n]["sure"] < r["sure"]):
            lowest = r["sure"]
    if lowest is None:
        raise ValueError(f"no cut-off is right {goal:.0%} of the time")
    return lowest


def share(rows: list[dict], of: Callable[[dict], bool], among: Callable[[dict], bool]) -> float:
    chosen = [r for r in rows if among(r)]
    return sum(map(of, chosen)) / max(1, len(chosen))


def with_interval(rows: list[dict], of: Callable[[dict], bool], among: Callable[[dict], bool], draws: int = 2000) -> list[float]:
    """Whole chats are drawn, because the actions in one chat are not independent of each other."""
    chats, rng = defaultdict(list), random.Random(0)
    for r in rows:
        chats[r["chat"]].append(r)
    names = sorted(chats)
    sample = sorted(share([r for c in rng.choices(names, k=len(names)) for r in chats[c]], of, among) for _ in range(draws))
    return [share(rows, of, among), sample[int(0.025 * draws)], sample[int(0.975 * draws)]]


def measure(development: Path, test: Path, goal: float = 0.95) -> dict:
    ready, new = (json.loads(f.read_text())["results"] for f in (development, test))
    cut = cut_off(ready, goal)

    def sure(r: dict) -> bool:
        return r["sure"] >= cut

    ordered, steps = sorted(new, key=lambda r: -r["sure"]), 20
    first = [ordered[: round(len(ordered) * i / steps)] for i in range(1, steps + 1)]
    return {
        "goal": goal,
        "cut_off": cut,
        "development": {"alone": share(ready, sure, lambda r: True), "right": share(ready, lambda r: r["both"], sure)},
        "chats": len({r["chat"] for r in new}),
        "alone": with_interval(new, sure, lambda r: True),
        "right_when_sure": with_interval(new, lambda r: r["both"], sure),
        "right_when_unsure": with_interval(new, lambda r: r["both"], lambda r: not sure(r)),
        "curve": [[i / steps, share(rows, lambda r: r["both"], lambda r: True)] for i, rows in enumerate(first, 1)],
    }
