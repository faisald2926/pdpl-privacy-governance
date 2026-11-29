"""Module catalogue with live status (drives navigation and greyed-out cards)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import audit
from app.core.config import Settings
from app.core.contracts.common import ModuleState
from app.core.dependencies import RegistryDep, SessionDep, SettingsDep
from app.core.errors import ApiError, not_found
from app.core.i18n import LocalizedText, MessageParams
from app.core.module_spec import ModuleSpec
from app.core.registry import ModuleRegistry
from app.core.security.deps import CurrentUserDep, require
from app.core.security.principal import CurrentUser

router = APIRouter(prefix="/platform/modules", tags=["platform"])


class StatusReason(BaseModel):
    key: str
    params: MessageParams


class ConsumedCapability(BaseModel):
    capability: str
    available: bool


class ModuleInfo(BaseModel):
    key: str
    name: LocalizedText
    description: LocalizedText
    order: int
    enabled: bool
    status: ModuleState
    reason: StatusReason | None
    setup_route: str | None
    consumes: list[ConsumedCapability]
    can_access: bool


class ModulePatch(BaseModel):
    enabled: bool


def module_info(
    session: Session,
    settings: Settings,
    registry: ModuleRegistry,
    spec: ModuleSpec,
    user: CurrentUser,
) -> ModuleInfo:
    status = registry.status(session, settings, spec.key)
    enabled = registry.is_enabled(session, spec.key)
    return ModuleInfo(
        key=spec.key,
        name=spec.name,
        description=spec.description,
        order=spec.order,
        enabled=enabled,
        status=status.state,
        reason=StatusReason(key=status.reason_key, params=status.reason_params)
        if status.reason_key
        else None,
        setup_route=status.setup_route,
        consumes=[
            ConsumedCapability(
                capability=name, available=registry.capability_available(session, name)
            )
            for name in spec.consumes
        ],
        can_access=enabled and bool(registry.module_permissions(spec.key) & user.permissions),
    )


@router.get("")
def list_modules(
    user: CurrentUserDep, session: SessionDep, settings: SettingsDep, registry: RegistryDep
) -> list[ModuleInfo]:
    return [module_info(session, settings, registry, spec, user) for spec in registry.modules]


@router.patch("/{key}")
def set_module_enabled(
    key: str,
    body: ModulePatch,
    user: Annotated[CurrentUser, Depends(require("platform.modules.manage"))],
    session: SessionDep,
    settings: SettingsDep,
    registry: RegistryDep,
) -> ModuleInfo:
    spec = registry.get(key)
    if spec is None:
        raise not_found("module")
    if body.enabled and not registry.allowed_by_config(key):
        raise ApiError(409, "module_locked_by_config", {"module": key})
    registry.set_enabled(session, key, body.enabled, updated_by=user.id)
    audit.record(
        session,
        actor=user,
        action="module.enabled" if body.enabled else "module.disabled",
        entity_type="module",
        entity_id=key,
        module=key,
    )
    session.commit()
    return module_info(session, settings, registry, spec, user)
