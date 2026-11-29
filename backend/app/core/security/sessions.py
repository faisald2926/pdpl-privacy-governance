"""Password login with lockout, and server-side sessions behind the JWT cookie."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core import audit
from app.core.config import Settings
from app.core.db import utcnow
from app.core.security.models import User, UserSession
from app.core.security.passwords import (
    burn_verification_time,
    hash_password,
    needs_rehash,
    verify_password,
)
from app.core.security.principal import CurrentUser
from app.core.security.rbac import permissions_of_user
from app.core.security.tokens import decode_session_token, issue_session_token


class LoginOutcome(StrEnum):
    SUCCESS = "success"
    INVALID = "invalid"
    LOCKED = "locked"


@dataclass(frozen=True)
class LoginAttempt:
    outcome: LoginOutcome
    user: User | None = None
    locked_until: datetime | None = None


@dataclass(frozen=True)
class IssuedSession:
    id: uuid.UUID
    token: str
    expires_at: datetime


def normalize_username(username: str) -> str:
    return username.strip().lower()


def principal_for(
    session: Session, user: User, *, session_id: uuid.UUID | None = None
) -> CurrentUser:
    return CurrentUser(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        roles=frozenset(user.role_keys),
        permissions=permissions_of_user(session, user.id),
        locale="en" if user.locale == "en" else "ar",
        session_id=session_id,
    )


def _failed(session: Session, user: User | None, reason: str, **extra: int) -> None:
    audit.record(
        session,
        actor=None,
        action="auth.login_failed",
        entity_type="user",
        entity_id=str(user.id) if user else "unknown",
        summary={"reason": reason, **extra},
    )


def attempt_login(
    session: Session, settings: Settings, username: str, password: str
) -> LoginAttempt:
    """Check credentials and apply the lockout policy. The caller commits, then responds."""
    now = utcnow()
    user = session.scalars(
        select(User).where(User.username == normalize_username(username)).with_for_update()
    ).first()
    if user is None or not user.is_active:
        burn_verification_time(password)
        _failed(session, user, "unknown_user" if user is None else "inactive")
        return LoginAttempt(LoginOutcome.INVALID)
    if user.locked_until is not None and user.locked_until > now:
        _failed(session, user, "locked")
        return LoginAttempt(LoginOutcome.LOCKED, user, user.locked_until)
    if not verify_password(user.password_hash, password):
        user.failed_login_count += 1
        if user.failed_login_count >= settings.lockout_threshold:
            user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
            user.failed_login_count = 0
            audit.record(
                session,
                actor=None,
                action="auth.account_locked",
                entity_type="user",
                entity_id=str(user.id),
                summary={"minutes": settings.lockout_minutes},
            )
            return LoginAttempt(LoginOutcome.LOCKED, user, user.locked_until)
        _failed(session, user, "bad_password", failed_attempts=user.failed_login_count)
        return LoginAttempt(LoginOutcome.INVALID, user)
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    return LoginAttempt(LoginOutcome.SUCCESS, user)


def issue_session(session: Session, settings: Settings, user: User) -> IssuedSession:
    now = utcnow()
    expires_at = now + timedelta(minutes=settings.session_ttl_minutes)
    row = UserSession(user_id=user.id, expires_at=expires_at)
    session.add(row)
    session.flush()
    token = issue_session_token(
        settings.secret_key.get_secret_value(),
        user_id=user.id,
        session_id=row.id,
        issued_at=now,
        expires_at=expires_at,
    )
    return IssuedSession(id=row.id, token=token, expires_at=expires_at)


def resolve_session(session: Session, settings: Settings, token: str) -> CurrentUser | None:
    """The user behind a session cookie, or None if the token or session is not valid."""
    claims = decode_session_token(settings.secret_key.get_secret_value(), token)
    if claims is None:
        return None
    row = session.get(UserSession, claims.session_id)
    if (
        row is None
        or row.user_id != claims.user_id
        or row.revoked_at is not None
        or row.expires_at <= utcnow()
    ):
        return None
    user = session.get(User, claims.user_id)
    if user is None or not user.is_active:
        return None
    return principal_for(session, user, session_id=row.id)


def revoke_session(session: Session, session_id: uuid.UUID) -> None:
    session.execute(
        update(UserSession)
        .where(UserSession.id == session_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


def revoke_user_sessions(
    session: Session, user_id: uuid.UUID, *, keep: uuid.UUID | None = None
) -> None:
    stmt = update(UserSession).where(
        UserSession.user_id == user_id, UserSession.revoked_at.is_(None)
    )
    if keep is not None:
        stmt = stmt.where(UserSession.id != keep)
    session.execute(stmt.values(revoked_at=utcnow()))
