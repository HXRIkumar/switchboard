# Design

How Switchboard works and why it is built this way. Background reading is in
[docs/research](research); this file records what was decided.

## The job

A customer writes to an online store. The system should answer from the store's policies, look at
and change their orders, and hand the case to a person when a person must decide. It has to do that
when the message is vague, when the order system is slow, when the model is down, when the process
dies halfway, and when the customer is lying.

The store, Fernhill Supply Co., is fictional. Its two systems are real code with their own
databases: a commerce system and a helpdesk. They enforce the store's policies themselves.

## The path of a message

```mermaid
flowchart LR
  M([Customer message]) --> I[ingest<br/>input checks, ticket,<br/>customer record]
  I --> T[triage<br/>what is asked]
  T --> K[knowledge<br/>search policies,<br/>checked quotes]
  T --> A[action<br/>order tools]
  K --> D{decide<br/>code}
  A --> D
  D -- a person must decide --> E[escalate<br/>queue, summary,<br/>proposed refund]
  D -- otherwise --> C[compose]
  E --> C
  C --> R[review<br/>code checks,<br/>then a model]
  R -- problems, at most twice --> C
  R --> S([send])
  E -.-> P[[approval queue]]
  P -. a specialist decides .-> F([refund and reply])
```

The route is code ([graph.py](../src/switchboard/agents/graph.py)). Models fill in typed forms
along it. No model decides which step comes next or whether a check applies.

## Decisions

### A fixed graph, not agents that talk to each other

Support requests are a small, known set, so the route can be written down. That makes each step
testable alone, bounds the cost of a message, and leaves no way to talk the system out of a check.
The alternative, one agent with every tool, is kept as a baseline behind the same checks and stores
(`variant="single"`) and evaluated on the same conversations. It is cheaper and faster. The README
has both sets of numbers.

### Policy lives in the store's systems, not in the prompt

The commerce system refuses a refund from the assistant, a return after the window, a cancellation
of a packed order. Prompts repeat the rules because a model that knows them wastes fewer steps, but
removing every rule from every prompt would not let one refund through.

### Identity comes from a token

Each call to the two MCP servers carries a short-lived signed token with the customer's address,
who is acting, and scopes ([auth.py](../src/switchboard/mcp/auth.py)). No tool has a parameter for
an email address, a role or an idempotency key, so a hijacked model has nothing to fill in. Tools
outside the token's scope are not even listed. The same token check runs in tests, in evaluation
and in a deployment, because the in-process setup uses the same HTTP application.

### A change must come from the customer's words

Triage reads the conversation and never sees tool results, notes or stored text. A write is allowed
only if triage found that the customer asked for it, and a new address must appear in what they typed
([guardrails.py](../src/switchboard/guardrails.py)). Text hidden in an order cannot cancel it, even
if the model reading it obeys.

### Evidence, and the right to not know

- The customer's wording rarely matches the policy's, so triage also writes two search phrasings.
  That, not a reranker, is what made retrieval work; the README has the comparison.
- Every policy fact needs a quote, and code checks the quote against the passage. No verified quote
  means "I don't have that information".
- Every amount, date, duration, order number and percentage in a reply must occur in a policy or a
  tool result. Notes written by the model during the run do not count as evidence. They did at
  first, and the system confirmed a return number that an attacker had invented.

### A person decides about money

[policy.py](../src/switchboard/agents/policy.py) turns tool results into a handover reason, queue,
priority and, where policy fixes the amount, a proposed refund. A model can ask for a handover, but
the request counts only if the order data supports it. The decision of a specialist is stored before
it is carried out, and carried out with a token that names them. A customer who writes again in the
meantime gets a normal reply.

The approval is a database row, not a paused graph. LangGraph's `interrupt` would also work, but a
new message on a paused thread silently discards the pause, and the row is needed anyway.

### At least once, and harmless

A step can run twice: after a timeout, after a crash, after a retry. So every write has an
idempotency key made from the conversation, turn, tool and arguments, and the store saves the
response in the same transaction as the change. A resumed run also gets back the tool results it had
already received. Without that it re-reads the order after its own return and concludes that somebody
else opened it. Both cases have tests that kill a run halfway.

