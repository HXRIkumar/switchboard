"""Optional tracing to a self-hosted Langfuse.

The operator's trace view reads the event store and needs none of this. Langfuse adds search
across runs and cost over time. Off unless SWITCHBOARD_TRACING_ENABLED is true and the LANGFUSE_*
keys are set, in the environment or in `.env`. A Langfuse that is down never affects a run: data
is sent from a background thread, and nothing here raises into the caller.

One message is one trace: a span per step, and under it each model call with its tokens and cost
and each tool call. `scripts/check_langfuse.py` proves it against a real server, and CI runs that.
"""

from __future__ import annotations

import hashlib
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from dotenv import dotenv_values

from switchboard.config import ROOT, get_settings
from switchboard.guardrails import redact

log = logging.getLogger(__name__)


@lru_cache
def _client() -> Any:
    if not get_settings().tracing_enabled:
        return None
    env = {**dotenv_values(ROOT / ".env"), **os.environ}
    public, secret = env.get("LANGFUSE_PUBLIC_KEY"), env.get("LANGFUSE_SECRET_KEY")
    if not (public and secret):
        log.warning("Tracing is enabled, but LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are not set. Nothing will be traced.")
        return None
    from langfuse import Langfuse

    return Langfuse(
        public_key=public,
        secret_key=secret,
        base_url=env.get("LANGFUSE_HOST"),
        mask=lambda *, data, **_: redact(data),
        # Only our own spans. The MCP library traces the same tool calls again, on both ends, and unmasked.
        should_export_span=lambda span: span.instrumentation_scope is not None and span.instrumentation_scope.name == "langfuse-sdk",
    )


def customer_ref(email: str) -> str:
    """A stable reference that is not the email address."""
    return hashlib.sha256(email.lower().encode()).hexdigest()[:16]


def trace_id(run_id: str) -> str:
    """The same id every time, so a trace can be found from a run."""
    from langfuse import Langfuse

    return Langfuse.create_trace_id(seed=run_id)


@contextmanager
def trace_run(run_id: str, conversation_id: str, email: str, message: str) -> Iterator[None]:
    client = _client()
    if client is None:
        yield
        return
    from langfuse import propagate_attributes

    with (
        client.start_as_current_observation(
            name="customer-message", as_type="agent", trace_context={"trace_id": trace_id(run_id)}, input=message, metadata={"run_id": run_id}
        ),
        propagate_attributes(session_id=conversation_id, user_id=customer_ref(email)),
    ):
        yield


@contextmanager
def step(name: str) -> Iterator[None]:
    client = _client()
    if client is None:
        yield
        return
    with client.start_as_current_observation(name=name):
        yield


def record(event: dict) -> None:
    """Mirror a run event. Model and tool calls become observations under the current step."""
    client = _client()
    if client is None:
        return
    try:
        if event["type"] == "llm.call":
            fresh = event["input_tokens"] - event["cached_tokens"]
            client.start_observation(
                name=event["role"],
                as_type="generation",
                model=event["model"],
                usage_details={"input": fresh, "input_cached_tokens": event["cached_tokens"], "output": event["output_tokens"]},
                cost_details={"total": event["cost_usd"]},
                metadata={"duration_ms": event["duration_ms"], "source": event["source"]},
            ).end()
        elif event["type"] == "tool.finished":
            client.start_observation(
                name=event["tool"],
                as_type="tool",
                input=event["args"],
                output=event["data"] if event["ok"] else event["error"],
                level="DEFAULT" if event["ok"] else "WARNING",
                metadata={"duration_ms": event["duration_ms"], "attempts": event["attempts"], "actor": event["actor"]},
            ).end()
        elif event["type"] == "message":
            client.update_current_span(output=event["text"])
    except Exception as e:  # tracing must never break a conversation
        log.warning("could not trace %s: %s", event["type"], type(e).__name__)


def flush() -> None:
    if client := _client():
        client.flush()
