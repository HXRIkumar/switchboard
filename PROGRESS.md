# Build log

## Where it stands

Finished and measured on 2026-12-19. The [README](README.md) has the results.

- The agent, its tools, the specialist approvals, the API and the operator UI work end to end.
- 250 Python tests, 4 unit tests and 3 browser tests for the web app.
- 170 evaluation conversations, run live three times. Recorded answers are replayed in CI.
- The model budget is nearly used: $3.76 of the $4.00 cap. The cap is enforced, so live mode will
  refuse calls soon. Raise `SWITCHBOARD_BUDGET_USD` in `.env` to go on.

## Not done

- No person has graded the judge's verdicts. Another AI model agreed with 97% of 58 of them. Grading
  the same ones takes about 20 minutes:
  `uv run python -m switchboard.evals.judge_check --label Hari`
- The 22 conversations with a failed attempt are listed in the Evaluation view and not fixed.
  Fixing them needs a new live run, and a new held-out set after that.
- The baseline was run once per conversation, the main system three times.

## What went wrong, and what it taught

- **A check that rejected the truth.** The model repeated the label in front of each passage id, so
  the quote check dropped about 10% of correct facts. The system looked careful and was just wrong.
  Only reading traces showed it.
- **A model vouching for itself.** The reply check accepted the model's own notes as evidence, and
  confirmed a return number an attacker had made up.
- **A resumed run that misread its own work.** After a crash it re-read the order, saw its own
  return and told the customer somebody had already opened one.
- **97% on development, 80% on unseen conversations.** The second number is the one that counts.
- **The usual recipe was worse.** Hybrid search with a reranker lost to plain embeddings here. Two
  search phrasings from the model made the difference.
- **Tracing that traced nothing.** The Langfuse hook never saw keys placed in `.env`, as its own
  instructions said to, and would have sent only an empty outer span. The first run
  against a real server then showed every tool call three times, because the MCP library traces
  them as well.
- **A button that could lie.** "Reply without refund" came with text saying a refund was approved.

## Choices made along the way

| Question | Choice | Why |
| --- | --- | --- |
| Model | gpt-6-luna, judged by gpt-6.1-terra | Cheapest current model; a stronger one to judge it |
| Model client | Direct use of the Responses API | LangChain's wrapper switched between two APIs depending on the call |
| Approvals | A database row, not a paused graph | A new message on a paused thread discards the pause |
| Jev | Left out | Needs a paid account |
