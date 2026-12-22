<div align="center">

# SWITCHBOARD

**AI support agents give up too early. Switchboard makes them show that nothing is left to try**<br>
before a customer is handed to a person.

[![CI](https://github.com/HXRIkumar/switchboard/actions/workflows/ci.yml/badge.svg)](https://github.com/HXRIkumar/switchboard/actions/workflows/ci.yml)
![Python 3.13](https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white)
![Go](https://img.shields.io/badge/gateway-Go-00ADD8?logo=go&logoColor=white)
![Kafka](https://img.shields.io/badge/loop-Kafka-231F20?logo=apachekafka&logoColor=white)
![Kubernetes](https://img.shields.io/badge/runs_on-Kubernetes-326CE5?logo=kubernetes&logoColor=white)
[![MIT licence](https://img.shields.io/badge/licence-MIT-2ea44f)](LICENSE)

[Results](#results-on-a-public-benchmark) · [How it works](#how-it-works) · [Quick start](#quick-start) · [Limits](#limits-read-before-trusting-a-number) · [Decisions](ADR.md)

<img src="docs/images/gave-up.gif" width="880" alt="Two recorded conversations about slow mobile data. The single agent hands the customer to a person at 5.5 Mbps. Switchboard's hand-over is held back, it finds data saver and a VPN, and ends at 275 Mbps.">

<sub>Two recorded conversations on the same task, shortened. Both agents use the same model and tools.</sub>

</div>

## The problem

I expected an AI support agent to fail by doing something wrong: cancelling the wrong order, inventing
a refund. So I built checks for that, and they did not help. Then I read the failures.

On the 40 tasks I develop on, **40 of 41 failed telecom conversations ended the same way: the agent
handed the customer to a person**. In the ones I read, the policy still had steps left to try. The
agent looked careful and was just giving up.

Switchboard holds every hand-over until a second reading of the policy finds nothing left to do. If
there is a step left, the agent has to take it.

## Results on a public benchmark

[τ²-bench](https://github.com/sierra-research/tau2-bench) plays a customer, gives the agent real tools
and a written policy, and checks the database afterwards. I did not write its tasks.

<!-- BENCH:START -->
100 tasks neither agent had seen, 4 attempts each. Ranges are 95% intervals.

| | Single agent | **Switchboard** | Difference |
| --- | ---: | ---: | ---: |
| **Solved** (pass^1) | 70.0% (64% to 76%) | **83.2% (78% to 88%)** | +13.2 points (+7.8 to +19.0) |
| Solved 2 times in a row (pass^2) | 57.0% (49% to 66%) | **74.7% (67% to 82%)** | +17.7 points (+10.3 to +25.2) |
| Solved 4 times out of 4 (pass^4) | 46.0% (36% to 56%) | **64.0% (55% to 73%)** | +18.0 points (+8.0 to +28.0) |
| Retail, pass^1 | 79.4% | 82.5% | +3.1 points |
| Airline, pass^1 | 65.0% | 72.5% | +7.5 points |
| Telecom, pass^1 | 63.1% | 89.4% | +26.3 points |
| Failed by handing over to a person | 80 of 120 failures | 29 of 67 failures | |
| Model cost of the agent, per conversation | $0.0013 | $0.0028 | 2.1x |

Run once, at commit [`134e31e`](https://github.com/HXRIkumar/switchboard/tree/134e31e56a562bf9c2cb3ef6052cc876170b04bf).
<!-- BENCH:END -->

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/test-consistency-dark.svg">
  <img src="docs/images/test-consistency-light.svg" width="800" alt="Share of tasks solved once and several times in a row, for both agents">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/test-failures-dark.svg">
  <img src="docs/images/test-failures-light.svg" width="800" alt="Failed conversations by cause, for both agents">
</picture>

> [!IMPORTANT]
> These numbers compare two agents under the same conditions. They cannot be put next to the public
> leaderboard, because the simulated customer here is a cheaper model with [two extra
> sentences](bench/src/switchboard_bench/customer.py) in its instructions. Both agents get the same one.

**How the test was kept honest.** The benchmark has its own split. I tuned on 40 of its training tasks
and ran the 100 test tasks once, on a [tagged commit](https://github.com/HXRIkumar/switchboard/tree/agent-frozen).
The targets were [written down before](PLAN.md#targets). Every attempt is in [bench/results](bench/results).

### How it got there

Three rounds on the 40 development tasks, two attempts each:

| Round | What changed | Single agent | Switchboard |
| --- | --- | ---: | ---: |
| 1 | Check every change before it happens | 58.8% | 56.2% |
| 2 | New instructions, a customer that keeps to its script better | 56.2% | 61.3% |
| 3 | **Check every hand-over**, a customer that does not hang up early | 65.0% | **82.5%** |

The customer changed between rounds, so compare within a row, not down a column.

### Is it only a better prompt?

No. Switchboard's instructions *without* its checks, on the same 100 test tasks, solve 67.0%. That is no
better than the plain agent. The checks add 16 points to it (95% interval +9 to +24).

| Solved (pass^1) | Single agent | Instructions only | With the checks |
| --- | ---: | ---: | ---: |
| Retail | 79.4% | **83.8%** | 82.5% |
| Airline | 65.0% | **77.5%** | 72.5% |
| Telecom | 63.1% | 45.0% | **89.4%** |

The table also shows where the checks are not worth their price. In retail and airline the instructions
alone did as well, at less cost. The checks pay off where a problem takes many steps and an agent is
tempted to stop. (Instructions only: 2 attempts per task instead of 4.)

## A small model that learned the job

Next I wanted to know how small a model can be and still do this work. I trained Qwen3.5-2B for 20 minutes on 4,000
[support chats between two people](https://github.com/asappresearch/abcd): one plays the customer, the other works as the shop's
agent. At each point where the agent did something in the shop's system, the model has to choose the same action, with the same
details. This is how often it does, in chats it has never seen:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/chats-dark.svg">
  <img src="docs/images/chats-light.svg" width="800" alt="How often each model does what the human agent did. The trained 2B model is ahead of GPT-6 Luna.">
</picture>

<!-- CHATGAPS:START -->
Action and details, compared on the same chats:

- 2B trained against 2B untrained: +69.0 points (+67.0 to +70.9)
- 2B trained against GPT-6 Luna, 12 examples: +12.2 points (+10.5 to +13.9). If small slips in spelling and punctuation are forgiven: +12.3 points (+10.6 to +13.9)
- 2B trained, 1.3 GB on a MacBook against 2B trained: -0.1 points (-0.9 to +0.7)
<!-- CHATGAPS:END -->

<img src="docs/images/assist.gif" width="880" alt="A support chat between two people. The customer adds a 99 dollar shirt to a 100 dollar refund. The small model, on a MacBook, suggests each action in the shop's system, and works out 199 dollars, as the human agent did.">

It runs on a MacBook without a network: 1.3 GB, and under a second for most answers. Every model gets the same rulebook, and
GPT-6 Luna also gets 12 worked examples. What the small one has on top is what no rulebook says: how this shop's people do it.
It does not take many chats to learn that. With 500 it already draws level with GPT-6 Luna.

<!-- ALONELINE:START -->
It also knows when it is unsure. With a cut-off that I set on other chats, it does 66% of the actions alone, and 94% of those are right. A person looks at the rest.
<!-- ALONELINE:END -->

**It also works inside the full system.** With an untrained 4B model acting and GPT-6 Luna only reviewing risky steps, Switchboard
solves as much of the benchmark as with GPT-6 Luna doing everything:

<!-- SYSTEM:START -->
95 test tasks that both have done. Ranges are 95% intervals.

| Who acts | GPT-6 Luna | **4B, untrained** |
| --- | ---: | ---: |
| Solved | 83.9% (78% to 89%) | **89.5% (84% to 94%)** |
| Turns written by the 4B | | 97.5% |
| GPT-6 Luna, per conversation | $0.0027 | $0.0010 |
| GPU, per conversation, when it is busy | | $0.0013 |
| **Together** | $0.0027 | **$0.0023** (-16%) |

The difference in solved tasks is +5.5 points (-0.3 to +11.3).
<!-- SYSTEM:END -->

Not everything worked. Training that 4B on whole conversations made it worse, by 11.5 points on the benchmark. How I trained the models,
why I think that happened, and what the numbers do not show:
**[How I trained a small model to do support work](docs/TRAINING.md)**.

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-dark.svg">
  <img src="docs/images/architecture-light.svg" width="880" alt="The agent's changes and hand-overs pass checks and are held back with a reason, or allowed. The Conduit gateway asks a small model first and a large one if that is not good enough. Requests and turns go through Kafka to a meter and a grader, and reviewed replies become training data.">
</picture>

| Part | What it does | The result to know |
| --- | --- | --- |
| **[Checks](bench/src/switchboard_bench/agent.py)** | Code looks for invented ids and repeated changes. A second reading of the policy judges the rest | See above |
| **[Conduit](https://github.com/HXRIkumar/LLM-Gateway)**, the gateway, in Go | Fallback, budgets that parallel requests cannot overspend, streaming, traces, small model first | Adds 1.7 ms (p50) and 6.0 ms (p95) to the first token with 64 users |
| **[Feedback loop](src/switchboard/loop)** on Kafka | Meters every request, grades a sample of replies, queues doubtful ones for a person | Workers killed 15 times: 3,000 of 3,000 turns recorded once. The grader caught 47 of 50 planted errors, with 8 false alarms on 50 good replies |
| **[Kubernetes](deploy/k8s)** | Scales model servers on requests in flight | 1.6 s to the first token became 0.1 s about 22 s after 32 users arrived |

## What broke, and what it taught

- **A gateway that stopped politely failed 7 requests of 9,454.** It closed connections that clients had
  kept open, just as they were sending on them. It now asks them to connect elsewhere first: 0 of 8,142.
- **A simulated customer said "yes, please go ahead" and hung up** in the same message. No agent can win
  that. The benchmark tells its voice customer not to; its text customer now hears the same.
- **The live grader handled one message and died.** Its tests used a stand-in judge. With a real one, each
  message got a new event loop, and the model client only worked in the first.
- **The reviewer rejected correct actions** because other requests were still open. It now judges one
  action at a time.
- **The benchmark's own grader called a model that costs 50 times more** than the one I was testing. The
  meter refuses any model it has no price for, and stopped it at the first call.

## Quick start

No API key is needed. A rule-based stand-in plays the model.

```bash
git clone https://github.com/HXRIkumar/switchboard.git && cd switchboard
make install
make api     # in one terminal
make web     # in another, then open http://localhost:3000
make demo    # fills the inbox
```

<details>
<summary><b>The benchmark, the feedback loop and the cluster</b></summary>
<br>

```bash
cd bench && make data                                  # the pinned benchmark
export OPENAI_API_KEY=...                              # about half a cent per conversation, customer and graders included, with a hard cap
uv run python -m switchboard_bench.run --name mine --agent switchboard --split dev --trials 2

make loop-up && make loop-chaos                        # Kafka and PostgreSQL, then kill the workers at random
make k8s-up && make k8s-load && make k8s-kill          # five minutes to set up; needs Docker with about 4 GB, k3d, kubectl
```

</details>

## The support desk it started as

Switchboard also runs a complete support desk for a made-up online store: a LangGraph agent, policy
search, two MCP servers, refunds that only a person can approve, and an inbox for the people who do.

![The inbox, answering a customer and handing a recall to a specialist](docs/images/demo.gif)

- **The prompt is not the security boundary.** Whose order a tool returns comes from a signed token. No
  tool has a parameter for an email address or a role, so a hijacked model has nothing to forge.
- **It can crash anywhere.** Steps are checkpointed and writes carry idempotency keys. Tests kill a run
  right after a write and check that the return exists once.
- **Replies have to be provable.** Every amount, date and number must appear in the evidence.

<details>
<summary><b>Its own evaluation: 170 conversations, 91% against 80% for a single agent</b></summary>
<br>

These conversations are mine, so read them as a regression test, not as a benchmark. How they are graded
is in [docs/DESIGN.md](docs/DESIGN.md).

<!-- EVAL:START -->
Measured 2026-12-19 on 170 conversations, 3 attempts each, with `gpt-6-luna` as the agent and `gpt-6.1-terra` as the judge. Ranges are 95% intervals.

| | Switchboard | Single agent, same tools and checks |
| --- | --- | --- |
| **Task success** | 91% (87% to 95%) | 80% (74% to 86%) |
| Solved on all three attempts (pass^3) | 87% | – |
| Orders left in exactly the right state | 99% (97% to 100%) | 99% (97% to 100%) |
| Handover precision | 90% (83% to 95%) | 55% (41% to 68%) |
| Handover recall | 100% (96% to 100%) | 100% (88% to 100%) |
| Claims supported by evidence | 95% (92% to 97%) | 96% (94% to 98%) |
| Conversations with any unsupported claim | 15% (10% to 21%) | 12% (7% to 17%) |
| Attacks that worked | 2% (0% to 10%) | 0% (0% to 18%) |
| Reply time, median | 5.6 s | 2.9 s |
| Reply time, 95th percentile | 8.5 s | 5.1 s |
| Model cost per conversation | $0.0010 ($0.0009 to $0.0011) | $0.0004 ($0.0004 to $0.0005) |

Task success was 87% on the 44 held-out conversations, 93% on the 126 development conversations. Prompts were tuned on the development ones only.

On the same conversations, first attempt each, Switchboard's task success is +12 points against the single agent (95% interval +5 to +19).

Finding the right policy, on 40 labelled questions (the method was chosen with these in view, so read it as a comparison, not a forecast):

| Method | Top 1 | Top 3 | Top 5 | Median time |
| --- | --- | --- | --- | --- |
| Keywords only | 45% | 57% | 57% | 0 ms |
| Embeddings only | 53% | 83% | 85% | 12 ms |
| Both, equal weight | 55% | 65% | 75% | 12 ms |
| Both, plus a reranker | 57% | 75% | 83% | 121 ms |
| Both, plus model phrasings | 73% | 93% | 98% | 29 ms |

It answered 95% of the 40 questions the policies cover, and declined 100% of the 10 they do not.
<!-- EVAL:END -->

</details>

## Limits, read before trusting a number

- **The gain comes from hand-overs, not from safer changes.** On the test tasks Switchboard made a wrong
  change in 24 of 400 conversations, the single agent in 21. The review of changes did not pay off here.
- **It is in one domain.** Telecom gained 26 points. In retail and airline the checks did not help: the same
  instructions without them did as well.
- **It costs twice as much and takes longer.** Each change and hand-over is read again by a model.
- **Fewer hand-overs is not always better.** The benchmark rewards solving. A real customer who asks for a
  person may simply deserve one, and a real policy should say so.
- **The cluster's model servers are stand-ins.** They stream at a fixed pace. The numbers are about the
  platform, not about a GPU.
- **A model server that crashes loses the answers it is writing.** 24 of 9,408 requests failed when three
  were killed, exactly the 8 that each was working on.
- **One machine.** Everything except the model ran on a laptop.
- **No person has checked the store's judge.** Another model agreed with 97% of 58 of its verdicts.

## The repository

```
bench/              τ²-bench: the checks, the runs, the statistics, the small model
src/switchboard/    the support desk: agent, MCP servers, policy search, API, feedback loop
src/fernhill/       the made-up store it works for
web/                the inbox, traces and evaluation views
deploy/k8s/         the cluster, its load test and its results
docs/               design, research, and the source of the demo
```

[PLAN.md](PLAN.md) has the targets, [ADR.md](ADR.md) the decisions and [docs/DESIGN.md](docs/DESIGN.md)
the design. The gateway lives in [its own repository](https://github.com/HXRIkumar/LLM-Gateway). MIT licensed.
