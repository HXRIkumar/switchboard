"""Runs on Colab: this machine gives itself up after MAX_HOURS, in case nobody is left to stop it.

Every earlier cut-off is cancelled first, wherever it came from. A launch that seemed to hang had once
left one running, and it ended a training run four hours later.
"""

import os
import threading


def release() -> None:
    from google.colab import runtime

    runtime.unassign()


old = [t for t in threading.enumerate() if isinstance(t, threading.Timer) and t.name.startswith("cutoff")]
old += [t for t in threading.enumerate() if isinstance(t, threading.Timer) and getattr(t.function, "__name__", "") in {"release", "unassign"}]
for timer in old:
    timer.cancel()
timer = threading.Timer(3600 * float(os.environ.get("MAX_HOURS", "6")), release)
timer.name, timer.daemon = "cutoff", True
timer.start()
print(f"{len(set(old))} earlier cut-offs cancelled, this machine stops in {os.environ.get('MAX_HOURS', '6')} hours")
