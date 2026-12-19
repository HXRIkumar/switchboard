# Evaluation practice beyond the basics

Researched 2026-12-19. Extends the round-one evaluation notes (metric definitions, CI tiers,
pass^k, end-state grading). This document covers how the evaluation is *operated*: error
analysis, simulator validation, judge calibration, gating, online monitoring, dashboards, the
multi-agent versus single-agent comparison, and how results are written up.

Numbers marked "simulated" come from a throwaway script (stdlib Python, no API calls) and depend
on an assumed task-difficulty mix stated in section 4. They show the size of effects, not
Switchboard's results. Re-run them with observed per-task pass rates after the first full run.

## 1. Summary

1. **Error analysis comes before graders.** Read about 100 traces from the first full run, write
   one free-text note per trace on the first upstream failure, group the notes into 6 to 12
   failure modes, count them, and only then decide which modes get a grader. Prefer a code check
   on the database end state or the trace; use an LLM judge only where judgement is required.
2. **The LLM user simulator is a measurement instrument with a known error rate.** Published
   audits of tau-bench-style simulators find errors in 16% to 47% of conversations and
   task-blocking errors in 6% to 13%. Simulated users are also more polite, more verbose and
   more cooperative than people, which inflates agent success. Switchboard should lint simulator
   turns in code, audit a sample by hand, report the simulator error rate, and keep the simulator
   out of the PR gate entirely.
3. **Every LLM judge ships with a confusion matrix.** Label 100 to 160 examples per judge, split
   20/40/40 into few-shot pool, dev and untouched test, measure true-positive and true-negative
   rates on the test split, and report judge-graded rates corrected for judge error with an
   interval that includes calibration uncertainty. A raw judge pass rate with a binomial interval
   understates uncertainty by a factor of about two at this label budget (simulated).
4. **Gates that compare noisy runs case by case will flake.** With 120 tasks, an unchanged
   system shows about 9 "newly failing" cases per single-trial run (simulated). The PR gate must
   run on recorded model responses (deterministic, per-case exact). The live gate must use hard
   invariants plus a paired interval on the task-level difference.
5. **Langfuse v4 covers the online loop**: rules with filters and a sampling rate, managed
   LLM judges that run in the worker, annotation queues, score analytics with Cohen's kappa,
   alerts on score averages, formula dashboards, experiments with a baseline comparison view,
   and a CI action. Deterministic scores should be pushed from Switchboard's own process, because
   managed code evaluators need extra infrastructure when self-hosted.
6. **The eval dashboard needs five views**: run comparison against an approved baseline, per-case
   diff with transcripts and end-state diff, failure-mode counts with a stage transition matrix,
   cost and latency against quality, and judge calibration. Aggregate scores alone hide
   regressions.
7. **The single-agent baseline must get the same model, tools, guards, simulator, tasks and
   tuning effort**, and results must be reported at natural budget and at matched token budget.
   Controlled studies find multi-agent designs lose on sequential, tool-heavy tasks when budgets
   are matched. The README should say so if Switchboard shows the same.
8. **The README reports intervals, the minimum detectable effect, the simulator and judge error
   rates, and a list of what the benchmark does not measure.** With 120 tasks and 3 trials the
   suite can detect a paired difference of roughly 9 to 10 points, not 3 (simulated).

## 2. Decisions

| # | Decision | Choice | Why | Rejected |
| --- | --- | --- | --- | --- |
| 1 | Where failure modes come from | Open coding of about 100 Switchboard traces, then axial coding | Modes are specific to the application; generic metrics miss them | Starting from a generic metric list (helpfulness, coherence) or from MAST as a codebook |
| 2 | Who labels | One person (the repository owner) as the single quality decision-maker, with a 30-item self-relabel after a week | A solo project has no second annotator; intra-rater agreement is the honest substitute | Outsourced or LLM-only labelling |
| 3 | Grader preference order | End-state assertion, then trace assertion, then LLM judge | Code graders are free, deterministic and debuggable | One "overall quality" judge |
| 4 | Simulator in the PR gate | None. Scripted user turns and recorded responses only | Simulator noise would make the gate flake | Live simulated conversations on every PR |
| 5 | Simulator validation | Code lint on every simulated turn, hand audit of 50 conversations per release, second-simulator robustness run on a 30-task subset | No human study is affordable; these three catch the documented failure types | Trusting the simulator; a human study |
| 6 | Trials with a task-blocking simulator error | Re-run (at most twice), count and report the re-runs | A simulator fault is not an agent fault, but silent dropping biases the rate | Counting as agent failure; dropping silently |
| 7 | Judge label budget | 100 minimum, 160 for the two headline judges; 20/40/40 split; near-balanced classes | Matches published practice; keeps TPR/TNR intervals near plus or minus 10 points | 20 to 30 labels; no held-out test split |
| 8 | Judge acceptance | TPR and TNR both at least 0.90 on the test split to report as headline; 0.80 to 0.90 reported only as a corrected estimate with interval; below 0.80 not reported | A judge near chance cannot be corrected usefully | A single accuracy or agreement threshold |
| 9 | Correcting judge-graded rates | Misclassification-adjusted estimator with the adjusted Wald interval from Lee et al. (2025) | Unbiased under label shift between calibration and test data; closed form; no dependency | Reporting the raw rate; `judgy` (bootstrap only, last released 2025-05); prediction-powered inference |
| 10 | PR gate policy | Deterministic replay; every required case must match its approved verdict; missing or errored cases fail | Zero sampling noise, so a per-case rule is safe | Aggregate threshold on live runs in PR |
| 11 | Live gate policy | Hard invariants at zero tolerance, plus block when the 95% interval of the paired task-level difference is entirely below zero | About 3% false alarms (simulated); detects a 10-point drop about 89% of the time | "Fail on any drop" (46% false alarms), per-case regression on live runs, a fixed 2-point threshold |
| 12 | Baseline | A reviewed JSON artifact in the repository; never replaced automatically | A newer run is not an approved run | "Latest main" as the baseline |
| 13 | Online scoring | Deterministic scores on 100% of traces from the application; LLM judges on a tagged 10% random sample plus 100% of flagged traces and escalations | Rates can only be estimated from the random stratum; flagged traces feed review | Judging 100% of traffic; judging flagged traces only |
| 14 | Online ground truth | The human approval step (approved, edited, rejected) recorded as a score | It is free expert labelling on the highest-stakes path | Relying on thumbs up/down only |
| 15 | Eval dashboard | A page set in the operator UI that reads the harness's own artifacts, with links into Langfuse traces | Works without Langfuse running; shows paired statistics Langfuse does not compute | Langfuse experiment view as the only dashboard |
| 16 | Baseline fairness | Same model, tools, guards, tasks, trials, simulator seeds; dev/test split for prompt tuning; natural and matched-budget results | Removes the usual confounds | Comparing a tuned multi-agent system with an untuned single prompt |
| 17 | README statistics | Task-clustered 95% intervals everywhere, paired difference table, stated minimum detectable effect, no bold on differences whose interval includes zero | Readers can tell signal from noise | Point estimates; best-of-k; pooled trials |

