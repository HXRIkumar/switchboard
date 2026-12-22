"""The guarded agent's control flow, with the model replaced by a script."""

import os
import types

import pytest

os.environ.setdefault("TAU2_DATA_DIR", "/nonexistent")
from tau2.data_model.message import AssistantMessage, ToolCall, ToolMessage, UserMessage

from switchboard_bench import agent as module
from switchboard_bench.agent import TRANSFER, CoachedAgent, GuardedAgent, Models, PromptOnlyAgent


def says(text):
    return AssistantMessage(role="assistant", content=text, cost=0.001, usage={"prompt_tokens": 10, "completion_tokens": 1})


def calls(name, **arguments):
    return AssistantMessage(
        role="assistant",
        tool_calls=[ToolCall(id="1", name=name, arguments=arguments)],
        cost=0.001,
        usage={"prompt_tokens": 10, "completion_tokens": 1},
    )


def verdict(kind, problem=""):
    return says(f'{{"reasoning": "r", "verdict": "{kind}", "problem": "{problem}"}}')


@pytest.fixture
def converse(monkeypatch):
    def run(script, customer="cancel W1000, yes please", kind=GuardedAgent, **options):
        requests = []

        def generate(**kwargs):
            requests.append(kwargs)
            return script.pop(0)

        monkeypatch.setattr(module, "generate", generate)
        tool = types.SimpleNamespace(name="cancel", openai_schema={"function": {"description": "d"}})
        agent = kind(tools=[tool], domain_policy="p", llm="m", llm_args={}, **options)
        reply, state = agent.generate_next_message(UserMessage(role="user", content=customer), agent.get_init_state())
        assert not script, "the agent asked for less than the test expected"
        return reply, state, requests

    return run


def test_a_plain_reply_needs_no_review(converse):
    reply, _, requests = converse([says("Which order?")])
    assert reply.content == "Which order?"
    assert len(requests) == 1


def test_an_approved_change_goes_through_and_everything_is_charged(converse):
    reply, _, _ = converse([calls("cancel", order_id="W1000"), verdict("approve")])
    assert reply.tool_calls[0].name == "cancel"
    assert reply.cost == pytest.approx(0.002)


def test_an_invented_identifier_is_caught_without_a_model(converse):
    reply, state, _ = converse([calls("cancel", order_id="W9999"), says("Which order do you mean?")])
    assert reply.content == "Which order do you mean?"
    assert reply.raw_data["guard"]["events"][0]["source"] == "code"
    assert len(state.messages) == 2, "a call that was held back is not part of the conversation"


def test_an_agent_that_insists_on_giving_up_has_to_carry_on(converse):
    give_up = [calls(TRANSFER, summary="s"), verdict("reject", "check Wi-Fi calling")]
    reply, _, requests = converse([*give_up, *give_up, *give_up, says("Please check Wi-Fi calling.")])
    assert reply.content == "Please check Wi-Fi calling."
    assert "tools" not in requests[-1]


def test_a_justified_transfer_goes_through(converse):
    reply, _, _ = converse([calls(TRANSFER, summary="s"), verdict("approve")])
    assert reply.tool_calls[0].name == TRANSFER


def test_an_unreadable_review_does_not_block(converse):
    reply, _, _ = converse([calls("cancel", order_id="W1000"), says("hmm")])
    assert reply.tool_calls[0].name == "cancel"


def test_the_prompt_only_agent_has_the_same_instructions_and_no_checks(converse):
    reply, _, requests = converse([calls("cancel", order_id="W9999")], kind=PromptOnlyAgent)
    assert reply.tool_calls[0].name == "cancel"
    assert requests[0]["messages"][0].content == GuardedAgent(tools=[], domain_policy="p", llm="m", llm_args={}).system_prompt


def test_a_large_model_reviews_and_takes_over_a_step_that_was_held_back(converse):
    script = [calls("cancel", order_id="W1000"), verdict("reject", "not confirmed"), says("Shall I cancel W1000?")]
    _, _, requests = converse(script, models=Models("large", {"reasoning_effort": "low"}, "large", {}))
    assert [r["model"] for r in requests] == ["m", "large", "large"]
    assert requests[1]["reasoning_effort"] == "medium"


def test_the_coached_agent_makes_only_the_changes_in_its_key(converse):
    step = types.SimpleNamespace(name="cancel_order", arguments={"order_id": "W1000"}, requestor="assistant")
    task = types.SimpleNamespace(evaluation_criteria=types.SimpleNamespace(actions=[step]))
    reply, _, requests = converse([calls("cancel_order", order_id="W2000"), calls("cancel_order", order_id="W1000")], kind=CoachedAgent, task=task)
    assert reply.tool_calls[0].arguments == {"order_id": "W1000"}
    assert "W1000" in requests[1]["messages"][-1].content  # the note names what is still to do
    assert "<answer_key>" in requests[0]["messages"][0].content
    reply, _, _ = converse([calls(TRANSFER, summary="stuck"), says("Shall I cancel W1000?")], kind=CoachedAgent, task=task)
    assert reply.content == "Shall I cancel W1000?"


def test_the_coached_agent_has_to_show_how_it_chose():
    step = types.SimpleNamespace(name="swap", arguments={"order_id": "W1", "item_ids": ["old"], "new_item_ids": ["v2"]}, requestor="assistant")
    task = types.SimpleNamespace(evaluation_criteria=types.SimpleNamespace(actions=[step]))
    agent = CoachedAgent(tools=[], domain_policy="p", llm="m", llm_args={}, task=task)
    history = [ToolMessage(id="1", role="tool", content='{"name": "Kettle", "variants": {"v1": {}, "v2": {}, "v3": {}, "v4": {}}}')]
    assert "without showing" in agent._problem(says("The right one is v2 for $30."), history, [])[0]
    assert agent._problem(says("v1 is sold out, v3 costs too much, so it is v2 for $30."), history, [])[0] is None
    assert agent._problem(says("Which order is it?"), history, [])[0] is None
    history.append(says("v1 is sold out, v3 costs too much, so it is v2 for $30."))
    assert agent._problem(says("Shall I swap it for v2?"), history, [])[0] is None  # shown once is enough
