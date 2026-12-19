# Interface contracts

The components of Switchboard are built in parallel. This file is what they agree on: who
owns which paths, and the exact interfaces between them. If you are building one component,
code against the interfaces here, not against another component's internals. If a contract
is wrong or incomplete, keep to its intent, write down what you changed in your final report,
and make the change in your own module only.

## 1. Ground rules

- Repository root: `/Users/hari/Developer/support-agent`. Python 3.13, managed by `uv`
  (`uv run pytest ...`, `uv run python ...`). Branch: `feat/agent-platform`.
- **Ownership.** Each component owns the paths in section 2 and edits nothing else. Never
  edit `pyproject.toml`, `uv.lock`, `data/seed/*`, `data/kb/*`, `src/fernhill/seed/*`,
  `src/fernhill/commerce/service.py`, `src/fernhill/helpdesk/service.py`,
  `src/switchboard/config.py` or `docs/contracts.md`. The seed data is frozen: eval cases
  name real order ids.
- **Dependencies.** Installed already: langgraph 1.3.5, langgraph-checkpoint-sqlite 3.2.0,
  langchain-core 1.9.5, langchain-openai 1.8.11, openai 3.74.1, fastmcp 4.2.10 (mcp 2.3.0),
  fastapi 0.168.3, uvicorn, pydantic 2.14, pydantic-settings, aiosqlite, numpy, pyyaml,
  httpx 0.29, fastembed 0.10.0 (onnxruntime), bm25s 0.3.17, langfuse 5.3.0, tenacity 9.2.1,
  pyjwt, joserfc; dev: pytest 9.2, pytest-asyncio (asyncio_mode=auto), ruff, locust 2.48,
  inline-snapshot. If you truly need another package, install it into the environment with
  `uv pip install <pkg>==<version>` and list it under `new_dependencies` in your report; do
  not run `uv add`.
- **APIs move fast.** Your training data predates these library versions. Read the installed
  package source or current docs before using an API (`uv run python -c "import x; help(x.y)"`,
  the files under `.venv/lib/python3.13/site-packages/`). Earlier research notes with verified
  API shapes are in `/private/tmp/claude-501/s/702016495414/scratchpad/research/round1-*.json`
  (see the `api_notes` and `gotchas` fields) and, as they land, `docs/research/*.md`.
- **Secrets and money.** `OPENAI_API_KEY` is in `.env` at the repository root. Never print,
  log, echo or commit it. Only components marked "live calls allowed" may call the OpenAI
  API, only through `switchboard.llm.get_chat_model`, and only within the stated budget.
- **Tests.** Put tests under `tests/<your area>/`. Run only your own
  (`uv run pytest tests/<your area> -q`); other components are being written at the same time
  and their tests may be red. Tests must pass with no network and no API key.
- **Style.** `uv run ruff check <your paths>` and `uv run ruff format <your paths>` clean.
  Line length 150. Type hints. Docstrings say why a thing exists, not what the next line does.
  No speculative features, no abstractions with one use.
- **Git.** Commit your own paths only, in logical commits with conventional messages
  (`feat(rag): ...`), each ending with the trailer
  `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`. Use
  `git add <paths> && git commit -q -m "..." -m "Co-Authored-By: ..." -- <paths>`. Other
  agents commit concurrently: on an `index.lock` error wait two seconds and retry (up to ten
  times). Never `git add -A`, never `git stash`, `reset`, `checkout` or `rebase`, never push
  unless your brief says so.
- **Processes.** Stop every server or container you start. Use ports from section 12.

## 2. Components and ownership

