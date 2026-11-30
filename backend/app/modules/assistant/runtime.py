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

DEFAULT_MODEL = "qwen3:8b"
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


def model_name(session: Session, settings: Settings) -> str:
    ai = load_platform_settings(session, settings).ai
    return ai.models.get(CHAT_TASK.key, CHAT_TASK.default_model)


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
        problem = None if model in names or f"{model}:latest" in names else "ai_model_not_found"
    except (httpx.HTTPError, ValueError):
        problem = "ai_unreachable"
    with _health_lock:
        _health[key] = (now, problem)
    return problem


def reset_health_cache() -> None:
    with _health_lock:
        _health.clear()
