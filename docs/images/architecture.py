"""Draws docs/images/architecture-{light,dark}.svg: python docs/images/architecture.py"""

from html import escape
from pathlib import Path

W, H = 980, 560
THEMES = {
    "light": {
        "bg": "#ffffff",
        "ink": "#191919",
        "soft": "#5f6b67",
        "box": "#f5f7f6",
        "line": "#c9d1ce",
        "arrow": "#7b8884",
        "key": "#e2f3eb",
        "keyline": "#3f9f78",
        "warn": "#b36b00",
    },
    "dark": {
        "bg": "#0d1117",
        "ink": "#ecf0ee",
        "soft": "#97a49f",
        "box": "#161c22",
        "line": "#36404a",
        "arrow": "#7f8d95",
        "key": "#12322a",
        "keyline": "#5fc79c",
        "warn": "#f0b54a",
    },
}
FONT = "font-family='-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif'"


def draw(t: dict) -> str:
    out: list[str] = []

    def text(x, y, s, size=13, color="soft", anchor="middle", weight=400):
        out.append(
            f"<text x='{x}' y='{y}' font-size='{size}' font-weight='{weight}' text-anchor='{anchor}' fill='{t[color]}' {FONT}>{escape(s)}</text>"
        )

    def box(x, y, w, h, title, *lines, key=False):
        fill, stroke = (t["key"], t["keyline"]) if key else (t["box"], t["line"])
        out.append(f"<rect x='{x}' y='{y}' width='{w}' height='{h}' rx='9' fill='{fill}' stroke='{stroke}' stroke-width='{1.6 if key else 1}'/>")
        top = y + h / 2 - 8.5 * len(lines) + 5
        text(x + w / 2, top, title, 14.5, "ink", weight=600)
        for i, line in enumerate(lines):
            text(x + w / 2, top + 18 + 17 * i, line, 12.5)

    def arrow(points, *, both=False, dashed=False, color="arrow"):
        path = "M" + " L".join(f"{x},{y}" for x, y in points)
        out.append(
            f"<path d='{path}' fill='none' stroke='{t[color]}' stroke-width='1.6' stroke-linejoin='round' marker-end='url(#{color})'"
            + (f" marker-start='url(#{color}-back)'" if both else "")
            + (" stroke-dasharray='5 4'" if dashed else "")
            + "/>"
        )

    def heading(y, s):
        text(28, y, s, 12.5, "soft", "start", 600)

    # A conversation
    heading(30, "A conversation")
    box(28, 76, 118, 56, "Customer")
    box(222, 76, 132, 56, "Agent")
    box(500, 48, 214, 112, "Checks", "Are the details real?", "Does the policy allow it?", "Is a step left to try?", key=True)
    box(812, 48, 140, 46, "Tools")
    box(812, 114, 140, 46, "A person")
    arrow([(150, 104), (218, 104)], both=True)
    arrow([(354, 90), (496, 90)])
    text(425, 81, "change or hand over")
    arrow([(500, 128), (358, 128)], color="warn")
    text(425, 146, "held back, and why", 13, "warn")
    arrow([(714, 71), (808, 71)])
    arrow([(714, 137), (808, 137)])
    text(761, 62, "allowed")

    # Models
    heading(218, "Models")
    box(188, 240, 200, 78, "Conduit gateway", "budgets, fallback, streaming,", "traces. Written in Go")
    box(546, 226, 168, 46, "Small model")
    box(546, 290, 168, 46, "Large model")
    arrow([(288, 136), (288, 236)], both=True)
    arrow([(388, 262), (542, 249)])
    text(465, 243, "first")
    arrow([(388, 296), (542, 313)])
    text(462, 328, "if not good enough")

    # Learning
    heading(398, "Learning")
    box(222, 424, 132, 94, "Kafka", "every request,", "every turn")
    box(438, 412, 156, 54, "Meter", "counts each cost once")
    box(438, 478, 156, 54, "Grader", "checks a sample")
    box(648, 412, 144, 54, "PostgreSQL")
    box(648, 478, 144, 54, "A person", "reviews the doubtful")
    box(840, 478, 112, 54, "Training", "data")
    arrow([(288, 318), (288, 420)])
    arrow([(236, 132), (236, 186), (160, 186), (160, 471), (218, 471)])
    arrow([(354, 452), (434, 440)])
    arrow([(354, 492), (434, 504)])
    arrow([(594, 439), (644, 439)])
    arrow([(594, 505), (644, 505)])
    arrow([(792, 505), (836, 505)])
    arrow([(896, 478), (896, 249), (718, 249)], dashed=True)
    text(886, 366, "next version", anchor="end")

    markers = "".join(
        f"<marker id='{c}{suffix}' viewBox='0 0 10 10' refX='8.5' refY='5' markerWidth='6.5' markerHeight='6.5' orient='{orient}'><path d='M0,0 L10,5 L0,10 z' fill='{t[c]}'/></marker>"
        for c in ("arrow", "warn")
        for suffix, orient in (("", "auto"), ("-back", "auto-start-reverse"))
    )
    label = (
        "The agent's changes and hand-overs pass checks. A gateway asks a small model first. Events flow through Kafka into costs and training data."
    )
    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {W} {H}' width='{W}' height='{H}' role='img' aria-label=\"{escape(label)}\"><defs>{markers}</defs>"
        f"<rect width='{W}' height='{H}' rx='10' fill='{t['bg']}'/>{''.join(out)}</svg>\n"
    )


for mode, theme in THEMES.items():
    Path(__file__).with_name(f"architecture-{mode}.svg").write_text(draw(theme))
