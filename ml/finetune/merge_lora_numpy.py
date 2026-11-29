"""Merge a LoRA adapter into bf16 safetensors with numpy only (Phase 8, Windows fallback).

    python ml/finetune/merge_lora_numpy.py --base <HF base dir> --adapter <adapter dir> --out <dir>

The WSL pipeline (`merge_lora.py`, torch + peft) does the same merge; this script exists
because WSL was unavailable during Phase 8. For every LoRA target weight W (bf16, out x in):
W' = W + (alpha / r) * B @ A, computed in float32 and rounded back to bf16 (nearest even).
The shards are copied and patched in place (same shapes, dtypes and offsets); config and
tokenizer files are copied, and the Jinja chat template is removed from the tokenizer config
so that a GGUF built from the output carries none (Ollama must use the Modelfile TEMPLATE,
docs/finetuning.md). Only the standard library and numpy.
"""

from __future__ import annotations

import argparse
import json
import shutil
import struct
from pathlib import Path

import numpy as np

DTYPES = {"BF16": np.uint16, "F32": np.float32, "F16": np.float16}


def header(path: Path) -> tuple[dict, int]:
    with path.open("rb") as fh:
        n = struct.unpack("<Q", fh.read(8))[0]
        meta = json.loads(fh.read(n))
    return meta, 8 + n


def to_f32(raw: bytes, dtype: str, shape: list[int]) -> np.ndarray:
    if dtype == "BF16":
        u = np.frombuffer(raw, dtype=np.uint16).astype(np.uint32) << 16
        return u.view(np.float32).reshape(shape)
    return np.frombuffer(raw, dtype=DTYPES[dtype]).astype(np.float32).reshape(shape)


def to_bf16(x: np.ndarray) -> bytes:
    u = np.ascontiguousarray(x, dtype=np.float32).view(np.uint32)
    rounded = (u + (((u >> 16) & 1) + 0x7FFF)) >> 16
    return rounded.astype(np.uint16).tobytes()


def load_adapter(adapter: Path) -> tuple[dict[str, tuple[np.ndarray, np.ndarray]], float]:
    config = json.loads((adapter / "adapter_config.json").read_text(encoding="utf-8"))
    if config.get("use_rslora") or config.get("use_dora"):
        raise SystemExit("rsLoRA/DoRA adapters are not supported here")
    scale = float(config["lora_alpha"]) / float(config["r"])
    path = adapter / "adapter_model.safetensors"
    meta, start = header(path)
    tensors: dict[str, dict[str, np.ndarray]] = {}
    with path.open("rb") as fh:
        for key, info in meta.items():
            if key == "__metadata__":
                continue
            fh.seek(start + info["data_offsets"][0])
            raw = fh.read(info["data_offsets"][1] - info["data_offsets"][0])
            base_key = key.replace("base_model.model.", "", 1)
            part = "A" if ".lora_A." in base_key else "B"
            target = base_key.replace(".lora_A.weight", ".weight").replace(".lora_B.weight", ".weight")
            tensors.setdefault(target, {})[part] = to_f32(raw, info["dtype"], info["shape"])
    return {k: (v["A"], v["B"]) for k, v in tensors.items()}, scale


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--adapter", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    base, out = Path(args.base), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    lora, scale = load_adapter(Path(args.adapter))
    merged = 0
    for f in sorted(base.iterdir()):
        if f.suffix == ".safetensors":
            dest = out / f.name
            shutil.copyfile(f, dest)
            meta, start = header(dest)
            with dest.open("r+b") as fh:
                for key, info in meta.items():
                    if key not in lora:
                        continue
                    if info["dtype"] != "BF16":
                        raise SystemExit(f"{key}: expected BF16, got {info['dtype']}")
                    lo, hi = info["data_offsets"]
                    fh.seek(start + lo)
                    w = to_f32(fh.read(hi - lo), "BF16", info["shape"])
                    a, b = lora[key]
                    w += scale * (b @ a)
                    fh.seek(start + lo)
                    fh.write(to_bf16(w))
                    merged += 1
        elif f.name == "tokenizer_config.json":
            config = json.loads(f.read_text(encoding="utf-8"))
            config.pop("chat_template", None)
            (out / f.name).write_text(json.dumps(config, indent=2), encoding="utf-8")
        elif f.is_file():
            shutil.copyfile(f, out / f.name)
    if merged != len(lora):
        raise SystemExit(f"merged {merged} of {len(lora)} adapted weights")
    print(f"merged {merged} weights (scale {scale}) into {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
