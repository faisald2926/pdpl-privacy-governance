"""WSL: `chat_format.render` (the product's raw prompt) equals the base tokenizer's own
`apply_chat_template` text, string for string, on the training conversations.

    $VENV/bin/python ml/eval_tasks/assistant/synth/check_format.py --model "$QWEN_BASE"
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]


def load_chat_format():  # the backend module, loaded by path (it imports nothing from the app)
    path = REPO / "backend/app/modules/assistant/chat_format.py"
    spec = importlib.util.spec_from_file_location("chat_format", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def hf_messages(messages: list[dict]) -> list[dict]:
    out = []
    for m in messages:
        item = {"role": m["role"], "content": m.get("content") or ""}
        if m.get("tool_calls"):
            item["tool_calls"] = [
                {"type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
                for c in m["tool_calls"]
            ]
        out.append(item)
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True)
    p.add_argument("--n", type=int, default=200)
    args = p.parse_args()
    from transformers import AutoTokenizer

    cf = load_chat_format()
    tok = AutoTokenizer.from_pretrained(args.model)
    tools = json.loads((HERE / "data/tools.json").read_text("utf-8"))
    rows = [json.loads(x) for x in (HERE / "data/train.jsonl").read_text("utf-8").splitlines()]
    rows += [json.loads(x) for x in (HERE / "data/dev.jsonl").read_text("utf-8").splitlines()]
    bad = 0
    for row in rows[: args.n]:
        msgs = hf_messages(row["messages"])
        for cut in range(2, len(msgs) + 1):
            part = msgs[:cut]
            gen = part[-1]["role"] != "assistant"
            ours = cf.render(part, tools, add_generation_prompt=gen)
            theirs = tok.apply_chat_template(
                part, tools=tools, tokenize=False, add_generation_prompt=gen
            )
            if ours != theirs:
                bad += 1
                if bad <= 2:
                    i = next(k for k, (a, b) in enumerate(zip(ours, theirs)) if a != b) if any(
                        a != b for a, b in zip(ours, theirs)
                    ) else min(len(ours), len(theirs))
                    print("MISMATCH", row["id"], cut, repr(ours[i - 60 : i + 60]), "||", repr(theirs[i - 60 : i + 60]))
    print(json.dumps({"conversations": min(args.n, len(rows)), "mismatches": bad}))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
