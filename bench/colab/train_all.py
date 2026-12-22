"""Runs on Colab: trains on 100%, 50% and 25% of the tasks, one after the other, in the background.

The most useful model comes first, in case the machine does not last. Each run continues from its last
checkpoint if it is started again, and is skipped if it is complete. Progress goes to /content/train.log.
"""

import os
import subprocess

shares = os.environ.get("SHARES", "1.0 0.5 0.25")
epochs = os.environ.get("EPOCHS", "3")
script = f"""
cd /content
pip install -q -U peft 'transformers>=5.8' accelerate flash-linear-attention 2>&1 | grep -v conflict | tail -1
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
for share in {shares}; do
  name=$(python -c "print(round(100 * $share))")
  [ -f adapter-$name/final/run.json ] && continue
  date +"share $share starts, %T"
  python train.py --data sft.jsonl --share $share --epochs {epochs} --accumulate 4 --out /content/adapter-$name || {{ echo "share $share FAILED"; continue; }}
  tar czf adapter-$name.tgz adapter-$name/final
  date +"share $share finished, %T"
done
echo ALL DONE
"""
with open("/content/train.log", "a") as log:
    subprocess.Popen(["bash", "-c", script], stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
print("training started:", shares)
