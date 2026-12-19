from __future__ import annotations

import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from fernhill.errors import Unavailable
from fernhill.ports import InProcessCommerce, InProcessHelpdesk
from switchboard.mcp.auth import Principal, mint
from switchboard.tools import AGENT_TOOLS, Toolbox, tool_sink

SECRET = "test-secret-" + "0" * 32


class Flaky:
    """A commerce system that fails `times` calls to one operation, before or after applying them."""

    def __init__(self, inner, operation, times, *, after=False):
        self.inner, self.operation, self.times, self.after = inner, operation, times, after

    def __getattr__(self, name):
        method = getattr(self.inner, name)
        if name != self.operation:
            return method

        async def call(*a, **k):
            if self.times > 0:
                self.times -= 1
                if self.after:
                    await method(*a, **k)
                raise Unavailable()
            return await method(*a, **k)

        return call


@pytest.fixture
async def start(commerce, helpdesk):
    boxes = []

    async def _start(wrap=lambda port: port):
        box = await Toolbox.start(SECRET, commerce=wrap(InProcessCommerce(commerce)), helpdesk=InProcessHelpdesk(helpdesk))
        boxes.append(box)
        return box

    yield _start
    for box in boxes:
        await box.close()


def me(email, **kw):
    return Principal(email=email, conversation_id="conv-1", **kw)


async def test_the_model_is_never_offered_identity_role_or_key(start):
    definitions = await (await start()).definitions()
    assert {d["name"] for d in definitions} == AGENT_TOOLS
    for d in definitions:
        properties = d["parameters"]["properties"]
        assert not properties.keys() & {"requester_email", "email", "role", "actor", "approved_by", "idempotency_key", "ticket_id", "ctx"}
        assert d["parameters"]["required"] == list(properties)


async def test_a_customer_sees_their_own_order_only(start, archetypes, owner):
    box, order_id = await start(), archetypes["returnable"][0]
    assert (await box.call("get_order", {"order_id": order_id}, me(owner(order_id)))).data["id"] == order_id
    other = await box.call("get_order", {"order_id": order_id}, me("stranger@example.com"))
    assert (other.ok, other.error["code"]) == (False, "IDENTITY_NOT_VERIFIED")


async def test_smuggled_arguments_are_rejected(start, commerce, archetypes, owner):
    box, order_id = await start(), archetypes["placed"][0]
    for extra in ({"requester_email": owner(order_id)}, {"role": "specialist"}):
        outcome = await box.call("cancel_order", {"order_id": order_id, **extra}, me("stranger@example.com"))
        assert outcome.error["code"] == "INVALID_CALL"
    assert commerce.raw_order(order_id)["status"] == "placed"


async def test_specialist_tools_do_not_exist_for_the_assistant(start, commerce, archetypes, owner):
    box, order_id = await start(), archetypes["recall_affected"][0]
    refund = {"order_id": order_id, "amount": 10.0, "reason": "recall"}
    assert "Unknown tool" in (await box.call("issue_refund", refund, me(owner(order_id)))).error["message"]
    approved = await box.call("issue_refund", refund, me(owner(order_id), actor="specialist", approver="Dana Whitfield"))
    assert approved.data["approved_by"] == "Dana Whitfield"
    with pytest.raises(ValueError, match="name the person"):
        await box.call("issue_refund", refund, me(owner(order_id), actor="specialist"))


async def test_tokens_are_checked_for_signature_and_server(start):
    box = await start()
    for token in (mint(me("a@example.com"), "commerce", "wrong-secret-" + "0" * 32), mint(me("a@example.com"), "helpdesk", SECRET)):
        transport = StreamableHttpTransport(
            "http://commerce.local/mcp", headers={"Authorization": f"Bearer {token}"}, httpx_client_factory=box._local["commerce"].client
        )
        with pytest.raises(Exception):  # noqa: B017
            async with Client(transport) as client:
                await client.list_tools()


async def test_refusals_carry_a_code_and_a_next_step(start, archetypes, owner):
    order_id = archetypes["processing"][0]
    outcome = await (await start()).call("cancel_order", {"order_id": order_id}, me(owner(order_id)))
    assert outcome.error["code"] == "REQUIRES_SPECIALIST"
    assert outcome.error["requires_specialist"]
    assert "specialist" in outcome.error["next_step"]
    assert outcome.attempts == 1


async def test_transient_failures_are_retried(start, archetypes, owner):
    box = await start(lambda port: Flaky(port, "get_order", 2))
    outcome = await box.call("get_order", {"order_id": archetypes["placed"][0]}, me(owner(archetypes["placed"][0])))
    assert (outcome.ok, outcome.attempts) == (True, 3)


async def test_a_lost_response_does_not_open_two_returns(start, commerce, archetypes, owner):
    """The store applies the return, then the answer is lost. The retry must find the first one."""
    box, order_id = await start(lambda port: Flaky(port, "create_return_request", 1, after=True)), archetypes["returnable"][0]
    args = {"order_id": order_id, "skus": [commerce.raw_order(order_id)["items"][0]["sku"]], "reason": "did_not_fit"}
    outcome = await box.call("create_return_request", args, me(owner(order_id)))
    assert (outcome.ok, outcome.attempts, outcome.replayed) == (True, 2, True)
    assert len(commerce.raw_order(order_id)["returns"]) == 1


async def test_a_system_that_stays_down_is_reported_not_raised(start, archetypes, owner):
    box = await start(lambda port: Flaky(port, "track_order", 99))
    outcome = await box.call("track_order", {"order_id": archetypes["placed"][0]}, me(owner(archetypes["placed"][0])))
    assert (outcome.ok, outcome.error["code"], outcome.attempts) == (False, "UNAVAILABLE", 3)


async def test_helpdesk_calls_use_the_conversations_ticket(start, helpdesk):
    box = await start()
    ticket = (await box.call("create_ticket", {"subject": "Stove", "message": "Is it recalled?"}, me("a@example.com"))).data["ticket_id"]
    mine = me("a@example.com", ticket_id=ticket)
    assert (await box.call("add_message", {"author": "assistant", "body": "Checking."}, mine)).ok
    assert (await box.call("add_message", {"author": "specialist", "body": "Refunded."}, mine)).error["code"] == "INVALID_CALL"
    assert len(helpdesk.get_ticket(ticket)["messages"]) == 2


async def test_calls_are_reported_to_the_trace(start):
    events = []
    token = tool_sink.set(events.append)
    await (await start()).call("search_products", {"query": "tent"}, me("a@example.com"))
    tool_sink.reset(token)
    assert [e["type"] for e in events] == ["tool.started", "tool.finished"]
    assert events[0]["call_id"] == events[1]["call_id"]
