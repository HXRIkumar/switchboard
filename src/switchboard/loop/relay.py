"""Publishes every finished turn to Kafka.

The runtime stores a finished run before the customer sees the reply, and knows nothing about Kafka.
This process looks for runs that have not been published, publishes them, and marks them only after
Kafka has confirmed. If it dies in between, the turn is published twice, never zero times.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from confluent_kafka import Producer

from switchboard.guardrails import redact
from switchboard.loop import TURNS
from switchboard.store import Store

log = logging.getLogger(__name__)
NOT_EVIDENCE = {"create_ticket", "add_message", "update_ticket"}


def turn_event(run: dict) -> dict[str, Any]:
    """What the loop needs to grade a turn. The customer's email address is not part of it."""
    r = run["record"]
    return redact(
        {
            "id": run["id"],
            "conversation_id": run["conversation_id"],
            "turn": run["turn"],
            "at": run["started_at"],
            "message": run["input"]["message"],
            "reply": r["reply"],
            "status": r["status"],
            "outcome": r["outcome"],
            "queue": (r["escalation"] or {}).get("queue"),
            "revisions": r["revisions"],
            "passages": [{"id": p["id"], "text": p["text"]} for p in r["passages"]],
            "tool_calls": [{k: c.get(k) for k in ("tool", "data", "error")} for c in r["tool_calls"] if c["tool"] not in NOT_EVIDENCE],
            "cost_usd": r["cost_usd"],
            "duration_ms": r["duration_ms"],
        }
    )


class Relay:
    def __init__(self, store: Store, brokers: str) -> None:
        self.store = store
        self.producer = Producer({"bootstrap.servers": brokers, "acks": "all", "enable.idempotence": True, "linger.ms": 20})

    def publish_once(self) -> int:
        """Publish what is waiting. Returns how many turns Kafka confirmed."""
        confirmed: list[str] = []

        def on_delivery(error: Any, message: Any) -> None:
            if error:
                log.warning("turn %s not delivered, will be tried again: %s", message.key(), error)
            else:
                confirmed.append(message.key().decode())

        for run in self.store.unpublished():
            self.producer.produce(TURNS, key=run["id"], value=json.dumps(turn_event(run), ensure_ascii=False), on_delivery=on_delivery)
        self.producer.flush(30)
        self.store.mark_published(confirmed)
        return len(confirmed)

    def run(self) -> None:
        while True:
            if not self.publish_once():
                time.sleep(0.5)
