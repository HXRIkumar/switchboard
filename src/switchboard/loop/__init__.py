"""The feedback loop: what happened in production becomes cost records, grades and new test cases.

    relay ──► support.turns ──┬──► meter  ──► PostgreSQL
    Conduit ► gateway.requests ┘
                               └──► grader ──► verdicts, and a queue for people to review

Delivery is at least once everywhere, and every row has the id of the turn or request as its key. So a
worker can be killed at any point: it may see a message twice, and the second time changes nothing.
"""

TURNS, REQUESTS = "support.turns", "gateway.requests"
