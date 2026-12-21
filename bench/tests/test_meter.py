from types import SimpleNamespace

import pytest
from litellm.exceptions import RateLimitError

from switchboard_bench import meter as module
from switchboard_bench.meter import BudgetExceeded, Meter


def reply(fresh, cached, output):
    usage = SimpleNamespace(prompt_tokens=fresh + cached, completion_tokens=output, prompt_tokens_details=SimpleNamespace(cached_tokens=cached))
    return lambda **_: SimpleNamespace(usage=usage)


def test_cached_tokens_are_priced_separately(tmp_path):
    meter = Meter(tmp_path / "spend.jsonl", 1, "t")
    meter.wrap(reply(1_000_000, 1_000_000, 1_000_000))(model="openai/responses/gpt-6-luna")
    assert meter.spent() == pytest.approx(0.10 + 0.01 + 0.50)


def test_nothing_is_sent_once_the_cap_is_reached_even_by_another_process(tmp_path):
    ledger = tmp_path / "spend.jsonl"
    Meter(ledger, 1, "first").wrap(reply(0, 0, 2_000_000))(model="gpt-6-luna")
    sent = []
    with pytest.raises(BudgetExceeded):
        Meter(ledger, 1, "second").wrap(lambda **k: sent.append(k))(model="gpt-6-luna")
    assert sent == []


def test_an_unpriced_model_is_refused_before_it_is_called(tmp_path):
    sent = []
    with pytest.raises(ValueError, match="no price"):
        Meter(tmp_path / "s.jsonl", 1, "t").wrap(lambda **k: sent.append(k))(model="gpt-9")
    assert sent == []


def test_a_model_we_serve_costs_no_tokens(tmp_path):
    meter = Meter(tmp_path / "s.jsonl", 1, "t")
    meter.wrap(reply(5, 0, 5))(model="openai/qwen", api_base="http://localhost:8000/v1")
    assert meter.spent() == 0


def test_a_rate_limit_is_waited_out(tmp_path, monkeypatch):
    waits = []
    monkeypatch.setattr(module.time, "sleep", waits.append)
    answers = [RateLimitError("slow down", "openai", "gpt-6-luna"), RateLimitError("slow down", "openai", "gpt-6-luna"), reply(1, 0, 1)()]

    def completion(**_):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    Meter(tmp_path / "s.jsonl", 1, "t").wrap(completion)(model="gpt-6-luna")
    assert len(waits) == 2


def test_calls_are_held_back_near_the_limit_of_all_processes_together(tmp_path, monkeypatch):
    ledger, now = tmp_path / "s.jsonl", [1000.0]
    monkeypatch.setattr(module.time, "time", lambda: now[0])
    monkeypatch.setattr(module.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    Meter(ledger, 9, "first").wrap(reply(0, module.TOKENS_PER_MINUTE, 0))(model="gpt-6-luna")
    Meter(ledger, 9, "second").wait_for_room()
    assert now[0] > 1060
