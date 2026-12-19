from __future__ import annotations

import json

import httpx
import pytest

from fernhill.ports import InProcessCommerce, InProcessHelpdesk
from switchboard.agents.stubs import STUBS
from switchboard.api import create_app
from switchboard.config import Settings
from switchboard.llm import ModelClient
from switchboard.rag.retriever import Retriever
from switchboard.runtime import Runtime


@pytest.fixture
async def api(tmp_path, commerce, helpdesk):
    settings = Settings(llm_mode="stub", data_dir=tmp_path)
    runtime = await Runtime.create(
        settings=settings,
        commerce=InProcessCommerce(commerce),
        helpdesk=InProcessHelpdesk(helpdesk),
        model=ModelClient(settings, stubs=STUBS),
        retriever=Retriever(dense_weight=0),
    )
    app = create_app(runtime, results_dir=tmp_path / "results", burst=8, per_minute=1)
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api") as client:
        client.runtime = runtime
        yield client
    await runtime.close()


async def say(api, email, message):
    return (await api.post("/api/conversations", json={"email": email, "message": message})).json()


async def stream(api, run_id, **headers):
    body = (await api.get(f"/api/runs/{run_id}/events", headers=headers)).text
    return [json.loads(line[6:]) for line in body.split("\n") if line.startswith("data: ")]


async def test_a_conversation_from_message_to_reply(api, archetypes, owner):
    order_id = archetypes["shipped_on_track"][0]
    started = await say(api, owner(order_id), f"Where is {order_id}?")
    events = await stream(api, started["run_id"])
    assert (events[0]["type"], events[-1]["type"]) == ("run.started", "run.finished")
    view = (await api.get(f"/api/conversations/{started['conversation_id']}")).json()
    assert [m["role"] for m in view["messages"]] == ["customer", "assistant"]
    assert view["customer"]["orders"]
    assert (await api.get("/api/conversations")).json()[0]["last_run_id"] == started["run_id"]
    assert (await api.get("/api/runs")).json()[0]["outcome"] == "answered"
    assert (await api.get("/api/stats")).json()["automated_share"] == 1.0


async def test_a_dropped_stream_continues_where_it_stopped(api):
    run_id = (await say(api, "new@example.com", "Do gift cards expire?"))["run_id"]
    everything = await stream(api, run_id)
    assert await stream(api, run_id, **{"Last-Event-ID": "4"}) == everything[4:]
    assert (await api.get(f"/api/runs/{run_id}/events.json")).json() == everything


async def test_an_approval_is_listed_decided_and_gone(api, commerce, archetypes, owner):
    order_id = archetypes["recall_affected"][0]
    started = await say(api, owner(order_id), f"My stove from {order_id} was recalled")
    await api.runtime.wait(started["run_id"])
    (approval,) = (await api.get("/api/approvals")).json()
    url = f"/api/approvals/{approval['id']}/decision"
    assert (await api.post(url, json={"specialist": "Dana", "decision": "approve", "amount": 999})).status_code == 422
    assert (await api.post(url, json={"specialist": "Dana", "decision": "approve"})).json()["status"] == "decided"
    assert (await api.get("/api/approvals")).json() == []
    assert commerce.raw_order(order_id)["refunds"][0]["amount"] == 149.0


async def test_errors_and_limits(api):
    for path in ("/api/conversations/x", "/api/runs/x", "/api/runs/x/events", "/api/passages/x"):
        assert (await api.get(path)).status_code == 404
    assert (await api.post("/api/conversations", json={"email": "nope", "message": "hi"})).status_code == 422
    codes = [(await api.post("/api/conversations", json={"email": "nope", "message": "hi"})).status_code for _ in range(8)]
    assert codes[-1] == 429


async def test_health_evals_and_passages(api):
    assert (await api.get("/api/health")).json()["mode"] == "stub"
    assert (await api.get("/api/evals")).json() == {"runs": [], "retrieval": None}
    assert "never expire" in (await api.get("/api/passages/gift-cards%23expiry-and-fees")).json()["text"]
