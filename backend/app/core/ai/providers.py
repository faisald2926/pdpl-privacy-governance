"""LLM providers. Ollama runs locally on the host; `NullProvider` means rules-only.

Providers never log prompts or outputs, only task, model, timing and outcome.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
import structlog

log = structlog.get_logger(__name__)


class AiError(Exception):
    """Base class; `code` is a stable, translatable key."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class AiUnavailableError(AiError):
    """The provider could not be reached or refused the call (AI off, timeout, model missing)."""


class AiInvalidOutputError(AiError):
    """The model answered, but not with a JSON object matching the task's schema."""


@dataclass(frozen=True)
class ModelInfo:
    name: str
    size_bytes: int | None
    family: str | None
    parameter_size: str | None
    quantization: str | None


@dataclass(frozen=True)
class ProviderHealth:
    connected: bool
    error: str | None = None


class LLMProvider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def base_url(self) -> str | None: ...

    def generate_json(
        self,
        task: str,
        prompt: str,
        schema: Mapping[str, Any],
        model: str,
        timeout: float,
        *,
        system: str | None = None,
    ) -> dict[str, Any]: ...

    def list_models(self) -> list[ModelInfo]: ...

    def health(self) -> ProviderHealth: ...


class NullProvider:
    """AI switched off: every call is unavailable and the engine runs rules-only."""

    name = "none"
    base_url = None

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
        raise AiUnavailableError("ai_disabled")

    def list_models(self) -> list[ModelInfo]:
        return []

    def health(self) -> ProviderHealth:
        return ProviderHealth(connected=False, error="ai_disabled")


class OllamaProvider:
    """Ollama's HTTP API: `/api/tags` for models and `/api/chat` with a JSON-schema `format`."""

    name = "ollama"

    def __init__(
        self,
        base_url: str,
        *,
        health_timeout: float = 3.0,
        keep_alive: str = "10m",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._health_timeout = health_timeout
        self._keep_alive = keep_alive
        self._transport = transport

    @property
    def base_url(self) -> str:
        return self._base_url

    def _client(self, timeout: float) -> httpx.Client:
        return httpx.Client(base_url=self._base_url, timeout=timeout, transport=self._transport)

    def list_models(self) -> list[ModelInfo]:
        try:
            with self._client(self._health_timeout) as client:
                response = client.get("/api/tags")
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AiUnavailableError("ai_unreachable") from exc
        models: list[ModelInfo] = []
        for item in payload.get("models", []):
            details = item.get("details") or {}
            models.append(
                ModelInfo(
                    name=str(item.get("name", "")),
                    size_bytes=item.get("size"),
                    family=details.get("family"),
                    parameter_size=details.get("parameter_size"),
                    quantization=details.get("quantization_level"),
                )
            )
        return models

    def health(self) -> ProviderHealth:
        try:
            with self._client(self._health_timeout) as client:
                client.get("/api/version").raise_for_status()
        except httpx.HTTPError:
            return ProviderHealth(connected=False, error="ai_unreachable")
        return ProviderHealth(connected=True)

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
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": prompt})
        body = {
            "model": model,
            "messages": messages,
            "stream": False,
            "think": False,
            "format": dict(schema),
            "keep_alive": self._keep_alive,
            "options": {"temperature": 0},
        }
        started = time.monotonic()
        response = self._post_with_retry(task, model, body, timeout)
        try:
            content = response.json()["message"]["content"]
            output = json.loads(content)
        except (ValueError, KeyError, TypeError) as exc:
            log.warning("ai_invalid_output", task=task, model=model)
            raise AiInvalidOutputError("ai_invalid_output") from exc
        if not isinstance(output, dict):
            log.warning("ai_invalid_output", task=task, model=model)
            raise AiInvalidOutputError("ai_invalid_output")
        log.info("ai_call", task=task, model=model, ms=round((time.monotonic() - started) * 1000))
        return output

    def _post_with_retry(
        self, task: str, model: str, body: dict[str, Any], timeout: float
    ) -> httpx.Response:
        """One retry on transport errors and 5xx; 4xx (e.g. unknown model) fails at once."""
        for attempt in (1, 2):
            try:
                with self._client(timeout) as client:
                    response = client.post("/api/chat", json=body)
            except httpx.TimeoutException:
                error = "ai_timeout"
            except httpx.TransportError:
                error = "ai_unreachable"
            else:
                if response.status_code == 404:
                    raise AiUnavailableError("ai_model_not_found")
                if response.is_success:
                    return response
                if response.status_code < 500:
                    raise AiUnavailableError("ai_request_rejected")
                error = "ai_server_error"
            log.warning("ai_call_failed", task=task, model=model, attempt=attempt, error=error)
        raise AiUnavailableError(error)


def build_provider(provider: str, base_url: str) -> LLMProvider:
    return OllamaProvider(base_url) if provider == "ollama" else NullProvider()
