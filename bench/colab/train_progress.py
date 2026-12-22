"""Runs on Colab: how far training is."""

import re
import subprocess
import time
from pathlib import Path

log = Path("/content/train.log").read_text(errors="replace").replace("\r", "\n")
lines = log.splitlines()
print(time.strftime("%T"))
for line in lines:
    if line.startswith(("share", "longest", "DONE", "ALL DONE", '{"tasks')) or "Error" in line:
        print(line[:330])
steps = [line for line in lines if "s/it" in line or "it/s" in line]
print(steps[-1][:120] if steps else "no steps yet")
print("loss", re.findall(r"'loss': '?([0-9.]+)", log)[-6:])
print(subprocess.run("ls /content/adapter-*.tgz 2>/dev/null | paste -s -", shell=True, capture_output=True, text=True).stdout.strip())
