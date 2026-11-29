"""Platform settings editable by an admin, stored as JSONB with environment defaults."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

import structlog
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import String, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.config import Settings
from app.core.db import Base
from app.core.i18n import Locale
from app.core.jsonutil import to_json_object

log = structlog.get_logger(__name__)

PLATFORM_SETTINGS_KEY = "platform"


class CoreSetting(Base):
    __tablename__ = "core_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict[str, Any]]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
    updated_by: Mapped[uuid.UUID | None]


class AiSettings(BaseModel):
    provider: Literal["ollama", "none"]
    base_url: str = Field(max_length=500)
    timeout_s: float = Field(gt=0, le=600)
    models: dict[str, str] = Field(default_factory=dict)  # task key -> model name

    @field_validator("base_url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("base_url must be an http(s) URL")
        return value.rstrip("/")


class RetentionSettings(BaseModel):
    samples_days: int = Field(ge=1, le=3650)
    audit_days: int = Field(ge=1, le=36500)
    # Notes (user-generated content): a note untouched for `notes_days` is removed; a removed
    # note (and its edit history) is purged for good `notes_deleted_days` after removal.
    notes_days: int = Field(default=1825, ge=30, le=36500)
    notes_deleted_days: int = Field(default=30, ge=1, le=3650)


class PlatformSettings(BaseModel):
    ai: AiSettings
    retention: RetentionSettings
    locale_default: Locale


def default_platform_settings(settings: Settings) -> PlatformSettings:
    return PlatformSettings(
        ai=AiSettings(
            provider=settings.ai_provider,
            base_url=settings.ollama_base_url,
            timeout_s=settings.ai_timeout_s,
        ),
        retention=RetentionSettings(
            samples_days=settings.retention_days_samples,
            audit_days=settings.retention_days_audit,
        ),
        locale_default=settings.locale_default,
    )


def get_value(session: Session, key: str) -> dict[str, Any] | None:
    row = session.get(CoreSetting, key)
    return dict(row.value) if row else None


def set_value(
    session: Session, key: str, value: dict[str, Any], *, updated_by: uuid.UUID | None = None
) -> None:
    row = session.get(CoreSetting, key)
    if row is None:
        session.add(CoreSetting(key=key, value=to_json_object(value), updated_by=updated_by))
    else:
        row.value = to_json_object(value)
        row.updated_by = updated_by
    session.flush()


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_platform_settings(session: Session, settings: Settings) -> PlatformSettings:
    """Stored values over environment defaults; a corrupt stored document falls back to defaults."""
    defaults = default_platform_settings(settings)
    stored = get_value(session, PLATFORM_SETTINGS_KEY)
    if not stored:
        return defaults
    try:
        return PlatformSettings.model_validate(_deep_merge(defaults.model_dump(), stored))
    except ValidationError:
        log.warning("platform_settings_invalid_using_defaults")
        return defaults


def save_platform_settings(
    session: Session, value: PlatformSettings, *, updated_by: uuid.UUID | None
) -> None:
    set_value(session, PLATFORM_SETTINGS_KEY, value.model_dump(mode="json"), updated_by=updated_by)
