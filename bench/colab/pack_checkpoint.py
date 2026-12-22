"""Runs on Colab: packs the newest checkpoint of the running training, to be copied off the machine."""

import glob
import os
import subprocess

found = sorted(glob.glob("/content/adapter-*/checkpoint-*"), key=os.path.getmtime)
if found:
    newest = found[-1].removeprefix("/content/")
    marker = f"/content/packed-{newest.replace('/', '-')}"
    if not os.path.exists(marker):
        subprocess.run(["tar", "cf", "/content/checkpoint.new.tar", "-C", "/content", newest], check=True)
        os.rename("/content/checkpoint.new.tar", "/content/checkpoint.tar")
        open(marker, "w").close()
    print("CHECKPOINT", newest, os.path.getsize("/content/checkpoint.tar") // 2**20, "MB")
else:
    print("no checkpoint yet")