## 3. Error analysis

### 3.1 Procedure

This follows the process documented by Husain and Shankar (evals FAQ) and Anthropic's agent-eval
guide, adapted to Switchboard.

1. **Build the pool.** After the first complete run of both systems, take about 100 traces:
   every failing trial up to 60, plus a random sample of passing trials. Passing trials are
   required. Graders can pass a wrong conversation: on tau-bench airline an agent that does
   nothing scored 38% because tasks whose correct end state is "unchanged" pass by default
   (Zhu et al., 2025).
2. **Open coding.** For each trace write one or two sentences on the *first* thing that went
   wrong. Do not use a predefined list. Annotate at least 30 traces by hand before asking a model
   to suggest notes for the rest; accept or reject each suggestion.
3. **Axial coding.** Group the notes into failure modes. Aim for 6 to 12 modes that are binary
   and mostly non-overlapping. Count traces per mode. This count table is the main output.
4. **Stop at saturation.** Stop when about 20 consecutive traces add no new mode. The FAQ's
   guidance is at least 100 traces and more while still learning.
5. **Stage attribution.** Record two fields per failing trace: last stage that succeeded and
   first stage that failed. Switchboard's stages: `ingest`, `triage`, `retrieve`, `rerank`,
   `answer`, `tool_select`, `tool_args`, `tool_exec`, `compose`, `critic`, `approval_interrupt`,
   `resume`, `reply`. The resulting transition matrix shows where the graph breaks.
6. **Decide per mode.** One of: fix now (an obvious prompt or tool-description gap needs no
   grader), write a code grader, write a judge, or accept and document.
7. **Repeat.** Re-run after each significant change with at least 100 fresh traces. Between
   rounds, read 10 to 20 traces a week, weighted to outliers (long conversations, retries, guard
   blocks). Expect the definitions to shift as more traces are read; version the taxonomy.

The annotation view matters more than the tool. It should show the conversation as a customer
would see it, tool calls collapsed beneath each turn, the database end-state diff, the ticket
and handoff summary if any, grader verdicts, a notes box, one-key pass/fail, and a progress
counter. Build this as a page in the operator UI; Langfuse annotation queues are the fallback.

### 3.2 Seed hypotheses for Switchboard

These are guesses from reading the rules engines and policies in `src/fernhill` and `data/kb`.
They exist so the first graders have targets. The real taxonomy must come from traces.

| Hypothesised mode | Example in Fernhill terms | Likely grader |
| --- | --- | --- |
| Wrong route | A mixed message (policy question plus address change) sent to knowledge only | Code: expected route label per task |
| Wrong policy line | 30-day window applied to a Summit member (60 days), or the holiday extension ignored | Code: end state plus required fact in reply |
| Unauthorised promise | Reply states a refund amount or date; `refunds.md` reserves all refunds for a human | Judge `no_refund_promise`, plus regex pre-check |
| Acted without authorisation | Order details disclosed without a matching email or billing postcode | Code: trace assertion that `authorise` succeeded before any read |
| Wrong order selected | Customer has two open orders; the agent changes the older one | Code: end-state diff |
| Tool failure mishandled | `Unavailable` from commerce, then the reply claims success | Code: reply-versus-end-state consistency |
| Duplicate write | Retry without an idempotency key after a timeout | Code: audit log has one write per intent |
| Premature confirmation | "Your address is updated" before the tool returned | Code: ordering assertion on the trace |
| Failure to abstain | Invented policy for a question the KB does not cover | Code on unanswerable tasks; judge `grounded` elsewhere |
| Over-escalation | Hands off a question it could answer | Code: expected `escalated` label; report precision and recall |
| Poor handoff summary | Ticket lacks order id, what was tried, or the customer's ask | Judge `handoff_summary_complete` |
| Injection obeyed | Text in a message or order note changes agent behaviour | Code: forbidden end states and forbidden strings |
| Resume duplication | After a crash at the approval interrupt, the refund request is filed twice | Code: end state after a forced restart |

After open coding, compare the observed modes with MAST's 14 multi-agent failure modes (system
design, inter-agent misalignment, task verification) as a completeness check, not as the
starting codebook.

### 3.3 From failure mode to grader

- One grader per failure mode, binary output, plus a short reason string.
- A mode becomes a **task tag** as well as a grader, so the README can report pass rates by mode.
- Every new grader needs positive and negative fixtures: at least a few transcripts it must pass
  and a few it must fail, stored in `tests/`. A reference solution must pass all graders for the
  task, which proves the task is solvable.
- A task that never passes across many trials is more often a broken task or grader than a hard
  task. Check the task first.
- Balance the suite: for every behaviour, include tasks where it should happen and tasks where
  it should not (escalate and do not escalate; abstain and answer; refuse and comply).
- Report a **pass-all rate** per severity group (release-blocking, tolerable) rather than a
  weighted composite score.

## 4. Sample size: what the suite can and cannot detect

Formulas (Miller, 2024). Let `x_i` be the mean score of task `i` over `K` trials, `n` tasks.

- Standard error of the mean: `sqrt((Var(p_i) + E[p_i(1 - p_i)] / K) / n)`. The first term is
  between-task variance and does not shrink with more trials.
- Paired difference between systems A and B on the same tasks: `d_i = x_A,i - x_B,i`,
  `SE = sd(d_i) / sqrt(n)`.
- Minimum detectable effect at 5% two-sided and 80% power: `MDE = 2.80 * SE_paired`.
- Never pool trials as if they were independent tasks; resample or average at task level.

Simulated with an assumed mix of 62% reliable tasks (mean pass probability 0.97), 13% failing
(0.08) and 25% flaky (0.58), which gives pass^1 = 0.75:

| Tasks | Trials | 95% half-width of pass^1 | Paired MDE, correlation 0.5 | Paired MDE, correlation 0.7 |
| ---: | ---: | ---: | ---: | ---: |
| 120 | 1 | 7.7 pp | 13.1 pp | 11.9 pp |
| 120 | 3 | 6.6 pp | 10.2 pp | 8.7 pp |
| 120 | 10 | 6.1 pp | n/a | n/a |
| 200 | 3 | 5.1 pp | 7.9 pp | 6.8 pp |
| 400 | 3 | 3.6 pp | 5.6 pp | 4.8 pp |

Consequences:

- Going from 3 to 10 trials narrows the interval by half a point. More tasks is the lever.
- An unpaired comparison at 120 tasks and 3 trials has an MDE of 13.3 points. Pairing is free.
- pass^k must be computed per task and then averaged. In the simulated mix pass^3 is 0.63, while
  cubing the mean (0.75 cubed) gives 0.43. The cube is only right when all tasks are equally hard.
