# Build log

## v2, from 2026-12-22

The goal, the targets and where each one stands are in [PLAN.md](PLAN.md). The decisions are in
[ADR.md](ADR.md). This is what went wrong on the way, in order.

- **I built the wrong thing first.** Checking every change before it happened scored 56% against 59% for a
  plain agent. Reading the failures showed that wrong changes were rare and giving up was common.
- **74 of 159 conversations crashed** in the first comparison, on the provider's limit of 2 million tokens
  a minute. Nothing was concluded from it. All processes now share one window, and crashed conversations
  are counted apart from failed ones.
- **The benchmark's grader wanted a model 50 times the price** of the one being tested. The meter refuses
  models it has no price for.
- **The simulated customer hung up while agreeing.** Raising its effort made it keep to its script better,
  and leave earlier. It needed two sentences that the benchmark gives only its voice customer.
- **The reviewer rejected correct actions** because other requests were still open.
- **k3d reported importing four images and had imported none.** Docker keeps images in containerd now.
- **KEDA read the port as part of a namespace** and scaled nothing.
- **Seven requests failed when a gateway stopped politely.** See the README.
- **The live grader handled one message and died**, unseen by tests that used a stand-in for the judge.
- **A budget that "cannot be overspent" could be**, by one long answer to a request without a limit. Found
  by reading the code against the README's claim.
- **Training ran out of memory twice**, both times from scoring words that were not needed.
- **My own safety switch ended a training run.** A Colab machine gives itself up after a few hours, in case
  nobody is left to stop it. One launch had seemed to hang and was started again; its switch was already
  running. The log fits that, but the machine is gone, so it cannot be proved. About an hour of training was
  lost, because checkpoints were not copied off the machine either. Both are fixed.
- **No A100 was free** in at least 15 requests, so the teacher is a 9B model and not a 27B one.
- **The 27B got its turn later, and was too slow.** On the rented A100 it played the customer for about a quarter of an hour. A 35B
  model that uses only part of its weights for each word was three times as fast and took over. See
  [the machine, the models and the runs](docs/TRAINING.md#the-machine-the-models-and-the-runs).
- **Training changed nothing, twice.** The 4B learned from that teacher, and then from its own better attempts. It was already
  at 86.5% on the test tasks, so there was little to gain. What worked in the end is in [docs/TRAINING.md](docs/TRAINING.md).
- **The first exam stopped being a test** when I used its result to decide what to change. The final numbers come from a
  second one, which was in the repository before any model saw it.
- **A busy GPU nearly became a bad score.** With two trainings running next to the model servers, test conversations came close
  to the benchmark's limit of 15 minutes. I stopped the runs before one was cut off, and went on after the trainings.
- **My first demo was unfair.** It showed two mistakes of GPT-6 Luna, and one of them it makes only at a weaker setting than the
  one I compare with. That one is gone.
- **More teaching made a good model worse.** The 4B learned from practice conversations that always ended with a change, and made
  more wrong changes afterwards. The untrained one stays.
- **I closed the laptop and the tests stopped.** They ran on a rented GPU, but the program that asks the questions did not.
  Conversations that were open at that moment were thrown away and held again.

## v1, finished on 2026-12-19

### Where it stood

Finished and measured on 2026-12-19. The [README](README.md) has the results.

- The agent, its tools, the specialist approvals, the API and the operator UI work end to end.
- 250 Python tests, 4 unit tests and 3 browser tests for the web app.
- 170 evaluation conversations, run live three times. Recorded answers are replayed in CI.
- The model budget is nearly used: $3.76 of the $4.00 cap. The cap is enforced, so live mode will
  refuse calls soon. Raise `SWITCHBOARD_BUDGET_USD` in `.env` to go on.

### Not done

- No person has graded the judge's verdicts. Another AI model agreed with 97% of 58 of them. Grading
  the same ones takes about 20 minutes:
  `uv run python -m switchboard.evals.judge_check --label Hari`
- The 22 conversations with a failed attempt are listed in the Evaluation view and not fixed.
  Fixing them needs a new live run, and a new held-out set after that.
- The baseline was run once per conversation, the main system three times.

### What went wrong, and what it taught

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

### Choices made along the way

| Question | Choice | Why |
| --- | --- | --- |
| Model | gpt-6-luna, judged by gpt-6.1-terra | Cheapest current model; a stronger one to judge it |
| Model client | Direct use of the Responses API | LangChain's wrapper switched between two APIs depending on the call |
| Approvals | A database row, not a paused graph | A new message on a paused thread discards the pause |
| Jev | Left out | Needs a paid account |
