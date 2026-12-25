# Targets, and what came out

I set these on 2026-12-22, before any test task was run, in
[this commit](https://github.com/HXRIkumar/switchboard/blob/7c26b83/PLAN.md). They were aims, not forecasts. Where I
missed one, the real number and the reason are here.

| | Target |
| --- | --- |
| Switchboard against the single agent, 100 τ²-bench test tasks | At least 5 points better on pass^1 (stretch: 10), with the 95% interval above zero, and better on pass^4. Pass^8 if the budget allows |
| Fine-tuned 4B model | Better than the untuned one with the interval above zero, at least 98% valid tool calls (stretch: 99.5%), compared at 25%, 50% and 100% of the data, and published with a model card |
| Small model first | Handles at least half of the turns, task success within 2 points of the large model, model cost at least 30% lower |
| Gateway | Adds under 5 ms at p50 and under 15 ms at p95 with 64 users, no failed requests, compared with the Python version |
| Feedback loop | No turn lost or counted twice when a worker is killed, metered cost within 1% of the gateway's own |
| Kubernetes | Load test at 1, 8, 32 and 64 users, autoscaling shown, no failed requests when a pod is killed |

## Where they stand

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
