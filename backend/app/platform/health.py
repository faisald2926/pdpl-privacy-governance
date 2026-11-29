"""Public endpoints: liveness/health and platform identity."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel

from app import __version__
from app.core.ai.providers import build_provider
from app.core.dependencies import ContextDep
from app.core.i18n import LocalizedText
from app.core.settings_store import default_platform_settings, load_platform_settings

router = APIRouter(tags=["platform"])


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    db: bool
    ai: bool


class InfoOut(BaseModel):
    name: LocalizedText
    version: str
    environment: str


@router.get("/health")
def health(context: ContextDep, response: Response) -> HealthOut:
    """`ok` when the database answers and the configured AI provider is reachable (or off).

    Answers 503 only when the database is down, so a missing Ollama never marks the API unhealthy.
    """
    db_ok = context.db.ping()
    if db_ok:
        with context.db.session() as session:
            ai_settings = load_platform_settings(session, context.settings).ai
    else:
        ai_settings = default_platform_settings(context.settings).ai
        response.status_code = 503
    provider = build_provider(ai_settings.provider, ai_settings.base_url)
    ai_ok = provider.health().connected
    ok = db_ok and (ai_ok or ai_settings.provider == "none")
    return HealthOut(status="ok" if ok else "degraded", db=db_ok, ai=ai_ok)


@router.get("/platform/info")
def info(context: ContextDep) -> InfoOut:
    settings = context.settings
    return InfoOut(
        name=LocalizedText(en=settings.platform_name_en, ar=settings.platform_name_ar),
        version=__version__,
        environment=settings.environment,
    )
