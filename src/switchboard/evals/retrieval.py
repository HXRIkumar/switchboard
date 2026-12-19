"""Compare ways of finding the right policy, and check when the assistant says it does not know.

    python -m switchboard.evals.retrieval [--publish]

The phrasings come from the real triage step, so this measures the search as it runs in production.
The table is computed on the `test` half, but the method was chosen while looking at all the queries,
so it compares methods fairly and does not predict how new questions will fare.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
from collections.abc import Callable
from datetime import UTC, datetime

import yaml
from fastembed.rerank.cross_encoder import TextCrossEncoder

from switchboard.agents import prompts
from switchboard.agents.graph import answer_from_policies, conversation_block, user
from switchboard.agents.schemas import Triage
from switchboard.config import ROOT, get_settings
from switchboard.evals.metrics import hit_at, reciprocal_rank, wilson
from switchboard.evals.run import RESULTS
from switchboard.llm import ModelClient
from switchboard.rag.retriever import Retriever

QUERIES = ROOT / "data" / "evals" / "retrieval" / "queries.yaml"
RERANKER = "Xenova/ms-marco-MiniLM-L-6-v2"


async def phrasings(model: ModelClient, query: str) -> list[str]:
    block = conversation_block({"history": [], "message": query})
    done = await model.complete("triage", instructions=prompts.TRIAGE, input=[user(block)], schema=Triage)
    return done.parsed.search_queries[:2]


async def main(publish: bool) -> None:
    model = ModelClient()
    queries = yaml.safe_load(QUERIES.read_text())
    gate = asyncio.Semaphore(8)

    async def limited(work):
        async with gate:
            return await work

    written = await asyncio.gather(*[limited(phrasings(model, q["query"])) for q in queries])
    extra = {q["id"]: w for q, w in zip(queries, written, strict=True)}

    full = Retriever()
    reranker = TextCrossEncoder(RERANKER, cache_dir=str(get_settings().data_dir / "models"))

    def reranked(query: str, rest: list[str]) -> list[str]:
        hits = full.search([query, *rest], 20).hits
        scores = list(reranker.rerank(query, [h.chunk.indexed_text for h in hits]))
        return [hits[i].chunk.id for i in sorted(range(len(hits)), key=lambda i: -scores[i])]

    def using(retriever: Retriever, with_rest: bool) -> Callable[[str, list[str]], list[str]]:
        return lambda query, rest: [h.chunk.id for h in retriever.search([query, *(rest if with_rest else [])], 20).hits]

    arms = [
        ("Keywords only", "BM25 on the customer's words", using(Retriever(dense_weight=0, bm25_weight=1), False)),
        ("Embeddings only", "the customer's words", using(Retriever(bm25_weight=0), False)),
        ("Both, equal weight", "the usual hybrid", using(Retriever(bm25_weight=1), False)),
        ("Both, plus a reranker", "cross-encoder over the top 20, with the added phrasings", reranked),
        ("Both, plus model phrasings", "what runs in production: keywords at 0.3", using(full, True)),
    ]
    held_out = [q for q in queries if q["split"] == "test" and q["gold"]]
    table = []
    for name, note, search in arms:
        search("warm up", [])
        ranked, times = [], []
        for q in held_out:
            started = asyncio.get_running_loop().time()
            ranked.append(search(q["query"], extra[q["id"]]))
            times.append((asyncio.get_running_loop().time() - started) * 1000)
        pairs = list(zip(ranked, (q["gold"] for q in held_out), strict=True))
        hits = {f"hit_{k}": sum(hit_at(r, g, k) for r, g in pairs) / len(pairs) for k in (1, 3, 5)}
        row = {
            "name": name,
            "note": note,
            **hits,
            "mrr": statistics.mean(reciprocal_rank(r, g) for r, g in pairs),
            "p50_ms": statistics.median(times),
        }
        table.append(row)
        print(f"{name:28s} @1 {hits['hit_1']:.2f}  @3 {hits['hit_3']:.2f}  @5 {hits['hit_5']:.2f}  mrr {row['mrr']:.2f}  {row['p50_ms']:.0f} ms")

    async def answers(q: dict) -> bool:
        state = {"history": [], "message": q["query"], "customer": {}, "triage": {"search_queries": extra[q["id"]]}}
        return (await answer_from_policies(model, full, get_settings().retrieval_k, state))["policy_answer"]["answerable"]

    test = [q for q in queries if q["split"] == "test"]
    answered = await asyncio.gather(*[limited(answers(q)) for q in test])
    known = [a for q, a in zip(test, answered, strict=True) if q["gold"]]
    unknown = [a for q, a in zip(test, answered, strict=True) if not q["gold"]]
    knowing = {
        "answered_when_it_could": {"value": sum(known) / len(known), "n": len(known), "range": wilson(sum(known), len(known))},
        "declined_when_it_should": {
            "value": 1 - sum(unknown) / len(unknown),
            "n": len(unknown),
            "range": wilson(len(unknown) - sum(unknown), len(unknown)),
        },
    }
    for name, m in knowing.items():
        print(f"{name}: {m['value']:.2f} of {m['n']}  [{m['range'][0]:.2f}, {m['range'][1]:.2f}]")
    print("wrong:", [q["query"] for q, a in zip(test, answered, strict=True) if a != bool(q["gold"])])
    if publish:
        RESULTS.mkdir(parents=True, exist_ok=True)
        result = {"created_at": datetime.now(UTC).isoformat(timespec="seconds"), "queries": len(held_out), "arms": table, "knowing": knowing}
        (RESULTS / "retrieval.json").write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true")
    asyncio.run(main(parser.parse_args().publish))
