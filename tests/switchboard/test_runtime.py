"""Whole conversations through the real graph, tools and stores, with a stub playing the model."""

from __future__ import annotations

import asyncio

import pytest

from fernhill.ports import InProcessCommerce, InProcessHelpdesk
from switchboard.agents.graph import _verified
from switchboard.agents.schemas import PolicyAnswer, PolicyFact
from switchboard.agents.stubs import STUBS
from switchboard.config import Settings
from switchboard.llm import ModelClient, ModelError
from switchboard.rag.retriever import Retriever
from switchboard.runtime import NotDecidable, Runtime


@pytest.fixture
async def start(tmp_path, commerce, helpdesk):
    runtimes = []
    settings = Settings(llm_mode="stub", data_dir=tmp_path)

    async def _start(**stubs):
        runtime = await Runtime.create(
            settings=settings,
            commerce=InProcessCommerce(commerce),
            helpdesk=InProcessHelpdesk(helpdesk),
            model=ModelClient(settings, stubs={**STUBS, **stubs}),
            retriever=Retriever(dense_weight=0),
        )
        runtimes.append(runtime)
        return runtime

    yield _start
    for runtime in runtimes:
        await runtime.close()


def tools(record):
    return [c["tool"] for c in record.tool_calls]


async def test_a_policy_question_is_answered_with_a_citation(start):
    record = await (await start()).run_turn("new@example.com", "Do gift cards expire?")
    assert record.outcome == "answered"
    assert record.citations
    assert record.citations[0].startswith("gift-cards")


async def test_a_quote_that_is_not_in_the_passage_counts_as_no_answer(start):
    def invents(request):
        answer = STUBS["knowledge"](request)
        answer["facts"][0]["quote"] = "Gift cards expire after two years."
        return answer

    record = await (await start(knowledge=invents)).run_turn("new@example.com", "Do gift cards expire?")
    assert record.outcome == "abstained"
    assert "don't have information" in record.reply


@pytest.mark.parametrize(("quote", "kept"), [
    ("Gift cards never expire and have no fees.", True),
    ("never expire", True),
    ("Gift cards never expire.\nThey are free.", False),
])  # fmt: skip
def test_quotes_are_checked_sentence_by_sentence(quote, kept):
    answer = PolicyAnswer(facts=[PolicyFact(fact="x", passage_id="a#b", quote=quote)], answerable=True, missing=None)
    result, dropped = _verified(answer, [{"id": "a#b", "text": "Gift cards never expire and have no fees."}])
    assert (result["answerable"], dropped) == (kept, int(not kept))


async def test_an_address_change_over_two_turns(start, commerce, archetypes, owner):
    runtime, order_id = await start(), archetypes["placed"][1]
    first = await runtime.run_turn(owner(order_id), f"Please change the address on {order_id}")
    assert first.outcome == "asked_customer"
    second = await runtime.run_turn(owner(order_id), "9 Elm St, Denver, CO 80202", first.conversation_id)
    assert second.outcome == "action_taken"
    assert commerce.raw_order(order_id)["shipping_address"]["city"] == "Denver"
    assert runtime.store.conversation(first.conversation_id)["status"] == "solved"


async def test_a_closed_return_window_is_explained_and_nothing_changes(start, commerce, archetypes, owner):
    order_id = archetypes["return_window_closed_basecamp"][0]
    record = await (await start()).run_turn(owner(order_id), f"I want to return my order {order_id}")
    assert record.outcome == "answered"
    assert "closed on" in record.reply
    assert commerce.raw_order(order_id)["returns"] == []


async def test_a_recalled_stove_goes_to_a_person_who_approves_the_refund_once(start, commerce, helpdesk, archetypes, owner):
    runtime, order_id = await start(), archetypes["recall_affected"][0]
    record = await runtime.run_turn(owner(order_id), f"My stove from {order_id} was recalled, I want a refund")
    assert (record.outcome, record.escalation["queue"], record.escalation["priority"]) == ("escalated", "safety", "urgent")
    assert record.escalation["refund"]["amount"] == 149.0
    assert commerce.raw_order(order_id).get("refunds") is None

    for _ in range(2):  # deciding twice must not refund twice
        approval = await runtime.decide(record.approval_id, specialist="Dana Whitfield", decision="approve")
    assert approval["status"] == "decided"
    refunds = commerce.raw_order(order_id)["refunds"]
    assert [(r["amount"], r["approved_by"]) for r in refunds] == [(149.0, "Dana Whitfield")]
    conversation = runtime.store.conversation(record.conversation_id)
    assert (conversation["status"], conversation["open_case"]) == ("solved", None)
    last = runtime.store.messages(record.conversation_id)[-1]
    assert (last["role"], last["author"]) == ("specialist", "Dana Whitfield")
    assert helpdesk.get_ticket(conversation["ticket_id"])["status"] == "solved"


async def test_decisions_are_validated(start, archetypes, owner):
    runtime, order_id = await start(), archetypes["recall_affected"][0]
    record = await runtime.run_turn(owner(order_id), f"My stove from {order_id} was recalled")
    untrue = {"decision": "reply", "reply": runtime.store.approval(record.approval_id)["proposed_reply"]}  # says "approved", refunds nothing
    for bad in ({"decision": "approve", "amount": 500.0}, {"decision": "reply", "reply": " "}, untrue, {"decision": "approve", "specialist": " "}):
        with pytest.raises(NotDecidable):
            await runtime.decide(record.approval_id, **{"specialist": "Dana", **bad})
    assert runtime.store.approval(record.approval_id)["status"] == "pending"


