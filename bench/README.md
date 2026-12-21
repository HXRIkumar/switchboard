# Switchboard on τ²-bench

Runs two agents on the same tasks of [τ²-bench](https://github.com/sierra-research/tau2-bench), with
the same model, tools and simulated customer:

- `llm_agent`: the benchmark's own single agent.
- `switchboard`: the same model, but a call that could change something is held until code and a
  second reading of the policy have checked it ([agent.py](src/switchboard_bench/agent.py)). A
  transfer to a person has to show that the policy leaves nothing else to try.
- `prompt_only`: Switchboard's instructions without its checks, to tell the two apart.

The simulated customer differs from the benchmark's in one way. It gets two sentences that τ²-bench
gives its voice customer and not its text customer: do not end the conversation before an action is
done ([customer.py](src/switchboard_bench/customer.py)). So these numbers compare the agents here with
each other, not with the public leaderboard.

```bash
make data   # fetches the pinned benchmark into .work/
export OPENAI_API_KEY=...
uv run python -m switchboard_bench.run --name dev-single --agent llm_agent --split dev --trials 2
uv run python -m switchboard_bench.run --name dev-guarded --agent switchboard --split dev --trials 2
uv run python -m switchboard_bench.report dev-single dev-guarded
```

| Split | Tasks | Used for |
| --- | --- | --- |
| `dev` | 40 | Tuning prompts and checks |
| `train` | 138 | Fine-tuning data |
| `test` | 100 | The published result, once the system is frozen |

Every model call is priced, including the benchmark's graders, and nothing is sent once the cap is
reached (`--cap`, 9 dollars by default).
