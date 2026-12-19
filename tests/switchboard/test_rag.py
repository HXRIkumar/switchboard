from __future__ import annotations

import pytest

from switchboard.rag.chunking import chunk_document, load_chunks
from switchboard.rag.retriever import Retriever, fuse


@pytest.fixture(scope="module")
def keywords():
    """Keyword search alone: needs no model download."""
    return Retriever(dense_weight=0)


def test_chunks_have_unique_stable_ids_and_carry_their_heading():
    chunks = {c.id: c for c in load_chunks()}
    window = chunks["returns-and-exchanges#return-window"]
    assert len(chunks) == 106
    assert window.indexed_text.startswith("Returns and Exchanges > Return window")
    assert "45 days" in window.text


def test_long_sections_are_split_on_paragraphs():
    body = "\n\n".join(" ".join([f"w{n}"] * 100) for n in range(5))
    chunks = chunk_document(f"---\nid: x\ntitle: X\n---\n\n# X\n\n## Long\n\n{body}\n")
    assert [c.id for c in chunks] == ["x#long-1", "x#long-2", "x#long-3"]


def test_fusion_adds_weighted_reciprocal_ranks():
    fused = dict(fuse([([1, 2], 1.0), ([2, 3], 0.5)], k=60))
    assert fused[2] == pytest.approx(1 / 62 + 0.5 / 61)
    assert max(fused, key=fused.get) == 2


def test_keyword_search_finds_an_exact_term(keywords):
    assert keywords.search("Emberlight stove recall").hits[0].chunk.id.startswith("product-safety-and-recalls#active-recall")


def test_empty_and_unknown_queries_return_nothing(keywords):
    assert keywords.search("").hits == []
    assert keywords.search("zzxqv").hits == []


def test_a_second_phrasing_brings_in_the_passage_the_first_one_missed(keywords):
    words = "can I swap my boots for a bigger pair"
    target = "returns-and-exchanges#exchanges"
    assert target not in [h.chunk.id for h in keywords.search(words).hits]
    assert target in [h.chunk.id for h in keywords.search([words, "free size exchange per order"]).hits]


@pytest.mark.models
def test_embeddings_find_a_paraphrase_and_are_cached_on_disk(tmp_path, monkeypatch):
    retriever = Retriever()
    assert "gift-cards#expiry-and-fees" in [h.chunk.id for h in retriever.search("does a gift voucher run out").hits]
    monkeypatch.setattr(Retriever, "_embed", lambda *_: pytest.fail("embedded again"))
    Retriever()
