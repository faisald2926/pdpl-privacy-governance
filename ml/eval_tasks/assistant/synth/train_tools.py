"""QLoRA fine-tuning of Qwen3-4B-Instruct-2507 for the assistant's tool use (WSL, Unsloth).

    $VENV/bin/python ml/eval_tasks/assistant/synth/train_tools.py --model "$QWEN_BASE" \
        --out "$RUNS/a1"          # run_train_tools.sh

- Data: `synth/data/{train,dev}.jsonl` from build_dataset.py (three synthetic companies; the
  Rawabi test company is never on the training platform). Each conversation is rendered with
  the product's own renderer, `backend/app/modules/assistant/chat_format.py`, which equals the
  base tokenizer's chat template (check_format.py) and is what `RawToolChatModel` sends to
  Ollama at inference: system prompt and tool signatures, the question, the router's planned
  lookups and their results, then the model's turns.
- Loss: only on the model's own turns (`"train": true`: its tool calls not covered by the
  planned lookups, and the final answer), each up to and including `<|im_end|>`. The prompt,
  the planned lookups and every tool result are masked (-100).
- Same hyperparameters as Phase 5b: LoRA r 16, alpha 32, dropout 0 on all attention and MLP
  projections; lr 2e-4 cosine, 3% warm-up; effective batch 16; 2 epochs; the epoch with the
  lower dev loss is kept. Examples longer than --max-seq-len are dropped, never truncated.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import random
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]


def chat_format():
    path = REPO / "backend/app/modules/assistant/chat_format.py"
    spec = importlib.util.spec_from_file_location("chat_format", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def encode(tokenizer, cf, tools: list[dict], messages: list[dict]) -> tuple[list[int], list[int]]:
    """Token ids of the whole conversation and labels (-100 except the trained turns)."""
    text = cf.render(messages, tools, add_generation_prompt=False)
    spans = []
    for i, m in enumerate(messages):
        if m["role"] == "assistant" and m.get("train"):
            start = len(cf.render(messages[:i], tools, add_generation_prompt=True))
            end = start + len(cf.assistant_text(m)) + len(cf.END)
            if text[start:end] != cf.assistant_text(m) + cf.END:
                raise ValueError("the rendering is not prefix-consistent")
            spans.append((start, end))
    enc = tokenizer(text, add_special_tokens=False, return_offsets_mapping=True)
    ids = list(enc["input_ids"])
    labels = [-100] * len(ids)
    for k, (a, b) in enumerate(enc["offset_mapping"]):
        if b <= a:
            continue
        if any(s <= a and b <= e for s, e in spans):
            labels[k] = ids[k]
    return ids, labels


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True)
    p.add_argument("--data", default=str(HERE / "data"))
    p.add_argument("--out", required=True)
    p.add_argument("--max-seq-len", type=int, default=7168)
    p.add_argument("--epochs", type=float, default=2.0)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--rank", type=int, default=16)
    p.add_argument("--alpha", type=int, default=32)
    p.add_argument("--grad-accum", type=int, default=16)
    p.add_argument("--max-steps", type=int, default=-1)
    p.add_argument(
        "--eval-steps", type=int, default=0, help="score dev every N steps (0 = every epoch)"
    )
    p.add_argument("--max-dev", type=int, default=80, help="dev conversations scored per epoch")
    p.add_argument("--stats-only", action="store_true")
    p.add_argument("--seed", type=int, default=3407)
    return p.parse_args()


class JsonlLogger:
    def __init__(self, path: Path) -> None:
        from transformers import TrainerCallback

        class _Callback(TrainerCallback):
            def on_log(self, args, state, control, logs=None, **kwargs):
                record = {"step": state.global_step, "time": round(time.time(), 1), **(logs or {})}
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(record) + "\n")

        self.callback = _Callback()


def main() -> int:  # noqa: PLR0915
    args = parse_args()
    out = Path(os.path.expanduser(args.out))
    out.mkdir(parents=True, exist_ok=True)
    random.seed(args.seed)
    cf = chat_format()
    tools = json.loads((Path(args.data) / "tools.json").read_text("utf-8"))

    def load(name: str) -> list[dict]:
        text = (Path(args.data) / name).read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    if args.stats_only:
        from transformers import AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(args.model)
    else:
        from unsloth import FastLanguageModel  # noqa: I001 - unsloth must be imported first

        model, tokenizer = FastLanguageModel.from_pretrained(
            model_name=args.model,
            max_seq_length=args.max_seq_len,
            dtype=None,
            load_in_4bit=True,
        )

    def tokenize(rows: list[dict]) -> tuple[list[dict], list[int]]:
        kept, lengths = [], []
        for row in rows:
            ids, labels = encode(tokenizer, cf, tools, row["messages"])
            lengths.append(len(ids))
            if len(ids) > args.max_seq_len or not any(t != -100 for t in labels):
                continue
            kept.append({"input_ids": ids, "attention_mask": [1] * len(ids), "labels": labels})
        return kept, lengths

    train_rows, dev_rows = load("train.jsonl"), load("dev.jsonl")
    dev_rows = random.Random(args.seed).sample(dev_rows, min(args.max_dev, len(dev_rows)))
    train, train_lengths = tokenize(train_rows)
    dev, dev_lengths = tokenize(dev_rows)
    lengths = sorted(train_lengths)
    stats = {
        "train_examples": len(train),
        "train_dropped_too_long": len(train_rows) - len(train),
        "dev_examples": len(dev),
        "train_tokens": sum(len(r["input_ids"]) for r in train),
        "train_target_tokens": sum(sum(1 for t in r["labels"] if t != -100) for r in train),
        "length_p50_p90_max": [
            lengths[len(lengths) // 2],
            lengths[int(len(lengths) * 0.9)],
            lengths[-1],
        ],
    }
    print(json.dumps(stats, indent=1), flush=True)
    if args.stats_only:
        (out / "token_stats.json").write_text(json.dumps(stats, indent=1) + "\n")
        return 0

    import torch
    from datasets import Dataset
    from transformers import DataCollatorForSeq2Seq, Trainer, TrainingArguments

    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    model = FastLanguageModel.get_peft_model(
        model,
        r=args.rank,
        lora_alpha=args.alpha,
        lora_dropout=0.0,
        bias="none",
        target_modules=TARGETS,
        use_gradient_checkpointing="unsloth",
        random_state=args.seed,
    )
    config = {
        **vars(args),
        **stats,
        "gpu": torch.cuda.get_device_name(0),
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    (out / "run_config.json").write_text(json.dumps(config, indent=1) + "\n")
    training_args = TrainingArguments(
        output_dir=str(out / "checkpoints"),
        per_device_train_batch_size=1,
        per_device_eval_batch_size=1,
        gradient_accumulation_steps=args.grad_accum,
        num_train_epochs=args.epochs,
        max_steps=args.max_steps,
        learning_rate=args.lr,
        lr_scheduler_type="cosine",
        warmup_steps=0.03,
        weight_decay=0.0,
        optim="adamw_8bit",
        bf16=True,
        logging_steps=5,
        eval_strategy=("steps" if args.eval_steps else "epoch") if args.max_steps < 0 else "no",
        save_strategy=("steps" if args.eval_steps else "epoch") if args.max_steps < 0 else "no",
        eval_steps=args.eval_steps or None,
        save_steps=args.eval_steps or None,
        save_total_limit=3,
        load_best_model_at_end=args.max_steps < 0,
        metric_for_best_model="eval_loss",
        greater_is_better=False,
        report_to="none",
        seed=args.seed,
        dataloader_num_workers=0,
    )
    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=Dataset.from_list(train),
        eval_dataset=Dataset.from_list(dev),
        data_collator=DataCollatorForSeq2Seq(tokenizer, padding=True, label_pad_token_id=-100),
        callbacks=[JsonlLogger(out / "train_log.jsonl").callback],
    )
    started = time.time()
    result = trainer.train()
    seconds = time.time() - started
    summary = {
        "train_seconds": round(seconds, 1),
        "train_loss": result.training_loss,
        "steps": trainer.state.global_step,
        "tokens_per_second": round(
            stats["train_tokens"] * (trainer.state.epoch or 1) / seconds, 1
        ),
        "peak_gpu_gb": round(torch.cuda.max_memory_reserved() / 2**30, 2),
        "best_checkpoint": trainer.state.best_model_checkpoint,
        "best_dev_loss": trainer.state.best_metric,
        "dev_loss_by_epoch": [
            {"epoch": h.get("epoch"), "eval_loss": h["eval_loss"]}
            for h in trainer.state.log_history
            if "eval_loss" in h
        ],
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    if args.max_steps < 0:
        model.save_pretrained(str(out / "adapter"))
        tokenizer.save_pretrained(str(out / "adapter"))
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, indent=1), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
