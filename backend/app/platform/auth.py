"""Login, logout and the current user's profile."""

from __future__ import annotations

import math
from typing import Annotated

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field, StringConstraints

from app.core import audit
from app.core.config import Settings
from app.core.db import utcnow
from app.core.dependencies import SessionDep, SettingsDep
from app.core.errors import ApiError
from app.core.i18n import Locale
from app.core.security.deps import CurrentUserDep
from app.core.security.models import User
from app.core.security.passwords import check_password_policy, hash_password, verify_password
from app.core.security.sessions import (
    LoginOutcome,
    attempt_login,
    issue_session,
    principal_for,
    revoke_session,
    revoke_user_sessions,
)
from app.core.security.tokens import SESSION_COOKIE
from app.platform.schemas import MeOut, Theme

router = APIRouter(prefix="/auth", tags=["auth"])

DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class LoginOut(BaseModel):
    user: MeOut


class MePatch(BaseModel):
    display_name: DisplayName | None = None
    locale: Locale | None = None
    theme: Theme | None = None


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


def _set_session_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_ttl_minutes * 60,
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
        path="/",
    )


@router.post("/login")
def login(
    body: LoginIn, response: Response, session: SessionDep, settings: SettingsDep
) -> LoginOut:
    attempt = attempt_login(session, settings, body.username, body.password)
    if attempt.outcome is not LoginOutcome.SUCCESS or attempt.user is None:
        session.commit()  # keep the failure count, lock and audit record
        if attempt.outcome is LoginOutcome.LOCKED and attempt.locked_until is not None:
            seconds = max((attempt.locked_until - utcnow()).total_seconds(), 1)
            raise ApiError(
                423,
                "account_locked",
                {"minutes": math.ceil(seconds / 60)},
                headers={"Retry-After": str(math.ceil(seconds))},
            )
        raise ApiError(401, "invalid_credentials")
    user = attempt.user
    issued = issue_session(session, settings, user)
    principal = principal_for(session, user, session_id=issued.id)
    audit.record(
        session, actor=principal, action="auth.login", entity_type="user", entity_id=user.id
    )
    session.commit()
    _set_session_cookie(response, settings, issued.token)
    return LoginOut(user=MeOut.of(user, principal))


@router.post("/logout", status_code=204)
def logout(user: CurrentUserDep, session: SessionDep, settings: SettingsDep) -> Response:
    if user.session_id is not None:
        revoke_session(session, user.session_id)
    audit.record(session, actor=user, action="auth.logout", entity_type="user", entity_id=user.id)
    session.commit()
    response = Response(status_code=204)
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        samesite="strict",
        secure=settings.cookie_secure,
    )
    return response


@router.get("/me")
def me(user: CurrentUserDep, session: SessionDep) -> MeOut:
    return MeOut.of(session.get_one(User, user.id), user)


@router.patch("/me")
def update_me(body: MePatch, user: CurrentUserDep, session: SessionDep) -> MeOut:
    row = session.get_one(User, user.id)
    changed = sorted(field for field in body.model_fields_set if getattr(body, field) is not None)
    for field in changed:
        setattr(row, field, getattr(body, field))
    if changed:
        audit.record(
            session,
            actor=user,
            action="user.profile_updated",
            entity_type="user",
            entity_id=user.id,
            summary={"fields": changed},
        )
    session.commit()
    return MeOut.of(row, user)


@router.post("/change-password", status_code=204)
def change_password(body: ChangePasswordIn, user: CurrentUserDep, session: SessionDep) -> Response:
    row = session.get_one(User, user.id)
    if not verify_password(row.password_hash, body.current_password):
        raise ApiError(400, "invalid_current_password")
    check_password_policy(body.new_password)
    if body.new_password == body.current_password:
        raise ApiError(422, "password_unchanged")
    row.password_hash = hash_password(body.new_password)
    row.password_changed_at = utcnow()
    revoke_user_sessions(session, row.id, keep=user.session_id)
    audit.record(
        session, actor=user, action="user.password_changed", entity_type="user", entity_id=row.id
    )
    session.commit()
    return Response(status_code=204)
