# Progress

Running log of the build. Newest entries at the top. Questions for Hari are in their own
section so they are easy to find.

## Status: foundation done, agent not built yet

There is no working agent yet. The store it will serve, the interfaces and most of the
research are done. Stopped on 2026-12-19 at Hari's request to save tokens.

**On `main`, tested (79 tests pass)**

- Fernhill, the fictional store: 16 policy documents, 64 products, 160 customers, 404 orders,
  110 past tickets.
- The commerce system and the helpdesk as rules engines: role checks, idempotent writes,
  audit log, frozen clock.
- Security fixes found by the research: unknown orders and other people's orders get the same
  refusal, wrong postal codes are limited to five, the assistant cannot write as a specialist.
- The async ports, the settings, and the knowledge-base chunker (106 chunks).
- `docs/contracts.md`: who builds what and the exact interfaces between components.
- `docs/research/`: agent engineering, agent security, evaluation practice, human-in-the-loop,
  prompting for gpt-6-luna, support agents in production.

**On `wip/platform-components`, unfinished and untested**

- Parts of the HTTP API models, the eval dataset loader and runner, the fault injector, the
  web app scaffold, a Dockerfile, and 16 red-team attack cases that have no runner yet.

**Not started or not landed**

- MCP servers, LLM layer, retrieval, guardrails, memory, the LangGraph agent and approvals.
- The 100+ evaluation conversations, any evaluation numbers, CI, load test, Langfuse setup.
- `docs/DESIGN.md`, the retrieval and reliability research, and the real README.

**Next, in this order, one at a time:** LLM layer, MCP servers and tools, retrieval, guardrails,
then the agent graph. Section 2 of the contracts is the checklist. Almost none of the OpenAI
credit has been used.

## Settled with Hari

- No Obsidian vault on this Mac (probably deleted), so nothing is captured there.
- Jev is left out.
- `gpt-6-luna` is the agent model.

## Research findings (verified against PyPI and the OpenAI model list on 2026-12-19)

- Python 3.13; langgraph 1.3.5 as a library inside FastAPI; langchain-openai 1.8.11.
- MCP: fastmcp 4.2.10 servers over stateless streamable HTTP, in-memory transport in tests.
  `langchain-mcp-adapters` is archived and cannot be installed next to fastmcp 4.
- Model: `gpt-6-luna` ($0.10 in / $0.50 out per 1M tokens), reasoning effort "none".
  `gpt-4o-mini` shuts down 2027-01-14. Judge on `gpt-6.1-terra`. Both are on this key.
- Topology: triage, then knowledge and action in parallel, compose, a critic loop capped at
  two revisions, human approval before refunds, escalation as a terminal branch. Keep a
  single-agent baseline in the eval suite and report both.
- Memory: thread checkpoints for the conversation; plain SQL tables for per-customer facts
  and episode summaries, written after the conversation behind a deterministic gate.
- Evals: own harness. Task success by database end state (tau-bench style), pass^k over 3
  trials, task-clustered bootstrap intervals, binary single-criterion judges. CI replays
  recorded model responses so it needs no key.
- Observability: self-hosted Langfuse v4 with SDK 5.3.0 behind a compose profile.
- UI: Next.js 16, React 19, Tailwind 4, shadcn/ui; a persisted event log served over SSE.
- Still open: the retrieval (RAG) topic and the cross-check pass had not finished.

## Decisions made on your behalf

| Decision | Choice | Why |
| --- | --- | --- |
| Repository | Public, `HXRIkumar/switchboard` | You chose this before sleeping. |
| Tracing | Self-hosted Langfuse in Docker | You chose this; no account or sign-in needed. |
| Ollama | Not used | It is not installed on this Mac. Local embeddings and reranking run in-process instead, which also works in CI. |
| Inspiration images | Used as patterns, not a spec | Triage → specialists → one reply, a bounded revise loop, a human approval step, and "no duplicates" on write actions. |

## Log

### 2026-12-19

- 03:35 Created the project folder with a git-ignored `.env`; verified the OpenAI key works without printing it.
- 03:50 Created the public GitHub repository and pushed the first commit.
- 11:50 Stopped the parallel build at Hari's request; see "Status".
- 05:10 Usage limit reached; work paused. See "Status" at the top.
- 04:55 Set up the Python project on 3.13 with pinned dependencies; wrote the KB chunker.
- 04:30 Merged PR #1: the store, its policies, both mock systems, 74 tests.
- 03:55 Started research across seven topics (agent orchestration, RAG, memory, MCP, evals, observability and cost, UI), with a critic pass to resolve contradictions and pin versions.
