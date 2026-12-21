from types import SimpleNamespace

import pytest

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
