# Shared locations for the fine-tuning scripts (sourced, not run). Override any of them in the
# environment. Large files (base weights, the HF cache, runs, merged weights, GGUF files) go
# under MIZAN_FT_CACHE, which should be on a drive with room: WSL's own ext4 disk lives on C:
# and never shrinks. Small, rebuildable tools (the venv, llama.cpp) stay under ~/mizan-ft.
MIZAN_FT_CACHE="${MIZAN_FT_CACHE:-/mnt/s/mizan-ft-cache}"
VENV="${VENV:-$HOME/mizan-ft/.venv}"
LLAMA="${LLAMA:-$HOME/mizan-ft/tools/llama.cpp}"
export HF_HOME="${HF_HOME:-$MIZAN_FT_CACHE/hf}"
ALLAM_BASE="${ALLAM_BASE:-$MIZAN_FT_CACHE/models/ALLaM-7B-Instruct-preview}"
QWEN_BASE="${QWEN_BASE:-$MIZAN_FT_CACHE/models/Qwen3-4B-Instruct-2507}"
RUNS="${RUNS:-$MIZAN_FT_CACHE/runs}"
OLLAMA_DIR="${OLLAMA_DIR:-$MIZAN_FT_CACHE/ollama}"  # Q4_K_M files + Modelfiles for `ollama create`