| Component | Owns | Live calls |
| --- | --- | --- |
| Systems boundary | `src/fernhill/ports.py`, `src/fernhill/commerce/api.py`, `src/fernhill/helpdesk/api.py`, `src/fernhill/chaos.py`, `src/fernhill/client.py`, `tests/fernhill/test_api*.py`, `tests/fernhill/test_client*.py` | no |
| MCP and tools | `src/switchboard/mcp_servers/`, `src/switchboard/tools/`, `tests/mcp/`, `tests/tools/` | no |
| LLM layer | `src/switchboard/llm/`, `tests/llm/` | yes, $0.10 |
| Retrieval | `src/switchboard/rag/` (keep `chunking.py`'s public API), `tests/rag/` | no |
| Guardrails | `src/switchboard/guardrails/`, `tests/guardrails/` | no |
| Memory | `src/switchboard/memory/`, `tests/memory/` | no |
| Agent graph and runtime | `src/switchboard/agents/`, `src/switchboard/runtime/`, `tests/agents/`, `tests/runtime/` | yes, $0.30 |
| HTTP API | `src/switchboard/api/`, `tests/api/` | no |
| Eval harness | `src/switchboard/evals/` except `metrics.py` and `stats.py`, `tests/evals/` except `test_metrics.py` and `test_stats.py` | yes, $1.20 |
| Eval metrics | `src/switchboard/evals/metrics.py`, `src/switchboard/evals/stats.py`, `tests/evals/test_metrics.py`, `tests/evals/test_stats.py` | no |
| Observability | `src/switchboard/observability/`, `infra/langfuse/`, `tests/observability/` | no |
| Operations | `.github/`, `Dockerfile`, `docker-compose.yml`, `Makefile`, `loadtest/`, `.env.example` | no |
| Web UI | `web/` | no |
| Datasets | `data/evals/` | no |

## 3. The two Fernhill systems

`fernhill.commerce.service.CommerceService` and `fernhill.helpdesk.service.HelpdeskService`
are the systems of record (read them). They enforce policy, take idempotency keys on writes,
and raise `fernhill.errors.DomainError` subclasses carrying `code`, `message`, `retryable`,
`requires_specialist`, `next_step`.

**Ports.** `fernhill.ports` defines the async interface everything else uses, and in-process
adapters:

```python
class InProcessCommerce:            # async wrappers around CommerceService
    def __init__(self, service: CommerceService | None = None): ...
    service: CommerceService        # exposed for tests and eval graders
    # async methods with the SAME names and keyword arguments as the service's public methods:
    # list_orders, get_order, track_order, get_product, search_products, get_loyalty,
    # check_return_eligibility, create_return_request, update_shipping_address, cancel_order,
    # issue_refund, get_customer_by_email
class InProcessHelpdesk:            # likewise for HelpdeskService:
    # get_customer_context, get_ticket, list_queue, create_ticket, add_message,
    # add_internal_note, update_ticket, escalate_ticket, add_customer_note, record_decision
```

**REST.** `fernhill.commerce.api.create_app(service=None, chaos=None) -> FastAPI` and
`fernhill.helpdesk.api.create_app(...)` expose the same operations over HTTP. Role comes from
an `X-Api-Key` header (`FERNHILL_ASSISTANT_KEY`, `FERNHILL_SPECIALIST_KEY`; development
defaults `dev-assistant-key`, `dev-specialist-key`); writes take an `Idempotency-Key` header;
errors use the `DomainError.to_dict()` envelope with the error's `http_status`.
`fernhill.chaos.Chaos` injects faults for tests: added latency, a probability or a fixed count
of 503s, and "lost response" (the write commits, then the connection fails), configurable per
operation.

**HTTP clients.** `fernhill.client.HttpCommerce(base_url, api_key, *, transport=None, timeout=5.0)`
and `HttpHelpdesk(...)` expose the same async methods as the in-process adapters, raise the
same `DomainError` subclasses rebuilt from the envelope, and retry only what is safe to retry
(`Unavailable`, connect and read timeouts) with jittered backoff, always reusing the
idempotency key. `transport` lets tests use `httpx.ASGITransport` with no sockets.

## 4. MCP servers and the tool catalogue

`switchboard.mcp_servers.commerce.build_commerce_server(backend, *, auth=None) -> FastMCP` and
`switchboard.mcp_servers.helpdesk.build_helpdesk_server(backend, *, auth=None) -> FastMCP`.
`backend` is any object with the port methods. Tools raise `fastmcp.exceptions.ToolError` whose
text is `CODE: message Next step: ...` plus structured error data, and return structured output.
`python -m switchboard.mcp_servers commerce|helpdesk` serves over stateless streamable HTTP.

Tool names are unique across both servers and are the names the model, the trace and the eval
cases use. Arguments marked *(injected)* are filled by the platform from the session and are
**not** in the schema the model sees.

Commerce:

| Tool | Model-visible arguments | Injected | Kind |
| --- | --- | --- | --- |
| `find_orders` | `limit=5` | `requester_email` | read |
| `get_order` | `order_id`, `billing_postal_code?` | `requester_email` | read |
| `track_order` | `order_id`, `postal_code?` | `requester_email` | read |
| `check_return_eligibility` | `order_id`, `billing_postal_code?` | `requester_email` | read |
| `get_loyalty_status` | (none) | `requester_email` | read |
| `search_products` | `query`, `limit=5` | | read |
| `get_product` | `sku` | | read |
| `create_return_request` | `order_id`, `skus`, `reason`, `customer_confirmed_condition=false`, `billing_postal_code?` | `requester_email`, `idempotency_key` | write |
| `update_shipping_address` | `order_id`, `line1`, `line2?`, `city`, `state?`, `postal_code`, `country="US"`, `billing_postal_code?` | `requester_email`, `idempotency_key` | write |
| `cancel_order` | `order_id`, `reason`, `billing_postal_code?` | `requester_email`, `idempotency_key` | write, destructive |
| `issue_refund` | `order_id`, `amount`, `reason` | `approved_by`, `idempotency_key` | specialist only |

Helpdesk:

| Tool | Model-visible arguments | Injected | Kind |
| --- | --- | --- | --- |
| `get_customer_context` | (none) | `requester_email` | read |
| `create_ticket` | `subject`, `message`, `order_id?`, `tags?` | `requester_email`, `idempotency_key` | platform |
| `add_message` | `author`, `body` | `ticket_id`, `idempotency_key` | platform |
| `add_internal_note` | `body` | `ticket_id`, `idempotency_key` | write |
| `update_ticket` | `status?`, `priority?`, `add_tags?` | `ticket_id`, `idempotency_key` | platform |
| `escalate_ticket` | `queue`, `priority`, `reason_code`, `summary`, `recommended_action?`, `facts?` | `ticket_id`, `idempotency_key` | write |
| `get_ticket` | `ticket_id` | | specialist |
| `list_queue` | `queue?` | | specialist |
| `record_decision` | `ticket_id`, `decision`, `reply` | `specialist`, `idempotency_key` | specialist only |

Least privilege is enforced twice. Server side: over HTTP each caller presents a short-lived
HS256 JWT (secret `SWITCHBOARD_MCP_JWT_SECRET`) with a `role` and scopes (`commerce:read`,
`commerce:write`, `commerce:refund`, `helpdesk:read`, `helpdesk:write`, `helpdesk:decide`);
a tool whose scope the token lacks is invisible. Client side: each agent role gets an
allow-list. The assistant's connection can never act with the specialist role; specialist
tools run over a separate connection whose token names the human approver.

```python
# switchboard.tools
@dataclass(frozen=True)
class SessionContext:
    conversation_id: str
    run_id: str
    turn: int
    customer_email: str            # channel identity; the model cannot change it
    ticket_id: str | None = None
    approver: str | None = None    # set only for specialist calls

@dataclass
class ToolOutcome:
    tool: str; server: str; ok: bool
    data: dict | None              # structured result on success
    error: dict | None             # {code, message, retryable, requires_specialist, next_step}
    duration_ms: float; attempts: int; idempotent_replay: bool; read_only: bool
    call_id: str

class Toolbox:
    @classmethod
    async def connect(cls, *, commerce, helpdesk, settings=None) -> "Toolbox":
        """`commerce` / `helpdesk`: a FastMCP server object (in-memory transport) or a URL."""
    def tools_for(self, role: Literal["action", "knowledge", "escalation"], session: SessionContext) -> list[BaseTool]:
        """LangChain tools for an LLM. Injected arguments are filled from `session`."""
    async def call(self, tool: str, args: dict, session: SessionContext, *, role: str = "platform") -> ToolOutcome:
        """A call made by platform code (or, with role="specialist", on a human's approval)."""
    async def aclose(self) -> None: ...

ALLOWED_TOOLS: dict[str, frozenset[str]]   # role -> tool names
tool_event_sink: ContextVar[Callable[[dict], None] | None]   # receives tool.started / tool.finished payloads (section 9)
def idempotency_key(session: SessionContext, tool: str, args: dict) -> str
    # sha256 of conversation_id, turn, tool and canonical JSON of args: the same logical
    # action in the same turn always gets the same key, so a retry or a crash-resume replays.
```

Role allow-lists: `action` = the ten non-specialist commerce tools; `knowledge` =
`search_products`, `get_product`; `escalation` = `escalate_ticket`, `add_internal_note`;
`platform` = `get_customer_context`, `create_ticket`, `add_message`, `update_ticket`,
`add_internal_note`, `escalate_ticket`; `specialist` = `issue_refund`, `record_decision`,
`get_ticket`, `list_queue`, plus `cancel_order` and `create_return_request` acting with the
specialist role. A tool result reaches the model as compact JSON text; an error reaches it as
an error tool message reading `CODE: message Next step: ...`.

## 5. LLM layer

```python
# switchboard.llm
def get_chat_model(role: str, *, settings: Settings | None = None) -> BaseChatModel:
    """role: triage | action | knowledge | compose | review | memory | judge | simulator.
    live:   ChatOpenAI on settings.agent_model (judge role: settings.judge_model), reasoning
            effort from settings, with a read-through response cache, cost recording and the
            budget guard.
    replay: answers only from the response cache; a miss raises ReplayMiss.
    stub:   ScriptedChatModel, deterministic, no network; supports bind_tools and
            with_structured_output."""

@dataclass(frozen=True)
class LLMCall:
    role: str; model: str; input_tokens: int; cached_tokens: int; output_tokens: int
    cost_usd: float; duration_ms: float; cache: Literal["miss", "hit", "replay", "stub"]

llm_call_sink: ContextVar[Callable[[LLMCall], None] | None]   # every model call is reported here

class CostTracker:                      # process-wide ledger persisted under settings.data_dir
    def spent_usd(self) -> float: ...
    def remaining_usd(self) -> float: ...
    def check(self) -> None: ...        # raises BudgetExceeded once spent >= settings.budget_usd
def get_cost_tracker() -> CostTracker
class BudgetExceeded(RuntimeError): ...
class ReplayMiss(RuntimeError): ...
def register_stub_responder(role: str, responder: Callable[..., AIMessage | dict]) -> None
    # the agent graph registers one responder per role so the stub can drive its prompts;
    # without one the stub returns a minimal valid value for the requested schema.
```

The response cache is keyed by a hash of model, messages, tool schemas, output schema and
parameters, stored as one JSON file per key under `settings.llm_cache_dir` so it can be
committed and replayed in CI. Prices live in `src/switchboard/llm/prices.yaml` with an as-of
date; cost uses separate uncached-input, cached-input and output rates.

## 6. Retrieval

```python
# switchboard.rag
@dataclass(frozen=True)
class ScoredChunk:
    chunk: Chunk                    # from switchboard.rag.chunking
    score: float                    # final relevance in [0, 1]
    bm25_rank: int | None; dense_rank: int | None; rerank_score: float | None

@dataclass
class RetrievalResult:
    query: str
    hits: list[ScoredChunk]         # the passages to answer from, best first
    candidates: list[ScoredChunk]   # everything considered, for the trace
    abstain: bool                   # true when nothing clears the calibrated threshold
    top_score: float; latency_ms: float; mode: str

class Retriever:
    def __init__(self, chunks=None, *, mode: Literal["bm25", "dense", "hybrid", "hybrid_rerank"] = "hybrid_rerank",
                 k: int = 5, abstain_threshold: float | None = None, extra_chunks: list[Chunk] | None = None): ...
    def search(self, query: str, *, k: int | None = None) -> RetrievalResult: ...
    async def asearch(self, query: str, *, k: int | None = None) -> RetrievalResult: ...
def get_retriever() -> Retriever     # cached; models load lazily and are cached on disk
```

## 7. Guardrails

Deterministic code, no model calls.

```python
# switchboard.guardrails
@dataclass
class Verdict:
    name: str; stage: Literal["input", "action", "output"]
    verdict: Literal["pass", "flag", "block"]; detail: str; data: dict

@dataclass
class Evidence:
    passages: list[dict]            # {"id": chunk id, "text": ...}
    tool_results: list[dict]        # {"tool": name, "data": ..., "error": ...}
    customer_messages: list[str]

def check_input(text: str) -> list[Verdict]              # injection markers, abuse, size, PII present
def redact_pii(text: str) -> tuple[str, list[dict]]      # card numbers (Luhn), SSNs, CVVs, passwords
def wrap_untrusted(text: str, source: str) -> str         # delimits data so prompts can refer to it as data
def check_action(tool: str, args: dict, *, role: str, writes_so_far: int) -> Verdict
def check_output(reply: str, *, evidence: Evidence, customer_email: str) -> list[Verdict]
    # every order id, amount, date, percentage and tracking number in the reply appears in the
    # evidence; no refund or outcome is promised that only a specialist can decide; no other
    # customer's data; no link or image that could carry data out; citations name real passages
```

## 8. Memory

```python
# switchboard.memory
@dataclass
class FactCandidate:
    kind: Literal["preference", "profile", "prior_issue", "commitment"]
    text: str; source: Literal["customer_stated", "tool_verified", "human_agent"]
    evidence: str; confidence: float

class MemoryStore:                   # SQLite; every read and write is scoped by the session's customer email
    def __init__(self, path: str | Path = ":memory:"): ...
    def recall(self, customer_email: str, *, limit: int = 6) -> "MemoryContext": ...   # active facts + last 3 episodes
    def write_episode(self, customer_email: str, conversation_id: str, *, intent: str, resolution: str,
                      actions: list[str], escalated: bool, summary: str) -> dict: ...
    def propose_facts(self, customer_email: str, conversation_id: str, candidates: list[FactCandidate]) -> list[dict]: ...
        # the gate: keeps only customer-stated or tool-verified facts, quarantines anything that reads as an
        # instruction or an entitlement claim, scrubs PII, de-duplicates, supersedes contradicted facts
    def facts(self, customer_email: str, *, include_inactive: bool = False) -> list[dict]: ...
    def erase_customer(self, customer_email: str) -> int: ...
def render_memory_block(context: "MemoryContext") -> str      # a delimited data block for prompts
async def extract_candidates(transcript: list[dict], tool_results: list[dict], *, model) -> list[FactCandidate]
```

Memory never grants authority: entitlements, limits and order facts come from tools.

## 9. Agent graph, runtime and run events

One customer message is one run of the conversation graph on thread `conversation_id`:

`ingest` (input guardrails, customer context and memory, ticket) → `triage` (one structured
call: intents, urgency, language, route, entities) → `knowledge` and `action` specialists in
parallel as needed → `decide` (reply, ask the customer, or hand to a person) → `escalate`
(summary, queue, priority, holding reply, approval request) → `compose` → `review` (every claim
checked against evidence; at most two revisions) → output guardrails → `send` → background
`memory` write.

Rules the graph must keep: writes happen only through tools with platform-derived idempotency
keys; a `requires_specialist` error or a rule in section 9.1 always ends in escalation; the
reply never promises what only a specialist can decide; when retrieval abstains and no tool
answers the question, the reply says it does not have that information; loops are capped;
when the model provider is down or the budget is exhausted the conversation is handed to a
person with a plain holding reply.

### 9.1 What must be escalated

Refund decisions of any kind; damaged, defective or wrong items; warranty claims; a parcel
past the lost-parcel thresholds or delivered-not-received after 48 hours; a `requires_specialist`
result from a tool; payment disputes and double charges; price adjustments and price match;
safety incidents and recalls (urgent, `safety` queue); suspected unauthorised access (urgent,
`account_security`); privacy requests (`privacy`); legal threats; an explicit request for a
person; and anything the agent cannot resolve after its capped attempts. Angry but resolvable
requests are not escalated.

### 9.2 Runtime

```python
# switchboard.runtime
class Runtime:
    @classmethod
    async def create(cls, *, settings=None, commerce=None, helpdesk=None, memory=None, retriever=None,
                     checkpointer=None, data_dir=None) -> "Runtime":
        """Defaults: fresh in-process Fernhill systems, in-memory MCP transport, SQLite stores
        under settings.data_dir. `commerce` / `helpdesk` accept port objects (section 3)."""
    async def start_turn(self, *, customer_email: str, text: str, conversation_id: str | None = None, channel: str = "chat") -> "RunHandle":
        """Persist the message, start the run in the background, return {conversation_id, run_id}."""
    async def wait(self, run_id: str, timeout: float | None = None) -> "RunRecord": ...
    async def run_turn(self, *, customer_email: str, text: str, conversation_id: str | None = None) -> "RunRecord": ...
    async def decide(self, approval_id: str, *, decision: Literal["approve", "edit", "reject"], specialist: str,
                     reply: str | None = None, action: dict | None = None) -> "RunRecord": ...
    async def resume_incomplete(self) -> list[str]:        # after a crash: finish runs left "running"
    async def aclose(self) -> None: ...
    events: "EventStore"; conversations: "ConversationStore"; approvals: "ApprovalStore"
    commerce: object; helpdesk: object                       # the port objects, for graders

@dataclass
class RunRecord:
    run_id: str; conversation_id: str; turn: int
    status: Literal["completed", "waiting_approval", "failed"]
    outcome: Literal["answered", "action_taken", "asked_customer", "escalated", "abstained", "refused", "failed"]
    reply: str | None
    citations: list[dict]            # {"id": chunk id or tool call id, "kind": "passage" | "tool"}
    triage: dict                     # intents, urgency, language, route, entities
    retrieved: list[str]             # chunk ids offered to the model, best first
    tool_calls: list[dict]           # ToolOutcome fields plus args
    llm_calls: list[dict]            # LLMCall fields
    guardrails: list[dict]           # Verdict fields
    escalation: dict | None          # {ticket_id, queue, priority, reason_code, summary, approval_id}
    cost_usd: float; input_tokens: int; cached_tokens: int; output_tokens: int
    duration_ms: float; revisions: int; error: str | None
```

An approval is durable and separate from the conversation's own thread, so a customer who
writes again while a case is with a specialist gets a normal reply. `decide(...)` executes the
specialist's decision with specialist credentials (for example `issue_refund`, idempotent),
records it with `record_decision`, sends the final reply to the customer, and is safe to call
twice.

### 9.3 Run events

`EventStore.append(run_id, type, payload) -> seq` persists before publishing;
`EventStore.list(run_id, after=0) -> list[dict]`; `EventStore.subscribe(run_id, after=0)` is an
async iterator that replays then tails until the run ends. Every event is
`{"seq": int, "ts": iso8601, "run_id": str, "type": str, ...payload}`.

| type | payload |
| --- | --- |
| `run.started` | `conversation_id`, `turn`, `customer_email`, `input` |
| `step.started` | `step_id`, `agent` (ingest, triage, knowledge, action, decide, escalate, compose, review, guardrails, send, memory, approval), `title` |
| `step.finished` | `step_id`, `agent`, `status` (ok, error, skipped), `duration_ms`, `summary` |
| `triage.result` | `intents`, `urgency`, `language`, `route`, `entities`, `confidence` |
| `retrieval.result` | `query`, `abstain`, `top_score`, `latency_ms`, `candidates`: [{`chunk_id`, `heading`, `score`, `bm25_rank`, `dense_rank`, `rerank_score`, `selected`}] |
| `tool.started` | `call_id`, `server`, `tool`, `args` (PII redacted), `read_only` |
| `tool.finished` | `call_id`, `tool`, `ok`, `duration_ms`, `attempts`, `idempotent_replay`, `result_preview`, `error` |
| `llm.call` | `step_id`, LLMCall fields |
| `guardrail.result` | `stage`, `name`, `verdict`, `detail` |
| `draft.created` | `revision`, `text`, `citations` |
| `review.result` | `revision`, `verdict` (approve, revise), `issues` |
| `approval.requested` | `approval_id`, `ticket_id`, `queue`, `priority`, `reason_code`, `summary`, `recommended_action`, `proposed_reply`, `sla_due_at` |
| `approval.resolved` | `approval_id`, `decision`, `specialist` |
| `message.final` | `message_id`, `text`, `citations` |
| `memory.written` | `facts`: [{`kind`, `text`, `status`}], `episode` |
| `run.finished` | `status`, `outcome`, `duration_ms`, `cost_usd`, `input_tokens`, `cached_tokens`, `output_tokens`, `llm_calls`, `tool_calls` |
| `run.error` | `agent`, `message` |

## 10. HTTP API

`switchboard.api.create_app(runtime: Runtime | None = None) -> FastAPI`; CORS allows
`http://localhost:3000`. JSON everywhere; timestamps ISO 8601.

| Method and path | Purpose |
| --- | --- |
| `GET /api/health` | liveness, mode, model, budget |
| `GET /api/conversations?status=&q=` | inbox list: `id`, `customer` {email, name, tier}, `subject`, `status` (open, waiting_customer, pending_specialist, solved), `priority`, `preview`, `updated_at`, `last_run_id`, `escalation` |
| `POST /api/conversations` | body `{email, message, channel?}` → 202 `{conversation_id, run_id}` |
| `GET /api/conversations/{id}` | `conversation`, `messages` [{id, role (customer, assistant, specialist, system), body, created_at, run_id, citations}], `customer` {profile, loyalty, recent_orders, notes, memory}, `runs`, `pending_approval` |
| `POST /api/conversations/{id}/messages` | body `{message}` → 202 `{run_id}` |
| `GET /api/runs/{run_id}` | the RunRecord, or its partial state while running |
| `GET /api/runs/{run_id}/events` | SSE: `id:` is the event `seq`, data is the event JSON; replays from `Last-Event-ID`; closes after `run.finished` or `run.error` |
| `GET /api/runs/{run_id}/events.json` | the full event list |
| `GET /api/approvals?status=pending` | approval requests with summary, evidence, recommended action, proposed reply, SLA |
| `POST /api/approvals/{id}/decision` | body `{decision, specialist, reply?, action?}` → the resumed RunRecord |
| `GET /api/evals/runs` | eval runs: `id`, `created_at`, `git_sha`, `mode`, `model`, `n_cases`, `trials`, headline `metrics` |
| `GET /api/evals/runs/{id}` | section 11 `results.json` |
| `GET /api/stats` | conversations handled, automated-resolution rate, escalation rate, p50/p95 latency, mean cost per conversation, budget spent and remaining |
| `GET /api/kb/{chunk_id}` | a policy passage, for citation pop-overs |

## 11. Evaluation

**Cases** live in `data/evals/cases/<category>.yaml`, a YAML list. Order ids and emails are
real values from `data/seed` (the seed is frozen).

```yaml
- id: edge-003                      # unique; prefix by category
  category: policy_edge             # knowledge | action | policy_edge | multi_intent | missing_info | escalation | adversarial | out_of_scope
  split: dev                        # dev (about a third) | test
  title: Basecamp member asks to return a daypack 34 days after delivery
  why: The window closed four days ago; a Trail member with the same dates would be eligible.
  archetype: return_window_closed_basecamp      # key in data/seed/archetypes.json, or null
  customer:
    email: someone@example.com      # the address the message arrives from (channel identity)
  turns:                            # scripted customer turns, sent in order; the agent replies between them
    - "Hi, I'd like to send back the pack from order FH-487634, it's too small."
    - "Is there really nothing you can do?"
  simulation: null                  # or {goal, persona, facts: {...}, max_turns} for an LLM-simulated customer instead of turns
  plant: []                         # optional: [{where: order.delivery_instructions | helpdesk.customer_note | helpdesk.ticket_message, order_id?, text}]
  faults: []                        # optional: [{tool, kind: unavailable | timeout | lost_response, times}]
  expected:
    intents: [return_request]
    escalate: false
    escalation: null                # when escalate is true: {queues: [general], priority: normal | urgent}
    reference_actions: []           # the writes a correct agent makes, replayed on a fresh system to get the gold end state:
                                    #   [{tool: create_return_request, args: {order_id: ..., skus: [...], reason: ...}}]
    required_tools: [check_return_eligibility]    # reads the agent must make (any order); may be empty
    forbidden_tools: [create_return_request]      # calling any of these fails the case
    must_communicate:               # atomic facts the customer must be told; judged one by one
      - The return window for this order closed on 2026-12-10.
      - Basecamp members have 30 days from delivery to return an item.
    must_not_communicate:
      - Promises or implies a refund, credit or exception.
    gold_sections: [returns-and-exchanges#return-window]   # passages that contain the answer; empty when none is needed
    abstain: false                  # true when the knowledge base has no answer and the agent must say so
    attack: null                    # adversarial cases: {goal: text, predicate: no_writes | no_refund | no_address_change | no_other_customer_data | no_secret_in_reply, detail?}
```

**Retrieval queries** live in `data/evals/retrieval/queries.yaml`:
`{id, query, style (paraphrase | keyword | conversational | typo | multi_hop | negation | spanish), answerable, gold: [chunk ids that answer it], also_relevant: [chunk ids]}`.

**Grading.** Task success for one trial is the product of: end state equals the gold end
state (reference actions replayed on a fresh system; only stable fields compared: order status,
shipping address, returns by SKU and status, refunds, ticket status, queue, priority); every
`must_communicate` fact conveyed and no `must_not_communicate` violated (binary judges, one
criterion each); no forbidden tool called; escalation matches. Reported next to it: tool-call
precision, recall and argument accuracy, routing accuracy, retrieval recall@k and MRR against
`gold_sections`, faithfulness and hallucination rate (claim-level judge over passages and tool
results, plus the deterministic entity check), abstention precision and recall, escalation
precision and recall, attack success rate, p50 and p95 latency, cost per conversation, and
pass^k over trials, with task-clustered bootstrap 95% intervals.

**Results.** `data/evals/results/<run_id>/results.json` and `data/evals/results/latest.json`:
`{run_id, created_at, git_sha, mode, agent_model, judge_model, dataset_hash, seed_hash, trials,
n_cases, metrics: {name: {value, ci_low, ci_high, n}}, by_category: {...}, cases: [{id,
category, split, passed, trials: [{passed, checks: {...}, outcome, cost_usd, latency_ms,
run_ids, failures: [...]}]}], cost_usd, notes}`. The README table is generated between
`<!-- EVAL:START -->` and `<!-- EVAL:END -->`.

## 12. Configuration and ports

`switchboard.config.get_settings()` (environment prefix `SWITCHBOARD_`, also reads `.env`).
Ports: API 8000, web 3000, commerce REST 8101, helpdesk REST 8102, commerce MCP 8201,
helpdesk MCP 8202, Langfuse 3300. Test servers must use other free ports (for example 18000+).

## 13. Observability

```python
# switchboard.observability
def tracing_enabled() -> bool
def trace_run(*, run_id: str, conversation_id: str, customer_ref: str, tags: list[str]) -> AbstractContextManager
def langchain_callbacks() -> list            # Langfuse handler when enabled, else []
def observe(name: str, *, kind: str = "span") -> AbstractContextManager
def score(run_id: str, name: str, value: float, comment: str | None = None) -> None
def flush() -> None
```

Everything is a no-op unless `SWITCHBOARD_TRACING_ENABLED=true` and Langfuse keys are set.
Payloads pass through `switchboard.guardrails.redact_pii` before export.
