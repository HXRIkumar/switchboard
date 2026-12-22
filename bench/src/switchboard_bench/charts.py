"""Draws the README's charts from a results file, as SVG for light and dark pages.

uv run python -m switchboard_bench.charts test test-single test-guarded
uv run python -m switchboard_bench.charts small
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from html import escape
from pathlib import Path

from switchboard_bench.failures import GROUPS
from switchboard_bench.run import ROOT

THEMES = {
    "light": {"surface": "#ffffff", "ink": "#191919", "soft": "#666666", "grid": "#e6e6e6", "ours": "#257de0", "base": "#f47230", "other": "#b9bec5"},
    "dark": {"surface": "#0d1117", "ink": "#efefef", "soft": "#9c9c9c", "grid": "#2a2f36", "ours": "#338ced", "base": "#e76624", "other": "#4a525c"},
}
FONT = "font-family='-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif'"
NAMES = {"ours": "Switchboard", "base": "Single agent"}
SHORT = {
    "gave_up": "Handed over to a person instead of solving it",
    "missing_action": "Left out a required change",
    "wrong_action": "Made a wrong change",
    "not_told": "Did not tell the customer something required",
    "customer_left": "Customer hung up while agreeing",
    "not_solved": "Did everything expected, problem remained",
}


def text(x: float, y: float, s: str, fill: str, size: int = 13, anchor: str = "start", weight: int = 400) -> str:
    return f"<text x='{x:.1f}' y='{y:.1f}' fill='{fill}' font-size='{size}' font-weight='{weight}' text-anchor='{anchor}' {FONT}>{escape(s)}</text>"


def frame(width: int, height: int, title: str, subtitle: str, t: dict, body: list[str]) -> str:
    head = [text(24, 34, title, t["ink"], 17, weight=600), text(24, 56, subtitle, t["soft"], 13)]
    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' width='{width}' height='{height}' viewBox='0 0 {width} {height}' role='img' aria-label='{escape(title, quote=True)}'>"
        f"<rect width='{width}' height='{height}' rx='8' fill='{t['surface']}'/>{''.join(head + body)}</svg>\n"
    )


def consistency(runs: dict[str, dict], t: dict) -> str:
    """pass^k against k: how often an agent solves the same task every time."""
    ks = sorted({int(k) for r in runs.values() for k in r["pass_hat"]})
    left, right, top, bottom, width, height = 64, 640, 88, 316, 800, 366
    x = {k: left + 30 + i * (right - left - 60) / max(1, len(ks) - 1) for i, k in enumerate(ks)}

    def y(v: float) -> float:
        return bottom - v * (bottom - top)

    body = []
    for v in (0, 0.25, 0.5, 0.75, 1):
        body += [
            f"<line x1='{left}' x2='{right}' y1='{y(v):.1f}' y2='{y(v):.1f}' stroke='{t['grid']}'/>",
            text(left - 10, y(v) + 4, f"{v:.0%}", t["soft"], 12, "end"),
        ]
    body += [text(x[k], bottom + 22, "once" if k == 1 else f"{k} times in a row", t["soft"], 12, "middle") for k in ks]
    for role in ("base", "ours"):
        scores = runs[role]["pass_hat"]
        points = [(x[k], y(scores[str(k)]["value"])) for k in ks]
        low_high = [(x[k], y(scores[str(k)]["interval"][0]), y(scores[str(k)]["interval"][1])) for k in ks]
        band = " ".join(f"{a:.1f},{hi:.1f}" for a, _, hi in low_high) + " " + " ".join(f"{a:.1f},{lo:.1f}" for a, lo, _ in reversed(low_high))
        body.append(f"<polygon points='{band}' fill='{t[role]}' opacity='0.12'/>")
        body.append(
            f"<polyline points='{' '.join(f'{a:.1f},{b:.1f}' for a, b in points)}' fill='none' stroke='{t[role]}' stroke-width='2' stroke-linejoin='round'/>"
        )
        body += [f"<circle cx='{a:.1f}' cy='{b:.1f}' r='5' fill='{t[role]}' stroke='{t['surface']}' stroke-width='2'/>" for a, b in points]
        end = scores[str(ks[-1])]["value"]
        body.append(text(x[ks[0]], points[0][1] - 13, f"{scores[str(ks[0])]['value']:.1%}", t["ink"], 13, "middle", 600))
        body.append(text(right + 4, points[-1][1] + 4, f"{end:.1%}  {NAMES[role]}", t["ink"], 13, weight=600))
    n = runs["ours"]["tasks"]
    subtitle = f"Share of {n} tasks solved, by how many attempts in a row must succeed. Bands are 95% intervals."
    return frame(width, height, "Solving a task once is easier than solving it every time", subtitle, t, body)


def reasons(runs: dict[str, dict], t: dict) -> str:
    """Why conversations failed, for both agents."""
    counts = {role: sum(map(Counter, runs[role]["failures"].values()), Counter()) for role in runs}
    groups = sorted(GROUPS, key=lambda g: -max(counts["base"][g], counts["ours"][g]))
    groups = [g for g in groups if counts["base"][g] or counts["ours"][g]]
    left, right, top, band = 330, 730, 104, 48
    largest = max(max(c.values(), default=1) for c in counts.values())
    height = top + band * len(groups) + 16
    body = []
    for i, role in enumerate(("base", "ours")):
        at = 24 + i * 130
        body += [f"<rect x='{at}' y='72' width='11' height='11' rx='2' fill='{t[role]}'/>", text(at + 17, 82, NAMES[role], t["soft"], 12)]
    body.append(f"<line x1='{left}' x2='{left}' y1='{top - 6}' y2='{height - 16}' stroke='{t['grid']}'/>")
    for i, g in enumerate(groups):
        row = top + i * band
        body.append(text(left - 14, row + 21, SHORT[g], t["ink"], 13, "end"))
        for j, role in enumerate(("base", "ours")):
            n, y = counts[role][g], row + j * 17
            w = (right - left) * n / largest
            if n:
                r = min(4, w / 2)
                body.append(
                    f"<path d='M{left},{y} h{w - r:.1f} a{r},{r} 0 0 1 {r},{r} v{15 - 2 * r} a{r},{r} 0 0 1 -{r},{r} h-{w - r:.1f} z' fill='{t[role]}'/>"
                )
            body.append(text(left + w + 8, y + 12, str(n), t["ink"], 12))
    total = runs["ours"]["conversations"]
    return frame(800, height, "What went wrong when it went wrong", f"Failed conversations by cause, out of {total} for each agent.", t, body)


def bars(chats: dict[str, dict], t: dict) -> str:
    """How often each model does just what the human agent did. The trained ones stand out."""
    models = sorted(chats, key=lambda m: chats[m]["both"][0])
    left, right, top, row = 300, 700, 88, 40
    height = top + row * len(models) + 14
    body = [f"<line x1='{left}' x2='{left}' y1='{top - 6}' y2='{height - 14}' stroke='{t['grid']}'/>"]
    for i, m in enumerate(models):
        value, low, high = chats[m]["both"]
        y, trained = top + i * row, " trained" in m
        w, ends = (right - left) * value, [left + (right - left) * v for v in (low, high)]
        body.append(text(left - 14, y + 18, m, t["ink"], 13, "end", 600 if trained else 400))
        body.append(
            f"<path d='M{left},{y + 2} h{w - 4:.1f} a4,4 0 0 1 4,4 v14 a4,4 0 0 1 -4,4 h-{w - 4:.1f} z' fill='{t['ours'] if trained else t['other']}'/>"
        )
        body.append(
            f"<path d='M{ends[0]:.1f},{y + 13} H{ends[1]:.1f} M{ends[0]:.1f},{y + 9} v8 M{ends[1]:.1f},{y + 9} v8' stroke='{t['ink']}' stroke-width='1.2' opacity='0.55'/>"
        )
        body.append(text(ends[1] + 10, y + 18, f"{value:.1%}", t["ink"], 13, weight=600))
    fewest, most = min(m["chats"] for m in chats.values()), max(m["chats"] for m in chats.values())
    number = f"{most:,}" if fewest == most else f"{fewest:,} to {most:,}"
    subtitle = f"Same action and same details as the human agent, in {number} new chats. Whiskers are 95% intervals."
    return frame(800, height, "Doing what the human agent did next", subtitle, t, body)


def curve(small: dict, t: dict) -> str:
    """How many chats it takes, with the best untrained rival as the line to cross."""
    points = [(int(n), v) for n, v in small["curve"]["models"].items()]
    rival, bar = small["curve"]["rival"], small["curve"]["rival_score"][0]
    left, right, top, bottom, width, height = 64, 700, 88, 316, 800, 372
    x = {n: left + 36 + i * (right - left - 72) / (len(points) - 1) for i, (n, _) in enumerate(points)}

    def y(v: float) -> float:
        return bottom - v * (bottom - top)

    body = []
    for v in (0, 0.25, 0.5, 0.75, 1):
        body.append(f"<line x1='{left}' x2='{right}' y1='{y(v):.1f}' y2='{y(v):.1f}' stroke='{t['grid']}'/>")
        body.append(text(left - 10, y(v) + 4, f"{v:.0%}", t["soft"], 12, "end"))
    body.append(f"<line x1='{left}' x2='{right}' y1='{y(bar):.1f}' y2='{y(bar):.1f}' stroke='{t['base']}' stroke-width='2' stroke-dasharray='6 5'/>")
    body.append(text(right - 4, y(bar) + 18, f"{rival}: {bar:.1%}", t["soft"], 12, "end"))
    band = " ".join(f"{x[n]:.1f},{y(v[2]):.1f}" for n, v in points) + " " + " ".join(f"{x[n]:.1f},{y(v[1]):.1f}" for n, v in reversed(points))
    body.append(f"<polygon points='{band}' fill='{t['ours']}' opacity='0.12'/>")
    line = " ".join(f"{x[n]:.1f},{y(v[0]):.1f}" for n, v in points)
    body.append(f"<polyline points='{line}' fill='none' stroke='{t['ours']}' stroke-width='2' stroke-linejoin='round'/>")
    for n, v in points:
        body.append(f"<circle cx='{x[n]:.1f}' cy='{y(v[0]):.1f}' r='5' fill='{t['ours']}' stroke='{t['surface']}' stroke-width='2'/>")
        steep = n == points[0][0]  # the line climbs away from the first point, so its number goes below
        body.append(text(x[n], y(v[0]) + (24 if steep else -13), f"{v[0]:.1%}", t["ink"], 13, "middle", 600))
        body.append(text(x[n], bottom + 22, f"{n:,}" if n else "untrained", t["soft"], 12, "middle"))
    body.append(text((left + right) / 2, bottom + 44, "chats to learn from", t["soft"], 12, "middle"))
    subtitle = (
        f"The 2B on {small['curve']['chats']} development chats, after one pass over more and more training chats. The band is the 95% interval."
    )
    return frame(width, height, "How many chats does it take?", subtitle, t, body)


def trust(small: dict, t: dict) -> str:
    """How often the model is right if it acts alone on the answers it is most sure about, from few of them to all."""
    s = small["sure"]
    left, right, top, bottom, width, height, floor = 64, 700, 88, 316, 800, 372, 0.7

    def x(v: float) -> float:
        return left + v * (right - left)

    def y(v: float) -> float:
        return bottom - (v - floor) / (1 - floor) * (bottom - top)

    body = []
    for v in (0.7, 0.8, 0.9, 1):
        body.append(f"<line x1='{left}' x2='{right}' y1='{y(v):.1f}' y2='{y(v):.1f}' stroke='{t['grid']}'/>")
        body.append(text(left - 10, y(v) + 4, f"{v:.0%}", t["soft"], 12, "end"))
    body += [text(x(v), bottom + 22, f"{v:.0%}", t["soft"], 12, "middle") for v in (0, 0.25, 0.5, 0.75, 1)]
    line = " ".join(f"{x(a):.1f},{y(b):.1f}" for a, b in s["curve"])
    body.append(f"<polyline points='{line}' fill='none' stroke='{t['ours']}' stroke-width='2' stroke-linejoin='round'/>")
    share, good = s["alone"][0], s["right_when_sure"][0]
    body.append(
        f"<line x1='{x(share):.1f}' x2='{x(share):.1f}' y1='{y(good):.1f}' y2='{bottom}' stroke='{t['base']}' stroke-width='2' stroke-dasharray='6 5'/>"
    )
    body.append(f"<circle cx='{x(share):.1f}' cy='{y(good):.1f}' r='6' fill='{t['ours']}' stroke='{t['surface']}' stroke-width='2'/>")
    body.append(text(x(share) + 12, y(good) - 10, f"{share:.0%} of the actions, {good:.1%} right", t["ink"], 13, weight=600))
    body.append(text(x(share) - 10, bottom - 12, "cut-off, set on other chats", t["soft"], 12, "end"))
    end = s["curve"][-1][1]
    body.append(text(x(1) + 8, y(end) + 4, f"{end:.1%}", t["ink"], 13, weight=600))
    body.append(text((left + right) / 2, bottom + 44, "share of the actions that it does alone, the surest first", t["soft"], 12, "middle"))
    return frame(width, height, "It knows when it is unsure", f"How often the 2B is right when it acts alone, in {s['chats']:,} test chats.", t, body)


def main(label: str, base: str = "", ours: str = "") -> None:
    folder: Path = ROOT.parent / "docs" / "images"
    if label == "small":
        small = json.loads((ROOT / "results" / "small-model.json").read_text())
        for mode, theme in THEMES.items():
            (folder / f"chats-{mode}.svg").write_text(bars(small["chats"], theme))
            if "curve" in small:
                (folder / f"chats-curve-{mode}.svg").write_text(curve(small, theme))
            if "sure" in small:
                (folder / f"chats-alone-{mode}.svg").write_text(trust(small, theme))
        return
    results = json.loads((ROOT / "results" / f"{label}.json").read_text())["runs"]
    runs = {"base": results[base], "ours": results[ours]}
    for mode, theme in THEMES.items():
        for name, draw in {"consistency": consistency, "failures": reasons}.items():
            (folder / f"{label}-{name}-{mode}.svg").write_text(draw(runs, theme))
    print("charts written to", folder)


if __name__ == "__main__":
    main(*sys.argv[1:])
