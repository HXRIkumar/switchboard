"""Runs on Colab: lets the served model hold conversations on the training tasks, in the background.

NAME, THINKING, TRIALS, LIMIT and CONCURRENCY can be set with `colab exec --env`. A run that is started again
continues where it stopped. Progress goes to /content/NAME.log.
"""

import os
import subprocess

env = os.environ
name = env.get("NAME", "teacher")
thinking = "--thinking" if env.get("THINKING", "1") == "1" else ""
script = f"""
cd /content/switchboard/bench
until curl -sf localhost:8000/v1/models > /dev/null; do sleep 5; done
date +'model is up, %T'
uv run python -W ignore -m switchboard_bench.run --name {name} --agent switchboard --split train \
  --model openai/served --api-base http://localhost:8000/v1 {thinking} --self-contained \
  --trials {env.get("TRIALS", "1")} --limit {env.get("LIMIT", "0")} --concurrency {env.get("CONCURRENCY", "12")}
date +'finished, %T'
"""
with open(f"/content/{name}.log", "a") as log:
    subprocess.Popen(["bash", "-c", script], stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
print("started", name)
