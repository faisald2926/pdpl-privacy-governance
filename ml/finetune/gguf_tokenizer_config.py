"""Write the tokenizer_config.json the GGUF export uses: ALLaM's own, plus add_prefix_space=false.

    python ml/finetune/gguf_tokenizer_config.py <base-model-dir> <export-dir>

Why: llama.cpp's SentencePiece tokenizer prepends a space to text that follows a special token
(`<s>`) unless the GGUF says `tokenizer.ggml.add_space_prefix = false`. ALLaM's HF tokenizer
(LlamaTokenizer, legacy=False) does not, so with the default the GGUF would read the chat
template's `<s> [INST]` as `<s>`, `▁`, `▁[`, ... (one extra token at the start of every
prompt). `convert_hf_to_gguf.py` takes the flag from `add_prefix_space` in tokenizer_config.json.
Only the export copy is changed; the chat template and everything else stay as shipped.
`template_roundtrip.py prepare` proves the result token for token.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> int:
    base, out = Path(sys.argv[1]).expanduser(), Path(sys.argv[2]).expanduser()
    config = json.loads((base / "tokenizer_config.json").read_text(encoding="utf-8"))
    config["add_prefix_space"] = False
    target = out / "tokenizer_config.json"
    if target.is_symlink():
        target.unlink()
    target.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{target}: add_prefix_space=false")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
