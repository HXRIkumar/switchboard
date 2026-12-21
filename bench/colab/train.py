"""Fine-tunes the small model with LoRA. Runs on a Colab GPU, as a background process.

    python train.py --data sft.jsonl --share 1.0 --out /content/adapter-100

A run continues from its last checkpoint. The loss covers only what the agent wrote: the policy, the
customer and the tool results are context.
"""

import argparse
import hashlib
import json
import math
import time
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model
from template import keep_thinking_block
from transformers import AutoModelForCausalLM, AutoTokenizer, Trainer, TrainingArguments
from transformers.trainer_utils import get_last_checkpoint

BASE = "Qwen/Qwen3.5-4B"
TURN, END = "<|im_start|>assistant\n<think>\n\n</think>\n\n", "<|im_end|>\n"


def encode(tokenizer, row: dict, max_len: int) -> dict | None:
    text = tokenizer.apply_chat_template(row["messages"], tools=row["tools"], tokenize=False, enable_thinking=False)
    # Tokenised in pieces that end where generation starts, so a token never spans context and answer.
    ids, labels, at = [], [], 0
    while (start := text.find(TURN, at)) >= 0:
        start += len(TURN)
        end = text.index(END, start) + len(END)
        for piece, learn in ((text[at:start], False), (text[start:end], True)):
            tokens = tokenizer(piece, add_special_tokens=False)["input_ids"]
            ids += tokens
            labels += tokens if learn else [-100] * len(tokens)
        at = end
    if not ids or len(ids) > max_len:
        return None
    return {"input_ids": ids, "labels": labels}


def collate(rows: list[dict], pad: int) -> dict:
    width = max(len(r["input_ids"]) for r in rows)
    fill = lambda values, with_: torch.tensor([v + [with_] * (width - len(v)) for v in values])  # noqa: E731
    return {
        "input_ids": fill([r["input_ids"] for r in rows], pad),
        "labels": fill([r["labels"] for r in rows], -100),
        "attention_mask": fill([[1] * len(r["input_ids"]) for r in rows], 0),
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--data", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--share", type=float, default=1.0, help="part of the training tasks to learn from")
    p.add_argument("--epochs", type=float, default=3)
    p.add_argument("--rate", type=float, default=1e-4)
    p.add_argument("--rank", type=int, default=32)
    p.add_argument("--batch", type=int, default=1)
    p.add_argument("--accumulate", type=int, default=8)
    p.add_argument("--max-len", type=int, default=16_384)
    p.add_argument("--max-steps", type=int, default=-1)
    a = p.parse_args()

    tokenizer = AutoTokenizer.from_pretrained(BASE)
    tokenizer.chat_template = keep_thinking_block(tokenizer.chat_template)
    rows = [json.loads(line) for line in a.data.open()]
    # Shares are cut by task and nested: the 25% set is part of the 50% set, and so on.
    tasks = sorted({r["id"].rsplit("/", 1)[0] for r in rows}, key=lambda t: hashlib.sha256(t.encode()).hexdigest())
    kept = set(tasks[: math.ceil(len(tasks) * a.share)])
    chosen = [r for r in rows if r["id"].rsplit("/", 1)[0] in kept]
    data = [e for r in chosen if (e := encode(tokenizer, r, a.max_len))]
    learned = sum(label != -100 for e in data for label in e["labels"])
    facts = {
        "tasks": len(kept),
        "conversations": len(data),
        "too_long": len(chosen) - len(data),
        "tokens": sum(len(e["input_ids"]) for e in data),
        "learned_tokens": learned,
    }
    print(json.dumps(facts), flush=True)

    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported(including_emulation=False) else torch.float16
    model = AutoModelForCausalLM.from_pretrained(BASE, dtype=dtype, device_map={"": 0}, attn_implementation="sdpa")
    model.config.use_cache = False
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(r=a.rank, lora_alpha=2 * a.rank, target_modules="all-linear", task_type="CAUSAL_LM"))
    for parameter in model.parameters():  # float16 gradients need full-precision weights to scale
        if parameter.requires_grad:
            parameter.data = parameter.data.float()
    model.print_trainable_parameters()
    trainer = Trainer(
        model=model,
        args=TrainingArguments(
            output_dir=str(a.out),
            num_train_epochs=a.epochs,
            max_steps=a.max_steps,
            learning_rate=a.rate,
            lr_scheduler_type="cosine",
            warmup_steps=5,
            per_device_train_batch_size=a.batch,
            gradient_accumulation_steps=a.accumulate,
            gradient_checkpointing=True,
            bf16=dtype == torch.bfloat16,
            fp16=dtype == torch.float16,
            logging_steps=1,
            save_steps=25,
            save_total_limit=1,
            report_to="none",
            remove_unused_columns=False,
            seed=0,
        ),
        train_dataset=data,
        data_collator=lambda batch: collate(batch, tokenizer.pad_token_id),
    )
    start = time.time()
    a.out.mkdir(parents=True, exist_ok=True)
    trainer.train(resume_from_checkpoint=get_last_checkpoint(str(a.out)))
    model.save_pretrained(a.out / "final")
    tokenizer.save_pretrained(a.out / "final")
    facts |= {
        "share": a.share,
        "seconds": round(time.time() - start),
        "gpu": torch.cuda.get_device_name(),
        "peak_memory_gb": round(torch.cuda.max_memory_allocated() / 2**30, 1),
        "loss": [entry["loss"] for entry in trainer.state.log_history if "loss" in entry],
    }
    (a.out / "final" / "run.json").write_text(json.dumps(facts))
    print("DONE", json.dumps(facts), flush=True)


if __name__ == "__main__":
    main()
