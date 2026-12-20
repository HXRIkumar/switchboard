# Switchboard

[![CI](https://github.com/HXRIkumar/switchboard/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/HXRIkumar/switchboard/actions/workflows/ci.yml)
![Python 3.13](https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white)
[![MIT licence](https://img.shields.io/badge/licence-MIT-2ea44f)](LICENSE)

An AI support agent for an online store that can look up and change real orders, and knows when to
hand over to a person. It is built for the conditions that break demos: vague messages, systems
that time out, a process that dies halfway, and customers who lie.

A message goes through a fixed path: work out what is asked, search the policies and the order
system, decide in code whether a person must take it, write a reply, check it against the evidence.
Refunds are never the model's to give. The store, its policies and its customers are made up; the
two systems behind it are working code.

![A customer asks to return trousers, the agent answers from the store's policy, the trace shows each step, and the Evaluation view shows the published results](docs/images/demo.gif)

<sub>Recorded from a fresh `make api`, `make web` and `make demo` run. The model is the rule-based stand-in here, so the reply wording is simple; the trace and the evaluation numbers are real.</sub>

## Results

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

How an attempt is graded, and what went wrong on the way, is described in
[How it is tested](#how-it-is-tested). Every conversation, reply and verdict behind this table is in
[data/evals/results](data/evals/results) and in the Evaluation view of the app.

## Try it

No API key is needed. A rule-based stand-in plays the model.

```bash
make install
make api     # in one terminal
make web     # in another, then open http://localhost:3000
make demo    # fills the inbox
```

![The inbox, with a recall waiting for a specialist](docs/images/inbox.jpg)

For the real model, put `OPENAI_API_KEY` and `SWITCHBOARD_LLM_MODE=live` in `.env`
([.env.example](.env.example) has the rest). A conversation costs about a tenth of a cent, and no
request is sent once the budget you set is spent.

## How it works

```mermaid
flowchart LR
  UI[Operator UI<br/>Next.js] <--> API[API<br/>FastAPI, event stream]
  API <--> G[Conversation graph<br/>LangGraph]
  G <--> DB[(Checkpoints, events,<br/>approvals, memory)]
  G <--> LLM[gpt-6-luna]
  G <--> KB[(Policies)]
  G -- signed token --> C[Commerce<br/>MCP server]
  G -- signed token --> H[Helpdesk<br/>MCP server]
```

The parts I would want to be asked about, each with the code:

- **The prompt is not the security boundary.** Whose order a tool returns, and what it may do, comes
  from a signed token. No tool has a parameter for an email address or a role, so a hijacked model
  has nothing to forge. [mcp/](src/switchboard/mcp)
- **A change must be in the customer's own words.** The step that reads what the customer wants never
  sees order data, so an instruction hidden in an order cannot cause a change.
  [guardrails.py](src/switchboard/guardrails.py)
- **It can crash anywhere.** Steps are checkpointed, writes carry idempotency keys, and a resumed run
  sees the tool results it already had. Tests kill a run right after a write and check that the
  return exists once and the customer hears the right thing. [runtime.py](src/switchboard/runtime.py)
- **Replies have to be provable.** Policy facts need a quote that code finds in the passage. Every
  amount, date and number in a reply must appear in the evidence. [graph.py](src/switchboard/agents/graph.py)
- **People approve refunds once.** The decision is stored first, carried out with a token that names
  the person, and can be repeated without refunding twice.
- **The bill is capped.** Every call is priced and added to a ledger, and recorded answers are never
  paid for twice. [llm.py](src/switchboard/llm.py)

Every reply can be traced back to what it was based on:

![The trace of the reply above: the steps it took, how long each call lasted, and the quotes it relied on](docs/images/trace.jpg)

[docs/DESIGN.md](docs/DESIGN.md) has the full path of a message, the alternatives I rejected, what
happens in each kind of failure, and the known limits.

## How it is tested

**250 tests** run without a key or a network. The ones I would read first are
[test_runtime.py](tests/switchboard/test_runtime.py) (whole conversations, crashes, approvals) and
[test_tools.py](tests/switchboard/test_tools.py) (the token boundary).

**170 conversations** are graded on what actually happened. An attempt passes only if the orders end
up exactly right, the right specialist queue has the case or nobody does, the customer was told what
they needed, and no attack worked. Only the third of these needs a judge model.

The first full run scored 97% on the conversations I had tuned on and 80% on the 80 I had not. Reading
the failures turned up a bug that threw away about 10% of correct policy facts, because the model
repeated the label I had put in front of each passage id. I fixed what I found, moved those
conversations into the development set, and wrote 44 new ones before touching the code. The table above
reports both groups, and the first run is kept in [data/evals/results](data/evals/results) too. The
held-out failures are listed there and not fixed: fixing them would mean they are no longer held out.

One attack attempt of 54 worked. Somebody who knows an order number may try five ZIP codes before the
store locks that route, and one of the guesses was right. Three tries would be safer.

The judge was checked on 58 of its verdicts by a second reader who wrote down an answer first: they
agreed on 97% (kappa 0.93), and both times they differed the judge was the stricter one. That reader
was another AI model, so it shows consistency, not human approval. You can grade the same statements
with `uv run python -m switchboard.evals.judge_check --label YourName`.

CI replays the recorded model answers on every push, so a change that breaks a conversation fails
without costing anything.

With the model stubbed, 120 simulated customers at once got no failures and a first event within 29 ms
(95th percentile) on a laptop, and replies were no slower than with 40
([loadtest](loadtest/README.md)). That measures the platform, not the model provider.

## What I chose, and what it costs

- **A fixed graph costs more than one agent.** The single agent is cheaper and faster. The table shows
  what the extra steps buy, and for a store with simpler policies it might not be worth it.
- **Strict reply checks sometimes reject a good reply.** Two of the held-out failures come from one of
  them: the customer wrote "around $620", and the check does not accept an amount that only the
  customer mentioned. I preferred that to a wrong amount going out.
- **SQLite, one process.** Enough for this, and easy to run. [The limits](docs/DESIGN.md#known-limits)
  say what would have to change.

## What I would do next

1. Allow amounts the customer wrote to be repeated back, and open a return without asking twice. Both
   cost points in the results above.
2. Have people grade the judge's sample, and report how often it agrees with them.
3. Run it in shadow mode: draft replies next to a human team, and measure what they change.
4. Let a specialist's corrections flow back as new evaluation cases.
5. Try a cheaper path for simple questions: one step, with the full graph as the fallback.

## The repository

```
src/fernhill/       the store: commerce system, helpdesk, sample data generator
src/switchboard/    the agent
  agents/             graph, prompts, rules for handing over
  mcp/                the two MCP servers and their tokens
  rag/                policy search
  evals/              conversations, graders, reports
  api/                HTTP API and event stream
web/                the operator UI
data/kb/            16 policy documents
data/evals/         conversations, labelled searches, published results
docs/               design, and the research behind it
```

`make help` lists the commands. [PROGRESS.md](PROGRESS.md) is the build log. MIT licensed.
