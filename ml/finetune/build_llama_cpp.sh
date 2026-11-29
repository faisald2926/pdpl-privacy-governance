#!/usr/bin/env bash
# Build the two llama.cpp tools the export needs (CPU only): llama-quantize, llama-tokenize.
# Source: the official repository, tag v1.0.0 (2026-11-13), cloned to ~/mizan-ft/tools/llama.cpp.
set -euo pipefail
TOOLS="${TOOLS:-$HOME/mizan-ft/tools}"
TAG="${LLAMA_CPP_TAG:-v1.0.0}"
mkdir -p "$TOOLS"
if [ ! -d "$TOOLS/llama.cpp" ]; then
  git clone --depth 1 --branch "$TAG" https://github.com/ggml-org/llama.cpp.git "$TOOLS/llama.cpp"
fi
cd "$TOOLS/llama.cpp"
cmake -B build -DGGML_CUDA=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_SERVER=OFF \
  -DCMAKE_BUILD_TYPE=Release
cmake --build build -j"${JOBS:-2}" --target llama-quantize llama-tokenize
ls -la build/bin/llama-quantize build/bin/llama-tokenize
