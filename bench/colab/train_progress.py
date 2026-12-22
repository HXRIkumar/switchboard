import subprocess

print(
    subprocess.run(
        r"date +%T; tr '\r' '\n' < /content/train.log | grep -E 'share|DONE|Error|tokens' | tail -8 | cut -c1-400; tr '\r' '\n' < /content/train.log | grep 'it/s\|s/it' | tail -1 | cut -c1-160; tr '\r' '\n' < /content/train.log | grep -o \"'loss': '*[0-9.]*\" | tail -3; nvidia-smi --query-gpu=name,memory.used,utilization.gpu --format=csv,noheader; ls /content/*.tgz 2>/dev/null",
        shell=True,
        capture_output=True,
        text=True,
    ).stdout
)
