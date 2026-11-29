"""AI provider status and the AI tasks registered by enabled modules."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.ai.providers import AiUnavailableError, build_provider
from app.core.dependencies import RegistryDep, SessionDep, SettingsDep
from app.core.i18n import LocalizedText
from app.core.security.deps import CurrentUserDep
from app.core.settings_store import load_platform_settings

router = APIRouter(prefix="/ai", tags=["ai"])


class ModelOut(BaseModel):
    name: str
    size_bytes: int | None
    family: str | None
    parameter_size: str | None
    quantization: str | None


class AiStatusOut(BaseModel):
    provider: Literal["ollama", "none"]
    connected: bool
    base_url: str | None
    models_available: list[ModelOut]
    active: dict[str, str]
    error: str | None


class AiTaskOut(BaseModel):
    key: str
    module: str
    name: LocalizedText
    default_model: str  # used when the platform settings name no model for the task


@router.get("/status")
def ai_status(
    _: CurrentUserDep, session: SessionDep, settings: SettingsDep, registry: RegistryDep
) -> AiStatusOut:
    ai = load_platform_settings(session, settings).ai
    provider = build_provider(ai.provider, ai.base_url)
    active = {
        task.key: ai.models.get(task.key, task.default_model) for task in registry.ai_tasks(session)
    }
    models: list[ModelOut] = []
    error: str | None = None
    if ai.provider == "none":
        error = "ai_disabled"
    else:
        try:
            models = [
                ModelOut(
                    name=m.name,
                    size_bytes=m.size_bytes,
                    family=m.family,
                    parameter_size=m.parameter_size,
                    quantization=m.quantization,
                )
                for m in provider.list_models()
            ]
        except AiUnavailableError as exc:
            error = exc.code
    return AiStatusOut(
        provider=ai.provider,
        connected=error is None,
        base_url=provider.base_url,
        models_available=models,
        active=active,
        error=error,
    )


@router.get("/tasks")
def list_ai_tasks(_: CurrentUserDep, session: SessionDep, registry: RegistryDep) -> list[AiTaskOut]:
    return [
        AiTaskOut(
            key=task.key, module=task.module, name=task.name, default_model=task.default_model
        )
        for task in registry.ai_tasks(session)
    ]
