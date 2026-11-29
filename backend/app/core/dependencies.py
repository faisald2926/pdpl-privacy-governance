"""FastAPI dependencies that give routes (core and modules) the platform's services."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.db import Database
from app.core.registry import ModuleRegistry


@dataclass(frozen=True)
class PlatformContext:
    """Process-wide services, stored on `app.state.platform` by `create_app`."""

    settings: Settings
    db: Database
    registry: ModuleRegistry


def get_context(request: Request) -> PlatformContext:
    context = request.app.state.platform
    if not isinstance(context, PlatformContext):
        raise RuntimeError("platform context is not configured")
    return context


ContextDep = Annotated[PlatformContext, Depends(get_context)]


def get_settings(context: ContextDep) -> Settings:
    return context.settings


def get_registry(context: ContextDep) -> ModuleRegistry:
    return context.registry


def get_session(context: ContextDep) -> Iterator[Session]:
    """One session per request; routes commit explicitly, anything else is rolled back."""
    with context.db.session() as session:
        yield session


SettingsDep = Annotated[Settings, Depends(get_settings)]
RegistryDep = Annotated[ModuleRegistry, Depends(get_registry)]
SessionDep = Annotated[Session, Depends(get_session)]