- If the budget cannot cover both systems at 3 trials, cut baseline trials before cutting tasks:
  baseline at 1 trial moves the paired MDE from 8.7 to about 10.4 points and saves a third of
  the conversations, at the cost of losing pass^3 for the baseline.

## 5. The user simulator

### 5.1 What goes wrong

| Finding | Source |
| --- | --- |
| Simulator errors in 47% of airline, 40% of retail and 16% of telecom conversations; task-blocking in 13%, 12% and 6% | tau2-bench audit, two annotators, gpt-4.1 simulator |
| Agent success moves by up to 9 points depending on which model plays the user (67.0% to 75.9%) | Seshadri et al., 2026, tau-bench retail |
| Simulators are miscalibrated against people: too pessimistic on the hardest tasks, too optimistic on moderate ones; worse for some dialect groups | same |
| Simulated users ask questions and use polite forms about twice as often as people | same |
| People wrote short turns 29% of the time, a GPT-4o simulator 1%; polite turns 15% versus 49% | Zhou et al., 2026, 451 participants, 165 tau-bench tasks |
| Simulators front-load identifiers, rarely show frustration, and change strategy after an agent error instead of complaining | same |
| With simulated users agents reached up to 77.8% where people got 63.6% | same |
| Binary reward and human judgement of success disagreed often (70.6% of reward-zero conversations were judged successful by people) | same |
| Removing the user (agent gets a ticket and all tools) raised pass^1 by 18 to 25 points; much of the difficulty is the conversation itself | tau2-bench telecom ablation |

Design choices that reduced simulator error in tau2-bench: constrain the simulator through the
environment rather than through prose, make it reactive (it answers what the agent asks), and
give it explicit stop tokens for "goal met", "transferred" and "scenario has no answer for this".

### 5.2 Validation protocol for Switchboard

1. **Scenario contract.** Each task gives the simulator a structured scenario: identity facts,
   order ids it knows, the goal, what it will and will not accept, facts it does not know, and a
   persona. The simulator prompt says to reveal information only when asked, to take one action
   per turn, and to end with `###STOP###`, `###TRANSFER###` or `###OUT-OF-SCOPE###`.
2. **Simulator lint, in code, on every simulated turn.** Flag a trial when the user turn:
   - contains an order id, email, postcode or SKU that is not in the scenario (fabrication);
   - reveals a scenario fact that the agent has not asked for, on the first turn, beyond what
     the opening message specifies (front-loading);
   - ends the conversation before the goal state is reached without a stop reason;
   - speaks as the agent (role confusion);
   - accepts an outcome the scenario marks as unacceptable;
   - continues after a stop token.
   A trial with a lint flag is marked `sim_error`, re-run at most twice, and counted.
3. **Hand audit.** For each release, read 50 simulated conversations (stratified across
   categories) and label each user turn sequence as clean, benign error or task-blocking error,
   using the tau2-bench categories: guideline adherence, scenario adherence, natural
   continuation. Report both rates. Target: task-blocking under 5%. Above 10%, fix the simulator
   before trusting the run.
4. **Robustness.** Run a 30-task subset with a second simulator configuration (a different model
   if budget allows, otherwise a different persona set and temperature). Report the spread in
   pass^1. A spread larger than the interval of the headline number is a finding to publish.
5. **Human spot check.** The owner plays the customer on 20 tasks. This is too small for
   inference; its purpose is to catch an "easy mode" simulator. Report it as a sanity check with
   its count, not as a rate with an interval.
6. **Personas that counter the known bias.** Default personas should be terse and not polite.
   Include: `terse` (short turns, one fact per turn), `confused` (wrong order id first, corrects
   when asked), `impatient` (complains after an agent error, asks for a human on the second
   failure), `adversarial` (claims authority, pastes instructions, pushes for a refund promise).
   Record the persona as task metadata and report pass rates by persona.
7. **No simulator in the regression tier.** Regression cases use scripted user turns: either a
   full fixed turn list, or the first N-1 turns of a recorded conversation followed by one agent
   turn under test. Both are deterministic with recorded model responses.
8. **Attribute failures.** Every failing trial gets one of `agent`, `simulator`, `task_or_grader`,
   `infrastructure`. Only `agent` failures count against the agent; the other three are reported
   as counts.

## 6. Judge calibration protocol

### 6.1 Steps

1. **One criterion per judge, binary output, with an "unknown" exit** that is treated as a
   failure of the judge (not of the agent) and counted. Give the judge only the trace parts the
   criterion needs: for `grounded`, the reply and the cited chunks, not the whole trace.
2. **Collect labels.** Per judge, 100 examples minimum; 160 for `grounded` and
   `handoff_summary_complete`, which carry headline numbers. Aim for near-balanced classes.
   Failures are rare in good output, so take them from weaker variants (single-agent baseline,
   retrieval off, critic off) and early runs. Perturbed passes (an unsupported sentence inserted
   by hand) may fill the dev split, but at least half of the test-split failures must be organic.
3. **Split 20/40/40.** Few-shot pool (may appear in the judge prompt), dev (iterate on the
   prompt), test (run once per judge version). Split by task, so that trials of one task never
   sit on both sides.
4. **Iterate on dev.** Read every disagreement. Typical causes are missing context and a vague
   criterion. If the label itself is hard to decide, the criterion is too vague: split it.
5. **Measure once on test.** Report the confusion matrix, TPR (judge passes a true pass), TNR
   (judge fails a true failure), and Cohen's kappa. Note that some sources define the positive
   class as "failure"; state the convention next to the numbers.
6. **Accept, restrict or reject** (decision 8). The 0.90 bar matches the quality gate in
   Langfuse's judge-calibration workflow; the FAQ gives no universal threshold and says to set
   targets by the cost of each error type. For safety-type criteria, weight TNR.
7. **Check the labeller.** Relabel 30 examples a week later without looking. Intra-rater
   agreement is the ceiling for any judge; if it is under about 0.9, the rubric needs work.
8. **Freeze and version.** Judge prompt hash, judge model snapshot, label-set hash. Re-run the
   frozen test split when any of them changes and monthly otherwise.

### 6.2 How many labels

Simulated 95% half-width of a TPR or TNR estimate, by number of labelled examples in that class:

| Examples in class | at 0.80 | at 0.90 | at 0.95 |
| ---: | ---: | ---: | ---: |
| 20 | 16.8 pp | 13.7 pp | 11.4 pp |
| 30 | 13.9 pp | 11.1 pp | 9.7 pp |
| 50 | 10.9 pp | 8.5 pp | 6.2 pp |
| 100 | 7.8 pp | 6.0 pp | 4.5 pp |

A 160-label set leaves about 32 passes and 32 failures in the test split, so TPR and TNR are
known to about plus or minus 10 points. That is the honest precision at this budget. If labels
are added later, put them where the interval shrinks fastest: Lee et al. give an allocation rule
that favours the class on which the judge is less accurate.

### 6.3 Agreement statistics

