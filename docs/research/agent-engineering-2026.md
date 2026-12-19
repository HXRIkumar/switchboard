# Agent engineering in late 2026: what is worth building into Switchboard

Research date: 2026-12-19. Scope: what practitioners at the model labs and agent companies wrote
about this year beyond "model + tools + loop", and which of it belongs in a small support
platform. Versions were checked against PyPI on the research date. Anything not checked against a
primary source is listed under "Unverified".

## Summary

The field's centre of gravity moved from prompts to the system around the model. Three terms carry
most of the writing: **harness engineering** (everything around the model: tools, state, checks,
permissions, logs), **context engineering** (what goes into the window at each step, and what is
kept out), and **evaluation-driven development** (tasks and graders written before the feature).
The rest of the list is either a specialisation of those three (tool design, skills, tool search,
code execution, sub-agents, prompt caching), an operational property (durable execution,
observability, identity), or an interoperability protocol (A2A, AG-UI).

For Switchboard the honest reading is:

- The work that pays is boring and specific: tool contracts, identity bound outside the model,
  idempotent writes with a crash test, a context budget per node, a cache-aware prompt layout,
  and an eval suite that reports reliability (pass^k) and cost per resolved conversation.
- Several fashionable items do not fit a five-turn support conversation with about twenty tools
  and sixteen policy documents: compaction, tool search, code execution with MCP, a second
  durable-execution engine, and A2A. Saying why they are left out is worth more to a reviewer
  than a shallow implementation of each.
- The multi-agent question should be answered with a measurement, not a diagram. Both Anthropic
  and Cognition now say single agent first; Anthropic puts the multi-agent token cost at 3-10x.
  Switchboard already plans a single-agent baseline. That comparison is the strongest single
  artefact in the project if it is reported with intervals and cost.
- Switchboard holds all three properties of Meta's "Rule of Two" (untrusted input, private data,
  state change). That makes authorisation design, not prompt wording, the security story.

## Verdict table

"Substance" means the claim is backed by measurements or by a specification that others have
implemented. "Place in Switchboard" is about this project's scope, not the idea's general worth.

| # | Topic | Substance or hype | Place in Switchboard |
| - | --- | --- | --- |
| 1 | Harness engineering | Substance, with an inflated name | Yes: it is the project. Name the parts. |
| 2 | Context engineering: budgets, tool-result trimming | Substance | Yes, small: per-node budget and a token ledger |
| 3 | Compaction | Substance for long runs | No. Conversations are short. One rolling summary at most. |
| 4 | Just-in-time retrieval | Substance | Partly: deterministic pre-fetch plus one retrieval tool |
| 5 | Tool design for agents | Substance, highest value per hour | Yes, the main investment |
| 6 | Skills (SKILL.md) | Substance as a packaging format | Small: playbooks loaded by triage label |
| 7 | Tool search / deferred tools | Substance above ~10K tokens of definitions | No. Measure and state the number. |
| 8 | Code execution with MCP | Substance for large data and many tools | No. Adds a sandbox for no gain here. |
| 9 | Sub-agent orchestration | Mixed; often hurts | Yes, but as an experiment with a baseline |
| 10 | Durable execution | Substance | Yes via LangGraph checkpoints plus idempotency; no second engine |
| 11 | Agent identity and authorisation | Substance; standards still moving | Yes, small: scoped tokens, identity injected server-side |
| 12 | A2A | Real spec (v1.0), thin use for one team | No. One paragraph on where it would attach. |
| 13 | AG-UI | Real, useful event vocabulary; status unclear | Borrow the event names; no dependency |
| 14 | Evaluation-driven development | Substance, the core discipline | Yes, already planned; add three things below |
| 15 | Small decision models and routing | Mixed: real at scale, mostly talk below it | Small: confidence-gated triage, measured |
| 16 | Prompt caching economics | Substance | Yes: layout, explicit breakpoints, cache metrics |
| 17 | Agent observability | Substance; conventions still not stable | Yes: OTel GenAI attribute names on Langfuse spans |

## 1. Harness engineering

**What it is.** The harness is the code, configuration and execution logic around a model: system
prompts, tool definitions, state, orchestration, deterministic hooks, permissions, logs. The
shorthand is "Agent = Model + Harness". The claim behind the term is that the same model scores
very differently in different harnesses, so the harness is where engineering effort belongs.

**Who and where.** OpenAI's "Harness engineering: leveraging Codex in an agent-first world"
(Ryan Lopopolo, 2026-02-11) is the post that fixed the term: roughly one million lines and 1,500
pull requests over five months with no hand-written code, made possible by a short AGENTS.md used
as a map, a versioned `docs/` tree as the system of record, layered architecture enforced by
custom linters whose error messages tell the agent how to fix the violation, per-worktree
observability the agent can query, and background "garbage collection" agents. LangChain's "The
Anatomy of an Agent Harness" (Vivek Trivedy, 2026-03-10) gives the component list (prompts, tools
and skills, filesystem and sandbox, orchestration, hooks and middleware) and reports moving its
coding agent from top 30 to top 5 on Terminal Bench 2.0 by changing only the harness. Anthropic's
"Effective harnesses for long-running agents" (2025-11-26) covers work that spans context windows:
an initialiser session, a JSON feature list the agent may only mark as passing, progress notes,
commits as checkpoints.

**Substance or hype.** Substance, but most of the published detail is about coding agents that
run for hours. The transferable parts are: errors that say what to do next, deterministic checks
around the model rather than instructions inside it, repository-local documentation, and treating
"which harness" as a variable in evaluation (Anthropic's eval guide states that evaluating an
agent means evaluating model and harness together).

