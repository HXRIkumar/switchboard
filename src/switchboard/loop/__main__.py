"""python -m switchboard.loop relay | meter | grader | review | export"""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path

from switchboard.config import get_settings
from switchboard.loop import REQUESTS, TURNS


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m switchboard.loop")
    p.add_argument("--brokers", default=os.environ.get("SWITCHBOARD_KAFKA_BROKERS", "localhost:9092"))
    p.add_argument("--database", default=os.environ.get("SWITCHBOARD_LOOP_DATABASE_URL", "postgresql://loop:loop@localhost:5433/loop"))
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("relay", help="publish finished turns")
    commands.add_parser("meter", help="record turns, requests and their cost")
    grade = commands.add_parser("grader", help="check a sample of replies against their evidence")
    grade.add_argument("--share", type=float, default=0.1, help="part of the turns to grade; revised replies are always graded")
    review = commands.add_parser("review", help="go through the turns the grader was unhappy with")
    review.add_argument("--name", required=True, help="your name, stored with each decision")
    out = commands.add_parser("export", help="write reviewed turns as training data")
    out.add_argument("path", type=Path)
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

    if a.command == "relay":
        from switchboard.loop.relay import Relay
        from switchboard.store import Store

        Relay(Store(get_settings().data_dir / "switchboard.db"), a.brokers).run()
        return
    from switchboard.loop import review as people
    from switchboard.loop import workers

    if a.command == "meter":
        workers.consume(a.brokers, "meter", [TURNS, REQUESTS], a.database, workers.meter)
    elif a.command == "grader":
        from switchboard.llm import ModelClient

        workers.consume(a.brokers, "grader", [TURNS], a.database, workers.grader(ModelClient(), a.share), batch=5)
    elif a.command == "export":
        print(people.export(workers.connect(a.database), a.path), "reviewed turns written to", a.path)
    else:
        conn = workers.connect(a.database)
        for turn_id, reason, event in people.waiting(conn):
            print(f"\n{turn_id}\nCustomer: {event['message']}\nReply:    {event['reply']}\nNot supported: {reason}")
            answer = input("Enter = the reply is fine, s = skip, or type what should have been sent: ").strip()
            if answer != "s":
                people.decide(conn, turn_id, a.name, answer or None)


if __name__ == "__main__":
    main()