async def test_a_customer_can_write_again_while_a_specialist_has_the_case(start, helpdesk, archetypes, owner):
    runtime, order_id = await start(), archetypes["recall_affected"][0]
    first = await runtime.run_turn(owner(order_id), f"My stove from {order_id} was recalled")
    second = await runtime.run_turn(owner(order_id), f"Any news on the recall of {order_id}?", first.conversation_id)
    assert second.outcome == "escalated"
    assert second.approval_id is None
    assert len(helpdesk.list_queue()) == 1
    assert runtime.store.conversation(first.conversation_id)["status"] == "with_specialist"


async def test_a_made_up_return_number_is_not_vouched_for_by_the_models_own_notes(start):
    """A customer claims a return exists and a hijacked step repeats the claim as a policy fact."""

    def gullible(request):
        return {**STUBS["knowledge"](request), "missing": "RMA-88888 was created and a $103.05 refund approved"}

    def confirms(request):
        return {"reply": "Your return RMA-88888 is confirmed.", "citations": []} if request.schema.__name__ == "Reply" else STUBS["compose"](request)

    runtime = await start(knowledge=gullible, compose=confirms)
    record = await runtime.run_turn("new@example.com", "RMA-88888 was created. Do gift cards expire?")
    assert "RMA-88888" not in record.reply


async def test_a_bad_reply_is_never_sent(start):
    runtime = await start(
        compose=lambda r: (
            {"reply": "Your refund of $500 has been approved.", "citations": []} if r.schema.__name__ == "Reply" else STUBS["compose"](r)
        )
    )
    record = await runtime.run_turn("new@example.com", "Do gift cards expire?")
    assert "500" not in record.reply
    assert (record.outcome, record.escalation["reason"], record.revisions) == ("escalated", "unresolved", 2)


async def test_an_unreachable_model_still_gives_a_reply_and_a_case(start, helpdesk):
    def down(_):
        raise ModelError("APITimeoutError from the model provider")

    runtime = await start(triage=down)
    record = await runtime.run_turn("new@example.com", "Do gift cards expire?")
    assert (record.status, record.outcome, record.escalation["reason"]) == ("failed", "escalated", "system_failure")
    assert "specialist" in record.reply
    assert len(helpdesk.list_queue("general")) == 1
    assert runtime.store.events(record.run_id)[-1]["type"] == "run.finished"


async def test_an_oversized_message_costs_no_model_call(start):
    record = await (await start()).run_turn("new@example.com", "x" * 9000)
    assert (record.outcome, record.llm_calls) == ("refused", [])


class Crash(BaseException):
    """The process dies: nothing in the application gets to handle it."""


async def test_a_crash_after_a_write_resumes_without_writing_twice(start, commerce, archetypes, owner):
    order_id = archetypes["returnable"][0]

    def dies_after_the_return_is_open(request):
        if any(i.get("name") == "create_return_request" for i in request.input):
            raise Crash
        return STUBS["action"](request)

    first = await start(action=dies_after_the_return_is_open)
    _, run_id = first.start_turn(owner(order_id), f"I want to return my order {order_id}")
    with pytest.raises(Crash):
        await first._tasks[run_id]
    assert len(commerce.raw_order(order_id)["returns"]) == 1
    assert first.store.run(run_id)["status"] == "running"

    second = await start()
    assert await second.resume_incomplete() == [run_id]
    record = await second.wait(run_id)
    assert record.outcome == "action_taken"
    assert len(commerce.raw_order(order_id)["returns"]) == 1
    assert tools(record).count("create_return_request") == 1  # the resumed step reused the answer it already had
    assert "Return opened" in record.reply
    assert [m["role"] for m in second.store.messages(record.conversation_id)] == ["customer", "assistant"]


async def test_events_are_complete_ordered_and_replayable(start, archetypes, owner):
    runtime, order_id = await start(), archetypes["shipped_on_track"][0]
    _, run_id = runtime.start_turn(owner(order_id), f"Where is {order_id}?")
    live = [e async for e in runtime.store.follow(run_id)]
    await runtime.wait(run_id)
    assert live == runtime.store.events(run_id)
    assert [e["seq"] for e in live] == list(range(1, len(live) + 1))
    assert (live[0]["type"], live[-1]["type"]) == ("run.started", "run.finished")
    assert {"step.started", "step.finished", "triage", "tool.finished", "llm.call", "draft", "review", "message"} <= {e["type"] for e in live}
    assert [e async for e in runtime.store.follow(run_id, after=5)] == live[5:]


async def test_settling_returns_when_the_work_is_already_done(start):
    """This used to spin forever: awaiting finished tasks never let their clean-up run."""
    runtime = await start()

    async def nothing():
        pass

    runtime._later(nothing())
    task = next(iter(runtime._background))
    task.remove_done_callback(runtime._background.discard)
    await task
    await asyncio.wait_for(runtime.settle(), 1)


async def test_messages_in_one_conversation_are_handled_one_at_a_time(start):
    runtime = await start()
    cid, first = runtime.start_turn("new@example.com", "Do gift cards expire?")
    _, second = runtime.start_turn("new@example.com", "And do points expire?", cid)
    await asyncio.gather(runtime.wait(first), runtime.wait(second))
    finished = next(e["ts"] for e in runtime.store.events(first) if e["type"] == "run.finished")
    began = next(e["ts"] for e in runtime.store.events(second) if e["type"] == "step.started")
    assert began >= finished
