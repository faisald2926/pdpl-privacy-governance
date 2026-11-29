"""The committed evaluation results (`eval_results/*.json`, written by `ml/eval`), shaped for
the "Model evaluation" page. Per-column rows stay on disk; the page gets metrics, intervals,
paired differences, confusion matrices, reliability bins, AI cost and the top misses.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

RESULTS_DIR = Path(__file__).with_name("eval_results")
DATASET_ORDER = ("gold_test", "shifa_clinic", "masar_fintech")


def _approach_order(item: dict[str, Any]) -> tuple[int, str]:
    return (0 if item.get("model") is None else 1, str(item.get("approach")))


@lru_cache(maxsize=1)
def _load(directory: Path, stamp: tuple[tuple[str, float], ...]) -> dict[str, Any]:
    files = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(directory.glob("*.json"))]
    files.sort(key=_approach_order)
    protocol: dict[str, Any] = next((f.get("protocol") or {} for f in files), {})
    names = [n for n in DATASET_ORDER if any(n in f.get("datasets", {}) for f in files)]
    approaches = []
    for f in files:
        blocks = {}
        for name, block in (f.get("datasets") or {}).items():
            if name not in DATASET_ORDER:
                continue
            blocks[name] = {k: v for k, v in block.items() if k != "rows"}
        approaches.append(
            {
                "approach": f.get("approach"),
                "model": f.get("model"),
                "mode": f.get("mode"),
                "prompt_version": f.get("prompt_version"),
                "generated_at": f.get("generated_at"),
                "datasets": blocks,
            }
        )
    datasets = [{"key": n, "columns": _columns(files, n)} for n in names]
    return {
        "available": bool(files),
        "protocol": protocol,
        "datasets": datasets,
        "approaches": approaches,
    }


def _columns(files: list[dict[str, Any]], name: str) -> int:
    return max(int((f.get("datasets") or {}).get(name, {}).get("columns", 0)) for f in files)


def evaluation_results(directory: Path = RESULTS_DIR) -> dict[str, Any]:
    if not directory.is_dir():
        return {"available": False, "protocol": {}, "datasets": [], "approaches": []}
    stamp = tuple((p.name, p.stat().st_mtime) for p in sorted(directory.glob("*.json")))
    return _load(directory, stamp)
