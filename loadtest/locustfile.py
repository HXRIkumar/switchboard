"""Load on the platform with a stubbed model: the graph, MCP calls, checkpoints, event store and streaming.

It cannot show how the model provider behaves under load, and is not meant to.
See loadtest/README.md for how to run it.
"""

import json
import random
import time
from itertools import count

from locust import HttpUser, between, events, task

MESSAGES = [
    ("visitor@example.com", "Do gift cards expire?"),
    ("visitor@example.com", "How much is expedited shipping?"),
    ("malik.haddad@example.com", "Where is FH-489230?"),
    ("jasmine.zhang@example.com", "Track FH-489573 please"),
    ("rosa.mori@example.com", "I want to return the pack from FH-487634"),
    ("eli.reyes@example.com", "My stove from FH-485079 was recalled"),
    ("camila.hoang@example.com", "How many points do I have?"),
]
serial = count()


class Customer(HttpUser):
    wait_time = between(1, 4)

    @task
    def ask(self) -> None:
        email, text = random.choice(MESSAGES)
        started = time.perf_counter()
        with self.client.post("/api/conversations", json={"email": email, "message": text}, catch_response=True) as response:
            if response.status_code != 202:
                response.failure(f"HTTP {response.status_code}")
                return
            run_id = response.json()["run_id"]
        self.follow(run_id, started)

    def follow(self, run_id: str, started: float) -> None:
        """Read the event stream to the end, as the browser does."""
        first = None
        error = None
        size = 0
        try:
            with self.client.get(f"/api/runs/{run_id}/events", stream=True, name="/api/runs/[id]/events", catch_response=True) as response:
                for line in response.iter_lines():
                    size += len(line)
                    if not line.startswith(b"data: "):
                        continue
                    if first is None:
                        first = time.perf_counter()
                    event = json.loads(line[6:])
                    if event["type"] == "run.finished":
                        if event["status"] != "completed":
                            error = RuntimeError("the run failed")
                        break
                else:
                    error = RuntimeError("the stream ended early")
                response.success()
        except Exception as e:
            error = e
        done = time.perf_counter()
        for name, end in (("first event", first or done), ("reply", done)):
            events.request.fire(
                request_type="MEASURE", name=name, response_time=(end - started) * 1000, response_length=size, exception=error, context={}
            )

    @task(1)
    def read_inbox(self) -> None:
        self.client.get("/api/conversations")
