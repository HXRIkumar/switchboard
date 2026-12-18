"""SQLite storage shared by the two mock systems.

Each system owns its own database. Records are stored as JSON documents with the few columns
that are looked up. Writes go through `transaction()`, and `idempotent()` stores a write's
response in the same transaction as the write itself, so a retried request can never apply
twice, even if the first response was lost on the way back.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from fernhill.clock import now
from fernhill.errors import Conflict

SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"

_seed_cache: dict[str, str] = {}


def load_seed(name: str, seed_dir: Path = SEED_DIR) -> list | dict:
    """Parse a seed file. The text is cached; every caller gets its own parsed copy."""
    key = str(seed_dir / f"{name}.json")
    if key not in _seed_cache:
        _seed_cache[key] = Path(key).read_text()
    return json.loads(_seed_cache[key])


class Database:
    def __init__(self, path: str = ":memory:") -> None:
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.lock = threading.RLock()
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS idempotency (
                key TEXT PRIMARY KEY, operation TEXT NOT NULL, request_hash TEXT NOT NULL,
                response TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor TEXT NOT NULL,
                action TEXT NOT NULL, subject TEXT NOT NULL, detail TEXT NOT NULL);
            """
        )

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            else:
                self.conn.execute("COMMIT")

    def one(self, sql: str, *params: object) -> sqlite3.Row | None:
        with self.lock:
            return self.conn.execute(sql, params).fetchone()

    def all(self, sql: str, *params: object) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, params).fetchall()

    def audit(self, actor: str, action: str, subject: str, detail: dict) -> None:
        self.conn.execute(
            "INSERT INTO audit_log (ts, actor, action, subject, detail) VALUES (?, ?, ?, ?, ?)",
            (now().isoformat(timespec="seconds"), actor, action, subject, json.dumps(detail, sort_keys=True)),
        )

    def idempotent(self, key: str | None, operation: str, request: dict, apply: Callable[[], dict]) -> dict:
        """Run `apply` once per idempotency key.

        The first call runs `apply` and records its response in the same transaction. A repeat
        with the same key and the same request returns the recorded response with
        `idempotent_replay: true`. The same key with a different request is a caller bug and
        is refused.
        """
        request_hash = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        with self.transaction() as conn:
            if key:
                row = conn.execute("SELECT operation, request_hash, response FROM idempotency WHERE key = ?", (key,)).fetchone()
                if row:
                    if row["operation"] != operation or row["request_hash"] != request_hash:
                        raise Conflict(
                            "IDEMPOTENCY_KEY_REUSED",
                            "This idempotency key was already used for a different request.",
                            next_step="Use a new key for a new request; reuse a key only to retry the same request.",
                        )
                    return {**json.loads(row["response"]), "idempotent_replay": True}
            response = apply()
            if key:
                conn.execute(
                    "INSERT INTO idempotency (key, operation, request_hash, response, created_at) VALUES (?, ?, ?, ?, ?)",
                    (key, operation, request_hash, json.dumps(response), now().isoformat(timespec="seconds")),
                )
            return {**response, "idempotent_replay": False}
