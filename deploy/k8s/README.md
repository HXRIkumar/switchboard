# On Kubernetes

The request path, the feedback loop and their stores on one small cluster. Model servers are
stand-ins, because vLLM needs a GPU: they stream at a fixed pace, work on 8 answers at a time and let
the rest wait. So the numbers below are about the platform, not about a model.

```mermaid
flowchart LR
  U[64 users] --> S{{Service}} --> G1[gateway] & G2[gateway]
  G1 & G2 -- least busy --> M1[model server] & M2[…] & M3[model server]
  G1 & G2 <-- budgets --> R[(Redis)]
  G1 & G2 -- one event per request --> K{{Kafka}} --> W1[meter] & W2[meter] --> P[(PostgreSQL)]
  A[KEDA] -. requests in flight .-> G1 & G2
  A -. adds and removes .-> M1 & M2 & M3
```

## Try it

```bash
make k8s-up      # k3d cluster, KEDA, images, everything above. Needs Docker with about 4 GB to spare
make k8s-load    # 1, 8, 32 and 64 users, 75 seconds each
make k8s-kill    # deletes pods under load, then checks the bill
make k8s-crash   # kills model servers in the middle of their answers
make k8s-down
```

## Results

Measured on 2026-12-22 on an M4 MacBook Air (Docker had 8 GB and was sharing the machine with other
work), with 2 gateways and 1 to 8 model servers. Each user asks again as soon as an answer is complete.

### Load

| Users | Requests | Failed | First token, p50 | First token, p95 | Tokens per second | Model servers |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 150 | 0 | 103 ms | 123 ms | 80 | 1 |
| 8 | 1,160 | 0 | 107 ms | 214 ms | 614 | 1 |
| 32 | 3,310 | 0 | 105 ms | 1,582 ms | 1,747 | 1, then 4 |
| 64 | 8,407 | 0 | 106 ms | 592 ms | 4,463 | 4, then 8 |

The model server itself needs 100 ms to its first token. The high p95 at 32 and 64 users is the time
before new servers were ready.

### Scaling, as a user feels it

32 users arrive when there is one server with room for 8:

| Seconds | First token, p50 | Tokens per second | Servers ready |
| --- | --- | --- | --- |
| 0 to 15 | 1,575 ms | 635 | 1 |
| 15 to 30 | 1,415 ms | 928 | 1, then 4 after about 22 s |
| 30 to 45 | 105 ms | 2,285 | 4 |
| 45 to 60 | 102 ms | 2,501 | 4 |

It scales on requests in flight, as counted by the gateways. CPU would say nothing here: a model
server is as busy with 8 answers as with 80 in its queue.

### Pods deleted under load, 64 users

| | Requests | Failed |
| --- | --- | --- |
| First try: one gateway and one model server deleted, one meter force-deleted | 9,454 | **7** |
| The same, after the fix | 8,142 | **0** |
| The same, and another model server force-deleted | 9,273 | **0** |
| The same again, on a cluster set up from nothing with `make k8s-up` | 8,062 | **0** |
| Three model servers killed with `kill -9` in the middle of their answers | 9,408 | **24** |

The seven came from the gateway that was going away. It closed connections that clients had kept open,
just as they were sending on them. Now it asks its clients to connect elsewhere before it stops.

The last line is the limit of what a gateway can do. Each server was writing 8 answers when it died, and
those 24 were lost. Every other request went to a server that was alive. An answer that has begun cannot
be started again somewhere else, because the client has already seen half of it.

**The bill.** After all of this the meters had recorded 41,247 requests, each once, and $4.9501691. The
gateways had charged $4.9501691.

## What this does not show

- **Several machines.** This is one node, with one copy each of Kafka, Redis and PostgreSQL. If one of
  those three goes, so does part of the system.
- **A real model.** How many answers a GPU can work on, and how fast, has to be measured on one.
