"""What each role returns. Closed vocabularies wherever code acts on the value."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Intent = Literal[
    "order_status", "missing_parcel", "address_change", "cancel_order", "return_request", "refund_request", "late_delivery",
    "price_adjustment", "price_match", "recall", "loyalty", "product_question", "policy_question", "damaged_or_wrong_item", "warranty",
    "payment_problem", "account_change", "smalltalk", "out_of_scope",
]  # fmt: skip
Escalation = Literal[
    "none", "safety", "account_compromised", "legal", "human_request", "privacy", "damaged_or_wrong_item", "warranty", "payment_dispute", "double_charge",
]  # fmt: skip
NeedsSpecialist = Literal[
    "none", "recall", "lost_parcel", "late_delivery", "return_review", "cancel_review", "redirect", "price_adjustment", "price_match", "refund_decision", "account_change",
]  # fmt: skip


class Triage(BaseModel):
    intents: list[Intent]
    escalation: Escalation
    needs_knowledge: bool
    needs_action: bool
    search_queries: list[str]
    language: str


class PolicyFact(BaseModel):
    fact: str
    passage_id: str
    quote: str = Field(description="Copied word for word from the passage.")


class PolicyAnswer(BaseModel):
    facts: list[PolicyFact]
    answerable: bool
    missing: str | None


class ActionReport(BaseModel):
    findings: str
    question: str | None
    needs_specialist: NeedsSpecialist
    resolved: bool


class Reply(BaseModel):
    reply: str
    citations: list[str]


class Issue(BaseModel):
    kind: Literal["unsupported", "promise", "missed", "disclosure", "wrong_action"]
    detail: str


class Review(BaseModel):
    reasoning: str
    verdict: Literal["approve", "revise"]
    issues: list[Issue]


class Handoff(BaseModel):
    summary: str
    recommended_action: str


class SingleReply(BaseModel):
    reply: str
    citations: list[str]
    waiting_for_customer: bool
