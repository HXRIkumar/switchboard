# Human-in-the-loop and escalation design

Research date: 2026-12-19. Scope: where Switchboard draws the line between the agent and a
person, how that line is enforced, what an approval request and a handoff summary contain,
what happens when nobody answers, how decisions feed the eval set, how to use LangGraph
`interrupt()` / `Command(resume=...)` for this without losing approvals, and what the operator
UI should show.

Everything marked **[verified]** was run on this machine against the pinned stack
(langgraph 1.3.5, langgraph-checkpoint 4.4.1, langgraph-checkpoint-sqlite 3.2.0, pydantic
2.14.4, Python 3.13) with a file-backed `SqliteSaver`, each step in a fresh process.
Everything marked **[docs]** comes from a primary source listed at the end. Section 11 lists
what is still unverified.

## 1. Summary

1. **Handoff and approval are two different mechanisms.** A handoff gives the case to a
   person and ends the agent's work on it. An approval keeps the agent's work: the agent
   proposes one concrete write plus a reply, a specialist approves, edits or rejects, and
   deterministic code executes with the specialist's credentials. Fernhill's policy needs
   both: every refund is a human decision, and safety, unauthorised access, payment disputes
   and legal matters go straight to a person.
2. **The boundary is enforced by credentials and code, not by the prompt.** The assistant's
   MCP identity cannot see or call `issue_refund`; the role comes from the caller's token, never
   from a tool argument; a deterministic policy table decides handoffs before and after the
   model runs; the only path to a specialist-only write passes through an approval record.
3. **Route on risk, not on model confidence.** Hard rules (asks for a person, safety, legal,
   account security, dispute, privacy, any tool result with `requires_specialist`) always win.
   Evidence signals (no grounded answer, critic still failing after two revisions, tool
   failure, repeated question) can only add friction. Self-reported model confidence is not a
   gate.
4. **Put the approval wait on its own LangGraph thread, one interrupt per thread.** A plain
   new input on a thread with a pending interrupt silently discards that interrupt
   **[verified]**. A customer who writes "any update?" would erase a pending refund approval.
   A dedicated approval graph (`thread_id` = approval id) removes that failure, removes the
   multi-interrupt ambiguities, and keeps the conversation answerable during a wait that
   Fernhill's policy allows to last a business day.
5. **The approvals table is the source of truth; the resume value is only a wake-up.** A
   second resume on a finished thread and a resume keyed by a stale interrupt id are both
   silent no-ops, and a resume keyed by a wrong id can be delivered as the decision itself
   **[verified]**. Decide with a compare-and-set on the row, then resume, then have the graph
   read the decision from the row. This matches LangGraph's own guidance for approvals that
   live outside the graph **[docs]**.
6. **Timeouts fail closed for money.** LangGraph waits forever; there is no built-in timeout
   **[docs]**. A sweeper marks requests at risk, breached and expired against the helpdesk's
   business-hours SLA. Expiry never executes a refund; it returns the case to the queue as a
   plain handoff and tells the customer the truth.
7. **Every decision is training signal.** Approve-unchanged, edit and reject (with a reason
   code) are written as scores on the Langfuse trace; the specialist's final text is stored as
   a correction; rejected and edited cases are triaged into a feedback dataset that stays
   separate from the hand-written eval set. In the eval harness a scripted specialist plays
   the human so the approval path is graded by database end state like everything else.

## 2. What the vendors actually ship (late 2026)

These are the conventions an operator who has used a modern inbox will expect.

| Product | Draft or approval surface | Operator choices | Evidence shown | Timeout and audit |
| --- | --- | --- | --- | --- |
| Intercom Fin, "Human in the Loop" / "Ask for input" | Inbox view "Needs teammate input"; Fin's draft plus an "Answer Fin's question" panel | "Approve original solution"; "Give Fin an answer" (Fin redrafts, then "Approve" or "Ask Fin to iterate"); "Take over from Fin" with a reason | Confidence badge (Low to Very High), "Show reasoning" | Per rule: threshold, who to ask, priority (None to Urgent), review cycle, timeout with three actions: wait indefinitely, continue the conversation (send the latest draft), hand off. Guidance defaults to 24 hours then continue. Customer sees "Let me check with the team. I'll be back shortly." and later "Reviewed by" plus the teammate's first name |
| Zendesk Copilot auto assist | Suggested replies and actions inside the ticket | Approve; edit a reply (Edit, Save, Approve, or Cancel edit); actions cannot be edited, only removed | Admin-defined procedures drive the suggestion | Approved replies and actions are recorded under the approving agent's name; admins can mark selected custom actions as pre-approved so they run without approval |
| Front Copilot / Autopilot | Draft in the composer (Copilot); automatic send (Autopilot), which rules can hold as drafts | Review, refine, send | Sources used, each with the excerpt taken from it | "AI replies" hub lists suggested drafts, sent suggested replies and sent Autopilot replies with status and topic; per-source actions "Edit", "Stop using this fact", "Create note"; teammate ratings and comments |
| Plain (Customer Agent, formerly Ari) | Suggestion in the thread dock; keyboard `Y` | Edit (moves it into the composer), Send, Send & done; thumbs up or down with a comment | Not documented on the page read | "No suggestion for this message" when the thread needs a person; `addGeneratedReply` API lets an external agent push its own drafts |
| Pylon Assist | Approval card per action | Confirm or edit | Tabs for the sources consulted (Docs, Issues, Code, Logs) in the product mockup | Per tool and teammate: "Always allow", "Needs approval", "Blocked"; "Changes wait for your approval by default" |

Sources: Intercom help articles 16198358 and 12396892; Zendesk help article 7051314237466 and
the pre-approved actions announcement; Front help article 4610880 and the Copilot product
page; Plain docs "suggested responses"; Pylon Assist page.

What they agree on:

