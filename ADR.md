# Decisions for v2

Short records of what was chosen, why, and what would change my mind. The decisions behind v1 are in
[docs/DESIGN.md](docs/DESIGN.md).

## 1. τ²-bench as the public benchmark

**Chosen** because it tests what Switchboard claims to do: hold a conversation, follow a written
policy, call tools that change data, and do it reliably. It grades the final state of the database,
and repeated trials give pass^k.

**Cost.** Its customers are simulated by a model, and simulated customers make mistakes.

## 2. An open-weight teacher for the small model

**Chosen:** Qwen3.8-27B, under Apache 2.0. The student's weights will be published, so the training
data should come from a model whose licence allows that. Outputs of the OpenAI models used elsewhere
in this repository are not used for training.

**Cost.** It needs GPU time, where an API teacher would need none.

## 3. Train only on solved conversations from training tasks

**Chosen:** a teacher conversation is used only if the benchmark scored it as solved, and only if it
comes from the 138 training tasks outside the development set.

**Cost.** Hard tasks that the teacher never solves are missing from the data.

## 4. The gateway in Go

**Chosen:** the request path of Conduit moves from Python to Go. A gateway mostly holds many slow
streams open and copies bytes, which suits goroutines and a small static binary.

**What would change my mind.** The measured overhead. If the Python version adds no more latency at
64 concurrent streams, the rewrite was not worth it, and the README will say so.

## 5. Check hand-overs, not only changes

**Chosen:** a transfer to a person has to pass a review that lists every step the policy gives and finds
none left. An agent that still insists has to write to the customer about the next step.

**Why.** The first design checked only changes, and did not beat a plain agent (56.2% against 58.8% on
the development tasks). 40 of 41 failed telecom conversations ended in a transfer.

**Cost.** More model calls per conversation. After 15 refused transfers the agent gets its way, so that
a customer cannot be kept from a person for ever.

**What would change my mind.** Real customers. The benchmark rewards solving a problem, and somebody who
asks for a person may simply deserve one.

## 6. A 9B teacher instead of 27B

**Decided by what was available.** Decision 2 planned Qwen3.8-27B on an A100. Colab had none free in at
least 12 requests over one night. On the L4 it did have, the 4-bit build of that model is 21 GB of 22.

**Chosen:** Qwen3.5-9B, also under Apache 2.0, keeping only conversations the benchmark scored as solved.
It solved 159 of 221, on 103 of the 138 training tasks. It played the customer as well, and a customer who
thinks like the agent is easier to serve, so 72% says nothing about how good it would be with others.

**Cost.** A weaker teacher solves fewer tasks, so there is less data and the hard tasks are missing from it.

## 7. One change to the small model's chat template

**Chosen:** the empty thinking block stays in every turn, in training and when serving the tuned model.

**Why.** The original template drops it from earlier turns. A whole conversation is one training example,
so most turns would be learned in a form that never occurs in use.

**Cost.** The tuned model has to be served with the changed template, which is saved with it. The untuned
model is compared with its original one.

## 8. The relay reads the database, and the agent does not know about Kafka

**Chosen:** a finished run is stored before the customer sees the reply. A separate process publishes
runs that have not been published yet, and marks them after Kafka has confirmed.

**Why.** Publishing from the agent would leave a gap between "stored" and "sent" in which a crash loses
the turn. This way a crash can only cause a repeat, and readers drop repeats by the turn's id.

**Cost.** Up to half a second of delay, and one more process.

## 9. How the small model is judged

Written before the model was trained.

**Tuned against untuned:** each model works alone (`prompt_only`), with the same instructions, tools,
sampling settings and customer, on the 100 test tasks with 4 attempts each. The checks are left out,
because a reviewer would hide what the model itself can do.

**Small model first:** the tuned model acts, the large model reviews its changes and hand-overs and takes
over a step that was held back (`switchboard --large-review`). This is compared with the published run in
which the large model does everything.

**A valid tool call** names a tool that exists and has arguments that match its schema. It is counted over
all tool calls of a run, by the same rules as the gateway's check.

**Which model is published** is decided on the development tasks, not on the test tasks.

## 10. A second round of training data

Written before either tuned model had been scored.

**Chosen:** with an A100 rented by the hour, the 27B teacher of decision 2 is possible after all. It holds
conversations on the same 138 training tasks, under the same instructions and with the same rule for what
is kept (solved, at most 4 per task). They are added to those of the 9B teacher, and the model is trained again.

**How the two are compared.** One model trained on the 9B data and one on both, each on all of its data, on
the 40 development tasks with 4 attempts. The one with the higher pass^1 is published, and the first one if
they are equal. The runs on 25% and 50% use the data of the winner. The test tasks see only the winner.

**Cost.** The comparison uses GPU hours that would otherwise go into more attempts on the test tasks. With
160 conversations a side, only a large difference will be clear, so the choice may come down to noise.

## 11. Learn from its own attempts, not from a teacher

Written after the untrained model was scored on the test tasks, and before any reinforcement learning.

**What changed.** The untrained 4B with this repository's instructions solved 86.5% of the test tasks (82 to 91).
The 9B teacher had solved 72% of its practice tasks, so it had little to teach: on the development tasks the model
trained on its conversations was no different (80% and 77% after 140 attempts each). Decision 10, more data
from a larger teacher, was dropped. The untrained model solved 98 of the 100 test tasks at least once in four attempts, but
only 71 every time. What it lacks is reliability.