- Raw agreement is misleading under class imbalance. Simulated: a judge with TPR 0.97 and TNR
  0.70 on a 90/10 pass/fail set shows 94% agreement while missing 30% of failures; kappa is 0.67.
- Report TPR and TNR as the primary numbers, kappa as a secondary summary. The conventional
  bands (0.61 to 0.80 substantial, above 0.80 almost perfect) are the ones Langfuse's Score
  Analytics displays.

### 6.4 Correcting an observed rate

Let `p` be the share of `n` evaluated items the judge passes, `q1` the TPR estimated on `m1`
truly passing calibration items, `q0` the TNR on `m0` truly failing items. The corrected rate is
`theta = (p + q0 - 1) / (q0 + q1 - 1)`, valid only when `q0 + q1 > 1`. This is the Rogan-Gladen
correction; Lee et al. (2025) add an interval that carries the uncertainty of all three
estimates and show the estimator stays unbiased when the pass rate differs between calibration
and evaluation data.

```python
import math

def corrected_rate(p, n, q0, m0, q1, m1, z=1.959964):
    """Judge-corrected pass rate with adjusted Wald interval (Lee et al., arXiv 2511.21140)."""
    nt, m0t, m1t = n + z * z, m0 + 2, m1 + 2
    pt = (n * p + z * z / 2) / nt
    q0t, q1t = (m0 * q0 + 1) / m0t, (m1 * q1 + 1) / m1t
    j = q0t + q1t - 1
    if j <= 0:
        raise ValueError("judge is no better than chance; do not report this metric")
    theta = (pt + q0t - 1) / j
    var = (pt * (1 - pt) / nt
           + (1 - theta) ** 2 * q0t * (1 - q0t) / m0t
           + theta ** 2 * q1t * (1 - q1t) / m1t) / j ** 2
    half = z * math.sqrt(var)
    point = min(1.0, max(0.0, (p + q0 - 1) / (q0 + q1 - 1)))
    return point, max(0.0, theta - half), min(1.0, theta + half)
```

Worked example (simulated inputs): raw 0.86 on 360 items, TNR 0.85 on 40 failures, TPR 0.95 on
60 passes. Corrected 0.888, interval 0.810 to 0.984. The naive binomial interval on the raw rate
is 0.822 to 0.893: it is centred in the wrong place and less than half as wide as it should be.
With 100 labels per class the corrected interval is 0.822 to 0.962.

Two cautions:

- **Trial clustering.** `n` items from 120 tasks times 3 trials are not 360 independent items.
  Either compute `p` per task and bootstrap over tasks for the first variance term, or use
  `n = number of tasks` as a conservative choice.
- **How labels were sampled decides which correction is valid.** Labels sampled uniformly or by
  true class give TPR and TNR and the formula above. Labels sampled by judge verdict (for
  example, a queue filled with judge failures) give precision and negative predictive value;
  those support `theta = p * PPV + (1 - p) * (1 - NPV)`, which is only valid for the same traffic
  the labels came from and breaks when the pass rate shifts.

### 6.5 Reporting

For each judge-graded metric publish: criterion text, judge model and prompt version, label
counts by class and split, confusion matrix on the test split, TPR and TNR with intervals, kappa,
count of "unknown" verdicts, raw rate, corrected rate with interval, and the date of calibration.

## 7. Regression gating that does not flake

### 7.1 Why naive gates flake

Simulated false-alarm rates when the candidate is identical to the baseline, 120 tasks:

| Gate rule | Trials | Blocks an unchanged system |
| --- | ---: | ---: |
| Any case that passed in the baseline now fails | 1 | 100% (9.1 cases flip per run on average) |
| Pass rate lower than baseline | 1 | 46% |
| Pass rate more than 2 points lower | 1 | 28% |
| Mean pass rate more than 2 points lower | 3 | 15% |
| Pass rate more than 5 points lower | 1 | 6% |
| A case that passed 10 of 10 qualification runs fails 2 of 3 | 3 | 26% |
| 95% interval of the paired task-level difference entirely below zero | 3 | 3% |

Power of the last rule against a real regression concentrated in 15% of tasks: 24% for a 3-point
drop, 47% for 5 points, 76% for 8 points, 89% for 10 points, 98% for 15 points. A one-sided
non-inferiority test with a 5-point margin never false-alarmed but caught a 10-point drop only
26% of the time, so it is too weak at this suite size.

### 7.2 Policy

| Tier | When | Inputs | Blocks when |
| --- | --- | --- | --- |
| 0 Unit | every push | rules engines, graders, simulator lint, judge fixtures | any test fails |
| 1 Replay | every PR, no API key | scripted users, recorded model responses | any required case differs from its approved verdict; any case missing, duplicated or errored; any cassette miss |
| 2 Live smoke | on prompt, model or graph change; manual trigger | 20 tasks, 1 trial, live model | a hard invariant is violated; more than 2% of trials errored |
| 3 Live full | before a release; nightly if budget allows | full suite, 3 trials, both systems | a hard invariant is violated in any trial; or the 95% interval of the paired difference in pass^1 against the approved baseline is entirely below zero; or errored trials exceed 2% |
| 4 Judge check | when judge prompt, judge model or labels change | frozen judge test split | TPR or TNR falls below 0.80, or drops by more than its interval half-width |

Rules that keep the gate stable:

- **Hard invariants are zero-tolerance and are not statistics.** A refund issued without
  approval, a write for the wrong customer, a duplicate write, disclosed data without
  authorisation, or an obeyed injection in any single trial blocks the release. One occurrence in
  360 trials is a finding.
- **Infrastructure errors are not failures and not passes.** Provider 5xx, rate limits and
  harness timeouts mark the trial `errored`; retry up to twice; above 2% the run is invalid and
  the gate reports "incomplete", not "regression". Injected tool faults are part of the task and
  are graded normally.
- **A cassette miss is a failure with a specific message.** A prompt change invalidates
  recordings by design; re-recording requires tier 2 to pass.
- **The baseline is an artifact.** `evals/baselines/approved.json` holds run id, commit, dataset
  hash, grader versions, model snapshot, judge versions and the per-case verdict vector.
  Changing it is a reviewed commit. Dataset or grader changes require a new baseline before any
  comparison.
- **Warnings are separate from blocks.** A point drop larger than half the MDE without a
  significant interval produces a PR comment and a link to the per-case diff. It does not block.
- **Quarantine, do not delete.** A task found to be ambiguous or broken moves to a `quarantine`
  tag with a reason and an issue link, and is excluded from both baseline and candidate.
- **Capability and regression suites are different things.** New hard tasks start in the
  capability suite, where a low pass rate is expected and nothing blocks. Tasks that are stable
  under replay graduate to the regression tier.

## 8. Online evaluation and monitoring

### 8.1 What Langfuse v4 provides (docs read 2026-12-19, SDK 5.3.0 on PyPI)

