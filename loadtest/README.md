# Load test

```
SWITCHBOARD_LLM_MODE=stub SWITCHBOARD_STUB_LATENCY_MS=700 SWITCHBOARD_RATE_PER_MINUTE=100000 uv run python -m switchboard.api
make loadtest
```

Forty simulated customers send messages and read the event stream to the end. The stub answers
after a random delay around 700 ms, close to what one gpt-6-luna call takes, so the numbers show
what the platform adds on top of the model. They say nothing about the provider's own limits.

## Result

Measured 2026-12-19 on an Apple M4 laptop, 45 seconds each, API and load generator on the same machine.

| Customers at once | Conversations per second | First event, p95 | Reply, median | Reply, p95 | Failures |
| --- | --- | --- | --- | --- | --- |
| 40 | 4.4 | 31 ms | 3.7 s | 5.2 s | 0 of 198 |
| 120 | 12.8 | 29 ms | 3.7 s | 5.1 s | 0 of 571 |

Nearly all of the reply time is the simulated model. It did not rise with three times the load, so
the platform was not the limit yet at 120.
