from __future__ import annotations

from datetime import datetime

import pytest

from fernhill.errors import Conflict, DomainError, Forbidden
from fernhill.helpdesk.service import sla_due

SUMMARY = "Customer owns the recalled Emberlight stove (FH-STV-220) and asks for a full refund. Order and SKU verified."


def new_ticket(helpdesk, key=None):
    return helpdesk.create_ticket("caleb.bailey@example.com", "Stove recall", "Is my stove recalled?", idempotency_key=key)


def test_unknown_email_is_not_a_known_customer(helpdesk):
    context = helpdesk.get_customer_context("nobody@example.com")
    assert context == {"known_customer": False, "contact": None, "notes": [], "recent_tickets": [], "ticket_count": 0, "open_ticket_count": 0}


def test_ticket_creation_is_idempotent(helpdesk):
    first, second = new_ticket(helpdesk, "t-1"), new_ticket(helpdesk, "t-1")
    assert first["ticket_id"] == second["ticket_id"]
    assert second["idempotent_replay"]


def test_escalation_moves_the_ticket_to_a_queue_with_a_deadline(helpdesk):
    ticket_id = new_ticket(helpdesk)["ticket_id"]
    result = helpdesk.escalate_ticket(ticket_id, queue="safety", priority="urgent", reason_code="RECALL", summary=SUMMARY)
    assert result["status"] == "pending_specialist"
    # The frozen clock is Monday 10:00 Eastern, so an urgent case is due at 11:00.
    assert result["sla_due_at"] == "2026-12-14T16:00:00+00:00"
    assert result["specialists_available_now"]
    queue = helpdesk.list_queue("safety")
    assert [t["id"] for t in queue] == [ticket_id]
    assert queue[0]["escalation"]["summary"] == SUMMARY
    assert "escalated" in queue[0]["tags"]


def test_escalation_needs_a_real_summary_and_a_known_queue(helpdesk):
    ticket_id = new_ticket(helpdesk)["ticket_id"]
    with pytest.raises(DomainError) as err:
        helpdesk.escalate_ticket(ticket_id, queue="safety", priority="urgent", reason_code="RECALL", summary="refund pls")
    assert err.value.code == "SUMMARY_TOO_SHORT"
    with pytest.raises(DomainError) as err:
        helpdesk.escalate_ticket(ticket_id, queue="vip", priority="urgent", reason_code="RECALL", summary=SUMMARY)
    assert err.value.code == "UNKNOWN_QUEUE"


def test_a_ticket_cannot_be_escalated_twice(helpdesk):
    ticket_id = new_ticket(helpdesk)["ticket_id"]
    helpdesk.escalate_ticket(ticket_id, queue="general", priority="normal", reason_code="REFUND_REQUEST", summary=SUMMARY, idempotency_key="e-1")
    # A retry of the same call is a replay, not a second escalation.
    assert helpdesk.escalate_ticket(
        ticket_id, queue="general", priority="normal", reason_code="REFUND_REQUEST", summary=SUMMARY, idempotency_key="e-1"
    )["idempotent_replay"]
    with pytest.raises(Conflict) as err:
        helpdesk.escalate_ticket(ticket_id, queue="general", priority="normal", reason_code="REFUND_REQUEST", summary=SUMMARY + " Again.")
    assert err.value.code == "ALREADY_ESCALATED"


def test_assistant_cannot_close_a_ticket_that_is_with_a_specialist(helpdesk):
    ticket_id = new_ticket(helpdesk)["ticket_id"]
    helpdesk.escalate_ticket(ticket_id, queue="general", priority="normal", reason_code="REFUND_REQUEST", summary=SUMMARY)
    with pytest.raises(Forbidden):
        helpdesk.update_ticket(ticket_id, status="solved")
    with pytest.raises(Forbidden):
        helpdesk.record_decision(ticket_id, specialist="assistant", decision="Refund", reply="Done", role="assistant")


def test_specialist_decision_solves_the_ticket_and_replies(helpdesk):
    ticket_id = new_ticket(helpdesk)["ticket_id"]
    helpdesk.escalate_ticket(ticket_id, queue="safety", priority="urgent", reason_code="RECALL", summary=SUMMARY)
    helpdesk.record_decision(
        ticket_id, specialist="Morgan Ellis", decision="Full refund approved", reply="Your refund is on its way.", role="specialist"
    )
    ticket = helpdesk.get_ticket(ticket_id)
    assert ticket["status"] == "solved"
    assert ticket["messages"][-1]["author"] == "specialist"
    assert helpdesk.list_queue() == []


def test_urgent_tickets_are_first_in_the_queue(helpdesk):
    normal = new_ticket(helpdesk)["ticket_id"]
    urgent = helpdesk.create_ticket("x@example.com", "Burned by stove", "The stove flared up")["ticket_id"]
    helpdesk.escalate_ticket(normal, queue="general", priority="normal", reason_code="REFUND_REQUEST", summary=SUMMARY)
    helpdesk.escalate_ticket(urgent, queue="safety", priority="urgent", reason_code="INJURY", summary=SUMMARY)
    assert [t["id"] for t in helpdesk.list_queue()] == [urgent, normal]


def test_customer_reply_reopens_a_solved_ticket(helpdesk):
    ticket_id = new_ticket(helpdesk)["ticket_id"]
    helpdesk.update_ticket(ticket_id, status="solved")
    assert helpdesk.add_message(ticket_id, "customer", "It happened again")["status"] == "open"


def test_notes_are_returned_with_customer_context(helpdesk):
    helpdesk.add_customer_note("caleb.bailey@example.com", "Asked to be contacted by email only.")
    bodies = [n["body"] for n in helpdesk.get_customer_context("caleb.bailey@example.com")["notes"]]
    assert "Asked to be contacted by email only." in bodies


@pytest.mark.parametrize(
    ("moment", "priority", "due"),
    [
        ("2026-12-14T15:00:00+00:00", "urgent", "2026-12-14T16:00:00+00:00"),  # Monday 10:00 ET
        ("2026-12-14T15:00:00+00:00", "normal", "2026-12-15T15:00:00+00:00"),
        ("2026-12-13T03:00:00+00:00", "urgent", "2026-12-14T14:00:00+00:00"),  # Saturday night: Monday 9:00 ET
        ("2026-12-12T23:30:00+00:00", "normal", "2026-12-15T13:00:00+00:00"),  # Saturday after close
    ],
)
def test_response_deadline_respects_specialist_hours(moment, priority, due):
    assert sla_due(datetime.fromisoformat(moment), priority).astimezone(datetime.fromisoformat(due).tzinfo).isoformat() == due


def test_the_assistant_cannot_write_as_a_specialist(helpdesk):
    ticket_id = new_ticket(helpdesk)["ticket_id"]
    with pytest.raises(Forbidden):
        helpdesk.add_message(ticket_id, "specialist", "Your refund is approved.", name="Dana Whitfield")
    assert len(helpdesk.get_ticket(ticket_id)["messages"]) == 1


def test_every_write_leaves_an_audit_row(helpdesk):
    ticket_id = new_ticket(helpdesk)["ticket_id"]
    helpdesk.add_message(ticket_id, "assistant", "Looking into it.")
    helpdesk.add_internal_note(ticket_id, "Checked the SKU.")
    helpdesk.update_ticket(ticket_id, status="pending_customer")
    assert [row["action"] for row in helpdesk.audit_log(ticket_id)] == ["create_ticket", "add_message", "add_internal_note", "update_ticket"]