**Chosen:** reinforcement learning on whole conversations (GRPO). The model attempts each practice task several times.
The benchmark checks what was really changed in the shop's or airline's records. An attempt counts by how much better it
went than the model's other attempts at the same task, and the words of better attempts become more likely. An unsolved
attempt still earns up to 0.4 for the expected changes it did make, so that hard tasks give a signal too.

- **The customer** is Qwen3.6-35B-A3B, under Apache 2.0. The 27B was tried and was a third as fast. In the test it is
  `gpt-6-luna`, as in every other run, so the model is never tested with the customer it practised with.
- **Invented tasks.** 57 retail tasks can be learned by heart. `invent.py` makes up new ones from the shop's own records,
  with an answer that follows from the policy and is tried out once in the real environment. Customers who occur in a
  test or development task are left out.
- **A repaired shop.** τ²-bench's shop has a bug: when several items of an order are swapped in one call, all of them get
  the price of the last one, so a right answer in another order counts as wrong. Practice uses a repaired shop
  (`mend_shop`). The development and test runs do not, because every agent has been measured with the bug. It can
  touch 2 of the 100 test tasks.
- **Which version is published** is decided on the 40 development tasks: the highest pass^1 over all attempts, and the later
  round if two are equal. That version is run once on the test tasks, with 4 attempts each. The model trained on the teacher's
  conversations is run there as well, to show what each kind of training did.

**Cost.** It needs far more GPU time than learning from a teacher, because every round starts with hundreds of new
conversations. The signal is noisy, because a whole conversation shares one result, however small the mistake was.


## 12. A smaller student, chats between people, and a teacher with the answers

Written when the development results were known, but no trained model's result on a final test. The compressed 2B was already
working through its 300 chats, and nobody had looked at its answers.

**What changed.** One round of decision 11 (304 conversations, 16 steps) did not help on tasks the model had not learned
from: the measure stayed around zero. The 4B also has little left to gain on this benchmark. So the question is now how much
a small model can learn when there is something to learn, and what it learns from.

**Chosen:**

- **Chats between people.** ABCD has 10,042 support chats, in which one person plays the customer. Qwen3.5-2B learns from
  4,000 of its 8,034 training chats, in one pass, to do what the human agent did next in the shop's system. An answer counts
  if the action and all its details are the same. The order of the details does not count, and neither do FAQ look-ups, whose
  numbers are not in the rulebook. Both rules were set on the development chats.
- **A teacher with the answers.** For an invented task the right result is known. Qwen3.6-35B-A3B gets it, has to reach it
  as the policy says, and code holds back what strays from it. After the first round the teacher also has to show how it chose:
  in half of its choices it had named the right item with less than two others next to it, and nobody learns to choose from that.
  The 4B learns from both rounds, but not from the messages that name a choice in this way. It only reads them.
- **Two exams.** The first one was used to decide how to go on, so it is not a final test any more. The final one was
  made with another seed, from customers that no training conversation has, and shares no task with the first. It is in
  [bench/exam](bench/exam), from before any model saw it.

**The final tests**, each run once:

| | Who takes it | Attempts |
| --- | --- | --- |
| 1,004 ABCD test chats | 2B untrained and trained, 4B untrained. GPT-6 Luna on the first 600, with 12 examples and more thinking, its best setting on the development chats, and on the first 300 without examples. The compressed 2B, on a MacBook, on the first 300 | 1 |
| Final exam, 100 tasks | GPT-6 Luna, 2B untrained and trained | 1 |
| | 4B untrained and trained | 2 |
| τ²-bench, 100 test tasks | 2B trained | 4 |
| | 2B untrained, 4B trained | 2 |

The attempts and GPT-6 Luna's smaller share of the chats follow from the budget, not from a result. There is one version of the
trained 4B. If it does worse than the untrained one on the development tasks, it is not published, and the number is still reported.

The full system was started twice. The first start served the untrained 4B with the chat template of the trained one, against
decision 7. I noticed after 14 conversations, 13 of them solved, set them aside and started again.

**How it ended.** The budget ran out after 173 of the 200 conversations of the full system and 195 of the 200 of the untrained 2B.
Five airline tasks were never tried by the full system, so it is compared on the other 95. The trained 4B did worse than the
untrained one on the development tasks (71.2% against 78.1%), so the untrained one went into the system.

**Added while the tests ran.** How sure the 2B is of an answer, taken as the probability it gave to the whole answer. The cut-off is
the lowest one at which 95% of the answers above it were right on the development chats. It is then used unchanged on the 1,004
test chats, to say how much the model could do alone and how often it would be right. The first pass had not recorded any
probabilities, so the same model answers these chats a second time. The headline score stays the one from the first pass.

**Changed while the tests ran.** The trained 2B gets 2 attempts on τ²-bench, not 4. The money goes to the full system with a small
model in it, on the same 100 test tasks with 2 attempts each: the 4B acts, the checks and GPT-6 Luna's review decide about risky
steps, and GPT-6 Luna takes over a step that was held back. That was a target of the plan and had no run. It uses the trained 4B, or
the untrained one if that is better on the development tasks. When I decided this, the trained 2B had solved 61 of its first 86
attempts and the untrained one 63 of 82, and neither the trained 4B nor the full system had started.
