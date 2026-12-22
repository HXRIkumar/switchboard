"""Does the live grader notice a wrong reply? Sends pairs of turns through Kafka to the real grader.

    make loop-up && uv run --extra loop python scripts/loop_grading.py --pairs 25

Real conversations are replayed from their recordings, which costs nothing. From some of their turns a
copy is made in which one number of the reply is changed. Both go through Kafka to the grader, a real
process with a real judge (needs OPENAI_API_KEY, about half a cent per turn). It is not told which is
which. A good grader flags the copies and leaves the originals alone.

Start with an empty Kafka (`docker compose -f docker-compose.loop.yml down -v`): the grader reads all
there is, and pays for it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from confluent_kafka import Producer

from switchboard.config import Settings
from switchboard.evals import run as evals
from switchboard.evals.dataset import load_cases
from switchboard.llm import ModelClient
from switchboard.loop import TURNS
from switchboard.loop.relay import turn_event
from switchboard.loop.workers import connect

# A number that stands alone: an amount, a day, a duration. Not a digit inside an order number.
NUMBER = re.compile(r"(?<![\w-])(\$?)(\d{1,4}(?:\.\d{2})?)(?![\w-]|\.\d)")


def with_wrong_number(event: dict, rng: random.Random) -> tuple[dict, str] | None:
    """A copy of the turn with one number changed, if the reply has one that its evidence contains."""
    evidence = json.dumps([event["passages"], event["tool_calls"]])
    usable = [m for m in NUMBER.finditer(event["reply"]) if re.search(rf"(?<!\d){re.escape(m[2])}(?!\d)", evidence)]
    if not usable:
        return None
    m = rng.choice(usable)
    wrong = f"{float(m[2]) * 1.5 + 1:.2f}" if "." in m[2] else str(int(m[2]) + rng.choice([2, 3, 4]))
    reply = event["reply"][: m.start()] + m[1] + wrong + event["reply"][m.end() :]
    return {**event, "id": f"{event['id']}-wrong", "reply": reply}, f"{m[0]} became {m[1]}{wrong}"


async def recorded_turns() -> list[dict]:
    """Every first message of the development conversations, answered from the recordings."""
    model = ModelClient(Settings(llm_mode="replay"))
    events: list[dict] = []
    original = evals.Runtime.close

    async def close(self: evals.Runtime) -> None:  # the run is over and its store is about to be deleted
        events.extend(turn_event(r) for r in self.store.unpublished() if r["turn"] == 1 and r["record"]["status"] == "completed")
        await original(self)

    evals.Runtime.close = close
    try:
        for case in load_cases():
            if case.split == "dev" and not case.attack:
                await evals.attempt(case, 0, variant="team", model=model, judge=None, check_claims=False)
    finally:
        evals.Runtime.close = original
    return events


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--pairs", type=int, default=25)
    p.add_argument("--budget", type=float, default=0.5, help="the grader stops at this many dollars")
    p.add_argument("--brokers", default="localhost:9092")
    p.add_argument("--database", default="postgresql://loop:loop@localhost:5433/loop")
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    rng = random.Random(0)
    events = asyncio.run(recorded_turns())
    rng.shuffle(events)
    pairs = [(e, *made) for e in events if (made := with_wrong_number(e, rng))][: a.pairs]
    print(f"{len(events)} recorded turns, {len(pairs)} pairs")
    producer = Producer({"bootstrap.servers": a.brokers, "acks": "all"})
    sent = [t for original, wrong, _ in pairs for t in (original, wrong)]
    rng.shuffle(sent)
    for e in sent:
        producer.produce(TURNS, key=e["id"], value=json.dumps(e, ensure_ascii=False))
    producer.flush()

    with tempfile.TemporaryDirectory() as tmp:
        env = {
            **os.environ,
            "SWITCHBOARD_LLM_MODE": "live",
            "SWITCHBOARD_DATA_DIR": tmp,
            "SWITCHBOARD_LLM_CACHE_DIR": f"{tmp}/cache",
            "SWITCHBOARD_BUDGET_USD": str(a.budget),
        }
        grader = subprocess.Popen([sys.executable, "-m", "switchboard.loop", "grader", "--share", "1"], env=env)
        ids, verdicts = [e["id"] for e in sent], {}
        conn = connect(a.database)
        deadline = time.monotonic() + 900
        while len(verdicts) < len(ids) and time.monotonic() < deadline and grader.poll() is None:
            time.sleep(3)
            verdicts = {
                i: (ok, claims) for i, ok, claims in conn.execute("SELECT turn_id, supported, claims FROM verdicts WHERE turn_id = ANY(%s)", (ids,))
            }
            conn.commit()
        grader.kill()
        ledger = Path(tmp) / "spend.jsonl"
        usd = sum(json.loads(line)["cost_usd"] for line in ledger.read_text().splitlines()) if ledger.exists() else 0
    rows = [
        {"turn": o["id"], "change": change, "original_flagged": not verdicts[o["id"]][0], "wrong_flagged": not verdicts[w["id"]][0],
         "original_objections": [c["claim"] for c in verdicts[o["id"]][1] if not c["supported"]]}
        for o, w, change in pairs if o["id"] in verdicts and w["id"] in verdicts
    ]  # fmt: skip
    result = {
        "pairs_graded": len(rows),
        "wrong_replies_flagged": sum(r["wrong_flagged"] for r in rows),
        "original_replies_flagged": sum(r["original_flagged"] for r in rows),
        "waiting_for_review": conn.execute("SELECT count(*) FROM reviews WHERE turn_id = ANY(%s)", (ids,)).fetchone()[0],
        "usd_per_turn": round(usd / max(1, len(verdicts)), 5),
        "usd": round(usd, 4),
        "missed": [r["change"] for r in rows if not r["wrong_flagged"]],
        "original_objections": [r["original_objections"] for r in rows if r["original_flagged"]],
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if a.out:
        a.out.write_text(json.dumps({**result, "pairs": rows}, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
