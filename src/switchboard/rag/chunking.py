"""Split the policy documents into retrievable chunks.

One chunk per `##` section. Policy sections are short and each states one rule, so the
section is the natural unit: a table or a numbered procedure stays whole, and a citation can
point at "Returns and Exchanges, Return window" instead of at characters 1200 to 1700.

Chunk ids are stable (`returns-and-exchanges#return-window`), which is what lets the eval set
name the passage that answers a question and keep naming it after the text is edited.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

KB_DIR = Path(__file__).resolve().parents[3] / "data" / "kb"
MAX_WORDS = 260


@dataclass(frozen=True)
class Chunk:
    id: str
    doc_id: str
    doc_title: str
    section: str
    category: str
    last_updated: str
    text: str

    @property
    def heading(self) -> str:
        return f"{self.doc_title} > {self.section}"

    @property
    def indexed_text(self) -> str:
        """What gets embedded and keyword-indexed: the section with its document title in front.

        "Add 3 business days" means nothing without knowing it sits under Shipping and Delivery,
        Alaska and Hawaii. Putting the heading path in front gives the retriever that context for
        free, with no model call.
        """
        return f"{self.heading}\n\n{self.text}"


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def parse_front_matter(raw: str) -> tuple[dict[str, str], str]:
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.DOTALL)
    if not match:
        raise ValueError("document has no front matter")
    meta = dict(line.split(": ", 1) for line in match.group(1).splitlines() if ": " in line)
    return meta, match.group(2)


def _split_long(text: str) -> list[str]:
    """Break an over-long section on paragraph boundaries. Tables and lists stay with their lead-in."""
    paragraphs = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    parts: list[str] = []
    current: list[str] = []
    for paragraph in paragraphs:
        if current and sum(len(p.split()) for p in current) + len(paragraph.split()) > MAX_WORDS:
            parts.append("\n\n".join(current))
            current = []
        current.append(paragraph)
    if current:
        parts.append("\n\n".join(current))
    return parts


def chunk_document(raw: str) -> list[Chunk]:
    meta, body = parse_front_matter(raw)
    title = meta["title"]
    chunks: list[Chunk] = []
    sections = re.split(r"^## +(.+)$", body, flags=re.MULTILINE)
    # sections[0] is whatever precedes the first "##": the "# Title" line and any intro.
    intro = re.sub(r"^# .+$", "", sections[0], flags=re.MULTILINE).strip()
    pairs = ([("Overview", intro)] if intro else []) + list(zip(sections[1::2], sections[2::2], strict=True))
    for section, text in pairs:
        section, text = section.strip(), text.strip()
        parts = _split_long(text) if len(text.split()) > MAX_WORDS else [text]
        for n, part in enumerate(parts):
            suffix = f"-{n + 1}" if len(parts) > 1 else ""
            chunks.append(
                Chunk(
                    id=f"{meta['id']}#{slugify(section)}{suffix}",
                    doc_id=meta["id"],
                    doc_title=title,
                    section=section,
                    category=meta.get("category", ""),
                    last_updated=meta.get("last_updated", ""),
                    text=part,
                )
            )
    return chunks


def load_chunks(kb_dir: Path = KB_DIR) -> list[Chunk]:
    chunks = [chunk for path in sorted(kb_dir.glob("*.md")) for chunk in chunk_document(path.read_text())]
    ids = [c.id for c in chunks]
    if len(ids) != len(set(ids)):
        raise ValueError(f"duplicate chunk ids: {sorted({i for i in ids if ids.count(i) > 1})}")
    return chunks
