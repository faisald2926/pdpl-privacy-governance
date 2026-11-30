#!/usr/bin/env bash
# Training run for the assistant's tool use (WSL). From the repo root inside WSL:
#   bash ml/eval_tasks/assistant/synth/run_train_tools.sh a1            # full run, background
#   MAX_STEPS=3 bash ml/eval_tasks/assistant/synth/run_train_tools.sh pilot   # memory/speed pilot
# Locations come from ml/finetune/paths.sh (MIZAN_FT_CACHE, QWEN_BASE, RUNS, VENV). Log:
# $RUNS/<run>/train.out. Data: synth/data/{train,dev}.jsonl from build_dataset.py (Windows).
set -euo pipefail
RUN="${1:-a1}"
REPO="$(cd "$(dirname "$0")/../../../.." && pwd)"
# shellcheck source=ml/finetune/paths.sh
source "$REPO/ml/finetune/paths.sh"
OUT="$RUNS/$RUN"
mkdir -p "$OUT"
cd "$MIZAN_FT_CACHE"  # Unsloth's compiled cache lands in the cwd, not in the repo
ARGS=(--model "${MODEL:-$QWEN_BASE}" --out "$OUT" --max-seq-len "${MAX_LEN:-7168}"
      --epochs "${EPOCHS:-1}" --max-steps "${MAX_STEPS:--1}" --eval-steps "${EVAL_STEPS:-32}")
if [ "${FOREGROUND:-0}" = "1" ]; then
  "$VENV/bin/python" "$REPO/ml/eval_tasks/assistant/synth/train_tools.py" "${ARGS[@]}" \
    > "$OUT/train.out" 2>&1
else
  setsid nohup "$VENV/bin/python" "$REPO/ml/eval_tasks/assistant/synth/train_tools.py" \
    "${ARGS[@]}" > "$OUT/train.out" 2>&1 &
  sleep 10
  echo "started $RUN, log: $OUT/train.out"
fi
