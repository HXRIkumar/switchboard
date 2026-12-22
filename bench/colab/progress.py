"""Runs on Colab: how far a run is, how fast the server works, and an archive of the results so far."""

import glob
import json
import os
import subprocess
import tarfile
import urllib.request

name = os.environ.get("NAME", "teacher")
folder = "/content/switchboard/bench/.work/tau2-bench/data/simulations"
for path in sorted(glob.glob(f"{folder}/{name}__*/results.json")):
    with open(path) as f:
        sims = json.load(f).get("simulations") or []
    solved = sum(((s.get("reward_info") or {}).get("reward") or 0) >= 1 for s in sims)
    broken = sum(s.get("termination_reason") == "infrastructure_error" for s in sims)
    print(path.split("__")[-1].split("/")[0], "finished", len(sims), "solved", solved, "broken", broken)
with tarfile.open(f"/content/{name}.tgz", "w:gz") as tar:
    for path in glob.glob(f"{folder}/{name}__*"):
        tar.add(path, arcname=os.path.basename(path))
try:
    metrics = urllib.request.urlopen("http://localhost:8000/metrics", timeout=5).read().decode()
    wanted = (
        "num_requests_running",
        "num_requests_waiting",
        "kv_cache_usage",
        "prompt_tokens_total",
        "generation_tokens_total",
        "prefix_cache_hits_total",
        "prefix_cache_queries_total",
    )
    print("\n".join(line for line in metrics.splitlines() if not line.startswith("#") and any(w in line for w in wanted)))
except OSError as e:
    print("server not reachable:", e)
print(
    subprocess.run(
        f"date +%T; tail -c 300 /content/{name}.log; tail -n 2 /content/serve.log | cut -c1-250", shell=True, capture_output=True, text=True
    ).stdout
)
