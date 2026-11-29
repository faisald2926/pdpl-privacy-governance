#!/usr/bin/env bash
# Control for the diagnostics (WSL): the *untrained* base, exported exactly like the fine-tuned
# model (same converter, tokenizer setting, Q4_K_M and Modelfile), so "base vs fine-tuned" is
# not confounded by another quantisation or template.
#   bash ml/finetune/export_base_gguf.sh                    # Phase 5: ALLaM-7B
#   PROFILE=qwen3 bash ml/finetune/export_base_gguf.sh      # Phase 8: Qwen3-4B-Instruct-2507
# Locations come from paths.sh (ALLAM_BASE, QWEN_BASE, MIZAN_FT_CACHE); OUT_DIR defaults to
# $OLLAMA_DIR/allam-base or $OLLAMA_DIR/qwen3-base. Then on Windows, in OUT_DIR:
#   ollama create allam-base:7b-q4km -f Modelfile   |   ollama create qwen3-base:4b-q4km -f Modelfile
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=ml/finetune/paths.sh
source "$REPO/ml/finetune/paths.sh"
if [ "${PROFILE:-allam}" = "qwen3" ]; then
  BASE="${BASE:-$QWEN_BASE}"
  WORK="$MIZAN_FT_CACHE/export/base-qwen3"
  NAME="qwen3-base-4b"
  OUT_DIR="${OUT_DIR:-$OLLAMA_DIR/qwen3-base}"
  mkdir -p "$WORK/hf" "$OUT_DIR"
  for f in "$BASE"/*; do ln -sf "$f" "$WORK/hf/$(basename "$f")"; done
  cd "$MIZAN_FT_CACHE"
  "$VENV/bin/python" "$LLAMA/convert_hf_to_gguf.py" "$WORK/hf" --outtype bf16 \
    --outfile "$WORK/$NAME-bf16.gguf"
  "$LLAMA/build/bin/llama-quantize" "$WORK/$NAME-bf16.gguf" "$WORK/$NAME-tpl.gguf" Q4_K_M
  # As for the fine-tuned Qwen: no embedded chat template, so Ollama uses the Modelfile's.
  "$VENV/bin/python" "$LLAMA/gguf-py/gguf/scripts/gguf_new_metadata.py" --force \
    --remove-metadata tokenizer.chat_template "$WORK/$NAME-tpl.gguf" "$OUT_DIR/$NAME-q4_k_m.gguf"
  rm -rf "$WORK"
  {
    echo "# Ollama model: qwen3-base:4b-q4km. Diagnostic control: Qwen3-4B-Instruct-2507, untrained,"
    echo "# exported like mizan-qwen3-ft:4b-q4km. Build: ollama create qwen3-base:4b-q4km -f Modelfile"
    echo "FROM ./$NAME-q4_k_m.gguf"
    sed -n '/^# Qwen3-4B-Instruct-2507.s own chat template/,/^PARAMETER stop "<|endoftext|>"/p' \
      "$REPO/ml/finetune/Modelfile.qwen3"
    echo 'LICENSE """Qwen3-4B-Instruct-2507 (Qwen team, Alibaba Cloud), Apache License 2.0."""'
  } > "$OUT_DIR/Modelfile"
  ls -la "$OUT_DIR"
  exit 0
fi
BASE="${BASE:-$ALLAM_BASE}"
WORK="$MIZAN_FT_CACHE/export/base"
NAME="allam-base-7b"
OUT_DIR="${OUT_DIR:-$OLLAMA_DIR/allam-base}"
mkdir -p "$WORK/hf" "$OUT_DIR"
for f in config.json generation_config.json tokenizer.model model.safetensors.index.json \
         model-00001-of-00003.safetensors model-00002-of-00003.safetensors \
         model-00003-of-00003.safetensors; do
  ln -sf "$BASE/$f" "$WORK/hf/$f"
done
"$VENV/bin/python" "$REPO/ml/finetune/gguf_tokenizer_config.py" "$BASE" "$WORK/hf"
cd "$MIZAN_FT_CACHE"
"$VENV/bin/python" "$LLAMA/convert_hf_to_gguf.py" "$WORK/hf" --outtype bf16 \
  --outfile "$WORK/$NAME-bf16.gguf"
"$LLAMA/build/bin/llama-quantize" "$WORK/$NAME-bf16.gguf" "$OUT_DIR/$NAME-q4_k_m.gguf" Q4_K_M
rm -rf "$WORK"
# Same TEMPLATE and parameters as the fine-tuned model; header and licence for the base.
{
  echo "# Ollama model: allam-base:7b-q4km. Diagnostic control: ALLaM-7B-Instruct-preview, untrained,"
  echo "# exported like mizan-allam-ft:7b-q4km. Build: ollama create allam-base:7b-q4km -f Modelfile"
  echo "FROM ./$NAME-q4_k_m.gguf"
  sed -n '/^# ALLaM.s own chat template/,/^PARAMETER stop "\[INST\]"/p' "$REPO/ml/finetune/Modelfile"
  echo 'LICENSE """ALLaM-7B-Instruct-preview (SDAIA), Apache License 2.0 (per its model card)."""'
} > "$OUT_DIR/Modelfile"
ls -la "$OUT_DIR"