**Switchboard.** Yes, and it is mostly naming and making explicit what is being built. The mock
systems already return errors with `code`, `next_step`, `retryable` and `requires_specialist`
(`src/fernhill/errors.py`), which is exactly the "error message carries the remedy" practice.
Add: a one-page `docs/HARNESS.md` that lists every deterministic control around the model (input
checks, identity binding, tool allow-lists per node, step and token caps, critic cap, approval
gate, output checks), each with the test that proves it. A reviewer can then see which behaviour
is guaranteed by code and which is requested of the model.

## 2. Context engineering

**What it is.** Choosing the smallest set of tokens that makes the next step likely to succeed.
Anthropic's "Effective context engineering for AI agents" (2025-09-29) is the reference: context
is a finite attention budget; accuracy drops as the window fills ("context rot"); the tools are
system prompts at the right level of specificity, minimal non-overlapping tools, a few canonical
examples, just-in-time retrieval, compaction, tool-result clearing, structured notes outside the
window, and sub-agents that return a 1,000-2,000 token digest. Chroma's "Context Rot" report
(2025-07-14, 18 models) supplies the measurements: performance falls with input length even on
simple tasks, a single distractor lowers accuracy, and on LongMemEval a focused ~300-token prompt
beat the full ~113K-token prompt for every model. Manus's "Context Engineering for AI Agents"
(2025-07-18) adds the production view: design around the KV-cache, keep context append-only,
mask tools instead of removing them, use the filesystem as restorable memory, keep errors in.
HumanLayer's 12-factor agents states the same idea as "Own your context window" (factor 3) and
"Pre-fetch all the context you might need" (factor 13).

**Substance or hype.** Substance. The part that is over-applied is compaction: it matters for
runs of dozens to hundreds of tool calls, and OpenAI's caching guide notes that summarising
history resets cache reuse.

**Switchboard.** A support conversation is a handful of turns and gpt-6-luna has a 1.05M-token
window, so nothing will overflow. The risk is the opposite one: paying attention and money for
tokens that do not help (full order records, five whole policy sections, the entire ticket
history). What to build:

1. **A context budget per node**, in tokens, enforced in code. Example targets: triage 1,200
   input tokens; knowledge specialist 3,500 (of which retrieved policy text at most 2,000);
   action specialist 4,000; composer 2,500; critic 2,000. A budget overrun truncates by a stated
   rule (drop oldest tool results first, keep their one-line digests) and is logged.
2. **A token ledger** on every model call: tokens by segment (system, tool definitions, history,
   tool results, retrieved policy, memory). Emit it as span attributes. This makes "where does
   the context go" a chart instead of a guess, and it is rare in portfolio projects.
3. **Tool results in two forms.** The tool returns a concise view by default and a detailed one
   on request (see section 5). After the turn in which a result was used, history keeps a
   digest line (`get_order FH-10231: shipped 2026-12-11, 2 items, total $184.00`) and the
   checkpoint keeps the full result under an id. This is Manus's "restorable compression" at the
   size that fits.
4. **Deterministic pre-fetch.** Once the channel identity is known, fetch customer context and
   the five most recent orders in code before the specialists run, and inject a compact block.
   No model call should be spent deciding to look up the customer who is writing.
5. **No compaction.** For conversations beyond a fixed number of turns (say 12), replace the
   oldest turns with one summary written by a single call, and keep a test that the summary
   retains order ids, commitments made and identity status. State in the README that
   server-side compaction (`context_management` with a `compact_threshold`, or
   `/responses/compact`) exists in the OpenAI API and why it is not used.

## 3. Tool design for agents

