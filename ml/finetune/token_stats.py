"""Token lengths of the fine-tuning set with the model's own tokenizer and chat template (WSL).

    $VENV/bin/python ml/finetune/token_stats.py --model "$ALLAM_BASE" --max-len 3072

Reports prompt / answer / total lengths per split and writes `data/<split>.fit.jsonl` with
the examples that fit in `--max-len` tokens (the training sequence length). Nothing is
truncated: an example that does not fit is dropped and counted.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path

from transformers import AutoTokenizer

HERE = Path(__file__).resolve().parent


def lengths(tokenizer, messages: list[dict[str, str]]) -> tuple[int, int]:
    from chat_tokens import encode

    ids, n_prompt = encode(tokenizer, messages)
    return n_prompt, len(ids) - n_prompt


def pct(values: list[int], q: float) -> int:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True, help="local HF checkpoint")
    parser.add_argument("--data", default=str(HERE / "data"))
    parser.add_argument("--max-len", type=int, default=2048)
    parser.add_argument("--suffix", default="fit", help="output: data/<split>.<suffix>.jsonl")
    args = parser.parse_args()
    tokenizer = AutoTokenizer.from_pretrained(args.model)
    report = {"max_len": args.max_len, "tokenizer": Path(args.model).name}
    for split in ("train", "dev"):
        path = Path(args.data) / f"{split}.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        kept, dropped = [], Counter()
        prompts, answers, totals = [], [], []
        for row in rows:
            p, a = lengths(tokenizer, row["messages"])
            row["prompt_tokens"], row["answer_tokens"] = p, a
            prompts.append(p)
            answers.append(a)
            totals.append(p + a)
            if p + a <= args.max_len:
                kept.append(row)
            else:
                dropped[row["n_columns"]] += 1
        with (Path(args.data) / f"{split}.{args.suffix}.jsonl").open("w", encoding="utf-8") as out:
            for row in kept:
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
        report[split] = {
            "examples": len(rows),
            "kept": len(kept),
            "dropped_by_batch_size": dict(sorted(dropped.items())),
            "prompt_tokens": {
                "mean": round(statistics.fmean(prompts)),
                "p50": pct(prompts, 0.5),
                "p95": pct(prompts, 0.95),
                "max": max(prompts),
            },
            "answer_tokens": {
                "mean": round(statistics.fmean(answers)),
                "p50": pct(answers, 0.5),
                "p95": pct(answers, 0.95),
                "max": max(answers),
                "per_column": round(sum(answers) / sum(r["n_columns"] for r in rows), 1),
            },
            "total_tokens": {
                "mean": round(statistics.fmean(totals)),
                "p50": pct(totals, 0.5),
                "p95": pct(totals, 0.95),
                "max": max(totals),
                "sum_kept": sum(r["prompt_tokens"] + r["answer_tokens"] for r in kept),
            },
        }
    system = rows[0]["messages"][0]["content"]
    report["system_prompt_tokens"] = len(tokenizer(system, add_special_tokens=False)["input_ids"])
    (Path(args.data) / "token_report.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