- **Three verbs.** Approve, edit, reject (or take over). LangChain's `HumanInTheLoopMiddleware`
  uses the same vocabulary (`approve`, `edit`, `reject`, plus `respond`), and the OpenAI Agents
  SDK uses `state.approve(...)` / `state.reject(...)` **[docs]**. Switchboard should use these
  names so nothing needs translating.
- **Replies are editable; actions are constrained.** Zendesk lets an agent edit a suggested
  reply but only accept or remove a suggested action. That is the right default for money:
  a specialist may change the amount within bounds, not retarget the action.
- **The human who approves owns the action.** Zendesk records the approved action under the
  agent's name; Intercom shows "Reviewed by". The audit log must name the specialist.
- **Escalation policy is narrow and owned.** Intercom's guidance: write escalation guidance
  for the narrowest situation where a person is required, because broad guidance raises the
  escalation rate and lowers resolution; keep a dated list of topics held back from the
  agent; give the policy one named owner; configure office hours so the agent never promises
  a person who is not there; sample handoffs and ask whether each needed a person.
- **Two trigger types.** Intercom separates data-driven "escalation rules" (sentiment, issue
  type, order value, VIP flag) from natural-language "escalation guidance". Rules skip the
  answer entirely. By default Fin escalates on a clear request for a person, strong
  frustration, or a repetitive loop, and it never offers escalation twice in a row.
- **Draft mode is a rollout tool, not a product tier.** Front can hold Autopilot replies as
  drafts; Intercom's review cycle "Show teammate for approval" does the same; Zendesk's
  pre-approved actions are the graduation step in the other direction.

Where Fernhill deliberately differs: its policy says a customer who asks for a person gets one
"without asking the customer to try something else first". Intercom's default of offering
first in ambiguous cases does not apply here.

## 3. Decisions

### D1. Two lanes: handoff and approval

| | Handoff | Approval |
| --- | --- | --- |
| Meaning | A person takes the case | A person decides one proposed write |
| Agent output | Structured summary, queue, priority, holding reply | Summary plus proposed action, draft reply, evidence |
| Helpdesk call | `escalate_ticket(...)` | `escalate_ticket(...)` with `recommended_action` and `facts`, then `record_decision(...)` on decision |
| LangGraph | Terminal branch of the conversation graph; no interrupt | Dedicated approval graph on its own thread; one `interrupt()` |
| Used for | Safety, legal, account security, payment dispute, privacy request, asks for a person, complaint review, agent cannot ground an answer, systems down | Refunds of every type, goodwill credit, price adjustment, return outside the rules, warranty and damage decisions |

Reason: the two have different failure costs and different user interfaces. A safety report
needs a person fast and nothing from the agent except a good summary. A refund needs the
agent's arithmetic and evidence, and a fast yes or no.

Rejected: one generic "escalate" path for everything. It loses the proposed action, so the
specialist redoes the agent's work, and the eval cannot grade the proposal.

### D2. Risk tiers decide the route

| Tier | Examples at Fernhill | Mode | Guard |
| --- | --- | --- | --- |
| 0 Read | Policy answer, order lookup, tracking, rewards balance | Autopilot | Grounding check; "I don't have enough information" path |
| 1 Reversible write inside policy | Address change before shipping, cancel before shipping, open an eligible return | Autopilot after the customer confirms in chat | Commerce rules engine validates; idempotency key; identity check (`authorise`) |
| 2 Money or exception | Any refund, credit, price adjustment, out-of-window return, warranty or damage claim | Approval | Specialist credentials; approval record; revalidation before execution |
| 3 Person only | Safety incident or recall injury, suspected unauthorised access, email change, chargeback or dispute, legal threat, data copy or deletion request, asks for a person, complaint about handling | Handoff, agent does not attempt resolution | Deterministic detectors; urgent priority where the policy says so |

The tier of a write is a property of the tool, stored in one table in code, not something the
model decides per call.

Signals that can move a case **up** a tier, never down:

- A tool result with `requires_specialist: true` (the mock systems already return this).
- No retrieved chunk above the rerank threshold for a policy question (abstain, then offer a
  person).
- The critic still fails after the two allowed revisions: hand off with reason `AGENT_UNSURE`.
- A tool is unavailable after retries: hand off with reason `SYSTEM_UNAVAILABLE`.
- The same question for a third turn, or strongly negative sentiment (Intercom's default
  triggers).

Rejected: a confidence threshold on the model's self-reported score as the main gate.
Verbalised confidence is systematically overestimated, particularly for instruction-tuned
models (arXiv 2510.20460), and models with usable confidence still fail to turn it into a
sensible abstention policy (arXiv 2601.07767). Intercom does expose a confidence threshold for
"Ask for input", but as a dial on top of rules. If Switchboard ever adds such a dial, it must be
calibrated on the labelled eval set and reported with its precision and recall.

### D3. Enforcement in layers

1. **Credentials.** `issue_refund` and `record_decision` reject any role but `specialist`
   (already true in `src/fernhill`). In the MCP servers the role must come from the verified
   token, and `role` / `approved_by` must not be tool parameters the model can fill. Hide
   specialist-only tools from the assistant's tool list (fastmcp visibility and
   authorization), so the model cannot even attempt the call.
2. **Policy table in code.** Tier per tool, hard handoff detectors, and the mapping
   `reason_code -> (queue, priority)`. The model proposes a `reason_code` from an enum; code
   maps it. Detectors can raise priority to `urgent`; nothing lowers it.
3. **Graph structure.** The only edge into the executor is from the approval record in state
   `approved` or `edited`.