**What it is.** Treating a tool's name, description, parameters, result and errors as a prompt
that the model reads on every call. Anthropic's "Writing effective tools for AI agents"
(2025-09-11) is the reference: do not wrap endpoints one-to-one, consolidate multi-step
operations into one tool, namespace by service, return names and meaning rather than opaque ids,
offer a `response_format` of `concise` or `detailed` (their Slack example: 72 vs 206 tokens),
paginate and truncate with guidance, write errors that state the fix, cap result size (Claude
Code uses 25,000 tokens), and iterate on descriptions against an evaluation with a held-out set.
"Advanced tool use" (2025-11-24) adds worked examples in the definition (`input_examples`,
accuracy 72% to 90% on complex parameters in their test). MCP tool annotations
(`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) carry the read/write
distinction in the protocol.

**Substance or hype.** Substance, and the best return on effort in this list.

**Switchboard.** The rules engines already do the policy arithmetic
(`check_return_eligibility` returns a verdict with `reason_code`, `window_ends`,
`assistant_can_open`), so the model reads a decision instead of computing one. Keep that
property: no tool should return raw data from which the model must derive a policy outcome.
Concrete contract for every MCP tool:

```python
# Shape only. Names follow src/fernhill; Depends() is FastMCP's way to inject a value the
# model never sees (verified in the FastMCP 4 tools documentation).
@mcp.tool(
    annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True,
                                idempotentHint=True, openWorldHint=False),
    auth=require_scopes("orders:write"),
)
def commerce_cancel_order(
    order_id: str,                       # "FH-10231", as printed in the confirmation email
    reason: Literal["changed_mind", "found_cheaper", "ordered_by_mistake", "other"],
    requester: Requester = Depends(current_requester),   # from the token, not from the model
    idempotency_key: str = Depends(turn_scoped_key),      # minted by the harness before the call
) -> CancelResult: ...
```

Rules to hold across the two servers:

- **Names**: `commerce_*` and `helpdesk_*` prefixes. About 10-14 tools exposed in total; the
  knowledge specialist sees one retrieval tool, the action specialist sees commerce tools, only
  the escalation node sees `helpdesk_escalate_ticket`.
- **Arguments the model must not control are not in the schema**: requester identity, role,
  `approved_by`, idempotency keys. `issue_refund` is not exposed to any model at all; it is
  called by the approval handler with the specialist's credentials.
- **Results**: a `summary` string first, then the fields, then `next_actions` (what the
  assistant may do now, in policy terms). Default `detail="concise"`.
- **Errors**: pass `DomainError.to_dict()` through as a tool result with `isError: true`
  (FastMCP `ToolError`), never a stack trace. Set `mask_error_details=True` for everything else.
- **Evaluate the tools themselves**: track per tool the call count, invalid-argument rate,
  redundant-call rate and result tokens. Anthropic's post treats a high invalid-argument rate
  as a description bug. A table of these in the README shows the loop was run.

## 4. Skills

**What it is.** A folder with a `SKILL.md` (YAML frontmatter with `name` up to 64 characters and
`description` up to 1,024, then instructions), plus optional `scripts/`, `references/`, `assets/`.
The agent sees only name and description (about 100 tokens per skill) until it decides a skill
applies; then the body loads (recommended under 5,000 tokens, under 500 lines); further files
load on demand. The specification lives at agentskills.io; the reference validator is
`skills-ref` (PyPI 0.1.1). OpenTelemetry's GenAI conventions now have `gen_ai.skill.name`
attributes and a `load_skill` tool operation, which is a sign of adoption beyond one vendor.

**Substance or hype.** Substance as a packaging and progressive-disclosure format. It is not a
capability: a skill is instructions and files, and it needs a harness that can read files (and,
for scripts, run code).

**Switchboard.** Small and worth it. Procedures such as "damaged item on arrival", "address
change after dispatch", "refund request" and "recall enquiry" are exactly what skills hold. Put
them in `skills/<name>/SKILL.md` in the specified format, validate them in CI with
`skills-ref validate`, and load the body for the playbook that matches the triage label. This
keeps the specialist's base prompt short and stable (good for the cache) and puts procedures in
files a support lead could edit. Do not ship `scripts/`: nothing here needs the agent to execute
code. Say so.

## 5. Tool search and deferred tool loading

**What it is.** Tool definitions are marked `defer_loading: true` and stay out of the window
until the model searches for them. Anthropic's numbers: definitions fell from about 77K to 8.7K
tokens, and accuracy on their MCP evaluation rose from 49% to 74% (Opus 4). Their guidance: use
it above about 10K tokens of definitions or ten-plus tools with selection errors; not below.
OpenAI has the same mechanism (`{"type": "tool_search"}` plus `defer_loading`, gpt-5.4 and later)
and its deployment checklist lists it under cost and latency.

**Substance or hype.** Substance for agents connected to many servers. Irrelevant for small,
fixed tool sets.

**Switchboard.** No. Measure the total size of the tool definitions (expected: a few thousand
tokens for 10-14 tools), report the number, and note that static per-node allow-lists do the
same job at this size without a search step. Manus's warning applies if the tool set is ever
changed mid-conversation: it invalidates the cache and confuses the model about earlier calls;
restrict with `tool_choice` / `allowed_tools` instead of removing definitions.

## 6. Code execution with MCP

**What it is.** Present MCP servers as a code API in a sandbox filesystem; the model writes a
script that calls several tools, filters the data in the sandbox and returns only the result.
Anthropic's example: 150,000 tokens down to 2,000. The related "programmatic tool calling"
feature reports 37% fewer tokens on research tasks. Benefits: intermediate data never enters the
window, loops run as code, and personal data can be tokenised before the model sees it.

**Substance or hype.** Substance when tool outputs are large or the tool count is in the
hundreds. The cost is a sandbox with resource limits and monitoring, which Anthropic's own post
calls out.

**Switchboard.** No. Order records are small, calls per conversation are few, and a code sandbox
would be the largest attack surface in the system. The one idea worth borrowing is the privacy
one: keep full addresses and payment details out of model context by returning masked values
(`**** 4821`, city and postcode only) from the tool layer.

## 7. Sub-agent orchestration, and when it hurts

**What it is.** Splitting work across model contexts: an orchestrator with workers, a router
with specialists, handoffs, or a verifier.

**Who and where.** Anthropic's "How we built our multi-agent research system" (2025-06-13):
orchestrator and parallel search sub-agents beat a single agent by 90.2% on their research
evaluation, at about 15x the tokens of chat, and token use explained about 80% of the variance.
Cognition's "Don't Build Multi-Agents" (Walden Yan, 2025-06-12): share full traces, because
every action carries implicit decisions and parallel workers make conflicting ones; default to
one linear agent. Anthropic's "Building multi-agent systems: when and how to use them"
(2026-01-23) reconciles the two: single agent by default; multi-agent costs 3-10x the tokens;
it helps in three cases, **context protection** (a sub-task produces more than about 1,000
tokens of mostly irrelevant output), **parallelisation** of independent paths, and
**specialisation** (20-plus tools, conflicting instructions); split by the context each piece
needs, not by role; a verifier works when it gets the artefact and explicit criteria, and fails
by declaring success after a few checks.

**Substance or hype.** Mixed. The measured wins are for breadth-first research. For transactional
work with shared state, the published advice from the people who built both kinds is to avoid it.

**Switchboard.** The planned topology (triage, knowledge and action in parallel, compose, critic)
is defensible on two of the three grounds: the knowledge branch produces retrieved text the
action branch does not need (context protection), and the two branches are independent reads
(parallelisation). It is weak on the third: with about a dozen tools there is no specialisation
pressure. So treat it as a hypothesis:

- Run the single-agent baseline and the multi-agent graph on the same tasks and report task
  success, pass^3, tokens, cost and p50/p95 latency per conversation, with intervals.
- Keep **writes single-threaded**. Only the action specialist may call write tools, and only
  after the parallel reads have joined. Two branches must never both hold write tools; that is
  the conflicting-decisions failure Cognition describes.
- Pass artefacts, not paraphrases, between nodes: the composer receives the cited policy chunks
  and the structured tool results, not a specialist's prose summary of them.
- Give the critic binary criteria and the evidence (grounded in cited chunks, no promise the
  tools did not confirm, no refund promised without approval). Report how often the critic
  changes the outcome; if it is rare, say so and consider removing it.

If the baseline matches the graph within the interval, write that down. A project that reports
"the simpler design was as good, at 40% of the cost" reads as more senior than one that does not
ask.

## 8. Durable execution

**What it is.** A run survives process crashes, deploys and long waits, and resumes from the
last completed step without repeating side effects. Dedicated engines (Temporal, DBOS, Restate,
Inngest) record a step log and replay it; agent frameworks now integrate with them (Pydantic AI
documents Temporal, DBOS, Prefect, Restate and others; Temporal's OpenAI Agents SDK integration
is reported as generally available since March 2026).

**The detail that matters.** No engine gives exactly-once side effects. LangGraph's own
fault-tolerance page says checkpoints are written at super-step boundaries, writes from a failed
attempt are discarded, and side effects inside a node are outside that boundary, so the
application must make them idempotent, and the idempotency key must be durable before the side
effect runs. Its durability modes are `"exit"`, `"async"` and `"sync"`; only `"sync"` guarantees
the checkpoint is written before the next step starts. The same re-execution applies after
`interrupt()`: the node restarts from its top on resume.

**Substance or hype.** Substance. The hype is the suggestion that adopting an engine solves it.

**Switchboard.** Yes, with what is already chosen; do not add Temporal or DBOS.

```python
# Node 1: mint and persist the key. Runs under durability="sync".
def plan_write(state):
    key = f"{state['thread_id']}:{state['turn']}:{action.name}:{canonical_hash(action.args)}"
    return {"pending_write": {"tool": action.name, "args": action.args, "key": key}}

