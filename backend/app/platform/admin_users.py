"""User administration."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, BeforeValidator, Field, StringConstraints
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.dependencies import SessionDep
from app.core.errors import ApiError, not_found
from app.core.pagination import Page, PageQuery, paginate
from app.core.security.deps import require
from app.core.security.models import Role, User
from app.core.security.passwords import check_password_policy, generate_password, hash_password
from app.core.security.principal import CurrentUser
from app.core.security.rbac import ADMIN_ROLE, count_active_admins, set_user_roles
from app.core.security.sessions import normalize_username, revoke_user_sessions
from app.platform.schemas import UserOut

router = APIRouter(prefix="/admin/users", tags=["admin"])

UserAdmin = Annotated[CurrentUser, Depends(require("admin.users.manage"))]


def _normalized(value: object) -> object:
    return normalize_username(value) if isinstance(value, str) else value


# Normalised (trimmed, lower-case) before the pattern check, so "Sara.A" is accepted as "sara.a".
Username = Annotated[
    str, BeforeValidator(_normalized), StringConstraints(pattern=r"^[a-z0-9_.-]{3,64}$")
]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Email = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
]


class UserCreate(BaseModel):
    username: Username
    display_name: DisplayName
    email: Email | None = None
    roles: list[str] = Field(default_factory=list)
    password: str = Field(min_length=1, max_length=256)


class UserPatch(BaseModel):
    display_name: DisplayName | None = None
    email: Email | None = None
    roles: list[str] | None = None
    is_active: bool | None = None


class TemporaryPassword(BaseModel):
    temporary_password: str


def _check_roles(session: Session, roles: list[str]) -> set[str]:
    wanted = set(roles)
    known = set(session.scalars(select(Role.key).where(Role.key.in_(wanted))))
    if wanted - known:
        raise ApiError(422, "unknown_role", {"roles": ", ".join(sorted(wanted - known))})
    return wanted


def _get_user(session: Session, user_id: uuid.UUID) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise not_found("user")
    return user


@router.get("")
def list_users(
    _: UserAdmin, session: SessionDep, page: PageQuery, q: str | None = None
) -> Page[UserOut]:
    stmt = select(User).order_by(User.username)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                User.username.ilike(pattern),
                User.display_name.ilike(pattern),
                User.email.ilike(pattern),
            )
        )
    return paginate(session, stmt, page, UserOut.of)


@router.post("", status_code=201)
def create_user(body: UserCreate, admin: UserAdmin, session: SessionDep) -> UserOut:
    username = body.username
    if session.scalar(select(User.id).where(User.username == username)) is not None:
        raise ApiError(409, "username_taken")
    roles = _check_roles(session, body.roles)
    check_password_policy(body.password)
    user = User(
        username=username,
        display_name=body.display_name,
        email=body.email,
        password_hash=hash_password(body.password),
    )
    session.add(user)
    session.flush()
    set_user_roles(session, user, roles)
    audit.record(
        session,
        actor=admin,
        action="user.created",
        entity_type="user",
        entity_id=user.id,
        summary={"roles": sorted(roles)},
    )
    session.commit()
    return UserOut.of(user)


@router.patch("/{user_id}")
def update_user(
    user_id: uuid.UUID, body: UserPatch, admin: UserAdmin, session: SessionDep
) -> UserOut:
    user = _get_user(session, user_id)
    before_roles = user.role_keys
    fields = sorted(body.model_fields_set)
    if body.display_name is not None:
        user.display_name = body.display_name
    if "email" in body.model_fields_set:
        user.email = body.email
    if body.roles is not None:
        set_user_roles(session, user, _check_roles(session, body.roles))
    if body.is_active is not None:
        user.is_active = body.is_active
    removes_admin = ADMIN_ROLE in before_roles and (
        ADMIN_ROLE not in user.role_keys or not user.is_active
    )
    if removes_admin and count_active_admins(session, excluding=user.id) == 0:
        raise ApiError(409, "last_admin")
    if body.is_active is False:
        revoke_user_sessions(session, user.id)
    summary: dict[str, object] = {"fields": fields}
    if body.roles is not None:
        summary["roles"] = {"before": before_roles, "after": user.role_keys}
    audit.record(
        session,
        actor=admin,
        action="user.updated",
        entity_type="user",
        entity_id=user.id,
        summary=summary,
    )
    session.commit()
    return UserOut.of(user)


@router.post("/{user_id}/reset-password")
def reset_password(user_id: uuid.UUID, admin: UserAdmin, session: SessionDep) -> TemporaryPassword:
    user = _get_user(session, user_id)
    temporary = generate_password(16)
    user.password_hash = hash_password(temporary)
    user.failed_login_count = 0
    user.locked_until = None
    revoke_user_sessions(session, user.id)
    audit.record(
        session, actor=admin, action="user.password_reset", entity_type="user", entity_id=user.id
    )
    session.commit()
    return TemporaryPassword(temporary_password=temporary)
