# Progress

Running log of the build. Newest entries at the top. Questions for Hari are in their own
section so they are easy to find.

## Questions for Hari

None yet.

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
- 03:55 Started research across seven topics (agent orchestration, RAG, memory, MCP, evals, observability and cost, UI), with a critic pass to resolve contradictions and pin versions.
