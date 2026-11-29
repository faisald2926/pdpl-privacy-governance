"""Round-trip test: the Ollama model's TEMPLATE renders exactly the base's HF chat template.

Step 1, WSL (HF tokenizer + the GGUF's own tokenizer):
    $VENV/bin/python ml/finetune/template_roundtrip.py prepare --model "$QWEN_BASE" \
        --gguf "$OLLAMA_DIR/mizan-qwen3-ft/mizan-qwen3-ft-4b-q4_k_m.gguf"      # (paths.sh)
  renders dev conversations with `tokenizer.apply_chat_template` and checks that llama.cpp's
  tokenizer (llama-tokenize on the GGUF, special tokens parsed, no extra BOS) gives the same
  token ids as HF. Writes data/roundtrip_ref.json.

Step 2, Windows (Ollama on the host):
    cd backend && uv run python ../ml/finetune/template_roundtrip.py check --model <ollama name>
  sends each conversation twice at temperature 0 with the scan's JSON schema: through
  /api/chat (Ollama applies the Modelfile TEMPLATE) and through /api/generate with raw=true
  and the HF-rendered text. Equal prompt token counts (= the HF count) and identical answers
  mean the TEMPLATE renders the HF text. The model is unloaded between requests, so no
  prompt cache shortens a count.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REF = HERE / "data" / "roundtrip_ref.json"


def prepare(args: argparse.Namespace) -> int:
    from chat_tokens import prompt_text
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(args.model)
    rows = [
        json.loads(line)
        for line in (HERE / "data" / "dev.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    rows = sorted(rows, key=lambda r: r["n_columns"])[:: max(1, len(rows) // args.n)][: args.n]
    out = []
    ok = True
    for row in rows:
        messages = row["messages"][:2]
        text = prompt_text(tokenizer, messages)  # with the generation prompt (Qwen: assistant turn)
        ids = tokenizer(text, add_special_tokens=False)["input_ids"]
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write(text)
        result = subprocess.run(  # noqa: S603 - fixed local binary and arguments
            [args.tokenize, "-m", args.gguf, "-f", f.name, "--ids", "--no-bos", "--log-disable"],
            capture_output=True,
            text=True,
            check=True,
        )
        Path(f.name).unlink()
        gguf_ids = json.loads(result.stdout.strip().splitlines()[-1])
        same = gguf_ids == ids
        ok &= same
        print(f"{row['id']}: hf={len(ids)} gguf={len(gguf_ids)} identical={same}")
        if not same:
            diff = next(i for i, (a, b) in enumerate(zip(ids, gguf_ids, strict=False)) if a != b)
            hf_part, gguf_part = ids[diff : diff + 5], gguf_ids[diff : diff + 5]
            print(f"  first difference at {diff}: hf={hf_part} gguf={gguf_part}")
        names = [c["column"] for c in json.loads(row["messages"][2]["content"])["columns"]]
        out.append(
            {
                "id": row["id"],
                "messages": messages,
                "columns": names,
                "hf_text": text,
                "hf_tokens": len(ids),
            }
        )
    REF.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("GGUF tokenizer matches HF:", ok)
    return 0 if ok else 1


def check(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(HERE.parents[1] / "backend"))
    import httpx

    from app.modules.discovery.ai.prompt import ColumnInput, parse_response, response_schema

    def post(path: str, body: dict) -> dict:
        response = httpx.post(f"{args.ollama}{path}", json=body, timeout=300)
        response.raise_for_status()
        return response.json()

    ref = json.loads(REF.read_text(encoding="utf-8"))
    ok = True
    for item in ref:
        names = item["columns"]
        schema = response_schema([ColumnInput(name=n) for n in names])
        options = {"temperature": 0}
        chat = post(
            "/api/chat",
            {
                "model": args.model,
                "messages": item["messages"],
                "stream": False,
                "format": schema,
                "options": options,
                "keep_alive": 0,
            },
        )
        raw = post(
            "/api/generate",
            {
                "model": args.model,
                "prompt": item["hf_text"],
                "raw": True,
                "stream": False,
                "format": schema,
                "options": options,
                "keep_alive": 0,
            },
        )
        content = chat["message"]["content"]
        valid = len(parse_response(content, [ColumnInput(name=n) for n in names])) == len(names)
        same = (
            chat.get("prompt_eval_count") == raw.get("prompt_eval_count") == item["hf_tokens"]
            and content == raw["response"]
        )
        ok &= same and valid
        print(
            f"{item['id']}: hf={item['hf_tokens']} chat={chat.get('prompt_eval_count')} "
            f"raw={raw.get('prompt_eval_count')} same_answer={content == raw['response']} "
            f"schema_valid={valid}"
        )
    print("TEMPLATE round trip:", "OK" if ok else "MISMATCH")
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--model", required=True, help="the base checkpoint (its tokenizer)")
    p.add_argument("--gguf", required=True)
    p.add_argument(
        "--tokenize",
        default=str(
            Path.home() / "mizan-ft" / "tools" / "llama.cpp" / "build" / "bin" / "llama-tokenize"
        ),
    )
    p.add_argument("--n", type=int, default=6)
    c = sub.add_parser("check")
    c.add_argument("--model", default="mizan-allam-ft:7b-q4km")
    c.add_argument("--ollama", default="http://localhost:11434")
    args = parser.parse_args()
    return prepare(args) if args.command == "prepare" else check(args)


if __name__ == "__main__":
    raise SystemExit(main())
