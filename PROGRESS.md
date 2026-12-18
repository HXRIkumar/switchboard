# Progress

Running log of the build. Newest entries at the top. Questions for Hari are in their own
section so they are easy to find.

## Status: paused early, not finished

The session hit its usage limit about an hour and a half in, so the overnight build stopped
far short of the goal. What exists is solid and tested, but it is the foundation only.

**Done and pushed**

- Fernhill, the fictional store: 16 policy documents, 64 products, 160 customers, 404 orders
  (144 built to sit on either side of a policy line), 110 past tickets.
- The commerce system and the helpdesk/CRM as rules engines with idempotent writes, role
  checks and a frozen clock. 74 passing tests. Merged as PR #1.
- Python project on 3.13 with pinned dependencies and a lockfile (branch
  `chore/project-scaffold`, not merged yet).
- The knowledge-base chunker (106 section-level chunks with stable ids).
- Research on six of seven topics, summarised under "Research findings" below.

**Not started**

- docs/DESIGN.md, the MCP servers, the LangGraph agents, retrieval, memory, guardrails.
- The eval suite, the 100+ conversation test set, CI, the load test.
- Langfuse, the web UI, and the real README with numbers.
- No OpenAI credit has been spent beyond two one-line test calls.

## Questions for Hari

1. Your global instructions point to an Obsidian vault at `~/Documents/Obsidian Vault`. That
   folder does not exist on this Mac, so nothing was captured there. Where is the vault?
2. "Jev" is most likely TypeSafe AI's decision model (returns typed choices and probabilities,
   not text). It needs a new paid account, so the plan is an optional, off-by-default backend.
   Say if you want it left out entirely or want to create the account.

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
- 05:10 Usage limit reached; work paused. See "Status" at the top.
- 04:55 Set up the Python project on 3.13 with pinned dependencies; wrote the KB chunker.
- 04:30 Merged PR #1: the store, its policies, both mock systems, 74 tests.
- 03:55 Started research across seven topics (agent orchestration, RAG, memory, MCP, evals, observability and cost, UI), with a critic pass to resolve contradictions and pin versions.
