"""Which tasks may be used for what.

`test` is the benchmark's own test split and is run once, on a frozen system. The benchmark's training
split is divided here into `dev`, for tuning, and `train`, for fine-tuning data. The choice depends
only on a hash of the task id, so it cannot be adjusted to flatter a result.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

DEV_TASKS = {"retail": 17, "airline": 6, "telecom": 17}
DOMAINS = tuple(DEV_TASKS)


def task_ids(data_dir: Path, domain: str, split: str) -> list[str]:
    official = json.loads((data_dir / "tau2" / "domains" / domain / "split_tasks.json").read_text())
    if split == "test":
        return list(official["test"])
    ordered = sorted(official["train"], key=lambda t: hashlib.sha256(f"{domain}:{t}".encode()).hexdigest())
    n = DEV_TASKS[domain]
    if split == "dev":
        return ordered[:n]
    if split == "train":
        return ordered[n:]
    raise ValueError(f"unknown split {split!r}")
