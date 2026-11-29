#!/usr/bin/env bash
# Download a base model from its official Hugging Face repository into MIZAN_FT_CACHE/models
# (paths.sh; the HF cache goes to $HF_HOME there too, never into WSL's ext4 disk on C:).
#   bash ml/finetune/download_base.sh                                  # Qwen/Qwen3-4B-Instruct-2507
#   bash ml/finetune/download_base.sh <org>/<repo>
set -euo pipefail
REPO_ID="${1:-Qwen/Qwen3-4B-Instruct-2507}"
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=ml/finetune/paths.sh
source "$REPO/ml/finetune/paths.sh"
DEST="$MIZAN_FT_CACHE/models/${REPO_ID##*/}"
mkdir -p "$DEST" "$HF_HOME"
"$VENV/bin/python" - "$REPO_ID" "$DEST" <<'PY'
import sys
from huggingface_hub import snapshot_download

repo, dest = sys.argv[1], sys.argv[2]
path = snapshot_download(
    repo_id=repo,
    local_dir=dest,
    allow_patterns=["*.json", "*.safetensors", "*.txt", "*.model", "LICENSE*", "README*"],
)
print(path)
PY
ls -la "$DEST"
du -sh "$DEST"
