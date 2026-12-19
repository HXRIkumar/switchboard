# Load test

```
SWITCHBOARD_LLM_MODE=stub SWITCHBOARD_STUB_LATENCY_MS=700 SWITCHBOARD_RATE_PER_MINUTE=100000 uv run python -m switchboard.api
make loadtest
```

Forty simulated customers send messages and read the event stream to the end. The stub answers
after a random delay around 700 ms, close to what one gpt-6-luna call takes, so the numbers show
what the platform adds on top of the model. They say nothing about the provider's own limits.
