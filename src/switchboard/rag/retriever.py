"""Find the policy passages that answer a customer's question.

A search takes several phrasings: the customer's own words, plus the queries the triage step
wrote in the store's vocabulary. Each phrasing is ranked by embedding similarity and by keywords
(BM25), and weighted reciprocal rank fusion merges the rankings.

Every part was chosen by measurement on data/evals/retrieval (`python -m switchboard.evals.retrieval`
prints the comparison). The extra phrasings matter most: customers write "can I swap my boots",
typos and Spanish, and the policy says "exchange". A cross-encoder reranker, the usual next step,
was slower and made the ranking worse on this corpus, so there is none.

The retriever does not decide whether a question can be answered. No score separated answerable
from unanswerable questions, so the answering step decides, and has to quote its evidence.

The index is a NumPy matrix in memory. With 106 passages an exact search takes microseconds and
a vector database would be one more service to run. Past roughly 100,000 passages, or once
several processes must share writes, pgvector would be the next step.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

import bm25s
import numpy as np
from fastembed import TextEmbedding

from switchboard.config import get_settings
from switchboard.rag.chunking import Chunk, load_chunks

EMBEDDER = "BAAI/bge-base-en-v1.5"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "  # the model was trained with it; fastembed does not add it
RRF_K = 60
BM25_WEIGHT = 0.3  # keywords break ties; at equal weight they pull in passages that merely share a word
DEPTH = 20


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float  # fusion score: useful for ordering, not a probability
    dense_rank: int | None  # best rank over all phrasings
    bm25_rank: int | None


@dataclass(frozen=True)
class Retrieval:
    queries: list[str]
    hits: list[Hit]  # best first
    latency_ms: float


def fuse(rankings: Sequence[tuple[Sequence[int], float]], k: int = RRF_K) -> list[tuple[int, float]]:
    """Weighted reciprocal rank fusion: an item scores weight / (k + rank) in every ranking that contains it."""
    scores: dict[int, float] = {}
    for ranking, weight in rankings:
        for rank, item in enumerate(ranking, 1):
            scores[item] = scores.get(item, 0.0) + weight / (k + rank)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))


class Retriever:
    def __init__(self, chunks: list[Chunk] | None = None, *, embedder: str = EMBEDDER, dense_weight: float = 1.0, bm25_weight: float = BM25_WEIGHT):
        self.chunks = chunks or load_chunks()
        self.embedder, self.dense_weight, self.bm25_weight = embedder, dense_weight, bm25_weight
        self._lock = threading.Lock()  # searches run in worker threads and share one ONNX session
        self._model: TextEmbedding | None = None
        self._bm25 = bm25s.BM25()
        self._bm25.index(_tokens([c.indexed_text for c in self.chunks]), show_progress=False)
        self._vectors = self._load_vectors() if dense_weight else None

    def _embed(self, texts: list[str]) -> np.ndarray:
        if self._model is None:
            self._model = TextEmbedding(self.embedder, cache_dir=str(get_settings().data_dir / "models"))
        vectors = np.array(list(self._model.embed(texts)), dtype=np.float32)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    def _load_vectors(self) -> np.ndarray:
        """Passage embeddings, cached on disk under a hash of the model and the texts."""
        texts = [c.indexed_text for c in self.chunks]
        digest = hashlib.sha256("\x00".join([self.embedder, *texts]).encode()).hexdigest()[:16]
        path = get_settings().data_dir / "index" / f"{digest}.npy"
        if path.exists():
            return np.load(path)
        vectors = self._embed(texts)
        path.parent.mkdir(parents=True, exist_ok=True)
        np.save(path, vectors)
        return vectors

    def _keyword_rankings(self, queries: list[str]) -> list[list[int]]:
        rankings = []
        for tokens in _tokens(queries):
            if not tokens:
                continue
            ids, scores = self._bm25.retrieve([tokens], k=min(DEPTH, len(self.chunks)), show_progress=False)
            rankings.append([int(i) for i, s in zip(ids[0], scores[0], strict=True) if s > 0])
        return rankings

    def search(self, queries: str | Sequence[str], k: int | None = None) -> Retrieval:
        started = time.perf_counter()
        queries = list(dict.fromkeys(q.strip() for q in ([queries] if isinstance(queries, str) else queries) if q.strip()))
        dense: list[list[int]] = []
        with self._lock:
            if self._vectors is not None and queries:
                similarity = self._embed([QUERY_PREFIX + q for q in queries]) @ self._vectors.T
                dense = [[int(i) for i in np.argsort(-row)[:DEPTH]] for row in similarity]
            keyword = self._keyword_rankings(queries) if self.bm25_weight else []
        fused = fuse([(r, self.dense_weight) for r in dense] + [(r, self.bm25_weight) for r in keyword])
        hits = [Hit(self.chunks[i], round(score, 5), _best_rank(dense, i), _best_rank(keyword, i)) for i, score in fused]
        return Retrieval(queries, hits[: k or get_settings().retrieval_k], round((time.perf_counter() - started) * 1000, 1))


def _best_rank(rankings: list[list[int]], item: int) -> int | None:
    return min((r.index(item) + 1 for r in rankings if item in r), default=None)


def _tokens(texts: list[str]) -> list[list[str]]:
    return bm25s.tokenize(texts, stopwords="en", stemmer=_stem, return_ids=False, show_progress=False)


def _stem(tokens: list[str]) -> list[str]:
    """Strip common endings, so "returns" matches "return". Enough for a light keyword signal."""
    stems = []
    for token in tokens:
        for ending in ("ies", "ing", "ed", "es", "s"):
            if token.endswith(ending) and len(token) - len(ending) >= 3:
                token = token[: -len(ending)] + ("y" if ending == "ies" else "")
                break
        stems.append(token)
    return stems


@lru_cache
def get_retriever() -> Retriever:
    return Retriever()