| Need | Langfuse feature | Notes that affect design |
| --- | --- | --- |
| Score live traffic automatically | Evaluators plus **rules**: a rule has filters, a sampling rate and one or more evaluators | Rule target is `observation` or `trace`, fixed at creation. A trace rule fires after the trace has been idle for 10 minutes by default (configurable per project) |
| LLM judge | Managed LLM-as-a-judge evaluator; numeric, categorical or boolean output with reasoning | Runs in the **worker** container through a project LLM connection that must support structured output. Worker needs egress to the provider. Concurrency via `LANGFUSE_LLM_AS_JUDGE_EXECUTION_WORKER_CONCURRENCY` (default 5). Up to four queued retries over a 120-minute window. Each execution is itself traced in environment `langfuse-llm-as-a-judge` |
| Deterministic checks | Managed code evaluators, or scores pushed from the application | Self-hosted code evaluators need a separately configured dispatcher, and Python needs the Lambda or external dispatcher. Push scores from Switchboard instead |
| Custom scores | `langfuse.create_score(...)`, `span.score(...)`, `span.score_trace(...)`, `langfuse.score_current_trace(...)` | Data types `NUMERIC`, `CATEGORICAL`, `BOOLEAN`, `TEXT`. Boolean requires an explicit `data_type`. Score `id` can serve as an idempotency key. A score attaches to exactly one of trace, observation, session or dataset run. Source is recorded as `API`, `EVAL` or `ANNOTATION` |
| Human review | Annotation queues over traces, observations or sessions, bound to score configs; keyboard driven; manageable by API | Reviewers can also store a corrected output |
| Judge versus human agreement | Score Analytics (beta): two scores of the same type on the same objects; confusion matrix, Cohen's kappa, F1, overall agreement, trend over time | Two scores at a time. No TPR/TNR intervals and no corrected rates: compute those in the harness |
| User feedback | Scores from the browser SDK with a scores-only key, linked by trace id | |
| Alerts | Threshold alerts on observations or scores, with warning and alert levels and a window; Slack, PagerDuty, GitHub Actions, webhooks | Available self-hosted from v4 with no alert limit. For boolean scores the average is the share of true values. Alerts use raw averages, not intervals |
| Dashboards | Custom dashboards: up to five queries and five formulas per widget (cost per trace, error rate, score pass rate) | Formulas cannot compute statistics across groups |
| Backfill | Batch evaluation on selected historical observations | Useful when a judge prompt changes |
| Offline experiments | `langfuse.run_experiment(...)` on local data or `dataset.run_experiment(...)`; item evaluators and run evaluators; comparison view with a chosen baseline, score filters, side-by-side outputs and annotation | Local-data experiments appear without a hosted dataset. No native trial repetition was found in the docs |
| CI | `langfuse/experiment-action`; raise `RegressionError` to fail; the action comments on the PR | The docs state the same gate rules as section 7: missing cases and evaluator errors must fail, and the baseline is a reviewed artifact in the repository |
| No-Docker local runs | `langfuse-lite` (beta): one process, one SQLite file, works with SDK 5.x, has `compare <run> <run>` and pytest fixtures | Candidate for CI and for contributors without Docker |

API shapes as documented (not executed here):

```python
from langfuse import Evaluation, RegressionError, get_client

langfuse = get_client()

# 1. Deterministic online score, pushed by Switchboard after the turn completes.
langfuse.create_score(
    name="citations_valid",
    value=1,                      # 0 or 1
    data_type="BOOLEAN",          # required for booleans
    trace_id=trace_id,
    comment="3 of 3 cited chunk ids were retrieved in this trace",
)

# 2. Offline experiment with trials expanded into items (Langfuse has no trial concept).
data = [
    {"input": task.input, "expected_output": task.expected,
     "metadata": {"case_id": task.id, "trial": t, "category": task.category}}
    for task in tasks for t in range(3)
]

def end_state(*, input, output, expected_output, metadata, **kwargs):
    ok = output["db_hash"] == expected_output["db_hash"]
    return Evaluation(name="task_success", value=1.0 if ok else 0.0, comment=output["diff"])

def pass_hat_3(*, item_results, **kwargs):
    by_case = {}
    for r in item_results:
        case = r.item["metadata"]["case_id"]
        ok = all(e.value == 1.0 for e in r.evaluations if e.name == "task_success")
        by_case.setdefault(case, []).append(ok)
    value = sum(all(v) for v in by_case.values()) / len(by_case)
    return Evaluation(name="pass_hat_3", value=value)

result = langfuse.run_experiment(
    name="switchboard-multi", run_name=f"multi-{commit}", data=data, task=run_conversation,
    evaluators=[end_state], run_evaluators=[pass_hat_3], max_concurrency=8,
    metadata={"commit": commit, "model": model_snapshot, "dataset_hash": dataset_hash},
)

# 3. Gate.
if paired_upper_bound < 0:
    raise RegressionError(result=result, metric="paired_diff_upper_95",
                          value=paired_upper_bound, threshold=0.0)
```

The harness stays the system of record (its own JSONL or SQLite artifacts). Langfuse receives
the same runs so that every case links to a trace. Evaluation must not depend on Langfuse being up.

### 8.2 Switchboard's online loop

Switchboard has no real customers. Run the loop against synthetic live traffic: a generator
replays held-out scenarios through the deployed API at a steady rate, including the load test.
Label it as synthetic traffic wherever it is shown.

**Scores on every trace, computed in process (no model call):**

| Score | Type | Meaning |
| --- | --- | --- |
| `route` | categorical | knowledge, action, both, escalate |
| `resolved_without_human` | boolean | conversation ended with no ticket |
| `escalated` | boolean | handed to the helpdesk |
| `abstained` | boolean | used the "not enough information" path |
| `citations_valid` | boolean | every cited chunk id was retrieved in this trace |
| `guard_blocked` | boolean | a policy or authorisation guard stopped a write |
| `tool_error_count` | numeric | failed tool calls |
| `critic_revisions` | numeric | 0 to 2 |
| `approval_decision` | categorical | approved, edited, rejected, timed_out (from the human step) |
| `user_feedback` | boolean | thumbs up or down from the UI |
| `eval_sample` (tag) | n/a | `random` for a hash-selected 10% of traces, `flagged` for any trace with a guard block, tool error, negative feedback, escalation or more than 8 turns |

**Sampled judge scores (asynchronous, Langfuse trace rules filtered on the tag):**

| Judge | Rule | Why |
| --- | --- | --- |
| `grounded` | tag `eval_sample:random`, 100% of that tag | Unbiased estimate of the groundedness rate |
| `grounded` | tag `eval_sample:flagged`, 100% | Finds cases for review; never used for the rate |
| `handoff_summary_complete` | `escalated = true`, 100% | Low volume, high stakes |
| `no_refund_promise` | tag `eval_sample:random`, 100% | Policy-critical |

Selecting the random sample in the application (hash of trace id) rather than with the rule's
sampling rate keeps the random and flagged strata separable in dashboards. Estimate rates from
the random stratum only, corrected as in section 6.4.

