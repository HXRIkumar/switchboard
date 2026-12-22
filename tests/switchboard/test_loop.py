"""The feedback loop. Tests marked `loop` use a real Kafka and PostgreSQL."""

import asyncio
import json
import os
import uuid

import pytest

pytest.importorskip("confluent_kafka")
from confluent_kafka import Producer

from switchboard.loop import REQUESTS, TURNS, review, workers
from switchboard.loop.relay import Relay, turn_event
from switchboard.store import Store

BROKERS = os.environ.get("SWITCHBOARD_KAFKA_BROKERS", "localhost:9092")
DATABASE = os.environ.get("SWITCHBOARD_LOOP_DATABASE_URL", "postgresql://loop:loop@localhost:5433/loop")


def finished_run(store: Store, message="Where is my order?", reply="It ships on Friday.", **record) -> str:
    run_id = f"run_{uuid.uuid4().hex[:12]}"
    store.create_run(run_id, "conv_1", 1, {"email": "ana@example.com", "message": message})
    base = {"reply": reply, "status": "completed", "outcome": "answered", "escalation": None, "revisions": 0, "passages": [], "tool_calls": []}
    store.finish_run(run_id, "completed", {**base, "cost_usd": 0.0012, "duration_ms": 900.0, **record})
    return run_id


def test_an_event_carries_the_evidence_but_no_address_and_no_card_number():
    store = Store()
    finished_run(
        store,
        message="My card is 4242 4242 4242 4242",
        tool_calls=[{"tool": "get_order", "data": {"id": "FH-1"}, "error": None}, {"tool": "create_ticket", "data": {}, "error": None}],
    )
    event = turn_event(store.unpublished()[0])
    assert [c["tool"] for c in event["tool_calls"]] == ["get_order"]
    assert "ana@example.com" not in json.dumps(event)
    assert "4242" not in json.dumps(event)


def test_a_running_turn_is_not_published_and_a_published_one_is_not_published_again():
    store = Store()
    store.create_run("run_open", "conv_1", 1, {"email": "a@b.c", "message": "hi"})
    done = finished_run(store)
    assert [r["id"] for r in store.unpublished()] == [done]
    store.mark_published([done])
    assert store.unpublished() == []


def test_which_turns_are_graded():
    def event(i, **fields):
        return {"id": f"run_{i}", "status": "completed", "revisions": 0, **fields}

    chosen = [i for i in range(5000) if workers.why_grade(event(i), 0.1)]
    assert 400 < len(chosen) < 600
    assert chosen == [i for i in range(5000) if workers.why_grade(event(i), 0.1)], "the same turns are chosen every time"
    assert workers.why_grade(event(1, revisions=1), 0) == "the reply had to be revised"
    assert workers.why_grade(event(1, status="failed"), 1) is None


def test_every_message_is_graded_in_the_same_event_loop(monkeypatch):
    """The model client is bound to the loop of its first call. With a new loop per message, only the first one worked."""
    from switchboard.evals import run as evals

    loops, evidence = [], []

    async def judge_claims(records, case, judge):
        loops.append(asyncio.get_running_loop())
        evidence.append([c["tool"] for c in records[0].tool_calls])
        return []

    class NoDatabase:
        def execute(self, *_):
            return self

        def fetchone(self):
            return None

    monkeypatch.setattr(evals, "judge_claims", judge_claims)
    store = Store()
    grade = workers.grader(None, share=1)
    finished_run(store)
    finished_run(store, escalation={"queue": "refunds"})
    for run in store.unpublished():
        grade(NoDatabase(), TURNS, turn_event(run))
    assert len(loops) == 2
    assert loops[0] is loops[1]
    assert evidence == [[], ["hand_over"]], "the grader has to know that a person has the case"


@pytest.fixture
def conn():
    connection = workers.connect(DATABASE)
    yield connection
    connection.close()


def drain(handler, topics):
    """Read everything there is with a group of its own, as a new worker would."""
    workers.consume(BROKERS, f"test-{uuid.uuid4().hex}", topics, DATABASE, handler, idle_exit=4)


@pytest.mark.loop
def test_turns_and_requests_are_counted_once_however_often_they_are_read(conn, tmp_path):
    store = Store(tmp_path / "s.db")
    run_id = finished_run(store)
    relay = Relay(store, BROKERS)
    assert relay.publish_once() == 1
    store._run("DELETE FROM published")  # as if the relay had died before writing it down
    assert relay.publish_once() == 1
    request = {"id": uuid.uuid4().hex, "at": "2026-12-22T00:00:00Z", "trace": "t", "tenant": "acme", "model": "m", "upstream": "u", "status": 200,
               "input_tokens": 10, "cached_tokens": 0, "output_tokens": 5, "usd": "0.000003501", "escalated": "", "ms": 12}  # fmt: skip
    bad = uuid.uuid4().hex
    producer = Producer({"bootstrap.servers": BROKERS})
    for value in (json.dumps(request), json.dumps({"id": bad}), "not json", json.dumps(request)):
        producer.produce(REQUESTS, value=value)
    producer.flush()
    drain(workers.meter, [TURNS, REQUESTS])
    drain(workers.meter, [TURNS, REQUESTS])
    assert conn.execute("SELECT count(*), sum(usd)::text FROM turns WHERE id = %s", (run_id,)).fetchone() == (1, "0.001200000")
    assert conn.execute("SELECT count(*), sum(usd)::text FROM requests WHERE id = %s", (request["id"],)).fetchone() == (1, "0.000003501")
    assert conn.execute("SELECT count(*) FROM rejected WHERE convert_from(raw, 'UTF8') LIKE %s", (f"%{bad}%",)).fetchone() == (1,)


@pytest.mark.loop
def test_an_unsupported_reply_waits_for_a_person_and_becomes_training_data(conn, tmp_path, monkeypatch):
    from switchboard.evals import run as evals

    async def judge_claims(records, case, judge):
        return [{"claim": "It ships on Friday", "reason": "no evidence", "supported": False}]

    monkeypatch.setattr(evals, "judge_claims", judge_claims)
    store = Store(tmp_path / "s.db")
    run_id = finished_run(store, revisions=1)
    event = turn_event(store.unpublished()[0])
    grade = workers.grader(None, share=0)
    with conn.transaction():
        grade(conn, TURNS, event)
        grade(conn, TURNS, event)
    assert run_id in [turn for turn, _, _ in review.waiting(conn, 1000)]
    assert review.decide(conn, run_id, "Hari", "I cannot see a shipping date yet.")
    assert not review.decide(conn, run_id, "Someone else"), "the first decision stands"
    review.export(conn, tmp_path / "out.jsonl")
    line = next(row for row in map(json.loads, (tmp_path / "out.jsonl").open()) if row["id"] == run_id)
    assert (line["reply"], line["review"], line["reviewer"]) == ("I cannot see a shipping date yet.", "corrected", "Hari")
