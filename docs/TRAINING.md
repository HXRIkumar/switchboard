# How I trained a small model to do support work

I wanted to know how small a model can be and still do the job of a support agent. So I took Qwen3.5-2B, which is small
enough to run on a laptop, and taught it two things: to work in a shop's system the way its human agents do, and to handle
whole conversations with tools. This page shows what came out, how I did it, and what did not work first.

## Results

### 1. Chats between people

[ABCD](https://github.com/asappresearch/abcd) is a set of 10,042 support chats. One person plays a customer of a clothes shop.
Another one, trained on the shop's rulebook, helps them and works in the shop's system at the same time. At each point where
that person did something in the system, the model reads the chat so far and has to choose the same action, with the same
details. Every model gets the same rulebook and the same question.

<!-- CHATS:START -->
1,004 chats nobody trained on, 3,608 actions. Ranges are 95% intervals.

| | Right action | Right action and details |
| --- | ---: | ---: |
| 2B untrained | 34.6% (33% to 36%) | 14.3% (13% to 15%) |
| 4B untrained | 62.3% (60% to 64%) | 44.4% (43% to 46%) |
| GPT-6 Luna, on 300 of the chats | 79.1% (76% to 82%) | 64.3% (61% to 68%) |
| GPT-6 Luna, 12 examples, on 600 of the chats | 80.0% (77% to 83%) | 72.0% (69% to 75%) |
| **2B trained** | **87.6% (86% to 89%)** | **83.3% (81% to 85%)** |
| 2B trained, 1.3 GB on a MacBook, on 300 of the chats | 89.6% (87% to 92%) | 84.5% (81% to 88%) |

Action and details, compared on the same chats:

- 2B trained against 2B untrained: +69.0 points (+67.0 to +70.9)
- 2B trained against GPT-6 Luna, 12 examples: +12.2 points (+10.5 to +13.9). If small slips in spelling and punctuation are forgiven: +12.3 points (+10.6 to +13.9)
- 2B trained, 1.3 GB on a MacBook against 2B trained: -0.1 points (-0.9 to +0.7)
<!-- CHATS:END -->

"12 examples" means that GPT-6 Luna is also shown 12 past chats with the right answers, and may think longer. Anyone would try
that before training a model, and it was its best setting on the 200 chats I develop on.

**It is not the answer format.** 12% of the untrained 2B's answers could not be read at all. Among the ones that could, it was
right 16% of the time.

**It is not memory.** 58 of the test chats share more than a fifth of their text with a training chat, because agents have stock
sentences. Without those 58, the trained 2B is at 83.4% and GPT-6 Luna at 72.4%.

**It runs on a laptop.** Compressed to 1.3 GB, and on a MacBook with an M4, it gave the same quality. Half of its answers took
less than 0.85 seconds, and 95% less than 1.8.

### 2. How much could it do alone?

A model that is wrong 17% of the time cannot work alone. But it knows when it is unsure. The probability that it gives to its own
answer tells right from wrong quite well:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/chats-alone-dark.svg">
  <img src="images/chats-alone-light.svg" width="800" alt="How often the 2B is right by the share of actions that it does alone, the surest first. It stays above 95% up to 60% of the actions and falls to 83% for all of them.">
</picture>

<!-- ALONE:START -->
| In the test chats | |
| --- | ---: |
| Actions it is sure about, and does alone | 65.7% (64% to 68%) |
| **Right, when it is sure** | **93.9% (93% to 95%)** |
| Right, when it is not sure and a person should look first | 62.7% (59% to 66%) |
<!-- ALONE:END -->

I set the cut-off on the 200 chats I develop on, so that 95% of the answers above it were right. In the test chats it was a little
less. Asking GPT-6 Luna when the small model is unsure would not help: on the chats I develop on, it was right in only 48% of those
cases. They are the hard ones, and a person should decide. (The model answered the test chats a second time for this, because the
first pass had not kept the probabilities.)

### 3. A hard exam

τ²-bench has only 57 shop tasks and 24 airline tasks to practise on, and a good model already solves most of them. So I wrote
a [generator](../bench/src/switchboard_bench/invent.py) that makes harder ones from the shop's and the airline's own records:
two to four requests from one customer, a second choice if the first is sold out, a price limit, a change of mind after the
agent has listed the details, a refund to the wrong card, a claim that is not true. What the right result is follows from the
policy, and each one is tried out once in the real environment before I use it. Every fifth customer is kept for the exam, and
no model has learned from a conversation with one of them.

<!-- EXAM:START -->
100 invented tasks with two to four requests each, from customers that no training conversation had. Ranges are 95% intervals.

| | Solved | Solved twice in a row | Retail | Airline | Valid tool calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2B, untrained | 43.0% (33% to 53%) | tried once | 25% | 75% | 100.0% |
| 2B, trained | 52.0% (42% to 62%) | tried once | 42% | 69% | 100.0% |
| 4B, trained | 58.5% (50% to 66%) | 42% (32% to 52%) | 55% | 64% | 98.7% |
| 4B, untrained | 59.5% (52% to 68%) | 45% (35% to 55%) | 47% | 82% | 100.0% |
| **GPT-6 Luna** | **65.0% (55% to 74%)** | **tried once** | **56%** | **81%** | **100.0%** |

Compared task by task:

- 2B, trained against 2B, untrained: +9.0 points (-2.0 to +20.0)
- 2B, trained against GPT-6 Luna: -13.0 points (-25.0 to -1.0)
- 4B, trained against 4B, untrained: -1.0 points (-9.5 to +7.0)
- 4B, trained against GPT-6 Luna: -6.5 points (-16.5 to +3.5)
<!-- EXAM:END -->

There was a first exam, and I used its results to decide how to go on. That makes it a poor final test, so I made a second one
from another seed, which every model took once. For completeness, this is the first:

<!-- FIRSTEXAM:START -->
Another 100 tasks of the same kind, which I looked at while I was still changing the training. Ranges are 95% intervals.

| | Solved | Solved twice in a row | Retail | Airline | Valid tool calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2B, untrained | 39.5% (31% to 48%) | not all tried twice | 39% | 40% | 100.0% |
| 2B, trained | 51.5% (44% to 60%) | 36% (27% to 46%) | 48% | 57% | 100.0% |
| **GPT-6 Luna** | **67.0% (58% to 76%)** | **tried once** | **56%** | **86%** | **100.0%** |

Compared task by task:

- 2B, trained against 2B, untrained: +12.0 points (+3.5 to +20.5)
- 2B, trained against GPT-6 Luna: -15.5 points (-26.0 to -5.0)
<!-- FIRSTEXAM:END -->

### 4. The public benchmark

<!-- SMALLTEST:START -->
The 100 test tasks of τ²-bench, with the same instructions for every model. Ranges are 95% intervals.

| | Solved | Solved twice in a row | Retail | Airline | Telecom | Valid tool calls |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| GPT-6 Luna | 67.0% (59% to 75%) | 58% (49% to 67%) | 84% | 78% | 45% | 100.0% |
| 2B, untrained | 67.5% (60% to 76%) | not all tried twice | 59% | 55% | 82% | 99.6% |
| 2B, trained | 71.5% (64% to 78%) | 56% (46% to 65%) | 65% | 50% | 89% | 99.9% |
| 4B, trained | 75.0% (68% to 82%) | 64% (55% to 73%) | 68% | 62% | 89% | 99.9% |
| **4B, untrained** | **86.5% (82% to 91%)** | **79% (72% to 86%)** | **80%** | **82%** | **95%** | **99.8%** |

Compared task by task:

- 2B, trained against 2B, untrained: +4.0 points (-4.5 to +12.5)
- 2B, trained against GPT-6 Luna: +4.5 points (-6.5 to +16.0)
- 4B, trained against 4B, untrained: -11.5 points (-17.5 to -5.8)
- 4B, trained against GPT-6 Luna: +8.0 points (-2.5 to +18.5)
<!-- SMALLTEST:END -->

The untrained 4B is the best of them. With the right instructions, it needs no training for this. GPT-6 Luna's weak spot is phone
support, where it hands the customer to a person too early.

### 5. The small model inside the full system

Switchboard checks every risky step before it happens. Here the untrained 4B acts, GPT-6 Luna reviews the risky steps, and it takes
over a step that was held back:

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

The small model does the work without a loss that I can measure. Two things to know. It costs less only if the GPU is busy: this price
assumes 64 conversations at a time, and I had aimed for 30% less, not this. And the 4B alone solves 87.6% of these tasks, so the checks
add little to it (+1.8 points, -2.4 to +6.1). Five airline tasks are missing, because the budget ran out before their turn.

### 6. Under load

Both models behind the [gateway](https://github.com/HXRIkumar/LLM-Gateway), on one A100. The trained 2B chooses actions in chats. The
4B holds recorded conversations again, turn by turn, with the policy and all tools. The users do not pause to think or type, so 64 of
them stand for many more real ones:

<!-- LOAD:START -->
| Users at once | Actions a second | Time per action, half / 95% below | Conversations an hour | Time per turn, half / 95% below | Failed |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 5.1 | 0.17 / 0.33 s | 190 | 0.9 / 5.19 s | 0 of 136 |
| 8 | 15.9 | 0.44 / 0.98 s | 769 | 1.22 / 7.5 s | 0 of 944 |
| 32 | 34.7 | 0.78 / 1.9 s | 1,499 | 2.23 / 14.32 s | 0 of 1,636 |
| 64 | 39.6 | 1.19 / 4.92 s | 1,707 | 4.71 / 27.8 s | 0 of 2,531 |
<!-- LOAD:END -->

With 64 long conversations at once nothing fails, but one turn in twenty takes 28 seconds or more. For a live chat I would stay below 32.

## The machine, the models and the runs

Everything on this page, except the first teacher and the MacBook, ran on one rented machine on RunPod: an A100 SXM with 80 GB of GPU
memory, 125 GB of RAM and 14 vCPUs. I had it for about 10 hours. Most of that went into practice conversations and tests, and 3 hours
and 19 minutes into these eight training runs:

| Model | Learned from | Texts | Minutes | What came of it |
| --- | --- | ---: | ---: | --- |
| 4B | The first teacher's conversations | 158 | 50 | No change |
| 4B | Its own attempts, with reinforcement learning | 304 | 16 | No sign of learning, stopped |
| **2B** | **Chats between people** | **4,000** | **20** | **The published model** |
| 2B | Chats between people | 500, 1,000, 2,000 | 4, 9, 17 | How many chats it takes |
| 2B | Practice conversations, first round | 697 | 35 | Published as an experiment |
| 4B | Practice conversations, both rounds | 666 | 48 | Worse than before, not published |

Several runs shared the GPU with other work, so they took longer than they would have alone.

The larger models were used, not trained:

- **Qwen3.6-35B-A3B** played the customer in practice and in the exams, and was the teacher with the answers.
- **Qwen3.8-27B** was my first choice for both jobs. I ran it as the simulated customer for about a quarter of an hour. It was a third
  as fast as the 35B, which computes with only a small part of its weights for each word, so I replaced it. Nothing that was made
  with the 27B is in the training data or in any result here.

## What did not work

**Teaching whole conversations to a model that was already good.** The trained 4B is worse than the untrained one on the public
benchmark, by 11.5 points (5.8 to 17.5), and no better on the exam. It gave up less often, which was the aim. But it made a wrong
change in 16% of the conversations instead of 6%, and where handing over to a person was right, it did so in 20 of 30 cases instead
of 50 of 60. The likely reason is what I gave it to practise on: none of its 321 shop conversations ended without a change or with a
hand-over. It learned that there is always something to change. I have not tested this explanation, which would take the same
training with such conversations added. The model is not published.

For the 2B, the same kind of training gave +12.0 points on the first exam (3.5 to 20.5) and +9.0 on the final one (-2.0 to 20.0),
so on the final exam alone it is not proven. On the public benchmark it was +4.0 (-4.5 to 12.5), which is not proven either.

**Copying a teacher that was no better.** My first teacher was Qwen3.5-9B. It solved 72% of its practice tasks. I trained the 4B
on what it got right, and on the 40 development tasks nothing changed: 78.1% before, 79.2% after. When I measured the untrained
4B on the test tasks, I saw why. It was already at 86.5%.

**Reinforcement learning on a model that already knew the job.** Next I let the 4B try each practice task several times and
learn from its better attempts (GRPO, [rl.py](../bench/colab/rl.py)). One round used 304 conversations. After every step I
checked whether what it learned from some tasks helped on tasks it had not learned from yet. It did not: the measure stayed
around zero for all 16 steps. I stopped there, because more rounds would have cost hours of GPU time without a sign of life.

Two things from that attempt stayed. Credit goes to
[single changes](../bench/src/switchboard_bench/practice.py), not to whole conversations: if an agent gets the first request
right and the second one wrong, only the second part is marked down. And there is a repaired shop for practice, see below.

**A smaller model, just because it is small.** Qwen reports 48.8% for the 2B on this benchmark. With my instructions it solved
67.7% of the development tasks untrained. So the size alone did not make room for a big step. A harder test did.

## What worked

**Learning from the people who do the job.** 4,000 of the ABCD chats, in one pass. A rulebook says what is allowed.
The chats show what the shop's people really do, in which order, and how they write it down. That is something no prompt told
the other models.

It does not take that many. The same training on 500 chats, an eighth of the work, draws level with GPT-6 Luna at its best, and
1,000 are enough to pass it. Measured on the 200 chats I develop on:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/chats-curve-dark.svg">
  <img src="images/chats-curve-light.svg" width="800" alt="The score of the 2B model by the number of chats it learned from: 13.9% untrained, 73.1% with 500, 79.3% with 1,000, 80.3% with 2,000 and 84.0% with 4,000. GPT-6 Luna is at 72.4%.">
</picture>

## How I made the practice conversations

**A teacher that knows the answers.** For every invented task I know the right result. So I give a larger open model
(Qwen3.6-35B-A3B) that result and ask it to get there properly: identify the customer, look everything up, compare the options
openly, wait for a yes. At first it still got a quarter of the tasks wrong, because it did not always stick to the answer. Now
[code holds back](../bench/src/switchboard_bench/agent.py) every change that is not in the answer, and it solves about nine of ten.
What the student learns from is only what was solved, never mentions the answer, and never uses a number before it was looked up.

**A teacher that shows how it chose.** After the first round I read what the teacher had written. It knew the right item, so it often
just named it: in half of its choices, it showed fewer than two others. A student without the answers cannot learn to choose
from that. Now the teacher has to list the closest options, say what is wrong with each, and only then name one. Code checks this
too, and in 92% of the choices of the second round it did. The messages that still name a choice out of nowhere stay in the
conversation, but the student [is not trained on them](../bench/src/switchboard_bench/sft.py).

## What I found on the way

- **The benchmark has a bug.** When several items of an order are swapped in one call, its shop gives all of them the price and
  the options of the last one. A right answer, listed in another order, counts as wrong. I found it because an invented task
  was never solved although the agent did everything right. Practice uses a repaired shop. The tests do not, so that every
  model is measured the same way. It can touch 2 of the 100 test tasks.
- **A clock can look like a bad model.** One evening the untrained model fell from 85% to 60% in practice. It was no worse. The GPU
  was so busy that conversations ran into the 15-minute limit and counted as failures.
- **More at once can be slower.** With 110 conversations at a time the model server ran out of memory for what it had read before,
  read everything again, and worked at half the speed that it had with 80.
- **A training that runs without a GPU looks like one that runs.** It printed a warning and carried on, on the processor. Now it refuses to start.

## Limits

- The people in the ABCD chats were paid to play customers. The words are theirs, the problems were given to them.
- Part of what the model learned there is one company's habits. It would have to learn another company's from that company's chats.
- The exam is made by the same generator as most of the practice, with other customers and orders. It shows that the model
  handles this kind of work, not every kind.
- The public benchmark's simulated customer is `gpt-6-luna` with [two extra sentences](../bench/src/switchboard_bench/customer.py)
  in its instructions, so these numbers cannot be put next to the public leaderboard.
