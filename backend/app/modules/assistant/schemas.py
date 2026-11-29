"""HTTP contract of the Assistant module (see docs/modules/assistant.md)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.i18n import LocalizedText
from app.modules.assistant.citations import Citation
from app.modules.assistant.tools.base import PageContext

MAX_QUESTION = 2000


class ChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=MAX_QUESTION)
    conversation_id: uuid.UUID | None = None
    locale: Literal["ar", "en"] = "ar"
    page: PageContext | None = None
    # "auto": the model when available, else the router; "fallback": the router only.
    mode: Literal["auto", "fallback"] = "auto"


class StepOut(BaseModel):
    tool: str
    step: str
    status: str
    ms: int | None = None


class MessageOut(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    engine: Literal["ai", "fallback"] | None = None
    model: str | None = None
    fallback_reason: str | None = None
    citations: list[Citation] = Field(default_factory=list)
    steps: list[StepOut] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)
    latency_ms: int | None = None
    rating: Literal["up", "down"] | None = None


class ConversationOut(BaseModel):
    id: uuid.UUID
    title: str
    locale: str
    created_at: datetime
    last_message_at: datetime
    message_count: int
    expires_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class DeletedOut(BaseModel):
    deleted: int


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=500)


class ModuleAvailability(BaseModel):
    available: bool
    reason: str | None = None  # module_off | no_permission | explore_missing


class MetaOut(BaseModel):
    engine: Literal["ai", "fallback"]
    ai_reason: str | None
    model: str
    prompt_version: str
    discovery: ModuleAvailability
    risk: ModuleAvailability
    retention_days: int
    max_steps: int
    time_budget_s: int
    can_manage: bool


class SuggestionsOut(BaseModel):
    context: str  # what the suggestions are about (table / activity name), may be empty
    questions: list[str]


class HelpTopicOut(BaseModel):
    key: str
    title: LocalizedText
    body: LocalizedText


class SettingsOut(BaseModel):
    retention_days: int | None
    effective_retention_days: int
    max_steps: int
    time_budget_s: int


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    retention_days: int | None = Field(default=None, ge=1, le=3650)
    max_steps: int = Field(default=6, ge=2, le=10)
    time_budget_s: int = Field(default=90, ge=15, le=300)


class FeedbackBucket(BaseModel):
    engine: str | None
    model: str | None
    up: int
    down: int


class FeedbackSummaryOut(BaseModel):
    total: int
    up: int
    down: int
    by_engine: list[FeedbackBucket]


class EvaluationOut(BaseModel):
    available: bool
    results: dict[str, Any] | None = None
