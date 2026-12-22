"""Runs on a Colab GPU: installs vLLM and starts serving a model on port 8000, in the background.

MODEL, MAX_LEN and MEM can be set with `colab exec --env`. Progress goes to /content/serve.log.
"""

import os
import subprocess
import threading


def release() -> None:
    from google.colab import runtime

    runtime.unassign()


# The machine gives itself up after a while, in case nobody is left to do it.
watchdog = threading.Timer(3600 * float(os.environ.get("MAX_HOURS", "4")), release)
watchdog.daemon = True
watchdog.start()

model = os.environ.get("MODEL", "Qwen/Qwen3.8-27B-FP8")
script = f"""
set -e
date +'start %T'
pip install -q uv
uv venv -q /content/vllm --python 3.12
uv pip install -q --python /content/vllm/bin/python vllm==0.35.0 hf_transfer
date +'installed %T'
export HF_HUB_ENABLE_HF_TRANSFER=1
/content/vllm/bin/vllm serve {model} --served-model-name served --port 8000 \
  --max-model-len {os.environ.get("MAX_LEN", "32768")} --gpu-memory-utilization {os.environ.get("MEM", "0.94")} \
  --language-model-only --reasoning-parser qwen3 --enable-auto-tool-choice --tool-call-parser qwen3_coder --max-num-seqs 48
"""
with open("/content/serve.log", "w") as log:
    subprocess.Popen(["bash", "-c", script], stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
print(
    subprocess.run(
        "nvidia-smi --query-gpu=name,memory.total --format=csv,noheader; df -h /content | tail -1; free -g | sed -n 2p",
        shell=True,
        capture_output=True,
        text=True,
    ).stdout
)
