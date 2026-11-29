#!/usr/bin/env bash
# Quick tokenizer check before a full ALLaM export (WSL, CPU only, seconds): converts only the
# vocabulary of the base checkpoint to GGUF, with the same tokenizer settings the export uses,
# and compares llama.cpp's tokens with the HF tokenizer on dev prompts.
#   bash ml/finetune/vocab_check.sh            # locations from paths.sh (ALLAM_BASE, ...)
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=ml/finetune/paths.sh
source "$REPO/ml/finetune/paths.sh"
BASE="${BASE:-$ALLAM_BASE}"
WORK="$MIZAN_FT_CACHE/export/vocab-check"
rm -rf "$WORK" && mkdir -p "$WORK/hf"
for f in config.json generation_config.json tokenizer.model model.safetensors.index.json \
         model-00001-of-00003.safetensors model-00002-of-00003.safetensors \
         model-00003-of-00003.safetensors; do
  ln -s "$BASE/$f" "$WORK/hf/$f"
done
"$VENV/bin/python" "$REPO/ml/finetune/gguf_tokenizer_config.py" "$BASE" "$WORK/hf"
cd "$MIZAN_FT_CACHE"
"$VENV/bin/python" "$LLAMA/convert_hf_to_gguf.py" "$WORK/hf" --vocab-only \
  --outfile "$WORK/vocab.gguf" 2>&1 | grep -E "space|successfully" || true
"$VENV/bin/python" "$REPO/ml/finetune/template_roundtrip.py" prepare --model "$BASE" \
  --gguf "$WORK/vocab.gguf" --tokenize "$LLAMA/build/bin/llama-tokenize" --n 6
rm -rf "$WORK"
