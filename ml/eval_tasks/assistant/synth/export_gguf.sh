#!/usr/bin/env bash
# Export the assistant's adapter (WSL): merge -> HF bf16 -> GGUF bf16 -> GGUF Q4_K_M, then put
# the Q4_K_M file and its Modelfile where Ollama (Windows host) can read them.
#   bash ml/eval_tasks/assistant/synth/export_gguf.sh a1
# Then on Windows, in $OLLAMA_DIR/mizan-assistant-ft: ollama create mizan-assistant-ft:4b-q4km -f Modelfile
# Same pipeline as ml/finetune/export_gguf.sh (PROFILE=qwen3); the merged weights and the bf16
# GGUF are intermediates to delete once the quantised model is verified.
set -euo pipefail
RUN="${1:-a1}"
REPO="$(cd "$(dirname "$0")/../../../.." && pwd)"
# shellcheck source=ml/finetune/paths.sh
source "$REPO/ml/finetune/paths.sh"
BASE="${BASE:-$QWEN_BASE}"
NAME="mizan-assistant-ft-4b"
ADAPTER="${ADAPTER:-$RUNS/$RUN/adapter}"
OUT_DIR="${OUT_DIR:-$OLLAMA_DIR/mizan-assistant-ft}"
WORK="$MIZAN_FT_CACHE/export/$RUN"
MERGED="$WORK/merged"
mkdir -p "$WORK" "$OUT_DIR"
cd "$MIZAN_FT_CACHE"

echo "== merge $ADAPTER"
"$VENV/bin/python" "$REPO/ml/finetune/merge_lora.py" --base "$BASE" --adapter "$ADAPTER" --out "$MERGED"

echo "== convert to GGUF (bf16)"
"$VENV/bin/python" "$LLAMA/convert_hf_to_gguf.py" "$MERGED" --outtype bf16 \
  --outfile "$WORK/$NAME-bf16.gguf"

echo "== quantize Q4_K_M"
"$LLAMA/build/bin/llama-quantize" "$WORK/$NAME-bf16.gguf" "$OUT_DIR/$NAME-q4_k_m.gguf" Q4_K_M

# No embedded Jinja template: the assistant renders Qwen's template itself and calls
# /api/generate with raw: true; `ollama run` uses the Modelfile's plain template.
"$VENV/bin/python" "$LLAMA/gguf-py/gguf/scripts/gguf_new_metadata.py" --force \
  --remove-metadata tokenizer.chat_template "$OUT_DIR/$NAME-q4_k_m.gguf" "$WORK/notpl.gguf"
mv -f "$WORK/notpl.gguf" "$OUT_DIR/$NAME-q4_k_m.gguf"

cp "$REPO/ml/eval_tasks/assistant/synth/Modelfile.assistant" "$OUT_DIR/Modelfile"
(cd "$OUT_DIR" && sha256sum "$NAME-q4_k_m.gguf" | tee "$NAME-q4_k_m.gguf.sha256")
ls -la "$OUT_DIR"
echo "intermediates (delete once the quantised model is verified): $WORK"
