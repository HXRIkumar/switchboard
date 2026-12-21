"""People check what the grader was unhappy with, and their corrections become training data.

Nothing enters the training set because a model said so: only turns a named person has looked at.
"""

from __future__ import annotations

import json
from pathlib import Path

import psycopg


def waiting(conn: psycopg.Connection, limit: int = 20) -> list[tuple[str, str, dict]]:
    return conn.execute("SELECT turn_id, reason, event FROM reviews WHERE status = 'waiting' ORDER BY created_at LIMIT %s", (limit,)).fetchall()


def decide(conn: psycopg.Connection, turn_id: str, reviewer: str, corrected_reply: str | None = None) -> bool:
    """`corrected_reply` is what should have been sent. Without it, the reply was fine and the grader was wrong.

    The first decision stands. Returns False if there was one already, or no such turn.
    """
    if not reviewer.strip():
        raise ValueError("a review needs the name of the person making it")
    with conn.transaction():
        done = conn.execute(
            """UPDATE reviews SET status = %s, reviewer = %s, corrected_reply = %s, reviewed_at = now()
               WHERE turn_id = %s AND status = 'waiting'""",
            ("corrected" if corrected_reply else "accepted", reviewer.strip(), corrected_reply, turn_id),
        )
    return done.rowcount == 1


def export(conn: psycopg.Connection, path: Path) -> int:
    """Reviewed turns, one per line, with the reply that should have been given."""
    rows = conn.execute(
        """SELECT turn_id, status, reviewer, COALESCE(corrected_reply, event->>'reply'), event FROM reviews
           WHERE status != 'waiting' ORDER BY turn_id"""
    ).fetchall()
    with path.open("w") as f:
        for turn_id, status, reviewer, reply, event in rows:
            evidence = {"passages": event["passages"], "tool_calls": event["tool_calls"]}
            line = {"id": turn_id, "message": event["message"], "evidence": evidence, "reply": reply, "review": status, "reviewer": reviewer}
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    return len(rows)
