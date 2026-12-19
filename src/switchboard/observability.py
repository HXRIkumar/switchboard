"""Optional tracing to a self-hosted Langfuse.

The operator's trace view reads the event store and needs none of this. Langfuse adds search
across runs, cost over time and a place to attach scores. Off unless SWITCHBOARD_TRACING_ENABLED
is true and the LANGFUSE_* keys are set, and a Langfuse that is down never affects a run.
"""

from __future__ import annotations

import hashlib
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from switchboard.config import get_settings
from switchboard.guardrails import redact

log = logging.getLogger(__name__)


@lru_cache
def _client() -> Any:
    if not get_settings().tracing_enabled or not os.environ.get("LANGFUSE_PUBLIC_KEY"):
        return None
    from langfuse import Langfuse

    return Langfuse(mask=lambda *, data, **_: redact(data))


def customer_ref(email: str) -> str:
    """A stable reference that is not the email address."""
    return hashlib.sha256(email.lower().encode()).hexdigest()[:16]


@contextmanager
def trace_run(run_id: str, conversation_id: str, email: str) -> Iterator[None]:
    client = _client()
    if client is None:
        yield
        return
    from langfuse import propagate_attributes

    trace = {"trace_id": client.create_trace_id(seed=run_id)}
    with (
        client.start_as_current_observation(name="conversation-turn", as_type="agent", trace_context=trace),
        propagate_attributes(session_id=conversation_id, user_id=customer_ref(email)),
    ):
        yield


def flush() -> None:
    if client := _client():
        client.flush()
