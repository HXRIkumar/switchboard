"""Request and response shapes of the HTTP API.

Requests are strict: unknown fields are rejected and every string has a ceiling, so a client
bug or a hostile client fails at the door with a 422 instead of inside a run. Responses that
mirror runtime data (run records, conversations, approvals) allow extra fields: the runtime
owns those records and the API must not drop a field it does not know about yet.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_MESSAGE_CHARS = 8000
ConversationStatus = Literal["open", "waiting_customer", "pending_specialist", "solved"]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NewConversation(_Request):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    channel: str = Field(default="chat", pattern=r"^[a-z_]{1,20}$")

    @field_validator("email")
    @classmethod
    def lower_case(cls, value: str) -> str:
        return value.lower()


class NewMessage(_Request):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


class DecisionRequest(_Request):
    decision: Literal["approve", "edit", "reject"]
    specialist: str = Field(min_length=1, max_length=120)
    reply: str | None = Field(default=None, min_length=1, max_length=MAX_MESSAGE_CHARS)
    action: dict[str, Any] | None = None

    @model_validator(mode="after")
    def edit_changes_something(self) -> DecisionRequest:
        if self.decision == "edit" and self.reply is None and self.action is None:
            raise ValueError("an edit decision needs a reply or an action to replace the proposed one")
        return self


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorBody(BaseModel):
    error: ErrorDetail


class TurnAccepted(BaseModel):
    conversation_id: str
    run_id: str


class MessageAccepted(BaseModel):
    run_id: str


class Budget(BaseModel):
    limit_usd: float
    spent_usd: float | None  # None when the spend ledger is not available in this process
    remaining_usd: float | None


class Health(BaseModel):
    status: Literal["ok"]
    mode: str
    model: str
    budget: Budget


class _Open(BaseModel):
    model_config = ConfigDict(extra="allow")


class CustomerRef(BaseModel):
    email: str
    name: str | None = None
    tier: str | None = None


class ConversationSummary(_Open):
    id: str
    customer: CustomerRef
    subject: str | None = None
    status: str
    priority: str | None = None
    preview: str | None = None
    updated_at: str | None = None
    last_run_id: str | None = None
    escalation: dict[str, Any] | None = None


class Message(_Open):
    id: str
    role: str
    body: str
    created_at: str | None = None
    run_id: str | None = None
    citations: list[dict[str, Any]] = []


class CustomerPanel(BaseModel):
    profile: dict[str, Any] | None
    loyalty: dict[str, Any] | None
    recent_orders: list[dict[str, Any]]
    notes: list[dict[str, Any]]
    memory: dict[str, Any]
    unavailable: list[str]  # the panel sections whose source system could not answer


class RunView(_Open):
    """A RunRecord (contract section 9.2), or the same shape folded from events while it runs."""

    run_id: str
    conversation_id: str | None = None
    turn: int | None = None
    status: Literal["running", "completed", "waiting_approval", "failed"]
    outcome: str | None = None
    reply: str | None = None
    citations: list[dict[str, Any]] = []
    triage: dict[str, Any] = {}
    retrieved: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    llm_calls: list[dict[str, Any]] = []
    guardrails: list[dict[str, Any]] = []
    escalation: dict[str, Any] | None = None
    cost_usd: float = 0.0
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    duration_ms: float | None = None
    revisions: int = 0
    error: str | None = None


class ConversationDetail(BaseModel):
    conversation: ConversationSummary
    messages: list[Message]
    customer: CustomerPanel
    runs: list[RunView]
    pending_approval: dict[str, Any] | None


class Stats(BaseModel):
    conversations: int
    runs: int
    automated_resolution_rate: float | None  # None until there is at least one conversation
    escalation_rate: float | None
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    mean_cost_per_conversation_usd: float | None
    outcomes: dict[str, int]
    budget: Budget


class EvalRunSummary(BaseModel):
    id: str
    created_at: str | None = None
    git_sha: str | None = None
    mode: str | None = None
    model: str | None = None
    n_cases: int | None = None
    trials: int | None = None
    metrics: dict[str, Any] = {}


class Passage(BaseModel):
    id: str
    doc_id: str
    doc_title: str
    section: str
    heading: str
    category: str
    last_updated: str
    text: str
