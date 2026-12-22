"""The two readers: `meter` records what everything cost, `grader` checks a sample of replies."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import psycopg
from confluent_kafka import Consumer, KafkaException, Message
from psycopg.types.json import Jsonb

from switchboard.loop import REQUESTS, TURNS

log = logging.getLogger(__name__)
Handler = Callable[[psycopg.Connection, str, dict], None]

SCHEMA = """
CREATE TABLE IF NOT EXISTS turns (
    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, turn INT NOT NULL, at TIMESTAMPTZ NOT NULL, status TEXT NOT NULL,
    outcome TEXT NOT NULL, usd NUMERIC(18, 9) NOT NULL, duration_ms DOUBLE PRECISION NOT NULL, event JSONB NOT NULL);
CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY, at TIMESTAMPTZ NOT NULL, trace TEXT, tenant TEXT NOT NULL, model TEXT NOT NULL, upstream TEXT NOT NULL, status INT NOT NULL,
    input_tokens BIGINT NOT NULL, cached_tokens BIGINT NOT NULL, output_tokens BIGINT NOT NULL, usd NUMERIC(18, 9) NOT NULL,
    escalated TEXT NOT NULL, ms BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS verdicts (
    turn_id TEXT PRIMARY KEY, reason TEXT NOT NULL, claims JSONB NOT NULL, supported BOOLEAN NOT NULL, graded_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS reviews (
    turn_id TEXT PRIMARY KEY, reason TEXT NOT NULL, event JSONB NOT NULL, status TEXT NOT NULL DEFAULT 'waiting',
    reviewer TEXT, corrected_reply TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), reviewed_at TIMESTAMPTZ);
CREATE TABLE IF NOT EXISTS rejected (
    topic TEXT, part INT, pos BIGINT, error TEXT NOT NULL, raw BYTEA, PRIMARY KEY (topic, part, pos));
"""


def connect(dsn: str) -> psycopg.Connection:
    conn = psycopg.connect(dsn)
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(7241)")  # several workers may start at once
        conn.execute(SCHEMA)
    return conn


def consume(brokers: str, group: str, topics: list[str], dsn: str, handle: Handler, *, batch: int = 200, idle_exit: float | None = None) -> None:
    """Handle messages in batches. The database is committed first and Kafka second.

    Killed between the two, the worker reads the batch again, and the keys make that harmless. The
    other order would lose the batch.
    """
    consumer = Consumer(
        {
            "bootstrap.servers": brokers,
            "group.id": group,
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
            "allow.auto.create.topics": True,
            "session.timeout.ms": 10_000,
        }
    )
    consumer.subscribe(topics)
    conn = connect(dsn)
    idle = 0.0
    try:
        while idle_exit is None or idle < idle_exit:
            messages = [m for m in consumer.consume(batch, timeout=0.5) if _usable(m)]
            if not messages:
                idle += 0.5
                continue
            idle = 0.0
            with conn.transaction():
                for m in messages:
                    try:
                        with conn.transaction():  # one bad message must not undo, or stop, the others
                            handle(conn, m.topic(), json.loads(m.value()))
                    except (ValueError, KeyError, TypeError, psycopg.DataError, psycopg.IntegrityError) as e:
                        log.warning("message %s/%s/%s set aside: %r", m.topic(), m.partition(), m.offset(), e)
                        conn.execute(
                            "INSERT INTO rejected VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                            (m.topic(), m.partition(), m.offset(), repr(e), m.value()),
                        )
            consumer.commit(asynchronous=False)
    finally:
        consumer.close()
        conn.close()


def _usable(m: Message) -> bool:
    if (error := m.error()) is None:
        return True
    if error.retriable() or error.name() in {"UNKNOWN_TOPIC_OR_PART", "_PARTITION_EOF"}:
        return False
    raise KafkaException(error)


# ---- meter ---------------------------------------------------------------------------------


def meter(conn: psycopg.Connection, topic: str, e: dict) -> None:
    if topic == TURNS:
        conn.execute(
            "INSERT INTO turns VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            (e["id"], e["conversation_id"], e["turn"], e["at"], e["status"], e["outcome"], e["cost_usd"], e["duration_ms"], Jsonb(e)),
        )
    elif topic == REQUESTS:
        names = [
            "id",
            "at",
            "trace",
            "tenant",
            "model",
            "upstream",
            "status",
            "input_tokens",
            "cached_tokens",
            "output_tokens",
            "usd",
            "escalated",
            "ms",
        ]
        conn.execute(f"INSERT INTO requests VALUES ({', '.join(['%s'] * len(names))}) ON CONFLICT DO NOTHING", [e[n] for n in names])


# ---- grader --------------------------------------------------------------------------------


def why_grade(event: dict, share: float) -> str | None:
    """Turns that look risky are always graded. Of the others, a fixed share, chosen by a hash of the id."""
    if event["status"] == "failed":
        return None  # the customer got a holding reply; there is nothing to check
    if event["revisions"]:
        return "the reply had to be revised"
    bucket = int(hashlib.sha256(event["id"].encode()).hexdigest()[:8], 16) / 2**32
    return "sample" if bucket < share else None


def grader(model: Any, share: float) -> Handler:
    from switchboard.evals.run import judge_claims

    runner = asyncio.Runner()  # one event loop for all messages: the model client keeps its connections in the first one it sees

    def grade(conn: psycopg.Connection, _topic: str, event: dict) -> None:
        reason = why_grade(event, share)
        if reason is None or conn.execute("SELECT 1 FROM verdicts WHERE turn_id = %s", (event["id"],)).fetchone():
            return
        evidence = event["tool_calls"]
        if event["queue"]:  # without this, "a specialist has your case" looks made up
            evidence = [*evidence, {"tool": "hand_over", "data": {"handed_to_a_specialist": True, "queue": event["queue"]}, "error": None}]
        record = SimpleNamespace(passages=event["passages"], tool_calls=evidence, reply=event["reply"])
        claims = runner.run(judge_claims([record], SimpleNamespace(say=[event["message"]]), model))
        wrong = [c for c in claims if not c["supported"]]
        conn.execute(
            "INSERT INTO verdicts (turn_id, reason, claims, supported) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
            (event["id"], reason, Jsonb(claims), not wrong),
        )
        if wrong:
            conn.execute(
                "INSERT INTO reviews (turn_id, reason, event) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                (event["id"], "; ".join(c["claim"] for c in wrong), Jsonb(event)),
            )

    return grade