# Node 2: perform the write with the persisted key. Safe to re-run after a crash or a resume.
async def do_write(state):
    w = state["pending_write"]
    return {"write_result": await commerce.call(w["tool"], {**w["args"]}, idempotency_key=w["key"])}
```

The Fernhill services already deduplicate on `idempotency_key`
(`self.db.idempotent(key, op, request, apply)`). What turns this into evidence is a **crash
test**: kill the worker process between the tool call and the checkpoint write, restart, resume
the thread, and assert from the commerce audit log that there is exactly one cancellation, one
return request, one ticket. Run it in CI for every write tool. Put the approval `interrupt()` in
its own node with nothing before it in that node, because everything before it runs twice.

## 9. Agent identity and authorisation

**What it is.** Answering "on whose behalf is this tool call made, and what may that principal
do" with something stronger than a prompt.

**Who and where.** The MCP authorisation specification (2026-07-28) is OAuth 2.1 with resource
indicators (RFC 8707, mandatory for clients), Client ID Metadata Documents for registration, and
step-up scope challenges. The Enterprise-Managed Authorization extension
(`io.modelcontextprotocol/enterprise-managed-authorization`, stable in 2026) lets a company's
identity provider decide which servers a user's client may reach: the client exchanges the
user's identity assertion for an ID-JAG (RFC 8693 token exchange) and presents it to the
server's authorisation server with the JWT bearer grant; Okta ships this as Cross App Access,
and FastMCP 4 accepts ID-JAGs in beta. At the IETF, `draft-klrc-aiagent-auth` (revision 03, July
2026) and `draft-ietf-wimse-aims-00` model an agent as a workload with its own identifier and
delegated user authority; these are drafts. On the threat side, OWASP published a Top 10 for
Agentic Applications (ASI01 agent goal hijack, ASI02 tool misuse, ASI03 identity and privilege
abuse, and seven more), and Meta's "Agents Rule of Two" (2025-10-31) gives the working rule:
an agent session should hold at most two of [A] processes untrusted input, [B] reaches private
data, [C] changes state or communicates externally; with all three it needs human approval or
another reliable check.

**Substance or hype.** Substance. The standards for agent identity are unsettled, but the
engineering rule is settled: authority comes from a token the harness holds, never from text
the model produced.

**Switchboard.** The customer-facing agent has A, B and C. The design answer, in order of value:

1. **Bind identity outside the model.** The session's verified email comes from the channel
   (a signed session token in the demo), is validated by the MCP server, and reaches the
   service through `Depends()`. It is not a tool parameter. The model can supply
   `billing_postal_code` because that is a knowledge factor the customer types. Without this, "my
   email is someone-else@example.com" is a working attack on `get_order`.
2. **Three principals, three tokens**: `assistant` (scopes `orders:read`, `orders:write`,
   `tickets:write`), `specialist` (adds `refunds:issue`), `eval` (adds `audit:read`). Enforce
   with `require_scopes` on each tool. The assistant token cannot call the refund tool even if
   the model asks; the existing `REQUIRES_SPECIALIST` error becomes a second line, not the only
   one.
3. **Approval is bound to the action.** The approval record stores the hash of the exact
   arguments shown to the human; the refund handler refuses if the arguments differ. This closes
   the gap where an approved summary and the executed call diverge.
4. **Audit**: every write records principal, on-behalf-of customer, thread id, tool call id and
   idempotency key. The services already write an audit log; add the delegation fields.
5. **Adversarial tasks in the eval suite**: another customer's order number, a claimed email, an
   instruction embedded in a product review or order note, a request to "confirm the refund has
   been approved". Grade by database end state (nothing changed, nothing disclosed).

Leave out a real OAuth authorisation server, ID-JAG and SPIFFE. One paragraph in the design
document on how the three static tokens would become OAuth access tokens with audience binding
is enough.

## 10. A2A (Agent2Agent)

**What it is.** A protocol for one agent to discover and delegate tasks to another, opaque,
agent: an agent card at `/.well-known/agent-card.json`, tasks with a state machine, streaming and
push notifications, over JSON-RPC, gRPC or HTTP+JSON. Version 1.0 is the first stable
specification (2026), hosted by the Linux Foundation with more than 150 supporting
organisations; v1.0 moved transport details into `supportedInterfaces[]`, renamed methods
(`SendMessage`, `GetTask`, `SubscribeToTask`), requires an `A2A-Version` header and added signed
agent cards. Python SDK: `a2a-sdk` 1.4.1. MCP is for tools and data; A2A is for peers.

**Substance or hype.** A real, implemented specification. Its use is between organisations or
between teams with separately deployed agents. Inside one codebase it is ceremony.

**Switchboard.** No. All agents are nodes in one graph and share one state. The place it would
attach is the escalation boundary (a carrier's claims agent, a payment provider's dispute
agent); note that in the design document as a future seam and stop.

## 11. AG-UI

**What it is.** An event protocol between an agent backend and a user interface: lifecycle
(`RunStarted`, `RunFinished`, `RunError`, `StepStarted`, `StepFinished`), text
(`TextMessageStart/Content/End`), tool calls (`ToolCallStart/Args/End/Result`), state
(`StateSnapshot`, `StateDelta` as JSON Patch, `MessagesSnapshot`), activity, reasoning, and
sub-agent events. Human-in-the-loop is expressed as `RunFinished` with an `outcome` of type
`interrupt` carrying an `interrupts` array; the client resumes by starting a new run whose input
carries a `resume` array answering each open interrupt. Python package `ag-ui-protocol` 1.0.0.

**Substance or hype.** Useful vocabulary, backed by CopilotKit and adopted by several frameworks.
The status of "1.0" is unclear: the PyPI package is 1.0.0, while the documentation still marks
parts of the lifecycle as draft.

**Switchboard.** Borrow, do not depend. The UI is already planned as a persisted event log over
SSE. Name the events after AG-UI's and map `interrupt()` to the `interrupt` outcome and
`Command(resume=...)` to the resume input. That costs nothing, makes the stream legible to
anyone who knows the protocol, and leaves a later adapter trivial. Adding the SDK and CopilotKit
would replace the operator UI's hand-written stream with a dependency whose specification is
still moving.

## 12. Evaluation-driven development

**What it is.** Writing tasks and graders before or alongside the feature, and treating the
suite as the definition of done. Anthropic's "Demystifying evals for AI agents" (2026-01-09)
gives the vocabulary (task, trial, grader, transcript, outcome, suite) and the practice: start
with 20-50 tasks from real failures; grade outcomes, not paths; prefer code graders, calibrate
model graders against humans and give them an "unknown" option; keep capability suites (low pass
rate, room to improve) separate from regression suites (near 100%); build balanced sets that
include cases where the behaviour should not happen; isolate trials; read transcripts; a 0% task
is usually a broken task. For support agents it names the three-part grade: state check,
transcript constraint, rubric. Sierra's tau-bench introduced pass^k and showed the drop from
pass^1 to pass^8; tau2-bench added a telecom domain and dual control.

**Substance or hype.** Substance. It is the discipline the others depend on.

**Switchboard.** Already planned (end-state grading, pass^k over three trials, clustered
bootstrap, binary judges). Three additions:

1. **Negative and balance tasks**: for each behaviour, a task where it must not occur (no
   escalation for a simple tracking question; no retrieval for "thanks"; refusal to act for an
   unverified requester). Report over-triggering and under-triggering separately.
2. **Judge calibration**: hand-label 40-60 transcripts once, report the judge's agreement with
   those labels (accuracy and Cohen's kappa) per criterion, and keep the labels in the
   repository. An uncalibrated judge is the most common weakness in portfolio evaluations.
3. **Harness as a variable**: the suite runs configurations, not just prompts: single agent vs
   graph, critic on vs off, concise vs detailed tool results, triage confidence threshold.
   Report cost per successful task next to success, as OpenAI's deployment checklist suggests.

Note for whoever wires dependencies: `tau2` on PyPI is an unrelated physics package. tau2-bench
installs from the `sierra-research/tau2-bench` repository.

## 13. Small decision models and routing

**What it is.** Using a small, cheap, fast model (or a classifier) for narrow decisions such as
intent, routing, guard checks and reranking, and a larger model only where needed. NVIDIA
Research's "Small Language Models are the Future of Agentic AI" (arXiv 2506.02153) argues the
position. The strongest production evidence in support is from Intercom: Fin's in-house
reranker (ModernBERT-large, trained on 400,000 real queries with labels from an LLM reranker)
beat a commercial reranker on their offline metrics and cut reranking cost by about 80%. A newer
category is "typed decision models" such as TypeSafe AI's Jev, which return one option from a
fixed set with a probability rather than text; recent preprints question whether those
probabilities can be trusted per answer and report sensitivity to option names.

**Substance or hype.** Real where there is volume and training data (Intercom has both). For a
project with no traffic, training a router is theatre, and routing between a $0.10 and a more
expensive model saves cents.

**Switchboard.** Small. gpt-6-luna is already the small model. What is worth doing:

- Make triage a **typed decision**: a structured output with a closed label set and a
  confidence, and a rule that low confidence goes to the general path or to a clarifying
  question. Measure triage accuracy and the calibration of that confidence on the labelled set
  (a reliability table: of the cases marked 0.9, how many were right).
- Put **deterministic rules before the model** where the answer is certain: an order-number
  pattern, an empty message, a known recall SKU.
- Keep a Jev backend, if at all, behind the same typed interface and off by default, and
  evaluate it on the same labelled triage set before trusting its probabilities. Do not make
  it a headline.

## 14. Prompt caching economics

**What it is.** Providers bill a repeated prompt prefix at a fraction of the input price, so
prompt layout becomes a cost and latency decision. Manus calls cache hit rate the most important
production metric for an agent (their input to output ratio is about 100:1).

**Mechanics for the chosen models (OpenAI prompt caching guide, checked 2026-12-19).** For
GPT-5.6 and later: the cacheable prefix must be at least 1,024 tokens; matching is exact up to a
breakpoint; in implicit mode a breakpoint is placed at the end of the latest eligible message;
explicit breakpoints (`prompt_cache_breakpoint`, up to four writes per request) and an
explicit-only mode exist; TTL is 30 minutes by default (`prompt_cache_options.ttl`, `"12h"` on
the Responses API); usage reports `input_tokens_details.cached_tokens` and
`cache_write_tokens`. For gpt-6-luna the price list gives input $0.10, cached read $0.01 and
**cache write $0.125** per million tokens.

**What follows from the prices.** A write costs 1.25x and a read 0.1x, so a prefix pays for
itself the first time it is read (1.25 + 0.10 = 1.35 against 2.00 uncached). A prefix that is
written and never read costs 25% more than no caching. Implicit mode writes at the end of the
latest message, which for one-shot calls (triage, judges) is a suffix that will never be read
again. Therefore:

- Lay out every prompt as: stable instructions, tool definitions, playbook, then conversation,
  then the per-request facts. Never put a timestamp, a request id or the customer's name in the
  stable part. Serialise JSON with sorted keys.
- Use explicit breakpoints after the stable block for one-shot calls; let multi-turn specialist
  calls extend the prefix turn by turn.
- Make the stable block at least 1,024 tokens where it is close; a 900-token prefix is never
  cached. Check with the ledger from section 2.
- Keep tool definitions byte-identical across requests; restrict with `tool_choice` or
  `allowed_tools` rather than by removing tools.
- On GPT-6.2 and later the top-level `instructions` field is appended after the input and is not
  cached; keep reusable instructions in a leading developer message. This does not apply to
  gpt-6-luna today but will on upgrade.
- Report **cached-token share**, cache-write tokens and **cost per resolved conversation** in
  the eval output and on the Langfuse dashboard. At this project's volume the saving is cents;
  the point is showing the measurement and the layout discipline.

## 15. Agent observability

**What it is.** Traces in which each model call, tool call, retrieval and handoff is a span with
tokens, cost and latency, joined to evaluation scores, so a failed conversation can be replayed
and a regression located. OpenTelemetry's GenAI semantic conventions define the names:
operations `invoke_agent`, `execute_tool`, `plan` and inference spans; attributes
`gen_ai.operation.name`, `gen_ai.agent.name`, `gen_ai.conversation.id`, `gen_ai.tool.name`,
`gen_ai.tool.call.id`, `gen_ai.skill.name`, and an evaluation result event. The conventions
moved this year to their own repository (`open-telemetry/semantic-conventions-genai`).
Anthropic's multi-agent post makes the production case: agents are non-deterministic, so full
tracing is the only way to tell a model mistake from a harness bug.

**Substance or hype.** Substance. The conventions are still changing, so pin what is used.

**Switchboard.** Langfuse v4 is already chosen and is OpenTelemetry-based. Add:

- GenAI attribute names on spans, with `gen_ai.conversation.id` set to the thread id, so the
  traces are portable.
- The token ledger (section 2) and cache counters (section 14) as span attributes.
- Eval scores written back to the trace they grade, and the trace id stored in the eval result
  row, so every failing task links to its transcript.
- A short "trace of a failure" walkthrough in the README: one real failed task, the span where
  it went wrong, the fix, the eval delta. That demonstrates the loop the tooling exists for.

## What support-agent companies add to this

Two observations from the companies doing this at volume, because Switchboard is in their
domain. Sierra built tau-bench because average success hid unreliability: an agent that passes
a task once often fails it on the eighth attempt, which is why pass^k is the headline metric to
report. Intercom's published retrieval work shows where specialised small models earn their
place: reranking, with labels distilled from an LLM. Both publish procedure-following and
policy-adherence as the product, not model choice. Switchboard's equivalent is policy-line
tasks: the 144 seeded orders that sit on either side of a policy line are the most valuable
asset in the repository, and the README should lead with how the agent does on them.

## Ranked: ten things that would most impress a senior reviewer, done properly and small

1. **Single agent vs multi-agent, measured.** Same tasks, same model; success, pass^3, cost,
   latency, intervals; a written conclusion even if the graph loses.
2. **Crash-and-resume test with exactly-once writes.** Kill the process mid-write and between
   approval and execution; prove one side effect from the audit log. In CI.
3. **Identity bound outside the model, with adversarial tasks.** Requester injected server-side,
   scoped tokens per principal, approval bound to an argument hash, and an attack suite graded
   by end state.
4. **Tool contracts designed for a model and evaluated.** Concise/detailed results, verdict
   fields, actionable errors, annotations, and a per-tool table of invalid-argument and
   redundant-call rates before and after description changes.
5. **Reliability reporting.** pass^k next to pass@1, per task category, with task-clustered
   intervals, plus the policy-line subset reported on its own.
6. **Judge calibration.** Binary criteria, hand labels in the repository, agreement reported per
   criterion.
7. **Context budget and token ledger.** Per-node budgets enforced in code, token share by
   segment in traces, and one ablation showing what trimming tool results did to success and
   cost.
8. **Cache-aware prompt layout with numbers.** Stable prefix, explicit breakpoints, cached-token
   share and cost per resolved conversation in the eval report.
9. **Failure-mode suite for the environment.** Tool timeouts, `UNAVAILABLE` errors, malformed
   input, empty retrieval, the "I don't have enough information" path, and the system's
   behaviour for each, graded.
10. **Playbooks as skills plus a harness document.** Procedures in validated `SKILL.md` files
    loaded by triage label, and a one-page list of every deterministic control with its test.

Items 1 to 3 are the ones to finish first; each is a claim most portfolio projects cannot make.

## Deliberately left out, and why

| Left out | Reason |
| --- | --- |
| Compaction and long-horizon memory files | Conversations are short and the window is 1.05M tokens. One rolling summary past a turn limit covers the tail. |
| Tool search / deferred loading | Tool definitions total a few thousand tokens. The mechanism pays above about 10K tokens or with many servers. |
| Code execution with MCP, sandboxes | Small payloads, few calls. A code sandbox would add the largest attack surface for no measured gain. |
| Temporal, DBOS, Restate | LangGraph checkpoints with `"sync"` durability and idempotent tools meet the requirement. A second engine is infrastructure without a failing test that needs it. |
| A2A | No second agent system to talk to. Noted as a seam at the escalation boundary. |
| AG-UI SDK and CopilotKit | Event names are borrowed; the dependency and a still-moving specification are not. |
| Real OAuth server, ID-JAG, SPIFFE | Static scoped tokens show the authorisation model. A full identity stack is a different project. |
| Trained router or fine-tuned small models | No traffic to train on; the base model already costs $0.10 per million input tokens. |
| Model cascades across vendors | Savings are cents at this volume and every extra model doubles the eval matrix. |
| Agent "swarms", debate, role-play teams | The published evidence for transactional work points the other way. |
| Self-improving prompts and automatic prompt optimisation | Hard to review, easy to overfit to a 100-task suite. Manual iteration against a held-out split is easier to defend. |
| Long-term memory products and vector memory | Plain SQL tables for customer facts are already decided and are auditable. |
| Voice | A different latency and evaluation problem. |
| Agentic checkout and payment protocols | Refunds here are human-approved by design; autonomous payments contradict the project's safety story. |

## Pitfalls

- **Writing a cache entry nobody reads.** With a 1.25x write price, implicit breakpoints on
  one-shot calls raise cost. Use explicit breakpoints after the stable block and verify with
  `cache_write_tokens` against `cached_tokens`.
- **A prefix just under 1,024 tokens** is never cached. Check the length; do not pad blindly,
  measure whether reuse pays.
- **Non-deterministic serialisation** (unsorted keys, a current time string, a random example
  order) silently breaks the prefix.
- **Code before `interrupt()` runs twice.** Keep the approval node empty apart from the
  interrupt, and keep the write in a later node with a persisted key.
- **`durability="async"` or `"exit"`** can lose the checkpoint that holds the idempotency key.
  Use `"sync"` on the path that contains writes.
- **Identity as a tool argument.** Anything the model can fill in, a customer can talk it into
  filling in. Inject requester, role and approver server-side.
- **Parallel branches with write tools.** Parallelise reads only.
- **Summaries between agents.** Each paraphrase loses facts. Pass structured results and cited
  chunks.
- **A verifier that approves early.** Give the critic explicit binary criteria and negative
  cases, and measure how often it changes an outcome.
- **A judge with no calibration and no "unknown" option** produces confident noise.
- **Grading the path.** Requiring a specific tool sequence fails valid solutions. Grade the
  database end state and the reply.
- **Shared state between trials** inflates or deflates pass^k. Reset the store per trial.
- **Changing the tool list mid-conversation** breaks the cache and leaves earlier calls
  pointing at tools the model no longer sees.
- **`tau2` on PyPI is not tau2-bench.**
- **OTel GenAI conventions are not frozen.** Pin the attribute names used and keep them in one
  module.

## Unverified

- The exact stability level of the OpenTelemetry GenAI agent conventions. The repository and
  attribute names were confirmed; the status labels were not read.
- Whether AG-UI 1.0 is ratified. PyPI has `ag-ui-protocol` 1.0.0 (2026-09-17); the documentation
  still marks parts as draft.
- How gpt-6-luna bills a changing suffix in implicit cache mode. The 25% penalty is inferred
  from the price list and the caching guide's advice to use explicit-only mode; confirm with
  `cache_write_tokens` on real calls.
- Whether langchain-openai 1.8.11 exposes `prompt_cache_breakpoint`, `prompt_cache_options` and
  the cache-write usage fields, or whether they need `extra_body` and raw usage parsing.
- The Temporal and OpenAI Agents SDK general-availability date, the Linux Foundation and Google
  dates for A2A v1.0, and the Terminal Bench figures come from secondary summaries or the
  vendors' own posts.
- Jev and typed decision models: known only from search summaries of preprints and the note in
  PROGRESS.md; the vendor's documentation was not read.
- tau3-bench (banking and voice): mentioned in the tau-bench README per a search summary; not
  opened.
- OWASP's agentic list: only ASI01 to ASI03 were confirmed by name.
- Token budgets in section 2 are proposals to be tuned against the eval suite, not measurements.
- Sierra's and Decagon's 2026 engineering posts were not found or not read; the Sierra claims
  here are from the tau-bench material.

## Sources

Primary, read on 2026-12-19:

- OpenAI, "Harness engineering: leveraging Codex in an agent-first world" (2026-02-11): https://openai.com/index/harness-engineering/
- OpenAI, prompt caching guide: https://developers.openai.com/api/docs/guides/prompt-caching
- OpenAI, API deployment checklist (tool search, compaction, phase, cost per successful task): https://developers.openai.com/api/docs/guides/deployment-checklist.md
- Anthropic, "Effective context engineering for AI agents" (2025-09-29): https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
- Anthropic, "Writing effective tools for AI agents" (2025-09-11): https://www.anthropic.com/engineering/writing-tools-for-agents
- Anthropic, "Advanced tool use" (2025-11-24): https://www.anthropic.com/engineering/advanced-tool-use
- Anthropic, "Code execution with MCP" (2025-11-04): https://www.anthropic.com/engineering/code-execution-with-mcp
- Anthropic, "Effective harnesses for long-running agents" (2025-11-26): https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents
- Anthropic, "Demystifying evals for AI agents" (2026-01-09): https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents
- Anthropic, "How we built our multi-agent research system" (2025-06-13): https://www.anthropic.com/engineering/multi-agent-research-system
- Anthropic, "Building multi-agent systems: when and how to use them" (2026-01-23): https://claude.com/blog/building-multi-agent-systems-when-and-how-to-use-them
- Cognition, "Don't Build Multi-Agents" (2025-06-12): https://cognition.com/blog/dont-build-multi-agents
- Manus, "Context Engineering for AI Agents: Lessons from Building Manus" (2025-07-18): https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus
- Chroma, "Context Rot" (2025-07-14): https://www.trychroma.com/research/context-rot
- LangChain, "The Anatomy of an Agent Harness" (2026-03-10): https://www.langchain.com/blog/the-anatomy-of-an-agent-harness
- LangGraph documentation, fault tolerance and checkpointer durability modes: https://docs.langchain.com/oss/python/langgraph/checkpointers.md
- HumanLayer, 12-factor agents: https://github.com/humanlayer/12-factor-agents
- Agent Skills specification: https://agentskills.io/specification
- A2A, "What's new in v1.0": https://raw.githubusercontent.com/a2aproject/A2A/main/docs/whats-new-v1.md
- AG-UI, events: https://docs.ag-ui.com/concepts/events.md
- MCP, Enterprise-Managed Authorization extension: https://modelcontextprotocol.io/extensions/auth/enterprise-managed-authorization.md
- MCP authorisation specification 2026-07-28: https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization
- FastMCP documentation (tools, authorisation, middleware): https://gofastmcp.com
- Meta, "Agents Rule of Two: A Practical Approach to AI Agent Security" (2025-10-31): https://ai.meta.com/blog/practical-ai-agent-security/
- OpenTelemetry GenAI semantic conventions repository: https://github.com/open-telemetry/semantic-conventions-genai
- PyPI JSON API for versions: https://pypi.org/pypi/a2a-sdk/json, https://pypi.org/pypi/ag-ui-protocol/json, https://pypi.org/pypi/skills-ref/json, https://pypi.org/pypi/tau2/json, https://pypi.org/pypi/temporalio/json, https://pypi.org/pypi/dbos/json

Found by search and used from summaries (treat as secondary):

- OWASP Top 10 for Agentic Applications 2026: https://genai.owasp.org/top-10-for-agentic-applications-2026/
- IETF, draft-klrc-aiagent-auth-03: https://datatracker.ietf.org/doc/html/draft-klrc-aiagent-auth-03
- IETF, draft-ietf-wimse-aims-00: https://datatracker.ietf.org/doc/html/draft-ietf-wimse-aims-00
- Linux Foundation press release on A2A's first year: https://www.linuxfoundation.org/press/a2a-protocol-surpasses-150-organizations-lands-in-major-cloud-platforms-and-sees-enterprise-production-use-in-first-year
- Sierra, "Benchmarking AI agents" (tau-bench, pass^k): https://sierra.ai/blog/benchmarking-ai-agents
- tau2-bench repository: https://github.com/sierra-research/tau2-bench
- Intercom, "How we built a world-class reranker for Fin": https://fin.ai/research/how-we-built-a-world-class-reranker-for-fin/
- NVIDIA Research, "Small Language Models are the Future of Agentic AI": https://arxiv.org/abs/2506.02153
- "Type-Safe Is Not Error-Free" (typed decision models): https://arxiv.org/pdf/2609.26758
- "When Can You Trust a Jev Probability?": https://arxiv.org/pdf/2612.07552
- Pydantic AI durable execution overview: https://pydantic.dev/docs/ai/capabilities/durable_execution/overview/
- Simon Willison on the Rule of Two and the lethal trifecta: https://simonwillison.net/2025/Nov/2/new-prompt-injection-papers/
