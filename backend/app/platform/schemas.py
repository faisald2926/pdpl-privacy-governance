"""Response shapes shared by several platform routers (see docs/api-platform.md)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from app.core.audit import AuditEvent
from app.core.jobs import Job, JobStatus
from app.core.security.models import User
from app.core.security.principal import CurrentUser

Theme = Literal["light", "dark", "system"]


class AuditActor(BaseModel):
    id: uuid.UUID
    username: str


class AuditItem(BaseModel):
    id: uuid.UUID
    at: datetime
    actor: AuditActor | None
    action: str
    module: str | None
    entity_type: str
    entity_id: str
    summary: dict[str, Any]
    request_id: str | None

    @classmethod
    def of(cls, event: AuditEvent) -> AuditItem:
        actor = (
            AuditActor(id=event.actor_id, username=event.actor_name or "")
            if event.actor_id is not None
            else None
        )
        return cls(
            id=event.id,
            at=event.at,
            actor=actor,
            action=event.action,
            module=event.module,
            entity_type=event.entity_type,
            entity_id=event.entity_id,
            summary=event.summary,
            request_id=event.request_id,
        )


class JobOut(BaseModel):
    id: uuid.UUID
    kind: str
    status: JobStatus
    attempts: int
    progress: float | None
    result: dict[str, Any] | None
    error: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, job: Job) -> JobOut:
        return cls.model_validate(job, from_attributes=True)


class UserOut(BaseModel):
    id: uuid.UUID
    username: str
    display_name: str
    email: str | None
    roles: list[str]
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime

    @classmethod
    def of(cls, user: User) -> UserOut:
        return cls(
            id=user.id,
            username=user.username,
            display_name=user.display_name,
            email=user.email,
            roles=user.role_keys,
            is_active=user.is_active,
            last_login_at=user.last_login_at,
            created_at=user.created_at,
        )


class MeOut(BaseModel):
    id: uuid.UUID
    username: str
    display_name: str
    email: str | None
    roles: list[str]
    permissions: list[str]
    locale: Literal["ar", "en"]
    theme: Theme

    @classmethod
    def of(cls, user: User, principal: CurrentUser) -> MeOut:
        # locale/theme are constrained in the database; validation re-checks them here.
        return cls.model_validate(
            {
                "id": user.id,
                "username": user.username,
                "display_name": user.display_name,
                "email": user.email,
                "roles": user.role_keys,
                "permissions": sorted(principal.permissions),
                "locale": user.locale,
                "theme": user.theme,
            }
        )
