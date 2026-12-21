"""Conversations, runs, run events and approvals, in one SQLite file.

Events are written before anyone is told about them, so a trace that is opened late, reopened or
read next month shows exactly what a live viewer saw.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

LAST_EVENTS = {"run.finished", "run.error"}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class Store:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(
            """
            PRAGMA journal_mode = WAL;
            PRAGMA synchronous = NORMAL;
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY, email TEXT NOT NULL, subject TEXT NOT NULL, status TEXT NOT NULL, channel TEXT NOT NULL,
                ticket_id TEXT, open_case TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, role TEXT NOT NULL, body TEXT NOT NULL, author TEXT, run_id TEXT,
                citations TEXT NOT NULL, intents TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS messages_by_conversation ON messages (conversation_id);
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, turn INTEGER NOT NULL, status TEXT NOT NULL,
                input TEXT NOT NULL, record TEXT, started_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS runs_by_conversation ON runs (conversation_id);
            CREATE TABLE IF NOT EXISTS events (
                run_id TEXT NOT NULL, seq INTEGER NOT NULL, ts TEXT NOT NULL, type TEXT NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY (run_id, seq)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS approvals (
                id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, run_id TEXT NOT NULL, status TEXT NOT NULL, "case" TEXT NOT NULL,
                proposed_reply TEXT, decision TEXT, created_at TEXT NOT NULL, decided_at TEXT);
            CREATE TABLE IF NOT EXISTS published (run_id TEXT PRIMARY KEY) WITHOUT ROWID;
            """
        )
        self._waiting: dict[str, set[asyncio.Event]] = {}

    def _run(self, sql: str, *params: object) -> sqlite3.Cursor:
        with self._lock:
            return self._db.execute(sql, params)

    def _all(self, sql: str, *params: object) -> list[dict]:
        with self._lock:
            return [_decode(r) for r in self._db.execute(sql, params)]

    def _one(self, sql: str, *params: object) -> dict | None:
        return next(iter(self._all(sql, *params)), None)

    # ---- conversations -----------------------------------------------------------------

    def create_conversation(self, email: str, subject: str, channel: str) -> dict:
        cid, stamp = f"conv_{uuid.uuid4().hex[:12]}", _now()
        self._run("INSERT INTO conversations VALUES (?, ?, ?, 'open', ?, NULL, NULL, ?, ?)", cid, email.lower(), subject[:120], channel, stamp, stamp)
        return self.conversation(cid)

    def conversation(self, conversation_id: str) -> dict | None:
        return self._one("SELECT * FROM conversations WHERE id = ?", conversation_id)

    def conversations(self, status: str | None = None, limit: int = 100) -> list[dict]:
        return self._all(
            """SELECT c.*, (SELECT body FROM messages m WHERE m.conversation_id = c.id ORDER BY rowid DESC LIMIT 1) AS preview,
                      (SELECT id FROM runs r WHERE r.conversation_id = c.id ORDER BY rowid DESC LIMIT 1) AS last_run_id
               FROM conversations c WHERE (? IS NULL OR c.status = ?) ORDER BY c.updated_at DESC LIMIT ?""",
            status, status, limit,
        )  # fmt: skip

    def update_conversation(self, conversation_id: str, **fields: Any) -> None:
        fields["updated_at"] = _now()
        if "open_case" in fields and fields["open_case"] is not None:
            fields["open_case"] = json.dumps(fields["open_case"])
        assignments = ", ".join(f"{name} = ?" for name in fields)
        self._run(f"UPDATE conversations SET {assignments} WHERE id = ?", *fields.values(), conversation_id)

    def add_message(
        self, conversation_id: str, role: str, body: str, *, author: str | None = None, run_id: str | None = None,
        citations: list[str] | None = None, intents: list[str] | None = None, key: str | None = None,
    ) -> str:  # fmt: skip
        """With a `key`, adding the same message twice (after a crash) has no effect."""
        mid = key or f"msg_{uuid.uuid4().hex[:12]}"
        self._run(
            "INSERT OR IGNORE INTO messages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            mid, conversation_id, role, body, author, run_id, json.dumps(citations or []), json.dumps(intents or []), _now(),
        )  # fmt: skip
        return mid

    def set_intents(self, message_id: str, intents: list[str]) -> None:
        self._run("UPDATE messages SET intents = ? WHERE id = ?", json.dumps(intents), message_id)

    def messages(self, conversation_id: str) -> list[dict]:
        return self._all("SELECT * FROM messages WHERE conversation_id = ? ORDER BY rowid", conversation_id)

    # ---- runs --------------------------------------------------------------------------

    def create_run(self, run_id: str, conversation_id: str, turn: int, input: dict) -> None:
        self._run("INSERT INTO runs VALUES (?, ?, ?, 'running', ?, NULL, ?)", run_id, conversation_id, turn, json.dumps(input), _now())

    def finish_run(self, run_id: str, status: str, record: dict) -> None:
        self._run("UPDATE runs SET status = ?, record = ? WHERE id = ?", status, json.dumps(record), run_id)

    def run(self, run_id: str) -> dict | None:
        return self._one("SELECT * FROM runs WHERE id = ?", run_id)

    def runs(self, conversation_id: str | None = None, status: str | None = None, limit: int = 200) -> list[dict]:
        return self._all(
            "SELECT * FROM runs WHERE (? IS NULL OR conversation_id = ?) AND (? IS NULL OR status = ?) ORDER BY rowid DESC LIMIT ?",
            conversation_id, conversation_id, status, status, limit,
        )  # fmt: skip

    def unpublished(self, limit: int = 200) -> list[dict]:
        """Finished runs the feedback loop has not been told about yet, oldest first."""
        return self._all("SELECT * FROM runs WHERE status != 'running' AND id NOT IN (SELECT run_id FROM published) ORDER BY rowid LIMIT ?", limit)

    def mark_published(self, run_ids: list[str]) -> None:
        with self._lock:
            self._db.executemany("INSERT OR IGNORE INTO published VALUES (?)", [(r,) for r in run_ids])

    # ---- events ------------------------------------------------------------------------

    def append_event(self, run_id: str, event: dict) -> int:
        payload = {k: v for k, v in event.items() if k != "type"}
        with self._lock:
            seq = self._db.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM events WHERE run_id = ?", (run_id,)).fetchone()[0]
            self._db.execute(
                "INSERT INTO events VALUES (?, ?, ?, ?, ?)",
                (run_id, seq, _now(), event["type"], json.dumps(payload, ensure_ascii=False, default=str)),
            )
        for waiter in self._waiting.get(run_id, ()):
            waiter.set()
        return seq

    def events(self, run_id: str, after: int = 0) -> list[dict]:
        rows = self._all("SELECT * FROM events WHERE run_id = ? AND seq > ? ORDER BY seq", run_id, after)
        return [{"seq": r["seq"], "ts": r["ts"], "type": r["type"], **r["payload"]} for r in rows]

    async def follow(self, run_id: str, after: int = 0) -> AsyncIterator[dict]:
        """Events after `after`, then new ones as they arrive, until the run ends."""
        waiter = asyncio.Event()
        self._waiting.setdefault(run_id, set()).add(waiter)
        try:
            while True:
                waiter.clear()
                for event in self.events(run_id, after):
                    after = event["seq"]
                    yield event
                    if event["type"] in LAST_EVENTS:
                        return
                await waiter.wait()
        finally:
            self._waiting[run_id].discard(waiter)
            if not self._waiting[run_id]:
                del self._waiting[run_id]

    # ---- approvals ---------------------------------------------------------------------

    def create_approval(self, run_id: str, conversation_id: str, case: dict, proposed_reply: str | None) -> str:
        """One approval per run, so filing it again after a crash has no effect."""
        aid = f"apr_{run_id.removeprefix('run_')}"
        self._run(
            "INSERT OR IGNORE INTO approvals VALUES (?, ?, ?, 'pending', ?, ?, NULL, ?, NULL)", aid, conversation_id, run_id, json.dumps(case), proposed_reply, _now()
        )  # fmt: skip
        return aid

    def approval(self, approval_id: str) -> dict | None:
        return self._one("SELECT * FROM approvals WHERE id = ?", approval_id)

    def approvals(self, status: str | None = None, conversation_id: str | None = None) -> list[dict]:
        return self._all(
            """SELECT * FROM approvals WHERE (? IS NULL OR status = ?) AND (? IS NULL OR conversation_id = ?)
               ORDER BY json_extract("case", '$.priority') = 'urgent' DESC, created_at""",
            status, status, conversation_id, conversation_id,
        )  # fmt: skip

    def claim_approval(self, approval_id: str, decision: dict) -> bool:
        """Record the decision if nobody has decided yet. Exactly one caller can win."""
        return (
            self._run(
                "UPDATE approvals SET status = 'deciding', decision = ? WHERE id = ? AND status = 'pending'", json.dumps(decision), approval_id
            ).rowcount
            == 1
        )

    def release_approval(self, approval_id: str) -> None:
        """Put a decision that could not be carried out back in the queue."""
        self._run("UPDATE approvals SET status = 'pending', decision = NULL WHERE id = ? AND status = 'deciding'", approval_id)

    def close_approval(self, approval_id: str) -> None:
        self._run("UPDATE approvals SET status = 'decided', decided_at = ? WHERE id = ?", _now(), approval_id)


_JSON = {"open_case", "citations", "intents", "input", "record", "payload", "case", "decision"}


def _decode(row: sqlite3.Row) -> dict:
    return {k: json.loads(row[k]) if k in _JSON and row[k] is not None else row[k] for k in row.keys()}  # noqa: SIM118
