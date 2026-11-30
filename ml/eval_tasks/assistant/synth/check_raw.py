"""WSL: the fine-tuned model reads the raw prompt with the same tokens as training.

    $VENV/bin/python ml/eval_tasks/assistant/synth/check_raw.py --model "$QWEN_BASE" \
        --ollama http://<windows host>:11434 --name mizan-assistant-ft:4b-q4km

For dev conversations cut before each model turn, renders the prompt with `chat_format.render`
(as `RawToolChatModel` sends it), counts its tokens with the base's HF tokenizer, sends it to
Ollama's `/api/generate` with `raw: true`, and checks that Ollama's prompt_eval_count is the
same (special tokens parsed, no extra BOS) and that the model's first turn parses (a tool call
or an answer). Writes `synth/data/raw_check.json`.
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from pathlib import Path

from check_format import hf_messages, load_chat_format

HERE = Path(__file__).resolve().parent


def generate(url: str, model: str, prompt: str) -> dict:
    body = {
        "model": model,
        "prompt": prompt,
        "raw": True,
        "stream": False,
        "keep_alive": "2m",
        "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 200,
                    "stop": ["<|im_end|>", "<|endoftext|>"]},
    }
    req = urllib.request.Request(url + "/api/generate", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:  # noqa: S310 - local Ollama
        return json.loads(r.read())


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True)
    p.add_argument("--ollama", required=True)
    p.add_argument("--name", default="mizan-assistant-ft:4b-q4km")
    p.add_argument("--n", type=int, default=8)
    args = p.parse_args()
    from transformers import AutoTokenizer

    cf = load_chat_format()
    tok = AutoTokenizer.from_pretrained(args.model)
    tools = json.loads((HERE / "data/tools.json").read_text("utf-8"))
    rows = [json.loads(x) for x in (HERE / "data/dev.jsonl").read_text("utf-8").splitlines()]
    results = []
    for row in rows[: args.n]:
        msgs = hf_messages(row["messages"])
        cut = next(i for i, m in enumerate(row["messages"]) if m["role"] == "assistant"
                   and m.get("train"))
        prompt = cf.render(msgs[:cut], tools, add_generation_prompt=True)
        ours = len(tok(prompt, add_special_tokens=False)["input_ids"])
        out = generate(args.ollama, args.name, prompt)
        content, calls = cf.parse(out.get("response", ""))
        expected = row["messages"][cut]
        results.append({
            "id": row["id"],
            "hf_tokens": ours,
            "ollama_tokens": out.get("prompt_eval_count"),
            "equal": ours == out.get("prompt_eval_count"),
            "expected_calls": [c["name"] for c in expected.get("tool_calls") or []],
            "model_calls": [name for name, _ in calls],
            "answered": bool(content) and not calls,
        })
        print(results[-1], flush=True)
    summary = {"model": args.name, "all_equal": all(r["equal"] for r in results),
               "results": results}
    (HERE / "data/raw_check.json").write_text(json.dumps(summary, indent=1) + "\n", "utf-8")
    print("all_equal", summary["all_equal"])
    return 0 if summary["all_equal"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
