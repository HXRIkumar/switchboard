"""Kills the loop's workers at random while turns are being written, then checks the books.

    make loop-up && uv run --extra loop python scripts/loop_chaos.py --turns 3000

Turns are written to a Switchboard store at a steady pace. The relay and the meter are real processes
and get SIGKILL every second or so, with no chance to clean up. Afterwards every turn has to be in the
database once, with the right total. The turns are made up; no model is involved.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from decimal import Decimal
from pathlib import Path

from confluent_kafka import Consumer

from switchboard.loop import TURNS
from switchboard.loop.workers import connect
from switchboard.store import Store


def record(run_id: str, cost: float) -> dict:
    return {
        "run_id": run_id, "status": "completed", "outcome": "answered", "reply": "Your order ships on Friday.", "escalation": None,
        "revisions": 0, "passages": [], "tool_calls": [], "cost_usd": cost, "duration_ms": 1200.0,
    }  # fmt: skip


def start(command: str, data_dir: Path) -> subprocess.Popen:
    env = {**os.environ, "SWITCHBOARD_DATA_DIR": str(data_dir)}
    return subprocess.Popen([sys.executable, "-m", "switchboard.loop", command], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def delivered(brokers: str, conversation: str) -> list[str]:
    """Every message Kafka holds for this test, repeats included."""
    consumer = Consumer(
        {"bootstrap.servers": brokers, "group.id": f"count-{uuid.uuid4().hex}", "auto.offset.reset": "earliest", "enable.auto.commit": False}
    )
    consumer.subscribe([TURNS])
    ids, quiet = [], 0
    while quiet < 8:
        messages = consumer.consume(1000, timeout=1)
        quiet = 0 if messages else quiet + 1
        ids += [e["id"] for m in messages if not m.error() and (e := json.loads(m.value())).get("conversation_id") == conversation]
    consumer.close()
    return ids


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--turns", type=int, default=3000)
    p.add_argument("--per-second", type=float, default=150)
    p.add_argument("--brokers", default="localhost:9092")
    p.add_argument("--database", default="postgresql://loop:loop@localhost:5433/loop")
    p.add_argument("--seed", type=int, default=0)
    a = p.parse_args()
    rng = random.Random(a.seed)
    conversation = f"chaos-{uuid.uuid4().hex[:8]}"
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp) / "switchboard.db")
        workers = {name: start(name, Path(tmp)) for name in ("relay", "meter")}
        kills = dict.fromkeys(workers, 0)
        expected: dict[str, Decimal] = {}
        began, next_kill = time.monotonic(), 3.0
        while len(expected) < a.turns:
            run_id, cost = f"run_{uuid.uuid4().hex[:12]}", round(rng.uniform(0.0002, 0.004), 6)
            store.create_run(run_id, conversation, len(expected) + 1, {"email": "a@b.c", "message": "Where is my order?"})
            store.finish_run(run_id, "completed", record(run_id, cost))
            expected[run_id] = Decimal(str(cost))
            now = time.monotonic() - began
            if now > next_kill:
                name = rng.choice(list(workers))
                workers[name].send_signal(signal.SIGKILL)
                workers[name].wait()
                workers[name] = start(name, Path(tmp))
                kills[name] += 1
                next_kill = now + rng.uniform(0.6, 1.8)
            time.sleep(max(0, len(expected) / a.per_second - now))
        conn = connect(a.database)
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            rows = dict(conn.execute("SELECT id, usd FROM turns WHERE conversation_id = %s", (conversation,)).fetchall())
            conn.commit()
            if len(rows) >= len(expected) and not store.unpublished(1):
                break
            time.sleep(1)
        for w in workers.values():
            w.kill()
            w.wait()
        messages = delivered(a.brokers, conversation)
    result = {
        "turns_written": len(expected),
        "kills": kills,
        "messages_in_kafka": len(messages),
        "repeats_in_kafka": len(messages) - len(set(messages)),
        "turns_in_database": len(rows),
        "lost": len(expected.keys() - rows.keys()),
        "unexpected": len(rows.keys() - expected.keys()),
        "usd_written": str(sum(expected.values())),
        "usd_in_database": str(sum(rows.values()).normalize()),
    }
    print(json.dumps(result, indent=2))
    if rows != expected:
        sys.exit("the books do not balance")


if __name__ == "__main__":
    main()
