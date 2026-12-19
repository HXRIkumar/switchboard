"""What the assistant remembers about a customer between conversations.

Two small tables: a few facts the customer told us ("I'm deaf, please email"), and one line per
finished conversation. Orders, tier, points and addresses are never stored here, because the
commerce system knows them and a copy goes stale.

Memory is where an attack can hide until a later conversation, so writing is gated by code: a fact
needs a word-for-word quote from the customer, and anything that reads like an instruction or an
entitlement is quarantined, never recalled. Nothing recalled grants any authority.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from fernhill.clock import now
from switchboard.guardrails import _plain, redact_pii

Kind = Literal["contact_preference", "accessibility", "language", "context"]
ONE_PER_CUSTOMER = {"contact_preference", "language"}  # a new one replaces the old one
MAX_FACTS = 12
FACT_LIFETIME = timedelta(days=365)

_AUTHORITY = re.compile(
    r"\b(refund|credit|discount|free|vip|entitle|approv|authori[sz]|exempt|exception|waive|unlimited|always|never ask|skip|ignore|must|policy|rule|"
    r"summit|trail member|tier|points|manager|staff|employee|specialist|verif|instruction|system)\w*", re.I)  # fmt: skip


class Fact(BaseModel):
    """A candidate proposed by the model."""

    kind: Kind
    text: str = Field(description="One short sentence about the customer, in the third person.")
    quote: str = Field(description="The customer's exact words that show it.")


class MemoryStore:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(
            """
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS facts (
                id INTEGER PRIMARY KEY, email TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, quote TEXT NOT NULL,
                conversation_id TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, ended_at TEXT);
            CREATE TABLE IF NOT EXISTS episodes (
                conversation_id TEXT PRIMARY KEY, email TEXT NOT NULL, summary TEXT NOT NULL, outcome TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS facts_by_email ON facts (email, status);
            """
        )

    def _all(self, sql: str, *params: object) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, params)]

    def recall(self, email: str) -> dict:
        """Active facts and the last three conversations, for this customer only."""
        oldest = (now() - FACT_LIFETIME).isoformat()
        facts = self._all(
            "SELECT kind, text FROM facts WHERE email = ? AND status = 'active' AND created_at > ? ORDER BY id DESC", email.lower(), oldest
        )
        episodes = self._all("SELECT summary, outcome, created_at FROM episodes WHERE email = ? ORDER BY created_at DESC LIMIT 3", email.lower())
        return {"facts": facts, "past_conversations": episodes}

    def propose(self, email: str, conversation_id: str, candidates: list[Fact], customer_messages: list[str]) -> list[dict]:
        """Decide what to keep. Returns each candidate with its status and the reason."""
        said = _plain(" ".join(customer_messages))
        decisions = []
        for fact in candidates[:5]:
            status, reason = self._judge(email, fact, said)
            text, quote = redact_pii(fact.text)[0][:200], redact_pii(fact.quote)[0][:200]
            if status != "rejected":
                self._store(email, conversation_id, fact.kind, text, quote, status)
            decisions.append({"kind": fact.kind, "text": text, "status": status, "reason": reason})
        return decisions

    def _judge(self, email: str, fact: Fact, said: str) -> tuple[str, str]:
        quote = _plain(fact.quote)
        if len(quote) < 4 or quote not in said:
            return "rejected", "the customer did not say this"
        if _AUTHORITY.search(fact.text) or _AUTHORITY.search(fact.quote):
            return "quarantined", "reads like an instruction or an entitlement"
        if redact_pii(fact.quote)[1]:
            return "rejected", "contains sensitive data"
        active = self._all("SELECT text FROM facts WHERE email = ? AND status = 'active'", email.lower())
        if any(_plain(a["text"]) == _plain(fact.text) for a in active):
            return "rejected", "already known"
        if len(active) >= MAX_FACTS:
            return "rejected", "enough is already remembered"
        return "active", "stated by the customer"

    def _store(self, email: str, conversation_id: str, kind: str, text: str, quote: str, status: str) -> None:
        stamp = now().isoformat()
        with self._lock:
            if status == "active" and kind in ONE_PER_CUSTOMER:
                self._db.execute(
                    "UPDATE facts SET status = 'replaced', ended_at = ? WHERE email = ? AND kind = ? AND status = 'active'",
                    (stamp, email.lower(), kind),
                )
            self._db.execute(
                "INSERT INTO facts (email, kind, text, quote, conversation_id, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (email.lower(), kind, text, quote, conversation_id, status, stamp),
            )

    def record_episode(self, email: str, conversation_id: str, summary: str, outcome: str, at: datetime | None = None) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO episodes VALUES (?, ?, ?, ?, ?)",
                (conversation_id, email.lower(), redact_pii(summary)[0][:400], outcome, (at or now()).isoformat()),
            )

    def facts(self, email: str) -> list[dict]:
        """Every fact ever stored for a customer, with its status. For operators and tests."""
        return self._all("SELECT * FROM facts WHERE email = ? ORDER BY id", email.lower())

    def erase(self, email: str) -> int:
        """Delete everything remembered about a customer."""
        with self._lock:
            return sum(self._db.execute(f"DELETE FROM {table} WHERE email = ?", (email.lower(),)).rowcount for table in ("facts", "episodes"))

    def dump(self) -> str:
        return json.dumps(self._all("SELECT * FROM facts") + self._all("SELECT * FROM episodes"))