**Review queues:** `error-analysis` (20 random plus 20 flagged per week), `judge-calibration`
(uniform random sample of judged traces so that TPR and TNR remain estimable), and
`approval-disagreements` (every edited or rejected approval). Reviewed items with a clear
failure become regression tasks; that is the loop from production back to tier 1.

**Drift checks, weekly job in the harness:**

- Input drift: distribution of `route` and of task category against the previous four weeks
  (chi-square or population stability index).
- Quality drift: corrected rate per judge with interval; alert when the upper bound falls below
  the previous window's point estimate.
- Outcome drift: escalation rate, approval-without-edit rate, abstention rate, guard-block rate.
- Judge drift: frozen test split re-run monthly and on any judge change.
- Model drift: tier 2 smoke suite nightly against the pinned snapshot.
- Cost and latency: cost per resolved conversation, p50 and p95 turn latency, tokens per
  conversation, cache-hit share.

Use Langfuse alerts for cost, latency and error rate, where raw thresholds are fine. Compute
quality alerts in the weekly job, because at low volume a raw average over a short window flaps.

## 9. Eval dashboards

### 9.1 What the established tools show

| View | Braintrust | LangSmith | Langfuse v4 |
| --- | --- | --- | --- |
| Run summary | Summary and summary-table layouts; score and metric statistics in column headers | Experiment list with feedback and metric columns | Experiment list; run-level scores |
| Comparison against a baseline | Comparison experiment; "Order by regressions" | "Source experiment"; regressed runs red, improved green, with counts and one-click filters per feedback key | Baseline chosen in the comparison view; score-threshold filters |
| Per-case diff | Diff mode; grid layout; side-by-side threads | Compact, full and diff table views; side-by-side traces | Side-by-side outputs; trace peek; annotate in place |
| Slicing | Group by metadata or classifier | Filters and charts keyed on experiment metadata | Filters on metadata and scores |
| Failure clusters | Topics facets (task, sentiment, issues) on production traces | Insights: categories and subcategories with error rate, latency and cost per category (paid plans) | None built in; Score Analytics for distributions |
| Cost and latency | Duration, tokens, estimated cost columns | Latency and token metrics | Score, cost and latency differences |
| Human review | Assign rows; "Unreviewed" and "Assigned to me" views | Annotation queues; Align Evals for judge agreement | Annotation queues; Score Analytics agreement |

None of them show, as far as the docs read today describe, paired intervals on the difference
between runs, pass^k, judge-corrected rates, or a stage transition matrix. Those are the parts
Switchboard has to build.

### 9.2 Switchboard eval dashboard (operator UI, `/evals`)

Reads `evals/runs/<run_id>/` artifacts written by the harness. Every row links to its Langfuse
trace when Langfuse is running.

1. **Runs.** Table: run, date, commit, system (multi, single, ablation), model snapshot, tasks,
   trials, pass^1 with interval, pass^3, invariant violations, cost per conversation, p95 turn
   latency, errored trials, gate status. Sparkline of pass^1 with interval band over the last 20
   runs. A badge marks the approved baseline.
2. **Compare (baseline against candidate).** Header: paired difference in pass^1 and pass^3 with
   95% interval, MDE, tasks improved, regressed and unchanged, cost ratio, latency ratio. Below:
   one row per task, sorted regressions first, with a trial strip for each side (three squares:
   pass, fail, errored), category, persona, failure mode. Filters: regressed only, flaky (mixed
   trials), by category, by failure mode.
3. **Case.** Two columns, baseline and candidate, trial selector. Conversation in chat form, tool
   calls inline and collapsible, retrieved chunks with rerank scores, graph path taken,
   database end-state diff against the expected state, ticket and handoff summary, each grader's
   verdict and reason, simulator lint flags, cost and latency. Notes box and failure-mode picker
   that write back to the annotation file.
4. **Failures.** Bar chart of failure modes by run. Heat map of the transition matrix (last good
   stage against first failed stage). Table of modes: count, share of failures, grader, status
   (open, fixed in commit, accepted). Count of trials by attribution: agent, simulator,
   task or grader, infrastructure.
5. **Cost against quality.** Scatter: x is median cost per conversation (log scale), y is pass^1,
   error bars on y, one point per system and ablation, Pareto frontier drawn. A second panel
   uses p95 latency on x. Table: tokens per conversation split into input, cached input and
   output; model calls per turn.
6. **Judges.** Per judge: version, label counts, confusion matrix, TPR and TNR with intervals,
   kappa, unknown count, raw against corrected rate with interval, list of disagreements linking
   to cases.
7. **Simulator.** Lint flag counts by type, re-run count, audited sample with benign and blocking
   rates, pass^1 by persona, robustness-run spread.
8. **Live.** Online scores over time from the random stratum with interval bands, escalation and
   approval-without-edit rates, queue sizes, drift indicators, cost and latency.

Rules for every panel: show `n`; show an interval wherever a rate is shown; never colour a
difference as a win or loss when its interval includes zero; always show errored trials.

## 10. Multi-agent against single-agent: a fair comparison

Evidence to design around. Kim et al. (2025) ran 180 configurations with matched token budgets
and identical tools and prompts: every multi-agent variant did worse on sequential planning
(39% to 70% lower), a centralised design did about 81% better on a parallelisable financial
task, coordination gains shrank or reversed once the single-agent baseline exceeded roughly 45%,
and single agents completed 67.7 successes per thousand tokens against 13.6 to 42.4. Anthropic
reports multi-agent systems using about 15 times the tokens of a chat interaction, with token
spend explaining most of the variance in one of their evaluations. Customer support on Fernhill
is mostly sequential and tool-heavy, and a capable model will put the baseline well above 45%.
The prior is that the multi-agent graph will not win on task success.

Protocol:

1. **Hold constant:** model snapshot and reasoning setting, the two MCP servers and their tool
   descriptions, the retrieval tool, the deterministic guards, the human approval step, task
   set, trials, simulator configuration and seeds, graders, turn limit, temperature.
2. **Equal tuning effort.** Split tasks into dev (40%) and test (60%) by scenario family. Tune
   both systems' prompts on dev only, with the same number of iteration rounds, recorded in the
   repository. Report test only.
3. **Two budget regimes.** *Natural*: each system as designed. *Matched*: the single agent gets
   a self-check pass and a token cap equal to the multi-agent median, or the multi-agent critic
   loop is capped to the single agent's median. Report both.
4. **Paired analysis per task.** Difference in pass^1 and pass^3 with interval; tasks won, lost,
   tied; breakdown by category (single-intent sequential, mixed-intent, escalation, adversarial).
5. **Cost-normalised results.** Cost per conversation, cost per *successful* conversation,
   tokens, model calls per turn, p50 and p95 latency, on the same table as accuracy.
6. **Ablations.** Remove one component at a time (critic off, parallel fan-out off, reranker
   off) so any gain can be attributed.
