"""QLoRA fine-tuning for `discovery.classify_column` (WSL, Unsloth): ALLaM-7B, Qwen3-4B (5b).

    $VENV/bin/python ml/finetune/train.py --model "$ALLAM_BASE" --out "$RUNS/r1"  # run_train.sh

- Base: a local HF checkpoint (ALLaM: LlamaForCausalLM; Qwen3), loaded in 4 bit (NF4).
- Each example is rendered with the model's own chat template (`chat_tokens.encode`): for ALLaM
  `<s> [INST] <<SYS>>\\n{system}\\n<</SYS>>\\n\\n{user} [/INST] {answer} </s>`, for Qwen ChatML
  up to `<|im_end|>`. The loss covers the answer only: every prompt token is masked (-100).
- LoRA r 16, alpha 32, dropout 0 on all attention and MLP projections; lr 2e-4 cosine;
  effective batch 16 (1 x 16 gradient accumulation); gradient checkpointing.
- The dev set (never trained on) is scored every epoch; the epoch with the lowest dev loss is
  kept (`load_best_model_at_end`) and saved as `<out>/adapter`.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True, help="local HF checkpoint of the base")
    p.add_argument("--data", default=str(HERE / "data"))
    p.add_argument("--train-file", default="train.fit.jsonl")
    p.add_argument("--dev-file", default="dev.fit.jsonl")
    p.add_argument("--out", required=True)
    p.add_argument("--max-seq-len", type=int, default=2048)
    p.add_argument("--epochs", type=float, default=2.0)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--rank", type=int, default=16)
    p.add_argument("--alpha", type=int, default=32)
    p.add_argument("--dropout", type=float, default=0.0)
    p.add_argument("--batch-size", type=int, default=1)
    p.add_argument("--grad-accum", type=int, default=16)
    p.add_argument("--warmup-ratio", type=float, default=0.03)
    p.add_argument("--max-train", type=int, default=0, help="subsample the train set (0 = all)")
    p.add_argument("--max-steps", type=int, default=-1, help="pilot runs: stop after N steps")
    p.add_argument("--seed", type=int, default=3407)
    p.add_argument(
        "--resume",
        default="",
        help="continue an interrupted run from this checkpoint (optimizer, scheduler, RNG)",
    )
    return p.parse_args()


def tokenize(tokenizer, rows: list[dict], max_len: int) -> list[dict]:
    """input_ids from the model's chat template; labels = answer tokens only."""
    from chat_tokens import encode

    out = []
    for row in rows:
        ids, n_prompt = encode(tokenizer, row["messages"])
        if len(ids) > max_len:
            continue  # never truncate a target; token_stats.py already filtered these
        labels = [-100] * n_prompt + ids[n_prompt:]
        out.append({"input_ids": ids, "attention_mask": [1] * len(ids), "labels": labels})
    return out


class JsonlLogger:
    """Trainer callback: every log line (loss, lr, eval_loss, epoch) to <out>/train_log.jsonl."""

    def __init__(self, path: Path) -> None:
        from transformers import TrainerCallback

        class _Callback(TrainerCallback):
            def on_log(self, args, state, control, logs=None, **kwargs):
                record = {"step": state.global_step, "time": round(time.time(), 1), **(logs or {})}
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(record) + "\n")

        self.callback = _Callback()


def main() -> int:
    args = parse_args()
    out = Path(os.path.expanduser(args.out))
    out.mkdir(parents=True, exist_ok=True)
    random.seed(args.seed)

    from unsloth import FastLanguageModel  # noqa: I001 - unsloth must be imported first

    import torch
    from datasets import Dataset
    from transformers import DataCollatorForSeq2Seq, Trainer, TrainingArguments

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=args.model,
        max_seq_length=args.max_seq_len,
        dtype=None,  # bfloat16 on Ampere
        load_in_4bit=True,
    )
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.unk_token  # padding is masked; </s> stays a target
    model = FastLanguageModel.get_peft_model(
        model,
        r=args.rank,
        lora_alpha=args.alpha,
        lora_dropout=args.dropout,
        bias="none",
        target_modules=TARGETS,
        use_gradient_checkpointing="unsloth",
        random_state=args.seed,
    )

    def load(name: str) -> list[dict]:
        text = (Path(args.data) / name).read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    train_rows, dev_rows = load(args.train_file), load(args.dev_file)
    if args.max_train and len(train_rows) > args.max_train:
        train_rows = random.Random(args.seed).sample(train_rows, args.max_train)  # noqa: S311
    train = tokenize(tokenizer, train_rows, args.max_seq_len)
    dev = tokenize(tokenizer, dev_rows, args.max_seq_len)
    n_tokens = sum(len(r["input_ids"]) for r in train)
    n_target = sum(sum(1 for t in r["labels"] if t != -100) for r in train)
    config = {
        **vars(args),
        "train_examples": len(train),
        "dev_examples": len(dev),
        "train_tokens": n_tokens,
        "train_answer_tokens": n_target,
        "gpu": torch.cuda.get_device_name(0),
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    (out / "run_config.json").write_text(json.dumps(config, indent=1) + "\n")
    print(json.dumps(config, indent=1), flush=True)

    training_args = TrainingArguments(
        output_dir=str(out / "checkpoints"),
        per_device_train_batch_size=args.batch_size,
        per_device_eval_batch_size=1,
        gradient_accumulation_steps=args.grad_accum,
        num_train_epochs=args.epochs,
        max_steps=args.max_steps,
        learning_rate=args.lr,
        lr_scheduler_type="cosine",
        warmup_steps=args.warmup_ratio,  # a float < 1 is a ratio of the total steps
        weight_decay=0.0,
        optim="adamw_8bit",
        bf16=True,
        logging_steps=5,
        eval_strategy="epoch" if args.max_steps < 0 else "no",
        save_strategy="epoch" if args.max_steps < 0 else "no",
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
    # Phase 8: a run cut short (q2b, WSL failure) continues from its last epoch checkpoint.
    result = trainer.train(resume_from_checkpoint=args.resume or None)
    seconds = time.time() - started
    summary = {
        "train_seconds": round(seconds, 1),
        "train_loss": result.training_loss,
        "steps": trainer.state.global_step,
        "tokens_per_second": round(n_tokens * (trainer.state.epoch or 1) / seconds, 1),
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
