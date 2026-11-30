"""Streaming chat with tool calling against the local Ollama server.

The core `LLMProvider` only does one-shot JSON generation, so the assistant talks to Ollama's
`/api/chat` itself, with the same base URL, provider switch and per-task model choice from the
platform settings. Thinking is disabled (`think: false`) and the temperature is 0. Like the core
provider, nothing here logs prompts or outputs: only the model, timing and the outcome.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
import structlog

from app.core.ai.providers import AiInvalidOutputError, AiUnavailableError

log = structlog.get_logger(__name__)

_THINK = re.compile(r"<think>.*?</think>\s*", re.DOTALL)


class ChatCancelledError(Exception):
    """The person pressed Stop (or left): the stream was closed."""


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]


@dataclass
class ModelTurn:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int | None = None
    output_tokens: int | None = None


DeltaFn = Callable[[str], None]


class ChatModel(Protocol):
    @property
    def name(self) -> str: ...

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        on_delta: DeltaFn,
        cancel: threading.Event,
        timeout: float,
    ) -> ModelTurn: ...


def strip_thinking(text: str) -> str:
    return _THINK.sub("", text).strip()


class OllamaChatModel:
    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        keep_alive: str = "5m",
        num_ctx: int = 8192,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._keep_alive = keep_alive
        self._num_ctx = num_ctx
        self._transport = transport

    @property
    def name(self) -> str:
        return self._model

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        on_delta: DeltaFn,
        cancel: threading.Event,
        timeout: float,
    ) -> ModelTurn:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "stream": True,
            "think": False,
            "keep_alive": self._keep_alive,
            "options": {"temperature": 0, "num_ctx": self._num_ctx},
        }
        if tools:
            body["tools"] = tools
        started = time.monotonic()
        deadline = started + timeout
        turn = ModelTurn()
        try:
            with (
                httpx.Client(
                    base_url=self._base_url,
                    timeout=httpx.Timeout(timeout, connect=3.0),
                    transport=self._transport,
                ) as client,
                client.stream("POST", "/api/chat", json=body) as response,
            ):
                if response.status_code == 404:
                    raise AiUnavailableError("ai_model_not_found")
                if response.status_code >= 500:
                    raise AiUnavailableError("ai_server_error")
                if not response.is_success:
                    raise AiUnavailableError("ai_request_rejected")
                for line in response.iter_lines():
                    if cancel.is_set():
                        raise ChatCancelledError
                    if time.monotonic() > deadline:
                        raise AiUnavailableError("ai_timeout")
                    if not line.strip():
                        continue
                    self._read_chunk(line, turn, on_delta)
                    if turn.output_tokens is not None:
                        break
        except httpx.TimeoutException as exc:
            log.warning("assistant_model_failed", model=self._model, error="ai_timeout")
            raise AiUnavailableError("ai_timeout") from exc
        except httpx.TransportError as exc:
            log.warning("assistant_model_failed", model=self._model, error="ai_unreachable")
            raise AiUnavailableError("ai_unreachable") from exc
        turn.content = strip_thinking(turn.content)
        log.info(
            "assistant_model_call",
            model=self._model,
            ms=round((time.monotonic() - started) * 1000),
            tool_calls=len(turn.tool_calls),
            prompt_tokens=turn.prompt_tokens,
            output_tokens=turn.output_tokens,
        )
        return turn

    @staticmethod
    def _read_chunk(line: str, turn: ModelTurn, on_delta: DeltaFn) -> None:
        try:
            chunk = json.loads(line)
        except ValueError as exc:
            raise AiInvalidOutputError("ai_invalid_output") from exc
        if not isinstance(chunk, dict):
            raise AiInvalidOutputError("ai_invalid_output")
        if chunk.get("error"):
            raise AiUnavailableError("ai_server_error")
        message = chunk.get("message") or {}
        delta = message.get("content") or ""
        if isinstance(delta, str) and delta:
            turn.content += delta
            on_delta(delta)
        for call in message.get("tool_calls") or []:
            function = call.get("function") if isinstance(call, dict) else None
            if not isinstance(function, dict) or not isinstance(function.get("name"), str):
                continue
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except ValueError:
                    arguments = {}
            turn.tool_calls.append(
                ToolCall(
                    name=function["name"],
                    arguments=arguments if isinstance(arguments, dict) else {},
                )
            )
        if chunk.get("done"):
            turn.prompt_tokens = chunk.get("prompt_eval_count")
            turn.output_tokens = chunk.get("eval_count") or 0


# Models whose chat format the assistant renders itself (see chat_format.py): the fine-tuned
# assistant models, trained on Qwen3's own tool-calling template.
RAW_FORMAT_PREFIXES = ("mizan-assistant-ft",)
_TOOL_START = "<tool_call>"


class RawToolChatModel(OllamaChatModel):
    """Same contract as `OllamaChatModel`, for a model trained on Qwen3's tool-calling template:
    the prompt is rendered by `chat_format.render` (byte for byte the training format) and sent
    to `/api/generate` with `raw: true`; `<tool_call>` blocks in the output become tool calls.
    Text that is turning into a tool call is not streamed to the person."""

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        on_delta: DeltaFn,
        cancel: threading.Event,
        timeout: float,
    ) -> ModelTurn:
        from app.modules.assistant import chat_format

        body: dict[str, Any] = {
            "model": self._model,
            "prompt": chat_format.render(messages, tools or None),
            "raw": True,
            "stream": True,
            "keep_alive": self._keep_alive,
            "options": {
                "temperature": 0,
                "num_ctx": self._num_ctx,
                "stop": [chat_format.END, "<|endoftext|>"],
            },
        }
        started = time.monotonic()
        deadline = started + timeout
        turn = ModelTurn()
        text: list[str] = []
        shown = 0

        def release() -> None:
            nonlocal shown
            joined = "".join(text)
            held = joined.lstrip()
            # Hold back while the output may still turn out to be a tool call.
            if held.startswith(_TOOL_START) or _TOOL_START.startswith(held):
                return
            if len(joined) > shown:
                on_delta(joined[shown:])
                shown = len(joined)

        try:
            with (
                httpx.Client(
                    base_url=self._base_url,
                    timeout=httpx.Timeout(timeout, connect=3.0),
                    transport=self._transport,
                ) as client,
                client.stream("POST", "/api/generate", json=body) as response,
            ):
                if response.status_code == 404:
                    raise AiUnavailableError("ai_model_not_found")
                if response.status_code >= 500:
                    raise AiUnavailableError("ai_server_error")
                if not response.is_success:
                    raise AiUnavailableError("ai_request_rejected")
                for line in response.iter_lines():
                    if cancel.is_set():
                        raise ChatCancelledError
                    if time.monotonic() > deadline:
                        raise AiUnavailableError("ai_timeout")
                    if not line.strip():
                        continue
                    if self._read_raw(line, text, turn):
                        break
                    release()
        except httpx.TimeoutException as exc:
            log.warning("assistant_model_failed", model=self._model, error="ai_timeout")
            raise AiUnavailableError("ai_timeout") from exc
        except httpx.TransportError as exc:
            log.warning("assistant_model_failed", model=self._model, error="ai_unreachable")
            raise AiUnavailableError("ai_unreachable") from exc
        content, calls = chat_format.parse("".join(text))
        turn.content = strip_thinking(content)
        turn.tool_calls = [ToolCall(name=name, arguments=args) for name, args in calls]
        if not turn.tool_calls and len(turn.content) > shown:
            on_delta(turn.content[shown:])  # a held-back answer that was not a tool call
        log.info(
            "assistant_model_call",
            model=self._model,
            ms=round((time.monotonic() - started) * 1000),
            tool_calls=len(turn.tool_calls),
            prompt_tokens=turn.prompt_tokens,
            output_tokens=turn.output_tokens,
        )
        return turn

    @staticmethod
    def _read_raw(line: str, text: list[str], turn: ModelTurn) -> bool:
        """One `/api/generate` chunk: appends its text; True when it is the last one."""
        try:
            chunk = json.loads(line)
        except ValueError as exc:
            raise AiInvalidOutputError("ai_invalid_output") from exc
        if not isinstance(chunk, dict):
            raise AiInvalidOutputError("ai_invalid_output")
        if chunk.get("error"):
            raise AiUnavailableError("ai_server_error")
        piece = chunk.get("response") or ""
        if isinstance(piece, str) and piece:
            text.append(piece)
        if chunk.get("done"):
            turn.prompt_tokens = chunk.get("prompt_eval_count")
            turn.output_tokens = chunk.get("eval_count") or 0
            return True
        return False


def chat_model_for(
    base_url: str, model: str, *, keep_alive: str = "5m", num_ctx: int = 8192
) -> OllamaChatModel:
    """The client for `model`: the raw-format one for the fine-tuned assistant models."""
    if model.startswith(RAW_FORMAT_PREFIXES):
        return RawToolChatModel(base_url, model, keep_alive=keep_alive, num_ctx=num_ctx)
    return OllamaChatModel(base_url, model, keep_alive=keep_alive, num_ctx=num_ctx)
