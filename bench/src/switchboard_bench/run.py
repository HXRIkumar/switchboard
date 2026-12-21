"""Run one agent on one split of τ²-bench.

    uv run python -m switchboard_bench.run --name dev-single --agent llm_agent --split dev --trials 2

Domains run as separate processes that share one spending ledger. An interrupted run resumes.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / ".work"
os.environ.setdefault("TAU2_DATA_DIR", str(WORK / "tau2-bench" / "data"))
DATA = Path(os.environ["TAU2_DATA_DIR"])

from switchboard_bench.splits import DOMAINS, task_ids  # noqa: E402

LUNA = "openai/responses/gpt-6-luna"


def save_name(name: str, domain: str) -> str:
    return f"{name}__{domain}"


def run_one(a: argparse.Namespace) -> None:
    import tau2.utils.llm_utils as llm_utils
    from tau2.data_model.simulation import TextRunConfig
    from tau2.run import run_domain

    from switchboard_bench.agent import register
    from switchboard_bench.meter import Meter

    register()
    llm_utils.completion = Meter(WORK / "spend.jsonl", a.cap, a.name).wrap(llm_utils.completion)

    def args(effort: str) -> dict:
        return {"reasoning_effort": effort, "allowed_openai_params": ["reasoning_effort"]}

    agent_args = {"api_base": a.api_base, "api_key": "none", "temperature": 0.0} if a.api_base else args(a.effort)
    ids = task_ids(DATA, a.domain, a.split)
    run_domain(
        TextRunConfig(
            domain=a.domain,
            task_split_name="test" if a.split == "test" else "train",
            task_ids=ids[: a.limit] if a.limit else ids,
            agent=a.agent,
            llm_agent=a.model,
            llm_args_agent=agent_args,
            user="user_simulator",
            llm_user=a.user_model,
            llm_args_user=args("low"),
            num_trials=a.trials,
            max_concurrency=a.concurrency,
            timeout=900,
            save_to=save_name(a.name, a.domain),
            auto_resume=True,
            log_level="ERROR",
        )
    )


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--name", required=True)
    p.add_argument("--agent", choices=["llm_agent", "switchboard"], required=True)
    p.add_argument("--split", choices=["dev", "train", "test"], required=True)
    p.add_argument("--domain", choices=[*DOMAINS, "all"], default="all")
    p.add_argument("--trials", type=int, default=1)
    p.add_argument("--limit", type=int, default=0, help="first N tasks of each domain")
    p.add_argument("--effort", default="low")
    p.add_argument("--model", default=LUNA)
    p.add_argument("--api-base", default="", help="an OpenAI-compatible server, for models we serve")
    p.add_argument("--user-model", default=LUNA)
    p.add_argument("--concurrency", type=int, default=10, help="conversations at once, per domain")
    p.add_argument("--cap", type=float, default=9.0, help="total USD across all runs; nothing is sent beyond it")
    a = p.parse_args()
    if a.domain != "all":
        return run_one(a)
    WORK.mkdir(exist_ok=True)
    children = []
    for d in DOMAINS:
        log = (WORK / f"{save_name(a.name, d)}.log").open("w")
        cmd = [sys.executable, "-W", "ignore", "-m", "switchboard_bench.run", *sys.argv[1:], "--domain", d]
        children.append((d, subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)))
    failed = [d for d, c in children if c.wait() != 0]
    if failed:
        sys.exit(f"failed: {', '.join(failed)}. See {WORK}/*.log")


if __name__ == "__main__":
    main()
