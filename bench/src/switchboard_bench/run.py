"""Run one agent on one split of τ²-bench.

    uv run python -m switchboard_bench.run --name dev-single --agent llm_agent --split dev --trials 2

Domains run as separate processes that share one spending ledger. An interrupted run resumes.
"""

from __future__ import annotations

import argparse
import json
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


def frozen_commit() -> str:
    """The commit this code is at. A test run with uncommitted changes could not be traced back, so it is refused."""

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=True).stdout.strip()

    if git("status", "--porcelain", "--", "."):
        sys.exit("the test split runs on committed code only")
    return git("rev-parse", "HEAD")


def run_one(a: argparse.Namespace) -> None:
    import tau2.utils.llm_utils as llm_utils
    from tau2.data_model.simulation import TextRunConfig
    from tau2.registry import registry
    from tau2.run import run_domain

    from switchboard_bench import customer
    from switchboard_bench.agent import Models, register
    from switchboard_bench.meter import Meter

    customer.install()
    if a.self_contained and a.split in ("train", "invented"):
        from switchboard_bench.practice import mend_shop

        mend_shop()
    llm_utils.completion = Meter(WORK / "spend.jsonl", a.cap, a.name).wrap(llm_utils.completion)

    def args(effort: str) -> dict:
        return {"reasoning_effort": effort, "allowed_openai_params": ["reasoning_effort"]}

    def served(thinking: bool, api_base: str = a.api_base) -> dict:
        extra = {"top_k": 20, "chat_template_kwargs": {"enable_thinking": thinking}}
        return {
            "api_base": api_base,
            "api_key": os.environ.get("BENCH_API_KEY", "none"),
            "temperature": 0.7,
            "top_p": 0.8,
            "max_tokens": 4096,
            "extra_body": extra,
        }

    agent_args = served(a.thinking) if a.api_base else args(a.effort)
    user_args, scoring = args(a.user_effort), {}
    if a.self_contained:
        # Training data and practice: an open model plays the customer and grades, so no closed model's text is involved.
        # It is the served model itself, unless another one is given.
        from tau2.evaluator import evaluator_nl_assertions as nl

        partner = a.customer_api_base or a.api_base
        a.user_model = "openai/served" if a.customer_api_base else a.model
        user_args = served(False, partner)
        nl.DEFAULT_LLM_NL_ASSERTIONS, nl.DEFAULT_LLM_NL_ASSERTIONS_ARGS = a.user_model, {**served(True, partner), "max_tokens": 8192}
        scoring = {"communicate_scoring": {"scorer": "substring"}}
    # Small model first: the served model acts, the large one reviews, and takes over a step that was held back.
    register(Models(LUNA, args(a.effort), LUNA, args(a.effort)) if a.large_review else None)
    task_set, split = a.domain, "test" if a.split == "test" else "train"
    if a.split == "invented":
        from tau2.data_model.tasks import Task

        every = [t for f in a.invented for t in json.loads(f.read_text())]
        invented = [Task.model_validate(t) for t in every if t["user_scenario"]["instructions"]["domain"] == a.domain]
        task_set, split = "invented", None
        registry.register_tasks(lambda task_split_name=None: invented, task_set)
        ids = [t.id for t in invented]
    else:
        ids = task_ids(DATA, a.domain, a.split)
    if not ids:
        return
    if a.tasks:
        wanted = set(json.loads(a.tasks.read_text()).get(a.domain, []))
        if unknown := wanted - set(ids):
            raise ValueError(f"not in the {a.split} split of {a.domain}: {sorted(unknown)}")
        ids = [i for i in ids if i in wanted]
        if not ids:
            return
    run_domain(
        TextRunConfig(
            domain=a.domain,
            task_set_name=task_set,
            task_split_name=split,
            task_ids=ids[: a.limit] if a.limit else ids,
            agent=a.agent,
            llm_agent=a.model,
            llm_args_agent=agent_args,
            user="user_simulator",
            llm_user=a.user_model,
            llm_args_user=user_args,
            num_trials=a.trials,
            max_concurrency=a.concurrency,
            timeout=3600 if a.self_contained else 900,  # practice fills the GPU, so each conversation is slow
            save_to=save_name(a.name, a.domain),
            auto_resume=True,
            log_level="ERROR",
            **scoring,
        )
    )


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--name", required=True)
    p.add_argument("--agent", choices=["llm_agent", "switchboard", "prompt_only", "coached"], required=True)
    p.add_argument("--split", choices=["dev", "train", "test", "invented"], required=True)
    p.add_argument("--invented", type=Path, nargs="+", default=[WORK / "invented-retail.json"], help="files made by switchboard_bench.invent")
    p.add_argument("--domain", choices=[*DOMAINS, "all"], default="all")
    p.add_argument("--trials", type=int, default=1)
    p.add_argument("--limit", type=int, default=0, help="first N tasks of each domain")
    p.add_argument("--tasks", type=Path, help='only these tasks of the split, as {"retail": ["1", ...], ...}')
    p.add_argument("--effort", default="low")
    p.add_argument("--model", default=LUNA)
    p.add_argument("--api-base", default="", help="an OpenAI-compatible server or gateway, for models we serve. Its key is read from BENCH_API_KEY")
    p.add_argument("--thinking", action="store_true", help="let a served model think before each step")
    p.add_argument("--large-review", action="store_true", help="the large model reviews the served one, and takes over a step that was held back")
    p.add_argument("--self-contained", action="store_true", help="the served model also plays the customer and grades")
    p.add_argument(
        "--customer-api-base", default="", help="with --self-contained: another server, whose model is called 'served', plays the customer and grades"
    )
    p.add_argument("--user-model", default=LUNA)
    p.add_argument("--user-effort", default="medium", help="at low effort the simulated customer often strays from its script")
    p.add_argument("--concurrency", type=int, default=10, help="conversations at once, per domain")
    p.add_argument("--cap", type=float, default=9.0, help="total USD across all runs; nothing is sent beyond it")
    a = p.parse_args()
    if a.self_contained and (not (a.api_base or a.customer_api_base) or a.split == "test"):
        p.error("--self-contained is for practice and exams with an open customer, never for the test split")
    if a.agent == "coached" and a.split not in ("train", "invented"):
        p.error("the coached agent knows the answers, so it only holds conversations to learn from")
    if a.customer_api_base and not a.self_contained:
        p.error("--customer-api-base is only used with --self-contained")
    if a.tasks and a.split == "test":
        p.error("the test tasks are run as a whole")
    if a.large_review and not a.api_base:
        p.error("--large-review needs a served model to review")
    if a.split == "invented" and not a.self_contained:
        p.error("invented tasks are for practice, with --self-contained")
    if a.domain != "all":
        return run_one(a)
    WORK.mkdir(exist_ok=True)
    if a.split == "test":
        (WORK / f"{a.name}.commit").write_text(frozen_commit())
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