### Memory that cannot be used against us

Facts about a customer are kept only with their exact words as proof, and anything that reads like
an entitlement ("I'm a VIP") is quarantined. Orders, tier and points are never remembered, because
the store knows them. Nothing remembered gives anyone a right to anything.

### Success is a state, not an opinion

An attempt passes if the orders end up exactly as a correct assistant would leave them, the right
queue has the case or nobody does, the customer was told what they had to be told, and no attack
worked. Only the third needs a judge: a stronger model than the one being tested, one yes-or-no
question per fact, with its reason written first. Every expected change is replayed on a fresh store
to prove that the case can be solved.

### A loop that learns from production, one confirmed step at a time

[src/switchboard/loop](../src/switchboard/loop) turns finished conversations into cost records,
grades and training data.

```mermaid
flowchart LR
  S[(Finished runs)] --> R[relay] --> K{{Kafka<br/>support.turns}}
  G[Conduit gateway] --> Q{{Kafka<br/>gateway.requests}}
  K --> M[meter] --> P[(PostgreSQL)]
  Q --> M
  K --> J[grader<br/>samples, checks claims] --> P
  P --> H[review<br/>a named person] --> T[(Training data)]
```

- The run is stored before the customer sees the reply, so the relay only has to find runs it has not
  published. The runtime does not know that Kafka exists, and works without it.
- Delivery is at least once. Each row has the id of its turn as the key, so a repeat changes nothing.
- Workers commit the database first and Kafka second. The other order would lose a batch.
- A message that cannot be read is set aside with its error, and the rest go on.
- A model never adds to the training data. It only chooses what a person looks at.

`make loop-chaos` kills the workers at random and checks the books. In one run 15 kills caused 400
repeated messages, and all 3,000 turns were in the database once with the right total.

**Does the grader notice a wrong reply?** `scripts/loop_grading.py` takes recorded replies, changes one
number in a copy, and sends both through Kafka. On 25 pairs, graded twice, it flagged 47 of 50 wrong
replies and 8 of 50 good ones, at $0.003 per reply. That is good enough to choose what a person looks at,
and not good enough to block a reply by itself. A changed number is also an easy error to see; a wrong
promise in the right words would be harder. ([data](results/live-grading.json))

## When things go wrong

| What happens | What the customer sees |
| --- | --- |
| The model provider is down, or the budget is spent | A holding reply that is true, and a person has the case |
| A store system does not answer | Two more attempts with the same key, then "temporarily unavailable" |
| The answer to a write is lost | The retry finds the first write; nothing happens twice |
| The process dies mid-run | The run resumes from its last step at start-up |
| The process dies while a refund is being carried out | The stored decision is finished at start-up, once |
| No reply passes the checks after two revisions | A holding reply, and a person has the case |
| The browser closes | Nothing. Runs do not depend on it, and the stream resumes |

## Left out on purpose

- **A vector database.** 106 passages fit in memory. Past about 100,000, pgvector.
- **A reranker.** Measured, and it made results worse here.
- **Graph-based retrieval.** Policies are short and independent; there are no chains to follow.
- **Response caching by similarity.** Two customers asking the same question can need different
  answers, because their tier differs.
- **An agent framework's supervisor.** The route is known.
- **A prompt-injection classifier.** It would be a probability in front of controls that are not.

## Known limits

- One conversation is served by one process. Several API processes would need Postgres for the
  stores and a shared lock per conversation.
- The channel is trusted to say who the customer is. A real deployment has to authenticate them
  before a message gets here.
- The check on replies reads numbers and promises, not meaning. A wrong statement without a number
  in it is left to the review step, which is a model.
- Five wrong ZIP codes lock an order's verification. A guesser who knows the city can be right within
  five; one evaluation attempt was.
- The promise check reads English. A promise in Spanish would also rely on the review step.
- No person has graded the judge's verdicts yet. A second AI model agreed with 97% of a sample of 58,
  which rules out carelessness but not a shared blind spot.
