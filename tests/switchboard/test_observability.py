from __future__ import annotations

import pytest

from switchboard import observability
from switchboard.config import Settings

CALL = {"type": "llm.call", "role": "triage", "model": "gpt-6-luna", "input_tokens": 100, "cached_tokens": 40, "output_tokens": 5, "cost_usd": 0.001, "duration_ms": 9.0, "source": "live"}  # fmt: skip


@pytest.fixture(autouse=True)
def fresh_client(monkeypatch):
    for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_HOST"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(observability, "ROOT", observability.ROOT / "does-not-exist")  # ignore the developer's .env
    observability._client.cache_clear()
    yield
    observability._client.cache_clear()


def enable(monkeypatch):
    monkeypatch.setattr(observability, "get_settings", lambda: Settings(tracing_enabled=True))


def test_off_by_default_and_silent():
    with observability.trace_run("run_1", "conv_1", "me@example.com", "hi"), observability.step("triage"):
        observability.record(CALL)
    assert observability._client() is None


def test_enabled_without_keys_says_so(monkeypatch, caplog):
    enable(monkeypatch)
    assert observability._client() is None
    assert "not set" in caplog.text


def test_keys_are_read_from_the_env_file(monkeypatch, tmp_path):
    enable(monkeypatch)
    (tmp_path / ".env").write_text("LANGFUSE_PUBLIC_KEY=pk-lf-x\nLANGFUSE_SECRET_KEY=sk-lf-x\nLANGFUSE_HOST=http://127.0.0.1:9\n")
    monkeypatch.setattr(observability, "ROOT", tmp_path)
    assert observability._client() is not None


def test_a_langfuse_that_is_down_does_not_disturb_a_run(monkeypatch):
    enable(monkeypatch)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-y")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-y")
    monkeypatch.setenv("LANGFUSE_HOST", "http://127.0.0.1:9")
    with observability.trace_run("run_1", "conv_1", "me@example.com", "hi"), observability.step("triage"):
        observability.record(CALL)
        observability.record({"type": "tool.finished"})  # malformed on purpose


def test_customers_are_a_stable_hash():
    assert observability.customer_ref("Me@Example.com") == observability.customer_ref("me@example.com")
    assert "me" not in observability.customer_ref("me@example.com")
