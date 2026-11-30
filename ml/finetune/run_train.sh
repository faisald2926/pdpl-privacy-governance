#!/usr/bin/env bash
# Training run (WSL). Usage, from the repo root inside WSL:
#   bash ml/finetune/run_train.sh r1                     # Phase 5: ALLaM-7B
#   PROFILE=qwen3 bash ml/finetune/run_train.sh q1       # Phase 5b: Qwen3-4B
# Locations come from paths.sh (MIZAN_FT_CACHE, ALLAM_BASE, QWEN_BASE, RUNS, VENV; or MODEL to
# point at any base). Runs in the background; log in $RUNS/<run>/train.out. Prerequisites:
# ml/finetune/data/{train,dev}.jsonl from build_dataset.py (Windows, backend env), the venv
# (unsloth, torch, transformers, peft, trl, bitsandbytes) and build-essential + python3-dev
# (Triton compiles a small CUDA helper at first use).
set -euo pipefail
RUN="${1:-r1}"
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=ml/finetune/paths.sh
source "$REPO/ml/finetune/paths.sh"
MAX_LEN="${MAX_LEN:-3072}"
EPOCHS="${EPOCHS:-2}"
# DATA: the folder with {train,dev}.jsonl (Phase 8 v2: DATA=$REPO/ml/finetune/data_v2a, with
# STATS=1 so the token lengths are measured with the model's own tokenizer).
DATA="${DATA:-$REPO/ml/finetune/data}"
if [ "${PROFILE:-allam}" = "qwen3" ]; then
  MODEL="${MODEL:-$QWEN_BASE}"
  # Phase 5b: the same 1,476 / 50 examples ALLaM was trained and scored on (selected at 3,072
  # ALLaM tokens); all of them fit in 3,072 Qwen tokens too, so no new selection.
  STATS="${STATS:-0}"
else
  MODEL="${MODEL:-$ALLAM_BASE}"
  STATS="${STATS:-1}"
fi
OUT="$RUNS/$RUN"
mkdir -p "$OUT"
# Unsloth writes its compiled kernels (unsloth_compiled_cache/) to the cwd: keep them out of
# the repo.
cd "$MIZAN_FT_CACHE"
if [ "$STATS" = "1" ]; then
  # Token lengths with the model's tokenizer; writes data/*.fit.jsonl (examples that fit).
  "$VENV/bin/python" "$REPO/ml/finetune/token_stats.py" --model "$MODEL" --data "$DATA" \
    --max-len "$MAX_LEN" > "$OUT/token_report.json" 2>/dev/null
fi
cp "$DATA/build_report.json" "$OUT/" 2>/dev/null || true
# RESUME=<checkpoint dir> continues an interrupted run (Phase 8, q2b): same arguments, the log
# is appended to, and the interrupted run's summary is kept as summary_interrupted.json.
EXTRA=()
if [ -n "${RESUME:-}" ]; then
  [ -f "$RESUME/optimizer.pt" ] || { echo "not a trainer checkpoint: $RESUME" >&2; exit 2; }
  [ -f "$OUT/summary.json" ] && cp -n "$OUT/summary.json" "$OUT/summary_interrupted.json"
  EXTRA=(--resume "$RESUME")
fi
setsid nohup "$VENV/bin/python" "$REPO/ml/finetune/train.py" --model "$MODEL" --data "$DATA" \
  --out "$OUT" --max-seq-len "$MAX_LEN" --epochs "$EPOCHS" \
  --rank 16 --alpha 32 --dropout 0 --lr 2e-4 --batch-size 1 --grad-accum 16 "${EXTRA[@]}" \
  >> "$OUT/train.out" 2>&1 &
PID=$!
sleep 10  # let it detach before this WSL session ends (or run train.py in the foreground)
echo "started $RUN (pid $PID), log: $OUT/train.out"
