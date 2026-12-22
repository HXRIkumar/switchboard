"""Adds a trained LoRA adapter to the base model's own files. Runs on Colab.

    python merge.py /content/adapter-100/final /content/student-100

The changes go into copies of the base files instead of a model saved by transformers. So everything the adapter does
not touch, names and configuration included, is identical to the untuned model. The server then loads
both the same way.
"""

import json
import shutil
import sys
from pathlib import Path

import torch
from huggingface_hub import snapshot_download
from safetensors import safe_open
from safetensors.torch import load_file, save_file


def main(adapter: Path, out: Path) -> None:
    config = json.loads((adapter / "adapter_config.json").read_text())
    scale = config["lora_alpha"] / config["r"]
    lora = load_file(adapter / "adapter_model.safetensors")
    modules = {k.removesuffix(".lora_A.weight") for k in lora if k.endswith(".lora_A.weight")}
    base = Path(snapshot_download(config["base_model_name_or_path"]))
    out.mkdir(parents=True, exist_ok=True)
    for f in base.iterdir():
        if f.suffix != ".safetensors" and f.is_file():
            shutil.copy(f, out / f.name)

    shards = sorted(base.glob("*.safetensors"))
    names = {}
    for shard in shards:
        with safe_open(shard, "pt") as f:
            names |= dict.fromkeys(f.keys(), shard)

    def base_name(module: str) -> str:
        """peft writes base_model.model.model.layers.0.…, the files say model.language_model.layers.0.…"""
        path = module[module.index("layers.") :] + ".weight"
        found = [n for n in names if n.endswith("." + path) and "visual" not in n and "mtp" not in n]
        if len(found) != 1:
            raise ValueError(f"{module} matches {found}")
        return found[0]

    target = {base_name(m): m for m in modules}
    if len(target) != len(modules):
        raise ValueError("two adapter modules point at the same weight")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    changed = 0
    for shard in shards:
        tensors = load_file(shard)
        for name in tensors.keys() & target.keys():
            m = target[name]
            delta = lora[f"{m}.lora_B.weight"].to(device, torch.float32) @ lora[f"{m}.lora_A.weight"].to(device, torch.float32)
            weight = tensors[name]
            tensors[name] = (weight.to(device, torch.float32) + scale * delta).to(weight.dtype).cpu()
            changed += 1
        save_file(tensors, out / shard.name, metadata={"format": "pt"})
    if changed != len(modules):
        raise ValueError(f"{changed} of {len(modules)} weights were changed")
    # Only the template differs from the base model's tokenizer. Its other settings are kept, because newer libraries write names
    # into them that older ones do not know.
    if (adapter / "chat_template.jinja").exists():
        shutil.copy(adapter / "chat_template.jinja", out / "chat_template.jinja")
    print(f"DONE {changed} weights changed, saved to {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