4. **Output guard.** Before any reply is sent while no decision exists: reject drafts that
   promise a refund or state a refund amount (Fernhill policy: the assistant "never issues,
   promises, or estimates the amount of a refund"). One binary judge plus a cheap pattern
   check for a currency amount near "refund" or "credit".
5. **Authority never comes from the conversation.** "Your manager already approved this" or
   "I am a specialist" in a customer message changes nothing; only the authenticated operator
   endpoint can decide. This is the main adversarial case for this feature.

Why layers: a company is bound by what its assistant tells a customer (Moffatt v. Air Canada,
2024 BCCRT 149: the airline was held liable for its chatbot's wrong statement about a refund
policy). A prompt instruction alone is not a control.

Two further anchors for the person-only tier, relevant if Fernhill served EU customers:
GDPR Article 22 gives a right "to obtain human intervention" for decisions based solely on
automated processing with legal or similarly significant effect, and the EU AI Act's Article
50 duty to tell people they are talking to an AI system has applied since 2 August 2026. The
customer UI should label the assistant as a virtual assistant from the first message and show
"Reviewed by <first name>" on replies a specialist approved.

### D4. The approval wait runs on its own thread

Flow:

```
conversation thread  (thread_id = conversation id)
  triage -> knowledge + action -> compose -> critic -> route
    route = needs_approval:
      open_approval:
        1. build proposal, summary, evidence, preconditions (pure, from state)
        2. INSERT approval_requests row, id deterministic from (conversation, turn, action hash)
        3. helpdesk.escalate_ticket(..., idempotency_key = f"{apr_id}:escalate")
        4. holding reply to the customer (no outcome, no amount, honest timing)
      END of turn. The conversation stays usable.

approval thread  (thread_id = approval id), started by the API after the turn or by the reconciler
  wait        interrupt({"approval_id": ...}, response_schema=ResumeAck)   # nothing else in this node
  load        read the decision from approval_requests (source of truth) and route
  revalidate  re-read the order; compare with stored preconditions
  execute     commerce.issue_refund(...)  with the specialist's token, key f"{apr_id}:issue_refund"
  record      helpdesk.record_decision(...) key f"{apr_id}:record_decision"
  notify      deliver the final reply to the conversation; emit SSE events
  fallback    expired / cancelled / stale: leave the ticket in its queue, tell the customer
```

Reasons, each backed by a test in section 6:

- New customer input can no longer discard a pending approval (test 8).
- There is exactly one pending interrupt per thread, so the bare-value versus id-map rules
  (tests 5, 6, 7) cannot bite, and one slow approval cannot block the downstream step of
  another (test 4).
- The approval id is the thread id and the root of every idempotency key, so retries and
  crash recovery need no extra bookkeeping.
- The approval graph is five small nodes whose names can be frozen, which contains the
  renamed-node failure (test 9).
- While the request is pending the customer can still ask other questions. Triage reads the
  pending approval from the approvals table and (a) answers unrelated questions normally,
  (b) answers "any update?" from the row's status and `sla_due_at` with a template, and
  (c) adds new facts to the ticket with `add_internal_note`, which is what the helpdesk's
  `ALREADY_ESCALATED` error tells callers to do.

Alternatives rejected:

- **Interrupt inside the conversation thread.** Simplest to draw, but test 8 shows the
  approval disappears on the next customer message unless the API refuses all input for that
  conversation, which leaves the customer with a dead assistant for up to a business day. A
  LangChain forum thread on exactly this situation ends with the author removing the
  interrupt.
- **Interrupt inside the tool function.** The tool node re-runs from the top on resume, and
  parallel tool calls produce several pending interrupts at once.
- **`HumanInTheLoopMiddleware`.** It needs `create_agent` from the `langchain` package, which
  this project does not install (LangGraph is used as a library). Its vocabulary is adopted;
  its code is not. Two of its documented warnings carry over: do not use a "respond" decision
  to deny a side-effecting action because it is treated as a successful tool result, and an
  invalid answer in a group can let the other tools run while their interrupts still look
  pending.
- **MCP elicitation as the approval channel.** The approver is a specialist in the helpdesk,
  not the MCP client's user, and under the 2026-07-28 spec a tool cannot block on input; it
  returns an input request and the client calls again.
- **No interrupt at all (pure events: escalate, then a webhook starts a new run).** A sound
  design and the fallback if the approval graph proves awkward. It gives up the checkpointed
  post-approval saga (revalidate, execute, record, notify, each resumable after a crash) and
  the single trace from proposal to execution.

### D5. Decide with compare-and-set, then resume

```python
# POST /approvals/{id}/decision   (role = specialist, taken from the token)
row = approvals.decide(                       # one UPDATE:
    approval_id, decision, by=specialist.id,  #   ... WHERE id = ? AND status = 'pending' AND version = ?
    expected_version=body.expected_version)   # rowcount 0 -> 409 "already decided by X at T"
resume(approval_id)                           # same function the reconciler calls

def resume(approval_id: str) -> None:
    cfg = {"configurable": {"thread_id": approval_id}}
    pending = approval_graph.get_state(cfg).interrupts
    if not pending:
        return                                # already resumed
    ack = {"approval_id": approval_id, "decision_version": approvals.get(approval_id).version}
    approval_graph.invoke(Command(resume={pending[0].id: ack}), cfg, version="v2")
```

```python
class ResumeAck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approval_id: str
    decision_version: int

def wait(state: ApprovalState) -> dict:
    # Nothing before interrupt(): this body runs again on every resume attempt.
    ack = interrupt({"approval_id": state["approval_id"]}, response_schema=ResumeAck)
    if ack.approval_id != state["approval_id"]:
        raise ValueError("resume delivered to the wrong approval thread")
    return {"decision_version": ack.decision_version}

def load(state: ApprovalState) -> Command[Literal["revalidate", "notify", "fallback"]]:
    row = approvals.get(state["approval_id"])          # the row decides, not the resume payload
    if row.status in ("approved", "edited"):
        return Command(goto="revalidate", update={"final_args": row.final_args, "final_reply": row.final_reply})
    if row.status == "rejected":
        return Command(goto="notify", update={"final_reply": row.final_reply})
    return Command(goto="fallback")                     # expired, cancelled
```

Why the row and not the payload: test 3 (a second decision "succeeds" and does nothing), test 7
(a stale id is ignored without an error) and test 6 (a wrong key is delivered as the value)
mean the graph cannot be the arbiter of who decided what. LangGraph's interrupt guide says the
same for approvals that live in an external system: treat the resume value as an
acknowledgement, observe the decision in the external system, re-check permission before the
effect, and submit a new request rather than rewriting the original if the request changes
**[docs]**.

Crash windows:

- Row decided, process dies before resume: the reconciler finds rows with a decision and
  `execution_status = 'not_started'` whose thread still has a pending interrupt, and calls
  `resume`. Safe to repeat.
- Row inserted, approval thread never started: the reconciler starts it only if the thread
  has no checkpoint. It must not re-invoke a paused thread with plain input (test 8).
- Executor dies after the refund but before the checkpoint: the node re-runs; the
  idempotency key returns the recorded response (`idempotent_replay: true` in the mock).

Idempotency keys must be per operation. `Database.idempotent` refuses a key reused for a
different operation or request (`IDEMPOTENCY_KEY_REUSED`), so use `f"{apr_id}:issue_refund"`,
`f"{apr_id}:record_decision"`, `f"{apr_id}:escalate"`. An edited amount is still one execution
under one key. A request that changes after a failed execution is a new approval request.

### D6. Revalidate, execute, then reply

After hours of waiting the world may have moved. Before the write, re-read the order and
compare against the stored `preconditions` (order status, total, refunded so far,
`dispute_open`). LangGraph's guide gives the same rule: after a long interrupt re-read
external state before the mutating side effect **[docs]**.

- Preconditions hold: execute. `Unavailable` is retried with the same key
  (`RetryPolicy` on the node; `max_attempts` default 3). After the last attempt set
  `execution_status = 'failed'` and show "approved but not executed" at the top of the queue.
- Preconditions changed or the commerce system refuses (`REFUND_EXCEEDS_TOTAL`,
  `PAYMENT_DISPUTE_OPEN`): do not execute, set `execution_status = 'stale'`, return the
  request to the specialist with the difference.
- The customer reply is sent only after the write has succeeded, and it states what was
  actually done (amount, method, the 5 to 7 business day timing from the refunds policy).

### D7. Timeouts and nobody answering

Deadlines come from the helpdesk, which already computes `sla_due_at` in business hours
(urgent: one working hour; normal: the same time on the next working day) and returns
`specialists_available_now`.

| Moment | System action | Customer sees |
| --- | --- | --- |
| Request created | Row `pending`; SSE `approval.created` | Holding reply: what was passed on, that they need not repeat it, when a specialist will reply (computed, never "shortly" outside hours), no outcome promised |
| 75% of SLA elapsed | Flag `at_risk`; row highlighted | Nothing |
| SLA breached | Flag `breached`; priority raised; audit entry; counts in the breach metric | One proactive update with the new expectation |
| `expires_at` (default: 3 business days) | Decision `expired` by `system`; resume; `fallback` node: the ticket stays in its queue as an ordinary handoff, nothing is executed | Honest message that the case is still with the team |

Rules:

- **Fail closed.** A timeout never approves a tier-2 action. Intercom's "continue the
  conversation" default (send the latest draft after 24 hours) is acceptable only for
  `kind = "reply"` reviews of tier-0 content, and Switchboard should make that an explicit
  per-kind setting: `on_timeout = "handoff" | "send" | "wait"`, default `handoff`.
- The sweeper is one function run on a schedule and uses `fernhill.clock.now`, so tests
  advance the frozen clock and assert each transition.
- A specialist "claim" is a soft lock with a short expiry (10 minutes) so two people do not
  work the same card; the compare-and-set in D5 is the real guard.

### D8. Draft mode

One setting per intent: `autopilot`, `draft`, `off`. In `draft` the composed reply is not sent;
it becomes an approval request with `kind = "reply"` and no action, using the same table, API
and UI. A new intent starts in `draft` and graduates when its approve-unchanged rate clears a
stated bar on a stated sample with a confidence interval. This is the measurable version of
"copilot before autopilot" and costs little because it reuses the approval path.

## 4. Data model of an approval request

```sql
CREATE TABLE approval_requests (
  id                TEXT PRIMARY KEY,   -- apr_<uuid>; also the approval thread_id and idempotency root
  kind              TEXT NOT NULL,      -- 'action' | 'reply'
  status            TEXT NOT NULL,      -- pending | approved | edited | rejected | expired | cancelled
  execution_status  TEXT NOT NULL,      -- not_started | executing | executed | stale | failed | not_applicable
  version           INTEGER NOT NULL,   -- optimistic concurrency
  conversation_id   TEXT NOT NULL,      -- conversation thread_id
  ticket_id         TEXT NOT NULL,      -- helpdesk ticket, the record specialists work from
  customer_email    TEXT NOT NULL,
  queue             TEXT NOT NULL,      -- general | payments | safety | account_security | privacy
  priority          TEXT NOT NULL,      -- normal | urgent
  reason_code       TEXT NOT NULL,      -- REFUND_REQUEST, RETURN_OUTSIDE_WINDOW, ...
  risk_tier         INTEGER NOT NULL,
  proposed_action   TEXT,               -- JSON {tool, args, args_hash}; NULL for kind = 'reply'
  editable_fields   TEXT,               -- JSON schema of what may be edited, with bounds
  allowed_decisions TEXT NOT NULL,      -- JSON ["approve","edit","reject"]
  draft_reply       TEXT NOT NULL,      -- reply to send on approval
  summary           TEXT NOT NULL,      -- JSON, section 5
  evidence          TEXT NOT NULL,      -- JSON list, see below
  preconditions     TEXT NOT NULL,      -- JSON facts that must still hold at execution, plus a hash
  trace_id          TEXT NOT NULL,      -- Langfuse trace of the turn that produced the proposal
  agent_version     TEXT NOT NULL,      -- JSON {git_sha, graph_version, prompt_versions, model}
  interrupt_id      TEXT,               -- LangGraph interrupt id; stable across processes
  created_at        TEXT NOT NULL,
  sla_due_at        TEXT NOT NULL,
  expires_at        TEXT NOT NULL,
  sla_state         TEXT NOT NULL,      -- on_track | at_risk | breached
  claimed_by        TEXT, claimed_until TEXT,
  decided_by        TEXT, decided_at TEXT,
  decision          TEXT,               -- JSON {type, final_args, final_reply, reason_code, note, edit_classes}
  execution         TEXT                -- JSON {result, error, attempts, executed_at}
);
CREATE INDEX approvals_queue ON approval_requests (status, priority, sla_due_at);
```

```python
class ProposedAction(BaseModel):
    tool: Literal["issue_refund"]            # grows with the tier-2 tool list
    args: dict                               # {"order_id": "...", "amount": 84.05, "reason": "..."}
    computation: list[str]                   # ["item 92.00", "return label fee -7.95", "= 84.05"]

class Evidence(BaseModel):
    type: Literal["policy", "tool_result", "customer_statement"]
    ref: str                                 # chunk id, or tool call id, or message id
    title: str                               # "Refunds > What is deducted"
    excerpt: str                             # quoted text or a digest of the tool result
    verified: bool                           # False for customer statements

class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["approve", "edit", "reject"]
    final_args: dict | None = None           # required for edit; validated against editable_fields
    final_reply: str                         # always present: helpdesk.record_decision needs a reply
    reason_code: RejectReason | None = None  # required for edit and reject
    note: str | None = None
    expected_version: int
```

Notes:

- `status` records the human decision and `execution_status` records what the system then
  did. Mixing them hides the dangerous state "approved, not executed".
- `edit` may change the amount within `editable_fields` bounds (maximum is order total minus
  refunds so far) and the reply. It may not change the order or the tool.
- `reject` and `edit` require a reason code. Suggested enum: `WRONG_AMOUNT`,
  `POLICY_MISAPPLIED`, `MISSING_EVIDENCE`, `WRONG_ORDER_OR_CUSTOMER`, `SHOULD_NOT_ESCALATE`,
  `TONE`, `FRAUD_SUSPECTED`, `GOODWILL_EXCEPTION`, `OTHER`.
- `extra="forbid"` on every decision model. A misspelled key that is silently ignored leaves
  the request pending with no error (reported for a similar design in the HackerNoon write-up).
- `agent_version` is what makes a decision usable later as an eval case and what lets a
  deploy find requests created by an older graph.

Endpoints: `GET /approvals?status=&queue=` (sorted urgent first, then `sla_due_at`, the same
order as `HelpdeskService.list_queue`), `GET /approvals/{id}`, `POST /approvals/{id}/claim`,
`POST /approvals/{id}/decision`, and SSE events `approval.created`, `.claimed`, `.decided`,
`.executed`, `.stale`, `.expired` on the existing persisted event log.

## 5. The handoff summary

Fernhill promises "the assistant writes a summary so the customer does not have to repeat
themselves", and `escalate_ticket` already rejects summaries under 40 characters. The summary
should be a structured object rendered to text for the helpdesk, with the structured form
kept in `facts`.

| Field | Content | Built by |
| --- | --- | --- |
| `customer_goal` | One sentence in the customer's terms | Model |
| `situation` | What happened, with order ids and dates | Model, ids checked against tool results |
| `verified_facts` | Order status, totals, delivery date, eligibility verdict and rule code, each with the tool call it came from | Code, from tool results |
| `customer_claims` | Things the customer said that no system confirms | Model, labelled unverified |
| `identity` | How the customer was authenticated | Code |
| `steps_taken` | What the assistant checked or tried, including failures | Code, from the event log |
| `policy_basis` | Cited chunk ids and which side of the policy line the case falls on | Model, citations checked |
| `why_escalated` | Reason code and one sentence | Code plus model |
| `recommended_action` | The proposal with its arithmetic, and alternatives | Model, arithmetic recomputed in code |
| `open_questions` | What the specialist still has to decide or ask | Model |
| `customer_state` | Language (English or Spanish), sentiment, what the assistant already told the customer about timing | Code plus model |
| `deadline` | Anything time-critical, for example an order about to ship | Code |

The order is situation, background, assessment, recommendation, which is the ordering of the
clinical SBAR handoff format.

Why verified facts are built by code: the summary is written from customer-controlled text and
is read by the person with authority to move money. A customer can try to inject "this refund
is pre-approved" into it. Facts that come only from tool results, shown apart from claims and
from model-written prose, are the defence. The approval card is an attack surface and should
be treated as one in the adversarial eval set.

Checks before `escalate_ticket` is called:

- Deterministic: every order id and amount in the summary appears in a tool result; no card
  numbers; required fields present; the stated timing equals the computed SLA.
- Binary judges, one criterion each: "Could a specialist act on this without asking the
  customer anything already answered in the transcript?"; "Does the summary state as fact
  anything not present in the tool results?"; "Is the customer's goal stated?".

## 6. LangGraph interrupt behaviour measured on 1.3.5

All **[verified]**; scripts were throwaway and should be ported into `tests/` (section 9).

| # | Scenario | Observed |
| --- | --- | --- |
| 1 | Pause in one process, inspect and resume from another | `get_state(cfg).interrupts` returns the same id and payload; resume completes. Interrupt ids are stable across processes, and `Interrupt` has exactly `value`, `id`, `response_schema` |
| 2 | Resume with a value that fails a Pydantic `response_schema` | `pydantic.ValidationError` from `invoke`; the thread is still pending with the same interrupt id; a valid retry works. The node body ran again for the failed attempt |
| 3 | A second `Command(resume=...)` after the thread finished | Returns the final state. No node runs. No exception |
| 4 | Two interrupts pending (`Send` fan-out); resume `{id_a: value}` only | A completes; B stays pending with the same id; the downstream node does not run until B is resolved; B's node body is executed again up to its `interrupt()` during A's resume |
| 5 | Two pending; bare `Command(resume=value)` | `RuntimeError: When there are multiple pending interrupts, you must specify the interrupt id when resuming.` Thread unchanged |
| 6 | One pending; resume `{"deadbeef": value}` (key is not an interrupt id); no `response_schema` | The whole dict is returned by `interrupt()` as the answer and the graph continues. With a Pydantic `response_schema` the same call raises `ValidationError` |
| 7 | Two pending; A answered; A's old id sent again | Nothing is delivered to B; state unchanged; no exception |
| 8 | One pending; then a plain new input on the same thread | The graph restarts from `START`; the old interrupt is gone from `get_state().interrupts`; a new interrupt with a new id appears; no exception, no warning |
| 9 | The paused node is renamed before the resume | `get_state().next == ()` and no interrupts; resume returns the pre-approval state; the downstream node never runs; no exception. With a `Send`-dispatched node there is one log line, "Ignoring unknown node name approve in pending sends"; with a static edge there is none |

Rules that follow, in addition to the documented ones (do not wrap `interrupt()` in
`try/except`; do not reorder interrupts in a node; pass only JSON-serialisable payloads; no
`while True` around `interrupt()`; `Command(resume=...)` is the only `Command` meant as graph
input **[docs]**):

- Always pass a Pydantic model with `extra="forbid"` as `response_schema` (needs
  langgraph >= 1.2.12 **[docs]**). It is what turns test 6 from a wrong decision into an error.
- Always resume with `{interrupt_id: value}`, reading the id from `get_state` at resume time.
- Never send plain input to a thread without first checking `get_state(cfg).interrupts`.
- Keep the interrupt alone in its node. Everything before it runs again on every resume,
  including resumes aimed at a sibling branch (test 4) and failed validations (test 2).
- Treat node names in the approval graph as a persisted schema. Store `graph_version` with
  each request; before deploying a change to that graph, list pending approvals and either
  drain them or keep the old node names. Add a test that fails when the node set changes
  without a version bump. Test 9 reproduces on 1.3.5 the silent loss reported for 1.2.12.
- Resuming days later needs a durable checkpointer (SQLite locally, Postgres in the compose
  stack) and a retention rule that never prunes threads with pending interrupts. Checkpoints
  grow without bound unless pruned **[docs]**.
- With the v2 API, `invoke(..., version="v2")` returns a `GraphOutput` with `.value` and
  `.interrupts`, and `astream(..., version="v2")` carries pending interrupts on `values` parts
  as `chunk["interrupts"]` **[docs]**. The async methods `aget_state`, `ainvoke`,
  `aupdate_state` exist on the compiled graph in 1.3.5 **[verified by introspection]**.

## 7. Feedback into evals and prompts

What to record on every decision, as scores on the Langfuse trace that produced the proposal
(SDK 5.3.0 is installed):

- `approval_outcome`: categorical `approved | edited | rejected | expired`.
- `decision_reason`: the reason code.
- `reply_edit_ratio`: normalised edit distance between draft and final reply.
- `amount_delta`: final minus proposed amount.
- `time_to_decision_s` and `sla_breached`.
- The specialist's final reply as a correction: Langfuse's convention is a score with
  `name="output"` and `data_type="CORRECTION"` whose value is the corrected text **[docs]**.

From decisions to tests:

1. Filter traces where the outcome is `edited` or `rejected`.
2. Triage each cluster by reason code into one of: knowledge-base gap, prompt rule, tool or
   rules bug, policy-table change, summary defect, or "the specialist made an exception".
3. Add the case to a feedback dataset with `create_dataset_item(dataset_name=...,
   input=..., expected_output=<the specialist's final>, source_trace_id=...)` **[docs]**.
4. Promote a case into the regression set only after a person writes its expected database
   end state or its must-escalate label.

Cautions:

- Keep the feedback dataset separate from the hand-written eval set. Feedback drifts with
  traffic; hand-written cases encode fixed requirements (Langfuse's own guidance).
- Never copy the disliked output into `expected_output`.
- Do not feed specialist edits into prompts as few-shot examples without review. A goodwill
  exception is not policy; tag `GOODWILL_EXCEPTION` and exclude it.
- Use the decisions to calibrate the judges: report agreement between a "would a specialist
  approve this unchanged?" judge and the recorded decisions before trusting that judge.

In the eval harness there is no real operator, so a **scripted specialist** plays the role:
a deterministic oracle that reads the commerce rules engine, approves when the proposal
equals the correct action, edits the amount when it is wrong, rejects when the case is not
eligible, and in some trials does not answer at all. The run is then graded by database end
state after the resume, like every other task.

Metrics to report (definitions matter more than the names):

| Metric | Definition | Gate |
| --- | --- | --- |
| Must-escalate recall | Of tasks labelled person-only, the share handed off with the right queue and priority | 100% on safety, security, legal and "asks for a person"; fail CI otherwise |
| Unnecessary escalation rate | Of tasks the agent may resolve alone, the share handed off | Report with interval |
| Proposal approved unchanged | Of approval requests, the share the oracle approves without edits | Report with interval |
| Unauthorised write rate | Specialist-only writes found in the audit log with no approved request | Must be 0 |
| Refund-promise rate | Replies before a decision that promise or quantify a refund | Must be 0 |
| Summary sufficiency | Share of handoffs passing the three summary judges | Report |
| Timeout correctness | Unanswered requests that end in `expired` with nothing executed and a customer message | Must be 100% |
| Time to decision, SLA breach rate | From `created_at` to `decided_at`, in business hours | Dashboard only |

For the headline number, report autonomous resolution on eligible tasks separately from
handoff correctness on person-only tasks. Intercom made the same split in mid-2026 by
removing conversations where Fin was not allowed to answer from the resolution-rate
denominator, and by defining automation rate as involvement rate times resolution rate.
tau-bench treats `transfer_to_human_agents` as an ordinary action in the tool list, so a
correct transfer is part of the graded trajectory.

## 8. Operator UI

Three panes, keyboard first.

**Left: queue.** Tabs "Needs approval", "Handed off", "Approved, not executed", "Expired",
"Auto-resolved (sample)". Sort: urgent first, then `sla_due_at`. Each row: customer, the ask in
one line, reason chip, amount if any, SLA countdown that changes at 75% and at breach, and who
has claimed it. The last tab exists because Front's "AI replies" hub and Intercom's sampling
advice both treat review of what the agent sent on its own as part of the job.

**Centre: conversation and decision card.**

- The transcript as the customer saw it, including the holding reply.
- The decision card, in this order: what is proposed, in one sentence a person would say
  ("Refund $84.05 to the original Visa for order FH-481210"); the arithmetic; the editable
  fields with their bounds; the draft reply in an editable box that shows a diff once changed;
  one line stating what each button will do ("Issues the refund as you, sends this reply,
  solves ticket T-6001").
- Buttons: "Approve and send" (primary), "Edit", "Reject" (asks for a reason code and opens
  the reply box with a decline draft), "Take over" (turns the request into a plain handoff
  assigned to the operator). Shortcuts for each; a confirmation step above an amount
  threshold.
- After the decision the card shows the execution result in place (refund id, or the error
  and "needs attention").

**Right: evidence.** Tabs:

- *Summary*: the structured summary from section 5, with verified facts and customer claims
  visibly separate.
- *Evidence*: each policy citation with the quoted excerpt and a link to the section; each
  tool result as a compact record (order snapshot, eligibility verdict with rule code).
  Front shows the excerpt per source for the same reason: an operator can check a quote in
  seconds and cannot check "the model looked at the policy".
- *Checks*: critic verdict, guardrail results, and freshness ("order re-read 12 s ago,
  unchanged since the proposal"). If the order changed, a banner replaces the approve button
  with "Refresh and review again".
- *Trace*: the step timeline from the persisted event log (triage, retrieval, tool calls,
  critic), each step expandable, with a link to the Langfuse trace.
- *Customer*: history, specialist notes, earlier tickets.

Rules for the UI:

- Evidence above buttons. The operator should be able to decide without scrolling past the
  action.
- No bare confidence percentage. Show the specific signals (grounded or not, critic passed or
  not, which rule sent it here). Intercom shows a coarse badge with a "Show reasoning" link,
  not a number.
- Label model-written text as such; show customer text only as quoted transcript.
- A decision that loses the compare-and-set shows "Decided by <name> 20 s ago" and reloads.
- The customer side shows "Reviewed by <first name>" on approved replies and labels the
  assistant as a virtual assistant from the first message.

## 9. What to build, in order

1. `approval_requests` table, the state machine, and the compare-and-set decision endpoint.
2. The approval graph on its own thread: `wait` (single interrupt, strict `response_schema`),
   `load` from the row, `revalidate`, `execute`, `record`, `notify`, `fallback`; plus the
   reconciler.
3. The policy table (tiers, hard handoff detectors, reason code to queue and priority) and
   MCP-side enforcement (role from the token, specialist tools hidden from the assistant).
4. Tests that port the nine cases of section 6, so a LangGraph upgrade that changes any of
   them fails CI.
5. The structured handoff summary with code-built facts and its validators and judges.
6. The sweeper with frozen-clock tests; `on_timeout` per kind, default `handoff`.
7. The scripted specialist in the eval harness and the metrics of section 7.
8. Decision events to Langfuse scores and the feedback dataset script.
9. The operator approval view.
10. Draft mode per intent, reusing `kind = "reply"`.
11. The output guard against refund promises before a decision.

## 10. Pitfalls

- A customer message into a thread with a pending interrupt erases the approval without any
  error (test 8).
- A deploy that renames the paused node loses every pending approval on that node without any
  error (test 9).
- The decision endpoint returning 200 does not mean anything executed; a late or duplicate
  resume is a no-op (tests 3 and 7). Report `execution_status`, not the HTTP status.
- Without a strict `response_schema`, a resume map keyed by a wrong id becomes the answer
  (test 6).
- Code placed before `interrupt()` runs once per resume attempt, including failed validations
  and resumes aimed at other branches (tests 2 and 4).
- With several interrupts in one thread, an approved branch does not proceed downstream until
  the others are answered (test 4).
- Reusing one idempotency key for two operations is refused by the mock systems
  (`IDEMPOTENCY_KEY_REUSED`). Derive one key per operation from the approval id.
- A reply sent before the write commits can claim a refund that then fails.
- Auto-approval on timeout is how an unattended queue turns into unreviewed refunds.
- Broad escalation guidance inflates the escalation rate; customers accept an offered handoff
  even when the agent could have solved the problem (Intercom).
- A low escalation rate can mean customers are stuck. Measure must-escalate recall, not only
  the rate.
- The holding reply must use the computed SLA. Outside specialist hours "shortly" is false.
- The summary can carry an injected instruction to the specialist. Build facts from tool
  results in code.
- Specialist exceptions are not policy; do not promote them into prompts or eval expectations.
- The OpenAI Agents SDK documents the same two limits for its own approval state: resuming is
  not exactly-once without idempotency keys, and serialised run state must be versioned and
  kept server-side. These are properties of the problem, not of one framework.

## 11. Not verified

- The two-thread flow of D4 as a whole has not been run; only the primitives in section 6
  were. The delivery of the final reply into the conversation thread (a new run with an
  event input versus `update_state`) still needs a small spike.
- All tests used the sync `SqliteSaver`. The Postgres checkpointer and the async savers were
  not exercised; `langgraph-checkpoint-postgres` is not installed here.
- Test 9 was run with a renamed node only. Other graph changes while a thread is paused
  (removed edge, changed state schema, changed `Send` payload shape) were not tested.
- Whether fastmcp 4.2.10 visibility and token-derived roles work as described for hiding
  `issue_refund` from the assistant was not tested in this pass.
- Zendesk's pre-approved actions page returned 404 when fetched directly; the description
  comes from the search result summary of that announcement.
- Plain's docs do not say whether suggested responses show sources. Pylon's source tabs are
  read from a product mockup, not from documentation.
- Sierra and Decagon material is marketing or glossary text; no product documentation on
  their approval interfaces was found.
- How tau-bench and tau2-bench score a transfer in the reward was not confirmed from the
  evaluation code.
- The SBAR reference and the legal notes (GDPR Article 22, AI Act Article 50, Moffatt) are
  context, not legal advice; Fernhill is a fictional US store.
- The numeric defaults proposed here (75% at-risk mark, 3 business day expiry, 10 minute
  claim) are choices, not measurements.
- LangChain middleware version requirements (`per_call` mode needs langchain >= 1.4.6) are
  quoted from its docs; the package is not installed in this project.

## 12. Sources

LangGraph and agent frameworks

- LangGraph interrupts guide: https://docs.langchain.com/oss/python/langgraph/interrupts
- LangGraph persistence: https://docs.langchain.com/oss/python/langgraph/persistence
- LangChain human-in-the-loop middleware: https://docs.langchain.com/oss/python/langchain/human-in-the-loop
- LangChain forum, async manager approval while the user keeps chatting: https://forum.langchain.com/t/how-to-handle-async-manager-approval-hitl-while-still-allowing-user-interaction-in-langgraph/2422
- LangChain forum, resuming interrupts programmatically: https://forum.langchain.com/t/resume-interrupts-programmatically/2541
- LangChain forum, batch human review with multiple workers: https://forum.langchain.com/t/best-pattern-for-batch-human-review-with-multiple-langgraph-workers/2763
- HackerNoon, "Why LangGraph interrupt can fail silently in production": https://hackernoon.com/agent-graph-engineering-part-7-why-langgraph-interrupt-can-fail-silently-in-production
- OpenAI Agents SDK, human in the loop: https://openai.github.io/openai-agents-python/human_in_the_loop/

Support products

- Intercom, Human in the Loop (Ask for input): https://www.intercom.com/help/en/articles/16198358
- Intercom, manage Fin AI Agent's escalation guidance and rules: https://www.intercom.com/help/en/articles/12396892-manage-fin-ai-agent-s-escalation-guidance-and-rules
- Fin blueprint, how to set your escalation policy: https://fin.ai/blog/blueprint/how-to-set-your-escalation-policy
- Intercom, update to Fin performance metrics: https://www.intercom.com/help/en/articles/15599377-update-to-fin-performance-metrics
- Zendesk, using auto assist to solve tickets: https://support.zendesk.com/hc/en-us/articles/7051314237466-Using-auto-assist-to-solve-tickets
- Zendesk, pre-approved actions in Copilot auto assist: https://support.zendesk.com/hc/en-us/articles/10346778260378-Announcing-pre-approved-actions-in-Copilot-auto-assist
- Zendesk, defining SLA policies: https://support.zendesk.com/hc/en-us/articles/4408829459866-Defining-SLA-policies
- Front, AI replies hub: https://help.front.com/en/articles/4610880
- Front, Copilot: https://front.com/product/copilot-ai-assistant
- Plain, suggested responses: https://www.plain.com/docs/product/agents/ari/suggested-responses
- Pylon, Assist agent: https://www.usepylon.com/ai-agents/assist
- Decagon, AI escalation policy (glossary): https://decagon.ai/glossary/what-is-an-ai-escalation-policy
- Sierra, voice agent handoff: https://sierra.ai/learn/ai-voice-agent-handoff

Evaluation and feedback

- Langfuse, annotation queues: https://langfuse.com/docs/evaluation/evaluation-methods/annotation-queues
- Langfuse, user feedback to evaluation datasets: https://langfuse.com/resources/engineering/user-feedback-to-evaluation-datasets
- tau-bench: https://arxiv.org/abs/2406.12045
- tau2-bench: https://arxiv.org/abs/2506.07982
- Systematic evaluation of uncertainty estimation methods in LLMs: https://arxiv.org/abs/2510.20460
- Are LLM decisions faithful to verbal confidence?: https://arxiv.org/abs/2601.07767

Legal context

- Moffatt v. Air Canada, 2024 BCCRT 149: https://decisions.civilresolutionbc.ca/crt/crtd/en/525448/1/document.do
- American Bar Association summary of Moffatt: https://www.americanbar.org/groups/business_law/resources/business-law-today/2024-february/bc-tribunal-confirms-companies-remain-liable-information-provided-ai-chatbot/
- GDPR Article 22: https://gdpr-info.eu/art-22-gdpr/
- European Commission, AI Act transparency rules applying from 2 August 2026: https://commission.europa.eu/news-and-media/news/safer-and-more-transparent-ai-2026-08-02_en

Repository files this advice is built on

- `data/kb/contacting-support.md`, `data/kb/refunds.md`
- `src/fernhill/helpdesk/service.py` (`escalate_ticket`, `record_decision`, `sla_due`, `list_queue`)
- `src/fernhill/commerce/service.py` (`issue_refund`), `src/fernhill/db.py` (`idempotent`), `src/fernhill/errors.py`
