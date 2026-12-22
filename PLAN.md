# Switchboard v2: plan

v1 answers "does this work on the store I built?". v2 answers three harder questions:

1. Does the design hold up on a public benchmark that I did not write?
2. How much of the work can a small open model do, and what does that save?
3. Can the whole thing be run, metered and improved like a service?

## Rules

- Every number is measured here, with its sample size and a 95% interval. Losses are reported.
- **Test tasks stay unseen.** τ²-bench publishes a split: 178 training tasks and 100 test tasks
  (retail 74/40, airline 30/20, telecom 74/40). Prompts, checks and training data come from the
  training tasks only. 40 of those are set aside as a development set, so 138 can supply training
  data. The test tasks are run once the system is frozen.
- One change per pull request, with CI.
- A component stays only if it does a job. The reasons are in [ADR.md](ADR.md).

## Targets

Set on 2026-12-22, before any test task was run. They are aims, not forecasts. A missed target is
reported with the real number and the reason.

| | Target |
| --- | --- |
| Switchboard against the single agent, 100 τ²-bench test tasks | At least 5 points better on pass^1 (stretch: 10), with the 95% interval above zero, and better on pass^4. Pass^8 if the budget allows |
| Fine-tuned 4B model | Better than the untuned one with the interval above zero, at least 98% valid tool calls (stretch: 99.5%), compared at 25%, 50% and 100% of the data, and published with a model card |
| Small model first | Handles at least half of the turns, task success within 2 points of the large model, model cost at least 30% lower |
| Gateway | Adds under 5 ms at p50 and under 15 ms at p95 with 64 users, no failed requests, compared with the Python version |
| Feedback loop | No turn lost or counted twice when a worker is killed, metered cost within 1% of the gateway's own |
| Kubernetes | Load test at 1, 8, 32 and 64 users, autoscaling shown, no failed requests when a pod is killed |

### Where they stand

| | Result | |
| --- | --- | --- |
| Switchboard against the single agent | +13.2 points on pass^1 (+7.8 to +19.0), +18.0 on pass^4 (+8.0 to +28.0) | Met |
| Fine-tuned 4B model | 11.5 points worse than the untuned one (5.8 to 17.5), with 99.9% valid tool calls. Not published | Missed |
| A 2B model instead, on chats between people | 14.3% before and 83.3% after, +69.0 points (+67.0 to +70.9). 79.3%, 80.3% and 84.0% with 25%, 50% and 100% of the data on development chats. Published | Met, with another model and test than planned |
| Small model first | The untuned 4B writes 97.5% of the turns. Task success +5.5 points against the large model (-0.3 to +11.3) on 95 tasks. Model cost 16% lower with a busy GPU included, not 30% | Partly met |
| Gateway | Adds 1.7 ms at p50 and 6.0 ms at p95 with 64 users, 0 of 640 failed | Met |
| Feedback loop | 3,000 of 3,000 turns recorded once after 15 kills, cost equal to the gateway's over 41,247 requests | Met |
| Kubernetes | 13,027 requests at 1 to 64 users without a failure, 1 to 8 servers by itself, 0 of 8,142 failed when pods were deleted | Met, with stand-in model servers. The real models were tested on one GPU: 0 of 5,247 requests failed at 1 to 64 users |

Pass^8 was not run. Eight attempts per task would have used the budget that the small model needed.

## Milestones

| | Milestone | Done when |
| --- | --- | --- |
| M1 | τ²-bench adapter, single-agent baseline | Baseline pass^1 to pass^8 on the 100 test tasks |
| M2 | Switchboard's guarded agent on τ²-bench | Same tasks and simulated customer, paired comparison, failures sorted by cause |
| M3 | Fine-tuned 4B model | Tuned against untuned, with 25%, 50% and 100% of the data; weights and model card published |
| M4 | Conduit, the gateway, in Go | Routing, fallback, budgets, streaming and traces; overhead measured |
| M5 | Small model first, large model as fallback | Share handled by the small model against task success and cost |
| M6 | Kafka feedback loop | Each turn is an event; costs metered, live samples graded, reviewed cases exported |
| M7 | Kubernetes on k3d, load test | Throughput and latency at 1, 8, 32 and 64 users |

M1 to M4 come first. M5 needs M3 and M4. M6 and M7 follow.

## What a run costs

Measured on 2026-12-22: 30 conversations, 5 training tasks per domain, at low and at medium
reasoning effort, with `gpt-6-luna` as both the agent and the simulated customer.

| | Measured |
| --- | --- |
| Model cost per conversation | about $0.002 (list prices, computed from token usage) |
| Input tokens served from the provider's cache | 80% to 93%, by domain |
| Time per conversation | 29 to 49 s, by domain |

This was a cost check. The sample is too small to say anything about quality.

| Budget | Hard limit |
| --- | --- |
| OpenAI API | $9 |
| Colab | 55 compute units |

## GPU jobs

Hours are estimates until a small sample of each job has been timed.

| Job | GPU | Hours | Units | If there is no A100 |
| --- | --- | --- | --- | --- |
| Try every job on a tiny sample | T4 | 1 | 1.5 | |
| Teacher conversations, Qwen3.8-27B | A100 40 GB | 3 | 16 | 4-bit teacher on an L4, 14 units |
| Train the 4B model three times | A100 40 GB | 2.5 | 13.5 | L4, 20 units |
| Run the tuned and untuned model on the test tasks | L4 | 6 | 10 | |
| Load test | L4 | 1.5 | 2.5 | |

Runs save checkpoints and can be resumed, because a session can end at any time.

## Risks

| Risk | What I do about it |
| --- | --- |
| The extra steps do not beat a single agent on tasks I did not write | Report it. The failure analysis is useful either way |
| The simulated customer makes mistakes that count against the agent | Label those failures separately, and repeat a sample with a stronger simulator |
| Scores are not comparable with the public leaderboard | It uses other simulator models. Compare only runs made here under equal conditions |
| No A100, or a session that ends early | L4 fallback, checkpoints |
| Training data teaches the teacher's mistakes | Keep only conversations the benchmark scored as solved |
