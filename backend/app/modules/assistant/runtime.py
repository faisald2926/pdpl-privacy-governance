"""Runtime wiring: the `assistant.chat` AI task, model choice, AI health and module settings."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.core.ai.tasks import AiTask, ai_tasks
from app.core.config import Settings
from app.core.i18n import l10n
from app.core.settings_store import get_value, load_platform_settings, set_value
from app.modules.assistant.agent import Limits
from app.modules.assistant.llm import ChatModel, chat_model_for

# Round 4 (docs/evaluation-assistant.md): on the same 84 fresh questions the fine-tuned 4B answered
# 71.4% correctly against 61.9% for qwen3:8b, and faster (median 2.65 s against 3.13 s). Its weights
# are built locally (ml/finetune), not pulled, so when it is not installed and no model was chosen
# explicitly, the assistant uses FALLBACK_MODEL.
DEFAULT_MODEL = "mizan-assistant-ft:4b-q4km"
FALLBACK_MODEL = "qwen3:8b"
SETTINGS_KEY = "assistant.settings"
HEALTH_TTL_S = 30.0


class ChatAnswer(BaseModel):
    """Contract of `assistant.chat`: a markdown answer (citations are added by code)."""

    answer: str


CHAT_TASK = ai_tasks.register(
    AiTask(
        key="assistant.chat",
        module="assistant",
        name=l10n("Assistant answers", "إجابات المساعد"),
        default_model=DEFAULT_MODEL,
        output=ChatAnswer,
    )
)


class AssistantSettings(BaseModel):
    """Module settings (core_settings key `assistant.settings`), edited by an administrator."""

    # None: follow the platform's samples retention period (30 days by default).
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    max_steps: int = Field(default=6, ge=2, le=10)
    time_budget_s: int = Field(default=90, ge=15, le=300)


def load_settings(session: Session) -> AssistantSettings:
    stored = get_value(session, SETTINGS_KEY) or {}
    try:
        return AssistantSettings.model_validate(stored)
    except ValidationError:
        return AssistantSettings()


def save_settings(session: Session, value: AssistantSettings, *, updated_by: Any) -> None:
    set_value(session, SETTINGS_KEY, value.model_dump(), updated_by=updated_by)


def retention_days(session: Session, settings: Settings) -> int:
    own = load_settings(session).retention_days
    if own is not None:
        return own
    return load_platform_settings(session, settings).retention.samples_days


def limits(session: Session, settings: Settings) -> Limits:
    own = load_settings(session)
    ai = load_platform_settings(session, settings).ai
    return Limits(
        max_steps=own.max_steps,
        time_budget_s=float(own.time_budget_s),
        call_timeout_s=min(float(ai.timeout_s), float(own.time_budget_s)),
    )


# ---------------------------------------------------------------- the model
ModelFactory = Callable[[str, str], ChatModel]


def _ollama(base_url: str, model: str) -> ChatModel:
    # The fine-tuned assistant models get the client that renders their training format.
    return chat_model_for(base_url, model)


_factory: ModelFactory = _ollama


def set_model_factory(factory: ModelFactory | None) -> None:
    """Test seam: build chat models with `factory(base_url, model)` (None restores Ollama)."""
    global _factory  # noqa: PLW0603 - a deliberate, documented seam
    _factory = factory or _ollama


def _has(model: str, names: set[str]) -> bool:
    return model in names or f"{model}:latest" in names


_tags_lock = threading.Lock()
_tags: dict[str, tuple[float, set[str] | None]] = {}


def _installed(base_url: str) -> set[str] | None:
    """Names of the models Ollama has installed (None if unreachable). Cached for 30 s."""
    now = time.monotonic()
    with _tags_lock:
        cached = _tags.get(base_url)
        if cached and now - cached[0] < HEALTH_TTL_S:
            return cached[1]
    names: set[str] | None
    try:
        with httpx.Client(base_url=base_url, timeout=2.0) as client:
            response = client.get("/api/tags")
            response.raise_for_status()
            names = {str(m.get("name", "")) for m in response.json().get("models", [])}
    except (httpx.HTTPError, ValueError):
        names = None
    with _tags_lock:
        _tags[base_url] = (now, names)
    return names


def pick_model(chosen: str | None, installed: set[str] | None) -> str:
    """The model chosen in the AI settings; else the default, or the fallback when the default
    is not installed but the fallback is (`installed` None = unknown: keep the default)."""
    if chosen:
        return chosen
    fallback = (
        installed is not None
        and not _has(DEFAULT_MODEL, installed)
        and _has(FALLBACK_MODEL, installed)
    )
    return FALLBACK_MODEL if fallback else DEFAULT_MODEL


def model_name(session: Session, settings: Settings) -> str:
    ai = load_platform_settings(session, settings).ai
    chosen = ai.models.get(CHAT_TASK.key)
    if chosen or ai.provider != "ollama":
        return pick_model(chosen, None)
    return pick_model(None, _installed(ai.base_url))


def chat_model(session: Session, settings: Settings) -> tuple[ChatModel | None, str | None]:
    """(model, None) when AI is on, else (None, reason). Reachability is found out on call."""
    ai = load_platform_settings(session, settings).ai
    if ai.provider != "ollama":
        return None, "ai_disabled"
    return _factory(ai.base_url, model_name(session, settings)), None


# ---------------------------------------------------------------- health (cached)
_health_lock = threading.Lock()
_health: dict[str, tuple[float, str | None]] = {}


def ai_problem(session: Session, settings: Settings) -> str | None:
    """None when the chat model looks usable; else a reason key. Cached for 30 s."""
    ai = load_platform_settings(session, settings).ai
    if ai.provider != "ollama":
        return "ai_disabled"
    model = model_name(session, settings)
    key = f"{ai.base_url}|{model}"
    now = time.monotonic()
    with _health_lock:
        cached = _health.get(key)
        if cached and now - cached[0] < HEALTH_TTL_S:
            return cached[1]
    problem: str | None
    try:
        with httpx.Client(base_url=ai.base_url, timeout=2.0) as client:
            response = client.get("/api/tags")
            response.raise_for_status()
            names = {str(m.get("name", "")) for m in response.json().get("models", [])}
        problem = None if _has(model, names) else "ai_model_not_found"
    except (httpx.HTTPError, ValueError):
        problem = "ai_unreachable"
    with _health_lock:
        _health[key] = (now, problem)
    return problem


def reset_health_cache() -> None:
    with _health_lock:
        _health.clear()
