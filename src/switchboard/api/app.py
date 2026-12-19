"""HTTP endpoints over the runtime.

A run executes in the background and writes its events to the store. The event stream only reads
that store, so closing the browser never stops a run, several people can watch the same one, and a
dropped connection picks up where it left off (`Last-Event-ID`).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from switchboard.api.limits import RateLimitMiddleware, TokenBucket
from switchboard.config import ROOT, get_settings
from switchboard.evals.metrics import percentile
from switchboard.mcp.auth import Principal
from switchboard.runtime import NotDecidable, Runtime

RESULTS = ROOT / "data" / "evals" / "results"
KEEP_ALIVE_S = 15


class NewConversation(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    message: str = Field(min_length=1, max_length=20_000)
    channel: Literal["chat", "email"] = "chat"


class NewMessage(BaseModel):
    message: str = Field(min_length=1, max_length=20_000)


class DecisionIn(BaseModel):
    specialist: str = Field(min_length=1, max_length=80)
    decision: Literal["approve", "reply"]
    reply: str | None = Field(default=None, max_length=5_000)
    amount: float | None = None


def _runtime(request: Request) -> Runtime:
    return request.app.state.runtime


RuntimeDep = Annotated[Runtime, Depends(_runtime)]


def _found(item, what: str):
    if item is None:
        raise HTTPException(404, f"There is no {what} with this id.")
    return item


def create_app(runtime: Runtime | None = None, *, results_dir: Path = RESULTS, burst: int = 30, per_minute: float | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.runtime = runtime or await Runtime.create()
        await app.state.runtime.resume_incomplete()
        yield
        if runtime is None:
            await app.state.runtime.close()

    app = FastAPI(title="Switchboard", lifespan=lifespan)
    app.add_middleware(RateLimitMiddleware, bucket=TokenBucket(burst, per_minute or get_settings().rate_per_minute))
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000"], allow_methods=["GET", "POST"], allow_headers=["content-type"])

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, e: HTTPException) -> JSONResponse:
        return JSONResponse({"error": {"message": e.detail}}, e.status_code)

    @app.exception_handler(NotDecidable)
    async def not_decidable(_: Request, e: NotDecidable) -> JSONResponse:
        return JSONResponse({"error": {"message": str(e)}}, 422)

    @app.get("/api/health")
    async def health(rt: RuntimeDep) -> dict:
        model = rt.services.model
        return {
            "status": "ok",
            "mode": model.mode,
            "model": model.settings.agent_model if model.mode != "stub" else "stub",
            "spent_usd": round(model.ledger.spent(), 4),
            "budget_usd": model.ledger.budget_usd,
        }

    # ---- conversations -----------------------------------------------------------------

    @app.get("/api/conversations")
    async def list_conversations(rt: RuntimeDep, status: str | None = None) -> list[dict]:
        return rt.store.conversations(status)

    @app.post("/api/conversations", status_code=202)
    async def new_conversation(body: NewConversation, rt: RuntimeDep) -> dict:
        conversation_id, run_id = rt.start_turn(body.email, body.message, channel=body.channel)
        return {"conversation_id": conversation_id, "run_id": run_id}

    @app.get("/api/conversations/{conversation_id}")
    async def get_conversation(conversation_id: str, rt: RuntimeDep) -> dict:
        conversation = _found(rt.store.conversation(conversation_id), "conversation")
        pending = rt.store.approvals("pending", conversation_id)
        return {
            "conversation": conversation,
            "messages": rt.store.messages(conversation_id),
            "runs": [{k: r[k] for k in ("id", "turn", "status", "started_at")} for r in reversed(rt.store.runs(conversation_id))],
            "approval": pending[0] if pending else None,
            "customer": await _customer(rt, conversation["email"]),
        }

    @app.post("/api/conversations/{conversation_id}/messages", status_code=202)
    async def new_message(conversation_id: str, body: NewMessage, rt: RuntimeDep) -> dict:
        conversation = _found(rt.store.conversation(conversation_id), "conversation")
        _, run_id = rt.start_turn(conversation["email"], body.message, conversation_id)
        return {"run_id": run_id}

    # ---- runs --------------------------------------------------------------------------

    @app.get("/api/runs")
    async def list_runs(rt: RuntimeDep, limit: int = 100) -> list[dict]:
        rows = []
        for run in rt.store.runs(limit=min(limit, 500)):
            record = run["record"] or {}
            rows.append(
                {k: run[k] for k in ("id", "conversation_id", "turn", "status", "started_at")}
                | {"message": run["input"]["message"][:140]}
                | {k: record.get(k) for k in ("outcome", "duration_ms", "cost_usd")}
            )
        return rows

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str, rt: RuntimeDep) -> dict:
        return _found(rt.store.run(run_id), "run")

    @app.get("/api/runs/{run_id}/events.json")
    async def run_events(run_id: str, rt: RuntimeDep) -> list[dict]:
        _found(rt.store.run(run_id), "run")
        return rt.store.events(run_id)

    @app.get("/api/runs/{run_id}/events")
    async def stream_events(run_id: str, rt: RuntimeDep, last_event_id: Annotated[int, Header()] = 0) -> StreamingResponse:
        _found(rt.store.run(run_id), "run")
        headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        return StreamingResponse(_sse(rt.store.follow(run_id, last_event_id)), media_type="text/event-stream", headers=headers)

    # ---- approvals ---------------------------------------------------------------------

    @app.get("/api/approvals")
    async def list_approvals(rt: RuntimeDep, status: str | None = "pending") -> list[dict]:
        return rt.store.approvals(status)

    @app.post("/api/approvals/{approval_id}/decision")
    async def decide(approval_id: str, body: DecisionIn, rt: RuntimeDep) -> dict:
        _found(rt.store.approval(approval_id), "approval")
        return await rt.decide(approval_id, **body.model_dump())

    # ---- knowledge, numbers --------------------------------------------------------------

    @app.get("/api/passages/{passage_id:path}")
    async def passage(passage_id: str, rt: RuntimeDep) -> dict:
        chunk = _found(next((c for c in rt.services.retriever.chunks if c.id == passage_id), None), "passage")
        return {"id": chunk.id, "title": chunk.doc_title, "section": chunk.section, "text": chunk.text, "last_updated": chunk.last_updated}

    @app.get("/api/stats")
    async def stats(rt: RuntimeDep) -> dict:
        records = [r["record"] for r in rt.store.runs(limit=10_000) if r["record"]]
        conversations = {r["conversation_id"] for r in records}
        handed_over = {r["conversation_id"] for r in records if r["escalation"]}
        durations = [r["duration_ms"] for r in records]
        return {
            "conversations": len(conversations),
            "messages": len(records),
            "automated_share": 1 - len(handed_over) / len(conversations) if conversations else None,
            "waiting_for_specialist": len(rt.store.approvals("pending")),
            "p50_ms": percentile(durations, 50) if durations else None,
            "p95_ms": percentile(durations, 95) if durations else None,
            "cost_per_conversation": sum(r["cost_usd"] for r in records) / len(conversations) if conversations else None,
        }

    @app.get("/api/evals")
    def evals() -> dict:  # not async: it reads files, so it runs in a worker thread
        """Every published result file, newest first, plus the retrieval comparison."""
        runs = [json.loads(p.read_text()) for p in results_dir.glob("run-*.json")] if results_dir.exists() else []
        retrieval = results_dir / "retrieval.json"
        return {
            "runs": sorted(runs, key=lambda r: r["created_at"], reverse=True),
            "retrieval": json.loads(retrieval.read_text()) if retrieval.exists() else None,
        }

    return app


async def _sse(events: AsyncIterator[dict]) -> AsyncIterator[str]:
    """Server-sent events, with a comment now and then so that proxies keep a quiet stream open."""
    pending = asyncio.ensure_future(anext(events, None))
    try:
        while True:
            done, _ = await asyncio.wait({pending}, timeout=KEEP_ALIVE_S)
            if not done:
                yield ": waiting\n\n"
                continue
            event = pending.result()
            if event is None:
                return
            yield f"id: {event['seq']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            pending = asyncio.ensure_future(anext(events, None))
    finally:
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
        await events.aclose()


async def _customer(rt: Runtime, email: str) -> dict:
    """The operator's side panel. Read through the same tools as the agent, so both see the same store wherever it runs."""
    me = Principal(email, "operator-view")
    call = rt.services.tools.call
    context, loyalty, orders = await asyncio.gather(
        call("get_customer_context", {}, me), call("get_loyalty_status", {}, me), call("find_orders", {"limit": 5}, me)
    )
    contact = (context.data or {}).get("contact")
    return {
        "email": email,
        "name": f"{contact['first_name']} {contact['last_name']}" if contact else None,
        "since": contact["created_at"] if contact else None,
        "loyalty": loyalty.data,
        "orders": (orders.data or {}).get("orders", []),
        "notes": (context.data or {}).get("notes", []),
        "memory": rt.services.memory.recall(email),
    }
