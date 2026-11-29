"""A disk-cached labeler for any Ollama model name.

Requests go through the platform's own path (core `OllamaProvider` -> `ProviderLabeler`, the
prompt contract in `discovery/ai/prompt.py`), so the harness measures what a scan does. A
recording transport keeps Ollama's raw answer and token counts. Answers are cached under
`.cache/llm/<model>/<prompt-hash>.json`; the hash covers the messages, the response schema
and the prompt-contract version, so a changed prompt is a cache miss. Invalid answers are
cached too (re-runs are deterministic); timeouts and connection errors are not.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from app.core.ai.providers import AiInvalidOutputError, AiUnavailableError, OllamaProvider
from app.modules.discovery.ai.calibration import slug
from app.modules.discovery.ai.hybrid import is_given_name
from app.modules.discovery.ai.labeler import ProviderLabeler
from app.modules.discovery.ai.prompt import (
    PROMPT_VERSION,
    ColumnAiLabel,
    ColumnInput,
    TableContext,
    build_messages,
    parse_response,
    prompt_hash,
    response_schema,
)
from discovery_eval.datasets import CACHE

LLM_CACHE = CACHE / "llm"


class RecordingTransport(httpx.BaseTransport):
    """Passes requests through and remembers the last `/api/chat` answer."""

    def __init__(self) -> None:
        self._inner = httpx.HTTPTransport()
        self.last: dict[str, Any] | None = None

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._inner.handle_request(request)
        if request.url.path.endswith("/api/chat"):
            response.read()
            try:
                self.last = response.json()
            except ValueError:
                self.last = {"raw": response.text[:2000]}
        return response

    def close(self) -> None:
        """The provider opens a client per call; keep the pool alive between calls."""

    def shutdown(self) -> None:
        self._inner.close()


@dataclass
class CallLog:
    cached: int = 0
    fresh: int = 0
    unavailable: int = 0
    invalid: int = 0
    latencies: list[float] = field(default_factory=list)  # original generation time per call
    prompt_tokens: list[int] = field(default_factory=list)
    answer_tokens: list[int] = field(default_factory=list)

    def reset(self) -> None:
        self.cached = self.fresh = self.unavailable = self.invalid = 0
        self.latencies, self.prompt_tokens, self.answer_tokens = [], [], []


class CachingLabeler:
    def __init__(
        self,
        model: str,
        *,
        base_url: str = "http://localhost:11434",
        timeout_s: float = 180.0,
        keep_alive: str = "1m",
        cache_dir: Path = LLM_CACHE,
        offline: bool = False,
    ) -> None:
        self._model = model
        self.transport = RecordingTransport()
        provider = OllamaProvider(base_url, keep_alive=keep_alive, transport=self.transport)
        self.inner = ProviderLabeler(provider, model, timeout_s=timeout_s, is_name=is_given_name)
        self.directory = cache_dir / slug(model)
        self.offline = offline  # cache only: a miss counts as unavailable
        self.log = CallLog()
        self.second: CachingLabeler | None = None  # the plan's second opinion (runner.decide)
        self._options = {
            "base_url": base_url,
            "timeout_s": timeout_s,
            "keep_alive": keep_alive,
            "cache_dir": cache_dir,
            "offline": offline,
        }

    def sibling(self, model: str) -> CachingLabeler:
        """Another model with the same server, cache and offline setting (a second opinion)."""
        return CachingLabeler(model, **self._options)  # type: ignore[arg-type]

    @property
    def model(self) -> str:
        return self._model

    def _entry_path(self, table: TableContext, columns: Sequence[ColumnInput]) -> Path:
        messages = build_messages(table, columns, is_name=is_given_name)
        return self.directory / f"{prompt_hash(messages, response_schema(columns))}.json"

    def _generate(self, path: Path, table: TableContext, columns: Sequence[ColumnInput]) -> None:
        started = time.monotonic()
        self.transport.last = None
        error: str | None = None
        try:
            self.inner.label(table, columns)
        except AiInvalidOutputError as exc:
            error = exc.code
        seconds = time.monotonic() - started
        answer = self.transport.last or {}
        entry = {
            "model": self._model,
            "prompt_version": PROMPT_VERSION,
            "response": (answer.get("message") or {}).get("content"),
            "error": error,
            "latency_s": round(seconds, 3),
            "prompt_tokens": answer.get("prompt_eval_count"),
            "answer_tokens": answer.get("eval_count"),
            "done_reason": answer.get("done_reason"),
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(entry, ensure_ascii=False, indent=1), encoding="utf-8")
        self.log.fresh += 1

    def label(self, table: TableContext, columns: Sequence[ColumnInput]) -> list[ColumnAiLabel]:
        path = self._entry_path(table, columns)
        if path.is_file():
            self.log.cached += 1
        elif self.offline:
            self.log.unavailable += 1
            raise AiUnavailableError("ai_cache_miss")
        else:
            try:
                self._generate(path, table, columns)
            except AiUnavailableError:
                self.log.unavailable += 1
                raise
        entry = json.loads(path.read_text(encoding="utf-8"))
        self.log.latencies.append(float(entry.get("latency_s") or 0.0))
        if entry.get("prompt_tokens"):
            self.log.prompt_tokens.append(int(entry["prompt_tokens"]))
        if entry.get("answer_tokens"):
            self.log.answer_tokens.append(int(entry["answer_tokens"]))
        labels = parse_response(entry.get("response") or "", columns)
        if entry.get("error") or not labels:
            self.log.invalid += 1
            raise AiInvalidOutputError(entry.get("error") or "ai_invalid_output")
        return labels
