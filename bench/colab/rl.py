"""One round of reinforcement learning (GRPO) on practice conversations. Runs on the GPU machine.

    python rl.py --batch rl-0.jsonl --out /content/adapter-rl1 [--start /content/adapter-rl0/final]

Every conversation comes with an advantage: how much better it went than the model's other attempts at the same task.
The update makes the agent's words in better attempts more likely, and in worse attempts less likely.
How far a word may move is limited as in PPO, and the round ends early when the model has moved too far
from the one that held the conversations, because then they no longer say much about it.
"""

import argparse
import json
import random
import time
from itertools import groupby
from pathlib import Path

import torch
from peft import LoraConfig, PeftModel, get_peft_model
from template import keep_thinking_block
from torch.nn.functional import cross_entropy
from torch.utils.checkpoint import checkpoint
from train import BASE, encode
from transformers import AutoModelForCausalLM, AutoTokenizer

TEMPERATURE = 0.7  # the conversations were sampled at this temperature, so words are scored at it as well


def without_greeting(row: dict, e: dict) -> dict:
    """The first message is a fixed greeting that the model did not write, so nothing can be learned from it."""
    if row["messages"][1]["role"] == "assistant":
        at = next(i for i, label in enumerate(e["labels"]) if label != -100)
        while e["labels"][at] != -100:
            e["labels"][at] = -100
            at += 1
    return e


def word_scores(model, e: dict, slice_size: int = 256) -> torch.Tensor:
    """Log-probability of each token the agent wrote, in slices as in train.py."""
    lm = model.get_base_model()
    ids, labels = (torch.tensor(e[k], device=lm.device) for k in ("input_ids", "labels"))
    hidden = lm.model(input_ids=ids[None]).last_hidden_state[0, :-1]
    at = (labels[1:] != -100).nonzero().squeeze(1)

    def score(h, y):
        return -cross_entropy(lm.lm_head(h).float() / TEMPERATURE, y, reduction="none")

    return torch.cat([checkpoint(score, hidden[some], labels[some + 1], use_reentrant=False) for some in at.split(slice_size)])


def surrogate(new: torch.Tensor, old: torch.Tensor, advantage: float, clip: float) -> torch.Tensor:
    ratio = (new - old).exp()
    return torch.minimum(ratio * advantage, ratio.clamp(1 - clip, 1 + clip) * advantage)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--batch", type=Path, required=True)
    p.add_argument("--start", default="", help="adapter to continue from; without one the untrained model is the start")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--base", default=BASE)
    p.add_argument("--rate", type=float, default=1e-4)
    p.add_argument("--rank", type=int, default=32)
    p.add_argument("--accumulate", type=int, default=16, help="conversations per step, never splitting a task")
    p.add_argument("--epochs", type=int, default=1)
    p.add_argument("--clip", type=float, default=0.2)
    p.add_argument("--max-shift", type=float, default=0.02, help="stop when the mean log-probability has moved this far (KL)")
    p.add_argument("--max-len", type=int, default=16_384)
    a = p.parse_args()
    random.seed(0)
    torch.manual_seed(0)
    began = time.time()

    tokenizer = AutoTokenizer.from_pretrained(a.base)
    tokenizer.chat_template = keep_thinking_block(tokenizer.chat_template)
    rows = [json.loads(line) for line in a.batch.open()]
    data = []
    for r in rows:
        if e := encode(tokenizer, r, a.max_len):
            data.append(without_greeting(r, e) | {"advantage": r["advantage"], "task": r["id"].rsplit("/", 1)[0]})

    cuda = torch.cuda.is_available()
    model = AutoModelForCausalLM.from_pretrained(a.base, dtype=torch.bfloat16, device_map={"": 0 if cuda else "cpu"}, attn_implementation="sdpa")
    model.config.use_cache = False
    model.enable_input_require_grads()
    if a.start:
        model = PeftModel.from_pretrained(model, a.start, is_trainable=True)
    else:
        model = get_peft_model(model, LoraConfig(r=a.rank, lora_alpha=2 * a.rank, target_modules="all-linear", task_type="CAUSAL_LM"))
    learned = [q for q in model.parameters() if q.requires_grad]
    for q in learned:
        q.data = q.data.float()
    model.gradient_checkpointing_enable()
    model.train()
    autocast = torch.autocast("cuda" if cuda else "cpu", dtype=torch.bfloat16)

    with torch.no_grad(), autocast:
        for e in data:
            e["old"] = word_scores(model, e).cpu()
    everything = torch.cat([e["old"] for e in data])
    facts = {
        "batch": a.batch.name,
        "start": a.start,
        "conversations": len(data),
        "too_long": len(rows) - len(data),
        "tasks": len({e["task"] for e in data}),
        "tokens": sum(len(e["input_ids"]) for e in data),
        "learned_tokens": len(everything),
        "mean_score": round(everything.mean().item(), 4),
        "surprising": round((everything < -5).float().mean().item(), 5),  # high if the text differs from what the model sampled
        "scored_after_s": round(time.time() - began),
    }
    print(json.dumps(facts), flush=True)

    optimizer = torch.optim.AdamW(learned, lr=a.rate, betas=(0.9, 0.95), weight_decay=0.0)
    steps = []
    for epoch in range(a.epochs):
        tasks = [list(g) for _, g in groupby(data, key=lambda e: e["task"])]
        random.shuffle(tasks)
        batches, current = [], []
        for task in tasks:
            current += task
            if len(current) >= a.accumulate:
                batches.append(current)
                current = []
        if current and (len(current) >= a.accumulate // 2 or not batches):
            batches.append(current)
        for batch in batches:
            words = sum(len(e["old"]) for e in batch)
            shift = clipped = gain = 0.0
            for e in batch:
                with autocast:
                    new = word_scores(model, e)
                    old = e["old"].to(new.device)
                    better = surrogate(new, old, e["advantage"], a.clip)
                    (-better.sum() / words).backward()
                with torch.no_grad():
                    shift += (old - new).sum().item() / words
                    clipped += ((new - old).exp() - 1).abs().gt(a.clip).sum().item() / words
                    gain += (better.sum().item() - e["advantage"] * len(old)) / words
            if shift > a.max_shift:  # this batch was only looked at: the model it would have changed has moved too far already
                print(f"stopped before step {len(steps) + 1}: shift {shift:.4f}", flush=True)
                optimizer.zero_grad(set_to_none=True)
                break
            for group in optimizer.param_groups:
                group["lr"] = a.rate * min(1, (len(steps) + 1) / 3)
            norm = torch.nn.utils.clip_grad_norm_(learned, 1.0).item()
            optimizer.step()
            optimizer.zero_grad(set_to_none=True)
            steps.append({"shift": round(shift, 5), "clipped": round(clipped, 4), "gain": round(gain, 6), "gradient": round(norm, 4)})
            print(f"epoch {epoch + 1} step {len(steps)}/{len(batches) * a.epochs} {json.dumps(steps[-1])} {time.time() - began:.0f} s", flush=True)
        else:
            continue
        break

    final = a.out / "final"
    model.save_pretrained(final)
    tokenizer.save_pretrained(final)
    facts |= {"rate": a.rate, "steps": steps, "seconds": round(time.time() - began)}
    if cuda:
        facts |= {"gpu": torch.cuda.get_device_name(), "peak_memory_gb": round(torch.cuda.max_memory_allocated() / 2**30, 1)}
    (final / "run.json").write_text(json.dumps(facts))
    print("DONE", json.dumps({k: v for k, v in facts.items() if k != "steps"}), flush=True)


if __name__ == "__main__":
    main()