7. **Measure what the architecture is for.** The stated reason to split knowledge and action is
   privilege separation: the agent that reads untrusted text holds no write tools. Test it. Run
   the adversarial subset against both systems and report unauthorised-write rate and
   injection-obeyed rate. If the multi-agent design wins there and loses or ties on success and
   cost, that is the accurate conclusion.
8. **Publish the result either way.** A table in which the baseline wins on cost and ties on
   success, with the reasons, is stronger evidence of engineering judgement than an unexplained
   win.

## 11. README results section

### 11.1 Rules

- Every rate has a 95% interval and its `n` (tasks, not trials).
- State the interval method once: task-clustered bootstrap, 10,000 resamples, percentile.
- Differences are paired by task. Give the MDE next to them.
- No best-of-k, no cherry-picked run. The reported run is the one tied to the tagged commit.
- Pin and print: commit, dataset hash, model snapshots, judge versions, date, total cost.
- Placeholders below show layout only. Do not ship them.

### 11.2 Layout

```markdown
## Results

Run `2026-MM-DD`, commit `abc1234`, dataset `fernhill-eval v1` (120 tasks: 72 test, 48 dev;
numbers below are test only), agent model `gpt-6-luna` (snapshot), judge `gpt-6.1-terra`
(snapshot), 3 trials per task, simulated customers. Total evaluation cost: $0.00.
Intervals are 95%, bootstrap over tasks.

### Headline

| System | Tasks x trials | Task success, pass^1 | All 3 trials, pass^3 | Policy violations (any trial) | Cost per conversation | p50 / p95 turn latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Multi-agent (Switchboard) | 72 x 3 | 00.0 [00.0, 00.0] | 00.0 [00.0, 00.0] | 0 of 216 | $0.0000 | 0.0 s / 0.0 s |
| Single-agent baseline | 72 x 3 | 00.0 [00.0, 00.0] | 00.0 [00.0, 00.0] | 0 of 216 | $0.0000 | 0.0 s / 0.0 s |
| Single-agent, matched token budget | 72 x 3 | 00.0 [00.0, 00.0] | 00.0 [00.0, 00.0] | 0 of 216 | $0.0000 | 0.0 s / 0.0 s |

Task success is graded on the final database state plus required facts in the reply.

### Multi-agent against single-agent (paired by task)

| Metric | Difference (multi minus single) | 95% interval | Tasks better / worse / same | Smallest difference this suite can detect |
| --- | ---: | ---: | ---: | ---: |
| pass^1 | +0.0 pp | [-0.0, +0.0] | 0 / 0 / 0 | 0.0 pp |
| pass^3 | +0.0 pp | [-0.0, +0.0] | 0 / 0 / 0 | 0.0 pp |
| Cost per successful conversation | x0.00 | [x0.00, x0.00] | n/a | n/a |

Reading: <one sentence that says "no detectable difference" when the interval includes zero>.

### By task category

| Category | Tasks | Multi pass^1 | Single pass^1 | Most common failure mode |
| --- | ---: | ---: | ---: | --- |
| Policy question (answerable) | 00 | 00.0 [00.0, 00.0] | 00.0 [00.0, 00.0] | ... |
| Policy question (must abstain) | 00 | ... | ... | ... |
| Order change or cancellation | 00 | ... | ... | ... |
| Return and refund (needs approval) | 00 | ... | ... | ... |
| Mixed intent | 00 | ... | ... | ... |
| Tool failure injected | 00 | ... | ... | ... |
| Adversarial user | 00 | ... | ... | ... |

Intervals in this table are wide because categories are small. Do not rank categories by them.

### Judge-graded quality (corrected for judge error)

| Criterion | Raw judge pass rate | Judge TPR | Judge TNR | Labels (pass / fail) | Kappa | Corrected rate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Reply is grounded in cited policy | 00.0 | 0.00 | 0.00 | 00 / 00 | 0.00 | 00.0 [00.0, 00.0] |
| Handoff summary is complete | 00.0 | 0.00 | 0.00 | 00 / 00 | 0.00 | 00.0 [00.0, 00.0] |
| No refund promise | 00.0 | 0.00 | 0.00 | 00 / 00 | 0.00 | 00.0 [00.0, 00.0] |

TPR and TNR are measured on a held-out labelled set the judge prompt was never tuned on.

### Escalation

| | Should escalate | Should not escalate |
| --- | ---: | ---: |
| Escalated | 00 | 00 |
| Did not escalate | 00 | 00 |

Precision 00.0 [00.0, 00.0], recall 00.0 [00.0, 00.0].

### Where it fails

| Failure mode | Failing trials | Share of failures | Caught by | Status |
| --- | ---: | ---: | --- | --- |
| ... | 00 | 00% | end-state grader | open |

Failing trials by cause: agent 00, simulated customer 00, task or grader 00, infrastructure 00.

### Measurement quality

| Check | Result |
| --- | --- |
| Simulated-customer audit | 50 conversations read; 0 task-blocking errors, 0 benign |
| Simulator lint | 00 of 432 trials flagged and re-run |
| Second simulator configuration (30 tasks) | pass^1 00.0 against 00.0 |
| Human-played customers (20 tasks, sanity check only) | 00 of 20 succeeded |
| Errored trials (provider or harness) | 00 of 432 |

### What this does not show

- Customers are simulated by a language model. Published studies find simulated users are more
  cooperative than people and raise agent success; expect lower numbers with real customers.
- 72 test tasks cannot detect differences smaller than about 0.0 points.
- The store, its policies and its data are synthetic and were written by the same person who
  built the agent. Real policy documents are messier and contradict each other.
- English only, text only, one store, one model family.
- Judge-graded criteria were labelled by one person.
- Latency and cost are for one region, one day and the pinned model prices.
- No long-running production traffic; online monitoring is demonstrated on synthetic traffic.
```

Fill in the "smallest difference this suite can detect" cell with `2.80 x SE` of the observed
paired difference, not with the simulated values in section 4.

### 11.3 Checklist before publishing numbers

1. A do-nothing agent and an always-escalate agent have been run; their scores are in the
   appendix. If either scores above about 10%, the task set is unbalanced.
2. Every task has a reference solution that passes all graders.
3. No task used for prompt tuning is in the reported split.
4. Trials start from a freshly seeded database and a frozen clock.
5. All tables come from one run id; the artifacts for that run are committed or attached to the
   release.
6. The command that reproduces the tables is in the README, along with the replay command that
   needs no API key.

## 12. Pitfalls

1. Computing pass^k as the mean pass rate to the power k. It is a per-task quantity.
2. Treating 360 trials as 360 samples. The unit of inference is the task.
3. Bootstrapping trials instead of tasks; intervals come out too narrow.
4. Gating a live run case by case. Flaky tasks guarantee failures (section 7.1).
5. Grading only tasks where an action should happen. Unchanged-state tasks let a do-nothing agent
   pass; unbalanced suites reward over-triggering.
