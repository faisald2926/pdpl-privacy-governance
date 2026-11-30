#!/usr/bin/env bash
# Export (WSL): merge the LoRA adapter -> HF bf16 -> GGUF bf16 -> GGUF Q4_K_M, then put the
# Q4_K_M file and its Modelfile in a folder Ollama (Windows host) can read.
#   bash ml/finetune/export_gguf.sh r1                        # Phase 5, ALLaM-7B
#   PROFILE=qwen3 bash ml/finetune/export_gguf.sh q1          # Phase 5b, Qwen3-4B
# Locations come from paths.sh; ADAPTER (default $RUNS/<run>/adapter) and OUT_DIR (default
# $OLLAMA_DIR/<model>) can be set. Then on Windows, in OUT_DIR: ollama create <name> -f Modelfile.
# The merged weights and the bf16 GGUF are intermediates: delete them once the quantised model
# is verified (the script prints their paths). Needs build_llama_cpp.sh (llama.cpp v1.0.0).
set -euo pipefail
RUN="${1:-r1}"
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=ml/finetune/paths.sh
source "$REPO/ml/finetune/paths.sh"
if [ "${PROFILE:-allam}" = "qwen3" ]; then
  BASE="${BASE:-$QWEN_BASE}"
  NAME="mizan-qwen3-ft-4b"
  # Phase 8 v2: MODELFILE=$REPO/ml/finetune/Modelfile.qwen3-v2 OUT_DIR=$OLLAMA_DIR/mizan-qwen3-ft-v2
  MODELFILE="${MODELFILE:-$REPO/ml/finetune/Modelfile.qwen3}"
  OUT_DIR="${OUT_DIR:-$OLLAMA_DIR/mizan-qwen3-ft}"
  SPM_FIX=0  # BPE tokenizer: no SentencePiece space prefix to switch off
else
  BASE="${BASE:-$ALLAM_BASE}"
  NAME="mizan-allam-ft-7b"
  # Phase 8 a2b: MODELFILE=$REPO/ml/finetune/Modelfile.allam-v2 OUT_DIR=$OLLAMA_DIR/mizan-allam-ft-v2
  MODELFILE="${MODELFILE:-$REPO/ml/finetune/Modelfile}"
  OUT_DIR="${OUT_DIR:-$OLLAMA_DIR/mizan-allam-ft}"
  SPM_FIX=1
fi
ADAPTER="${ADAPTER:-$RUNS/$RUN/adapter}"
WORK="$MIZAN_FT_CACHE/export/$RUN"
MERGED="$WORK/merged"
mkdir -p "$WORK" "$OUT_DIR"
cd "$MIZAN_FT_CACHE"  # HF and Unsloth caches land in the cwd, not in the repo

echo "== merge $ADAPTER"
"$VENV/bin/python" "$REPO/ml/finetune/merge_lora.py" --base "$BASE" --adapter "$ADAPTER" --out "$MERGED"

if [ "$SPM_FIX" = "1" ]; then
  # llama.cpp must not prepend a space after <s> (HF's ALLaM tokenizer does not): see
  # gguf_tokenizer_config.py; template_roundtrip.py checks the tokens afterwards.
  "$VENV/bin/python" "$REPO/ml/finetune/gguf_tokenizer_config.py" "$BASE" "$MERGED"
fi

echo "== convert to GGUF (bf16)"
"$VENV/bin/python" "$LLAMA/convert_hf_to_gguf.py" "$MERGED" --outtype bf16 \
  --outfile "$WORK/$NAME-bf16.gguf"

echo "== quantize Q4_K_M"
"$LLAMA/build/bin/llama-quantize" "$WORK/$NAME-bf16.gguf" "$OUT_DIR/$NAME-q4_k_m.gguf" Q4_K_M

if [ "$SPM_FIX" = "0" ]; then
  # Qwen: drop the embedded Jinja chat template. With it, Ollama 0.40 renders from the GGUF
  # template instead of the Modelfile TEMPLATE, and on that /api/chat path it builds the JSON
  # grammar with the schema's keys sorted alphabetically, not in the contract's order the model
  # was trained on (template_roundtrip.py `check` caught it: same prompt tokens, other answers).
  "$VENV/bin/python" "$LLAMA/gguf-py/gguf/scripts/gguf_new_metadata.py" --force \
    --remove-metadata tokenizer.chat_template "$OUT_DIR/$NAME-q4_k_m.gguf" "$WORK/notpl.gguf"
  mv -f "$WORK/notpl.gguf" "$OUT_DIR/$NAME-q4_k_m.gguf"
fi

cp "$MODELFILE" "$OUT_DIR/Modelfile"
(cd "$OUT_DIR" && sha256sum "$NAME-q4_k_m.gguf" | tee "$NAME-q4_k_m.gguf.sha256")
ls -la "$OUT_DIR"
echo "intermediates (delete once the quantised model is verified): $WORK"
