"""Authentication and authorization dependencies for routes.

user: Annotated[CurrentUser, Depends(require("discovery.scan"))]
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request

from app.core.dependencies import SessionDep, SettingsDep
from app.core.errors import ApiError
from app.core.security.principal import CurrentUser
from app.core.security.sessions import resolve_session
from app.core.security.tokens import SESSION_COOKIE


def current_user(request: Request, session: SessionDep, settings: SettingsDep) -> CurrentUser:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise ApiError(401, "not_authenticated")
    user = resolve_session(session, settings, token)
    if user is None:
        raise ApiError(401, "session_expired")
    return user


CurrentUserDep = Annotated[CurrentUser, Depends(current_user)]


def require(permission: str) -> Callable[[CurrentUser], CurrentUser]:
    """Dependency factory: the current user, if they hold `permission` (else 403 forbidden)."""

    def dependency(user: CurrentUserDep) -> CurrentUser:
        if not user.has(permission):
            raise ApiError(403, "forbidden", {"permission": permission})
        return user

    return dependency
