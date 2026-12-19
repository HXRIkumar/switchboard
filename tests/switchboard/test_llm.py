from __future__ import annotations

from types import SimpleNamespace as NS

import pytest
from pydantic import BaseModel

from switchboard.config import Settings
from switchboard.llm import BudgetExceeded, LLMCall, ModelClient, ModelError, ReplayMiss, ToolCall, call_sink, cost_usd, sample_id


class Answer(BaseModel):
    value: int


class Item(NS):
    def model_dump(self, **_):
        return dict(vars(self))


def message(*texts):
    return Item(type="message", content=[{"type": "output_text", "text": t} for t in texts])


class FakeOpenAI:
    """Returns the queued outputs in order and remembers what it was sent."""

    def __init__(self, *outputs, tokens=(1000, 0, 100)):
        self.outputs, self.sent, self.tokens = list(outputs), [], tokens
        self.responses = NS(create=self.create)

    async def create(self, **payload):
        self.sent.append(payload)
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        i, c, o = self.tokens
        return NS(output=output, usage=NS(input_tokens=i, output_tokens=o, input_tokens_details=NS(cached_tokens=c)))


@pytest.fixture
def client(tmp_path):
    def make(*outputs, mode="live", budget=1.0, **kw):
        settings = Settings(llm_mode=mode, budget_usd=budget, data_dir=tmp_path / "data", llm_cache_dir=tmp_path / "cache")
        return ModelClient(settings, transport=FakeOpenAI(*outputs, **kw))

    return make


ASK = {"instructions": "Be brief.", "input": [{"role": "user", "content": "hi"}]}


def test_cost_prices_cached_and_written_tokens_separately():
    cost = cost_usd("gpt-6-luna", input_tokens=10_000, cached_tokens=4_000, cache_write_tokens=1_000, output_tokens=2_000)
    # 5,000 fresh at 0.10, 4,000 cached at 0.01, 1,000 written at 0.125, 2,000 out at 0.50, per million.
    assert cost == pytest.approx((500 + 40 + 125 + 1000) / 1e6)


async def test_a_repeated_request_is_not_paid_for_twice(client):
    c = client([message("hello")])
    assert (await c.complete("compose", **ASK)).text == "hello"
    assert (await c.complete("compose", **ASK)).text == "hello"
    assert len(c._openai.sent) == 1


async def test_replay_uses_recordings_and_fails_loudly_without_one(client):
    await client([message("hello")]).complete("compose", **ASK)
    replay = client(mode="replay")
    assert (await replay.complete("compose", **ASK)).text == "hello"
    with pytest.raises(ReplayMiss, match="compose"):
        await replay.complete("compose", instructions="Be long.", input=[])
    assert replay._openai.sent == []


async def test_trials_are_separate_samples(client):
    c = client([message("a")], [message("b")])
    first = await c.complete("compose", **ASK)
    token = sample_id.set("1")
    second = await c.complete("compose", **ASK)
    sample_id.reset(token)
    assert (first.text, second.text) == ("a", "b")


async def test_nothing_is_sent_once_the_budget_is_spent(client):
    spent = client([message("a")], budget=0.0001)  # this call costs 0.00015
    await spent.complete("compose", **ASK)
    later = client([message("b")], budget=0.0001)  # a new process reads the same ledger
    with pytest.raises(BudgetExceeded):
        await later.complete("review", **ASK)
    assert later._openai.sent == []


async def test_structured_output_survives_a_stray_text_block(client):
    c = client([message("Here you go:", '{"value": 7}')])
    assert (await c.complete("triage", **ASK, schema=Answer)).parsed == Answer(value=7)


async def test_structured_output_is_retried_once_then_fails(client):
    assert (await client([message("nope")], [message('{"value": 1}')]).complete("triage", **ASK, schema=Answer)).parsed.value == 1
    with pytest.raises(ModelError, match="Answer"):
        await client([message("no")], [message("still no")]).complete("review", **ASK, schema=Answer)


async def test_tool_calls_are_parsed_and_can_be_fed_back(client):
    call = Item(type="function_call", id="fc_1", call_id="c1", name="get_order", arguments='{"order_id": "FH-1"}', status="completed")
    done = await client([call]).complete("action", **ASK, tools=[{"type": "function", "name": "get_order"}])
    assert done.tool_calls == [ToolCall("c1", "get_order", {"order_id": "FH-1"})]
    assert done.output == [{"type": "function_call", "call_id": "c1", "name": "get_order", "arguments": '{"order_id": "FH-1"}'}]


async def test_effort_is_always_explicit_and_only_long_prompts_are_cached(client):
    c = client([message("a")], [message("b")])
    await c.complete("compose", **ASK)
    await c.complete("compose", instructions="x" * 5000, input=[])
    short, long = c._openai.sent
    assert short["reasoning"] == {"effort": "none"}
    assert "prompt_cache_breakpoint" not in short["input"][0]["content"][0]
    assert "prompt_cache_breakpoint" in long["input"][0]["content"][0]


async def test_provider_failure_becomes_a_model_error_without_its_details(client):
    with pytest.raises(ModelError) as err:
        await client(RuntimeError("key sk-secret rejected")).complete("compose", **ASK)
    assert "sk-secret" not in str(err.value)


async def test_calls_are_reported(client):
    seen: list[LLMCall] = []
    token = call_sink.set(seen.append)
    c = client([message("a")], tokens=(2000, 500, 10))
    await c.complete("compose", **ASK)
    await c.complete("compose", **ASK)
    call_sink.reset(token)
    assert [(x.source, x.cached_tokens) for x in seen] == [("live", 500), ("recorded", 500)]


async def test_stub_mode_runs_registered_functions(tmp_path):
    stubs = {"triage": lambda r: {"value": len(r.input)}, "action": lambda r: [ToolCall("1", "t", {})]}
    c = ModelClient(Settings(llm_mode="stub", data_dir=tmp_path), stubs=stubs)
    assert (await c.complete("triage", **ASK, schema=Answer)).parsed.value == 1
    assert (await c.complete("action", **ASK)).tool_calls[0].name == "t"
    with pytest.raises(ModelError, match="judge"):
        await c.complete("judge", **ASK)
