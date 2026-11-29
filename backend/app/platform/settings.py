"""Platform settings: AI provider and per-task models, retention, default locale."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.core import audit
from app.core.ai.tasks import ai_tasks
from app.core.dependencies import SessionDep, SettingsDep
from app.core.errors import ApiError
from app.core.security.deps import CurrentUserDep, require
from app.core.security.principal import CurrentUser
from app.core.settings_store import (
    PlatformSettings,
    load_platform_settings,
    save_platform_settings,
)

router = APIRouter(prefix="/platform/settings", tags=["platform"])


def _flatten(value: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for key, item in value.items():
        path = f"{prefix}{key}"
        if isinstance(item, dict):
            flat.update(_flatten(item, f"{path}."))
        else:
            flat[path] = item
    return flat


def changed_paths(before: PlatformSettings, after: PlatformSettings) -> list[str]:
    old, new = _flatten(before.model_dump(mode="json")), _flatten(after.model_dump(mode="json"))
    return sorted(path for path in old.keys() | new.keys() if old.get(path) != new.get(path))


@router.get("")
def get_platform_settings(
    _: CurrentUserDep, session: SessionDep, settings: SettingsDep
) -> PlatformSettings:
    return load_platform_settings(session, settings)


@router.put("")
def put_platform_settings(
    body: PlatformSettings,
    user: Annotated[CurrentUser, Depends(require("platform.settings.manage"))],
    session: SessionDep,
    settings: SettingsDep,
) -> PlatformSettings:
    unknown = sorted(task for task in body.ai.models if ai_tasks.get(task) is None)
    if unknown:
        raise ApiError(422, "unknown_ai_task", {"tasks": ", ".join(unknown)})
    before = load_platform_settings(session, settings)
    save_platform_settings(session, body, updated_by=user.id)
    changed = changed_paths(before, body)
    if changed:
        audit.record(
            session,
            actor=user,
            action="platform.settings_updated",
            entity_type="settings",
            entity_id="platform",
            summary={"changed": changed},
        )
    session.commit()
    return load_platform_settings(session, settings)