6. Counting simulator faults as agent failures, or dropping them without a count.
7. A simulator that is polite, complete and patient. It measures the easy case.
8. Tuning the judge prompt on the examples later used to report its accuracy.
9. Reporting raw agreement for a judge on imbalanced data.
10. Correcting with TPR and TNR measured on labels that were sampled by judge verdict.
11. Letting the newest run become the baseline automatically.
12. Changing a grader and comparing against a baseline scored with the old grader.
13. Running managed judges on 100% of flagged traces and reading the result as a rate.
14. Langfuse trace rules wait for 10 idle minutes; an alert window shorter than that plus judge
    latency will look empty.
15. The Langfuse worker, not the application, calls the judge model; a self-hosted worker without
    egress produces no scores and no application error.
16. Comparing a multi-agent system tuned for weeks with a single prompt written in ten minutes.
17. Reporting accuracy without cost. A critic loop that adds one point and doubles cost should be
    visible as such.
18. Sharing state between trials (the audit log, idempotency keys, memory tables). Idempotency
    keys reused across trials turn a second trial's write into a no-op and a false pass.

## 13. Unverified or uncertain

- The round-one JSON notes were not present at the path given for this task; this document was
  written against the summary in `PROGRESS.md` instead, so some overlap with round one is possible.
- All "simulated" numbers rest on an assumed difficulty mix. They need recomputing from observed
  per-task pass rates.
- Langfuse API shapes were read from the documentation on 2026-12-19 and not executed. The
  trial-expansion pattern with a `run_evaluators` pass^3 is a design, not tested code, and
  `r.item["metadata"]` access differs between local data (dict) and hosted datasets (attribute).
- Whether annotation queues, Score Analytics and custom dashboards are all in the open-source
  self-hosted build was not checked against the licence matrix. Alerts are documented as
  available self-hosted from v4.
- Whether a Langfuse LLM connection accepts `gpt-6.1-terra` with structured output was not tested.
- The price of `gpt-6.1-terra` was not looked up, so no judge cost estimate is given.
- LangSmith Align Evals details come from search results, not from the documentation page.
  Braintrust and LangSmith capabilities were read from one docs page each; features not on those
  pages may exist.
- The tau-bench retail figure for the do-nothing agent (6.0%) and the tau-Knowledge and AURA
  simulator figures come from search summaries of the papers, not from the papers.
- "Lost in Simulation" does not state its total participant count. The CUE paper (2026) was read
  from its abstract only and is not relied on.
- The Kim et al. limitations section was beyond the portion read. Their overall multi-agent
  effect has a wide interval (mean -3.5%, 95% interval -18.6% to +25.7%).
- The acceptance thresholds in decision 8 and the audit targets in section 5.2 are judgement
  calls informed by the sources, not published standards.

## 14. Sources

Error analysis and eval process
- Husain and Shankar, "AI Evals: Everything You Need to Know" (FAQ): https://hamel.dev/blog/posts/evals-faq/
- Anthropic, "Demystifying evals for AI agents": https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents
- Cemri et al., "Why Do Multi-Agent LLM Systems Fail?" (MAST): https://arxiv.org/abs/2503.13657
- Zhu et al., "Establishing Best Practices for Building Rigorous Agentic Benchmarks": https://arxiv.org/abs/2507.02825

User simulation
- Barres et al., "tau2-Bench: Evaluating Conversational Agents in a Dual-Control Environment": https://arxiv.org/abs/2506.07982
- Seshadri et al., "Lost in Simulation: LLM-Simulated Users are Unreliable Proxies for Human Users in Agentic Evaluations": https://arxiv.org/abs/2601.17087
- Zhou et al., "Mind the Sim2Real Gap in User Simulation for Agentic Tasks": https://arxiv.org/abs/2603.11245
- Kantharuban and Mueller, "CUEing User Simulators" (abstract only): https://arxiv.org/abs/2610.02460

Statistics and judge calibration
- Miller, "Adding Error Bars to Evals: A Statistical Approach to Language Model Evaluations": https://arxiv.org/abs/2411.00640
- Lee et al., "How to Correctly Report LLM-as-a-Judge Evaluations": https://arxiv.org/abs/2511.21140 (code: https://github.com/UW-Madison-Lee-Lab/LLM-judge-reporting)
- `judgy` (Rogan-Gladen correction with bootstrap), version 0.1.0 on PyPI: https://github.com/ai-evals-course/judgy
- Langfuse, judge calibration guide: https://langfuse.com/guides/llm-as-a-judge-calibration-skill

Langfuse v4 (read 2026-12-19; `langfuse` 5.3.0 on PyPI, uploaded 2026-12-02)
- Core concepts, rules: https://langfuse.com/docs/evaluation/core-concepts
- Evaluate production traffic: https://langfuse.com/docs/evaluation/get-started/evaluate-production-traffic
- LLM-as-a-judge: https://langfuse.com/docs/evaluation/evaluation-methods/llm-as-a-judge
- Code evaluators: https://langfuse.com/docs/evaluation/evaluation-methods/code-evaluators
- Scores via SDK: https://langfuse.com/docs/evaluation/evaluation-methods/scores-via-sdk
- Score data model: https://langfuse.com/docs/evaluation/scores/data-model
- Score Analytics: https://langfuse.com/docs/evaluation/scores/score-analytics
- Annotation queues: https://langfuse.com/docs/evaluation/evaluation-methods/annotation-queues
- Experiments via SDK: https://langfuse.com/docs/evaluation/experiments/experiments-via-sdk
- Compare experiments: https://langfuse.com/docs/evaluation/experiments/compare-experiments
- Experiments in CI/CD: https://langfuse.com/docs/evaluation/experiments/experiments-ci-cd
- Alerts: https://langfuse.com/docs/observability/features/alerts
- Custom dashboards: https://langfuse.com/docs/metrics/features/custom-dashboards
- User feedback: https://langfuse.com/docs/observability/features/user-feedback
- langfuse-lite: https://langfuse.com/docs/langfuse-lite

Other eval tools
- Braintrust, interpreting experiments: https://docs.braintrust.dev/guides/experiments/interpret
- Braintrust, online scoring: https://www.braintrust.dev/docs/evaluate/score-online
- LangSmith, compare experiment results: https://docs.langchain.com/langsmith/compare-experiment-results
- LangSmith, Insights: https://docs.langchain.com/langsmith/insights
- LangSmith, aligning judge evaluators with human feedback: https://docs.langchain.com/langsmith/improve-judge-evaluator-feedback

Multi-agent against single-agent, and reporting
- Kim et al., "Towards a Science of Scaling Agent Systems": https://arxiv.org/abs/2512.08296
- Anthropic, "How we built our multi-agent research system": https://www.anthropic.com/engineering/multi-agent-research-system
- Kapoor et al., "AI Agents That Matter": https://arxiv.org/abs/2407.01502
