"""Runs on Colab: fetches this repository and the pinned benchmark. BRANCH selects the version."""

import os
import subprocess

print(
    subprocess.run(
        f"""set -e
cd /content && rm -rf switchboard
git clone -q --depth 1 -b {os.environ.get("BRANCH", "main")} https://github.com/HXRIkumar/switchboard.git
cd switchboard/bench && pip install -q uv && make data && uv sync -q --frozen && uv run python -c "import switchboard_bench.agent; print('bench ready')"
""",
        shell=True,
        capture_output=True,
        text=True,
        executable="/bin/bash",
    )
)
