"""Shared pieces of the AI-task evaluations: paths, a disk cache in front of Ollama, metrics.

The cache key is sha256(model + system prompt + user prompt + JSON schema), so a changed prompt
or contract is a new entry; cached answers make every reported number reproducible without a
GPU (`--offline`). Responses are synthetic-scenario outputs only: no personal data.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.core.ai.providers import (  # noqa: E402
    AiError,
    AiInvalidOutputError,
    AiUnavailableError,
    LLMProvider,
    ModelInfo,
    OllamaProvider,
    ProviderHealth,
)

CACHE_DIR = Path(__file__).resolve().parent / "cache"
SCENARIOS = REPO / "data" / "scenarios"
MODELS = ("iKhalid/ALLaM:7b", "qwen3:8b")
OLLAMA_URL = "http://localhost:11434"
# Another agent shares the GPU: unload soon after our last call instead of the default 10m.
KEEP_ALIVE = "30s"


class CachingProvider:
    """An `LLMProvider` that answers from the disk cache, and calls `inner` on a miss (or raises
    `AiUnavailableError("not_cached")` when offline). Errors are cached too."""

    name = "ollama-cached"
    base_url = OLLAMA_URL

    def __init__(
        self, inner: LLMProvider | None, cache_dir: Path = CACHE_DIR, *, refresh: bool = False
    ) -> None:
        self.inner = inner
        self.cache_dir = cache_dir
        # refresh: ask the model again even on a hit and overwrite the entry (a live rerun).
        self.refresh = refresh and inner is not None
        self.hits = 0
        self.changed = 0
        self.misses = 0
        self.seconds: list[float] = []

    @staticmethod
    def key(model: str, system: str | None, prompt: str, schema: Mapping[str, Any]) -> str:
        payload = json.dumps(
            {"model": model, "system": system, "prompt": prompt, "schema": schema},
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def generate_json(
        self,
        task: str,
        prompt: str,
        schema: Mapping[str, Any],
        model: str,
        timeout: float,
        *,
        system: str | None = None,
    ) -> dict[str, Any]:
        key = self.key(model, system, prompt, schema)
        path = self.cache_dir / task / f"{key}.json"
        if path.is_file() and not self.refresh:
            self.hits += 1
            entry = json.loads(path.read_text(encoding="utf-8"))
        else:
            previous = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
            if self.inner is None:
                raise AiUnavailableError("not_cached")
            self.misses += 1
            entry = self._call(task, prompt, schema, model, timeout, system)
            if previous is not None and previous.get("output") != entry.get("output"):
                self.changed += 1  # a rerun that answered differently from the cached run
            path.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps(entry, ensure_ascii=False, indent=1) + "\n"
            path.write_text(text, encoding="utf-8", newline="\n")
        # Wall time of the original call (queueing behind other GPU users included).
        if isinstance(entry.get("seconds"), (int, float)):
            self.seconds.append(float(entry["seconds"]))
        if entry.get("ok"):
            return dict(entry["output"])
        if entry.get("invalid"):
            raise AiInvalidOutputError(entry["error"])
        raise AiUnavailableError(entry["error"])

    def _call(
        self,
        task: str,
        prompt: str,
        schema: Mapping[str, Any],
        model: str,
        timeout: float,
        system: str | None,
    ) -> dict[str, Any]:
        assert self.inner is not None  # noqa: S101 - checked by the caller
        started = time.monotonic()
        entry: dict[str, Any]
        try:
            output = self.inner.generate_json(task, prompt, schema, model, timeout, system=system)
            entry = {"ok": True, "output": output}
        except AiError as exc:
            invalid = isinstance(exc, AiInvalidOutputError)
            entry = {"ok": False, "error": exc.code, "invalid": invalid}
        elapsed = round(time.monotonic() - started, 2)
        return {"task": task, "model": model, "seconds": elapsed, **entry}

    def list_models(self) -> list[ModelInfo]:
        return self.inner.list_models() if self.inner else []

    def health(self) -> ProviderHealth:
        return self.inner.health() if self.inner else ProviderHealth(connected=False)


def provider(offline: bool, *, refresh: bool = False) -> CachingProvider:
    inner = None if offline else OllamaProvider(OLLAMA_URL, keep_alive=KEEP_ALIVE)
    return CachingProvider(inner, refresh=refresh)


def load_scenarios(folder: str) -> list[dict[str, Any]]:
    files = sorted((SCENARIOS / folder).glob("*.json"))
    return [json.loads(f.read_text(encoding="utf-8")) for f in files]


# ---------------------------------------------------------------------- metrics
@dataclass
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def add(self, predicted: set[str], expected: set[str]) -> None:
        self.tp += len(predicted & expected)
        self.fp += len(predicted - expected)
        self.fn += len(expected - predicted)

    def as_dict(self) -> dict[str, Any]:
        p = self.tp / (self.tp + self.fp) if self.tp + self.fp else None
        r = self.tp / (self.tp + self.fn) if self.tp + self.fn else None
        f1 = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
        return {
            "tp": self.tp,
            "fp": self.fp,
            "fn": self.fn,
            "precision": _r(p),
            "recall": _r(r),
            "f1": _r(f1),
        }


@dataclass
class PerField:
    counts: dict[str, Counts] = field(default_factory=dict)

    def add(self, predicted: Iterable[str], expected: Iterable[str]) -> None:
        pred, exp = set(predicted), set(expected)
        for unit in pred | exp:
            group = unit_group(unit)
            self.counts.setdefault(group, Counts()).add(pred & {unit}, exp & {unit})

    def as_dict(self) -> dict[str, Any]:
        return {k: self.counts[k].as_dict() for k in sorted(self.counts)}


def unit_group(unit: str) -> str:
    for sep in ("=", ":"):
        if sep in unit:
            return unit.split(sep, 1)[0]
    return unit


def _r(value: float | None) -> float | None:
    return None if value is None else round(value, 3)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
