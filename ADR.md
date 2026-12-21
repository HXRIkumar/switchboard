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
