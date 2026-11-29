"""Merge the trained LoRA adapter into the bf16 base weights, one shard at a time (WSL).

    $VENV/bin/python ml/finetune/merge_lora.py --base "$ALLAM_BASE" \
        --adapter "$RUNS/r1/adapter" --out "$MIZAN_FT_CACHE/export/r1/merged"   # export_gguf.sh

W' = W + (alpha / r) * B @ A for every adapted projection, computed in float32 and stored in
the base dtype (bfloat16). Memory stays at about one shard (5 GB), so it fits WSL's RAM where
loading the whole 7B model in 16 bit would not. Configs, tokenizer files and the licence
are copied from the base checkpoint, so the merged folder is a plain HF checkpoint for
llama.cpp's `convert_hf_to_gguf.py` (ALLaM-7B in Phase 5, Qwen3-4B in Phase 5b).
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import torch
from safetensors import safe_open
from safetensors.torch import save_file

# Everything but the weights is copied from the base: configs, tokenizer files, licence.
COPY_SUFFIXES = (".json", ".txt", ".model", ".md", ".jinja")
COPY_NAMES = ("LICENSE",)


def load_adapter(directory: Path) -> tuple[dict[str, tuple[torch.Tensor, torch.Tensor]], float]:
    config = json.loads((directory / "adapter_config.json").read_text())
    if config.get("use_dora") or config.get("use_rslora"):
        raise SystemExit("DoRA / rsLoRA adapters are not handled by this merge")
    scale = float(config["lora_alpha"]) / float(config["r"])
    pairs: dict[str, dict[str, torch.Tensor]] = {}
    with safe_open(str(directory / "adapter_model.safetensors"), framework="pt") as handle:
        for key in handle.keys():  # noqa: SIM118 - safe_open has no __iter__
            # base_model.model.model.layers.0.self_attn.q_proj.lora_A.weight
            stem, _, part = key.rpartition(".lora_")
            target = stem.removeprefix("base_model.model.") + ".weight"
            pairs.setdefault(target, {})[part.split(".")[0]] = handle.get_tensor(key)
    out = {}
    for target, parts in pairs.items():
        if set(parts) != {"A", "B"}:
            raise SystemExit(f"incomplete LoRA pair for {target}: {sorted(parts)}")
        out[target] = (parts["A"], parts["B"])
    return out, scale


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True, help="the base checkpoint (bf16 safetensors)")
    parser.add_argument("--adapter", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    base, adapter, out = (Path(p).expanduser() for p in (args.base, args.adapter, args.out))
    out.mkdir(parents=True, exist_ok=True)
    lora, scale = load_adapter(adapter)
    index = json.loads((base / "model.safetensors.index.json").read_text())
    shards = sorted(set(index["weight_map"].values()))
    merged = 0
    max_delta = 0.0
    for shard in shards:
        tensors: dict[str, torch.Tensor] = {}
        with safe_open(str(base / shard), framework="pt") as handle:
            metadata = handle.metadata()
            for key in handle.keys():  # noqa: SIM118
                weight = handle.get_tensor(key)
                if key in lora:
                    a, b = lora[key]
                    delta = scale * (b.float() @ a.float())
                    max_delta = max(max_delta, float(delta.abs().max()))
                    weight = (weight.float() + delta).to(weight.dtype)
                    merged += 1
                tensors[key] = weight.contiguous()
        save_file(tensors, str(out / shard), metadata=metadata or {"format": "pt"})
        print(f"{shard}: {len(tensors)} tensors", flush=True)
        del tensors
    if merged != len(lora):
        raise SystemExit(f"merged {merged} of {len(lora)} adapted weights")
    for path in sorted(base.iterdir()):
        if path.is_file() and (path.suffix in COPY_SUFFIXES or path.name in COPY_NAMES):
            shutil.copy2(path, out / path.name)
    report = {"merged_weights": merged, "scale": scale, "max_abs_delta": round(max_delta, 6)}
    (out / "merge_report.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
