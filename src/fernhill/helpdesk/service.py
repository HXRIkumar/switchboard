"""Fernhill's helpdesk and CRM: tickets, the specialist queues, customer notes.

A separate system from commerce, with its own database and its own idea of a customer. The
assistant files every conversation here as a ticket, and hands a case to a person by
escalating that ticket to a queue with a written summary. Specialists work the queues.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fernhill.clock import now
from fernhill.db import Database, load_seed
from fernhill.errors import Conflict, DomainError, Forbidden, NotFound

EASTERN = ZoneInfo("America/New_York")
QUEUES = {
    "general": "Refund decisions, returns outside the rules, damage and warranty claims, carrier claims, exceptions.",
    "payments": "Payment disputes, double charges, Pay in 4 changes, price adjustments and price match.",
    "safety": "Injuries, fires, gas leaks, recalls and any other product safety report.",
    "account_security": "Suspected unauthorised access, email address changes, account closure.",
    "privacy": "Requests for a copy of personal data or for its deletion.",
}
PRIORITIES = ("normal", "urgent")
OPEN_STATUSES = {"open", "pending_customer", "pending_specialist"}
# Specialist hours in Eastern Time, by weekday (Monday is 0). Closed on Sunday.
HOURS = {0: (8, 20), 1: (8, 20), 2: (8, 20), 3: (8, 20), 4: (8, 20), 5: (9, 17)}


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def next_opening(moment: datetime) -> datetime:
    """The first moment at or after `moment` when specialists are working."""
    local = moment.astimezone(EASTERN)
    for _ in range(8):
        hours = HOURS.get(local.weekday())
        if hours:
            opens = local.replace(hour=hours[0], minute=0, second=0, microsecond=0)
            closes = local.replace(hour=hours[1], minute=0, second=0, microsecond=0)
            if local < opens:
                return opens.astimezone(moment.tzinfo)
            if local < closes:
                return moment
        local = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    raise AssertionError("no opening found within a week")


def sla_due(moment: datetime, priority: str) -> datetime:
    """Urgent: one working hour. Normal: the same time on the next working day."""
    start = next_opening(moment)
    return next_opening(start + (timedelta(hours=1) if priority == "urgent" else timedelta(days=1)))


class HelpdeskService:
    def __init__(self, db: Database | None = None, *, seed: bool = True) -> None:
        self.db = db or Database()
        self.db.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS contacts (email TEXT PRIMARY KEY, doc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS tickets (
                id TEXT PRIMARY KEY, email TEXT NOT NULL, status TEXT NOT NULL, queue TEXT, updated_at TEXT NOT NULL, doc TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS tickets_by_email ON tickets (email, updated_at);
            CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY, email TEXT NOT NULL, created_at TEXT NOT NULL, doc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
            """
        )
        if seed and self.db.one("SELECT 1 FROM contacts LIMIT 1") is None:
            self.load_seed()

    def load_seed(self) -> None:
        customers = {c["id"]: c for c in load_seed("customers")}
        with self.db.transaction() as conn:
            for c in customers.values():
                contact = {k: c[k] for k in ("id", "first_name", "last_name", "email", "phone", "language", "created_at")}
                conn.execute("INSERT INTO contacts VALUES (?, ?)", (c["email"], json.dumps(contact)))
            for t in load_seed("tickets"):
                email = customers[t["customer_id"]]["email"]
                t = {**t, "email": email, "queue": None, "escalation": None, "resolution": t["messages"][-1]["body"]}
                conn.execute("INSERT INTO tickets VALUES (?, ?, ?, ?, ?, ?)", (t["id"], email, t["status"], None, t["updated_at"], json.dumps(t)))
            for n in load_seed("customer_notes"):
                email = customers[n["customer_id"]]["email"]
                conn.execute("INSERT INTO notes VALUES (?, ?, ?, ?)", (n["id"], email, n["created_at"], json.dumps({**n, "email": email})))
            conn.execute("INSERT INTO counters VALUES ('ticket', 6000), ('note', 500)")

    def _next(self, counter: str) -> int:
        self.db.conn.execute("UPDATE counters SET value = value + 1 WHERE name = ?", (counter,))
        return self.db.one("SELECT value FROM counters WHERE name = ?", counter)["value"]

    def _ticket(self, ticket_id: str) -> dict:
        row = self.db.one("SELECT doc FROM tickets WHERE id = ?", ticket_id.strip().upper())
        if row is None:
            raise NotFound("TICKET_NOT_FOUND", "No ticket has this id.")
        return json.loads(row["doc"])

    def _save(self, ticket: dict) -> None:
        ticket["updated_at"] = _iso(now())
        self.db.conn.execute(
            "UPDATE tickets SET status = ?, queue = ?, updated_at = ?, doc = ? WHERE id = ?",
            (ticket["status"], ticket["queue"], ticket["updated_at"], json.dumps(ticket), ticket["id"]),
        )

    # ---- reads -----------------------------------------------------------------------

    def get_customer_context(self, email: str, recent: int = 5) -> dict:
        """What the helpdesk knows about a customer: contact record, specialist notes, recent tickets."""
        email = email.strip().lower()
        row = self.db.one("SELECT doc FROM contacts WHERE email = ?", email)
        tickets = [
            json.loads(r["doc"]) for r in self.db.all("SELECT doc FROM tickets WHERE email = ? ORDER BY updated_at DESC LIMIT ?", email, recent)
        ]
        notes = [json.loads(r["doc"]) for r in self.db.all("SELECT doc FROM notes WHERE email = ? ORDER BY created_at DESC", email)]
        counts = self.db.one(
            "SELECT COUNT(*) AS total, SUM(status IN ('open', 'pending_customer', 'pending_specialist')) AS open FROM tickets WHERE email = ?", email
        )
        return {
            "known_customer": row is not None,
            "contact": json.loads(row["doc"]) if row else None,
            "notes": [{"created_at": n["created_at"], "author": n["author"], "body": n["body"]} for n in notes],
            "recent_tickets": [self._summary(t) for t in tickets],
            "ticket_count": counts["total"],
            "open_ticket_count": counts["open"] or 0,
        }

    @staticmethod
    def _summary(ticket: dict) -> dict:
        return {
            "ticket_id": ticket["id"],
            "subject": ticket["subject"],
            "status": ticket["status"],
            "priority": ticket["priority"],
            "tags": ticket["tags"],
            "order_id": ticket.get("order_id"),
            "created_at": ticket["created_at"],
            "updated_at": ticket["updated_at"],
            "queue": ticket.get("queue"),
            "resolution": ticket.get("resolution"),
        }

    def get_ticket(self, ticket_id: str) -> dict:
        return self._ticket(ticket_id)

    def list_queue(self, queue: str | None = None) -> list[dict]:
        rows = self.db.all(
            "SELECT doc FROM tickets WHERE status = 'pending_specialist' AND (? IS NULL OR queue = ?) ORDER BY updated_at", queue, queue
        )
        tickets = [json.loads(r["doc"]) for r in rows]
        tickets.sort(key=lambda t: (t["priority"] != "urgent", t["escalation"]["sla_due_at"]))
        return tickets

    # ---- writes ----------------------------------------------------------------------

    def create_ticket(
        self,
        email: str,
        subject: str,
        message: str,
        *,
        channel: str = "chat",
        order_id: str | None = None,
        tags: list[str] | None = None,
        idempotency_key: str | None = None,
    ) -> dict:
        email = email.strip().lower()
        request = {"email": email, "subject": subject, "message": message, "channel": channel, "order_id": order_id}

        def apply() -> dict:
            current = _iso(now())
            ticket = {
                "id": f"T-{self._next('ticket')}",
                "email": email,
                "order_id": order_id,
                "subject": subject[:140],
                "channel": channel,
                "status": "open",
                "priority": "normal",
                "tags": sorted(set(tags or [])),
                "assignee": "assistant",
                "queue": None,
                "created_at": current,
                "updated_at": current,
                "escalation": None,
                "resolution": None,
                "messages": [{"author": "customer", "ts": current, "body": message}],
                "internal_notes": [],
            }
            self.db.conn.execute("INSERT INTO tickets VALUES (?, ?, ?, ?, ?, ?)", (ticket["id"], email, "open", None, current, json.dumps(ticket)))
            self.db.audit("assistant", "create_ticket", ticket["id"], {"subject": ticket["subject"]})
            return self._summary(ticket)

        return self.db.idempotent(idempotency_key, "create_ticket", request, apply)

    def add_message(
        self, ticket_id: str, author: str, body: str, *, name: str | None = None, role: str = "assistant", idempotency_key: str | None = None
    ) -> dict:
        if author not in {"customer", "assistant", "specialist"}:
            raise DomainError("INVALID_AUTHOR", "author must be customer, assistant or specialist.")
        if author == "specialist" and role != "specialist":
            raise Forbidden("REQUIRES_SPECIALIST", "Only a specialist can write as a specialist.", requires_specialist=True)

        def apply() -> dict:
            ticket = self._ticket(ticket_id)
            ticket["messages"].append({"author": author, "name": name, "ts": _iso(now()), "body": body})
            if author == "customer" and ticket["status"] in {"pending_customer", "solved"}:
                ticket["status"] = "open"
            self._save(ticket)
            self.db.audit(role, "add_message", ticket["id"], {"author": author, "characters": len(body)})
            return {"ticket_id": ticket["id"], "status": ticket["status"], "message_count": len(ticket["messages"])}

        return self.db.idempotent(idempotency_key, "add_message", {"ticket_id": ticket_id, "author": author, "body": body}, apply)

    def add_internal_note(self, ticket_id: str, body: str, *, author: str = "assistant", idempotency_key: str | None = None) -> dict:
        def apply() -> dict:
            ticket = self._ticket(ticket_id)
            ticket["internal_notes"].append({"author": author, "ts": _iso(now()), "body": body})
            self._save(ticket)
            self.db.audit(author, "add_internal_note", ticket["id"], {"characters": len(body)})
            return {"ticket_id": ticket["id"], "internal_note_count": len(ticket["internal_notes"])}

        return self.db.idempotent(idempotency_key, "add_internal_note", {"ticket_id": ticket_id, "body": body, "author": author}, apply)

    def update_ticket(
        self,
        ticket_id: str,
        *,
        status: str | None = None,
        priority: str | None = None,
        add_tags: list[str] | None = None,
        idempotency_key: str | None = None,
    ) -> dict:
        if status and status not in {"open", "pending_customer", "solved"}:
            raise DomainError(
                "INVALID_STATUS",
                "status must be open, pending_customer or solved.",
                next_step="To hand a ticket to a person, use escalate_ticket instead.",
            )
        if priority and priority not in PRIORITIES:
            raise DomainError("INVALID_PRIORITY", "priority must be normal or urgent.")

        def apply() -> dict:
            ticket = self._ticket(ticket_id)
            if ticket["status"] == "pending_specialist" and status:
                raise Forbidden("TICKET_WITH_SPECIALIST", "This ticket is with a specialist; the assistant cannot change its status.")
            ticket["status"] = status or ticket["status"]
            ticket["priority"] = priority or ticket["priority"]
            ticket["tags"] = sorted(set(ticket["tags"]) | set(add_tags or []))
            self._save(ticket)
            self.db.audit("assistant", "update_ticket", ticket["id"], {"status": status, "priority": priority, "add_tags": add_tags})
            return self._summary(ticket)

        return self.db.idempotent(
            idempotency_key, "update_ticket", {"ticket_id": ticket_id, "status": status, "priority": priority, "add_tags": add_tags}, apply
        )

    def escalate_ticket(
        self,
        ticket_id: str,
        *,
        queue: str,
        priority: str,
        reason_code: str,
        summary: str,
        recommended_action: str | None = None,
        facts: dict | None = None,
        idempotency_key: str | None = None,
    ) -> dict:
        """Hand a ticket to a specialist queue with everything the specialist needs to act."""
        if queue not in QUEUES:
            raise DomainError("UNKNOWN_QUEUE", "There is no queue with this name.", next_step=f"Use one of: {', '.join(QUEUES)}.")
        if priority not in PRIORITIES:
            raise DomainError("INVALID_PRIORITY", "priority must be normal or urgent.")
        if len(summary.strip()) < 40:
            raise DomainError(
                "SUMMARY_TOO_SHORT",
                "The summary must tell the specialist what the customer wants, what was checked, and what is needed.",
                next_step="Write two to five sentences.",
            )
        request = {"ticket_id": ticket_id, "queue": queue, "priority": priority, "reason_code": reason_code, "summary": summary}

        def apply() -> dict:
            ticket = self._ticket(ticket_id)
            if ticket["status"] == "pending_specialist":
                raise Conflict(
                    "ALREADY_ESCALATED",
                    f"Ticket {ticket['id']} is already with the {ticket['queue']} queue.",
                    next_step="Add an internal note with any new information instead.",
                )
            current = now()
            ticket.update(status="pending_specialist", queue=queue, priority=priority, assignee=f"queue:{queue}")
            ticket["escalation"] = {
                "escalated_at": _iso(current),
                "queue": queue,
                "priority": priority,
                "reason_code": reason_code,
                "summary": summary.strip(),
                "recommended_action": recommended_action,
                "facts": facts or {},
                "sla_due_at": _iso(sla_due(current, priority)),
                "decision": None,
            }
            ticket["tags"] = sorted(set(ticket["tags"]) | {"escalated", reason_code.lower()})
            self._save(ticket)
            self.db.audit("assistant", "escalate_ticket", ticket["id"], {"queue": queue, "priority": priority, "reason_code": reason_code})
            return {
                "ticket_id": ticket["id"],
                "status": ticket["status"],
                "queue": queue,
                "priority": priority,
                "sla_due_at": ticket["escalation"]["sla_due_at"],
                "specialists_available_now": next_opening(current) == current,
            }

        return self.db.idempotent(idempotency_key, "escalate_ticket", request, apply)

    def add_customer_note(self, email: str, body: str, *, author: str = "assistant", idempotency_key: str | None = None) -> dict:
        email = email.strip().lower()

        def apply() -> dict:
            note = {"id": f"N-{self._next('note')}", "email": email, "author": author, "created_at": _iso(now()), "body": body.strip()}
            self.db.conn.execute("INSERT INTO notes VALUES (?, ?, ?, ?)", (note["id"], email, note["created_at"], json.dumps(note)))
            self.db.audit(author, "add_customer_note", note["id"], {"characters": len(note["body"])})
            return note

        return self.db.idempotent(idempotency_key, "add_customer_note", {"email": email, "body": body, "author": author}, apply)

    # ---- specialist-only -------------------------------------------------------------

    def record_decision(self, ticket_id: str, *, specialist: str, decision: str, reply: str, role: str, idempotency_key: str | None = None) -> dict:
        """A specialist's decision on an escalated ticket, with the reply sent to the customer."""
        if role != "specialist":
            raise Forbidden("REQUIRES_SPECIALIST", "Only a specialist can decide an escalated ticket.", requires_specialist=True)

        def apply() -> dict:
            ticket = self._ticket(ticket_id)
            if ticket["status"] != "pending_specialist":
                raise Conflict("NOT_PENDING", f"Ticket {ticket['id']} is not waiting for a specialist.")
            current = _iso(now())
            ticket["escalation"]["decision"] = {"by": specialist, "at": current, "decision": decision}
            ticket["messages"].append({"author": "specialist", "name": specialist, "ts": current, "body": reply})
            ticket.update(status="solved", assignee=specialist, resolution=decision)
            self._save(ticket)
            self.db.audit(f"specialist:{specialist}", "record_decision", ticket["id"], {"decision": decision})
            return self._summary(ticket)

        return self.db.idempotent(idempotency_key, "record_decision", {"ticket_id": ticket_id, "decision": decision, "reply": reply}, apply)

    def audit_log(self, subject: str | None = None) -> list[dict]:
        rows = self.db.all("SELECT * FROM audit_log WHERE (? IS NULL OR subject = ?) ORDER BY id", subject, subject)
        return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]
