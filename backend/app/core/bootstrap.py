"""Idempotent first-run setup: roles and permissions, the admin user and demo users."""

from __future__ import annotations

from dataclasses import dataclass, field

import structlog
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.config import Settings
from app.core.registry import ModuleRegistry
from app.core.security.models import Role, User
from app.core.security.passwords import MIN_PASSWORD_LENGTH, hash_password
from app.core.security.rbac import (
    ADMIN_ROLE,
    SyncReport,
    set_user_roles,
    sync_roles_and_permissions,
)
from app.core.security.sessions import normalize_username

log = structlog.get_logger(__name__)

# One demo user per non-admin role; the username is the role key.
DEMO_ROLES = ("privacy_officer", "data_steward", "product_manager", "auditor")


class BootstrapError(Exception):
    pass


@dataclass
class BootstrapReport:
    permissions: SyncReport
    admin_created: bool = False
    demo_users_created: list[str] = field(default_factory=list)


def _password(secret: SecretStr | None, variable: str) -> str | None:
    """The configured password, or None when unset; a password that is set must be strong."""
    value = secret.get_secret_value() if secret is not None else ""
    if not value:
        return None
    if len(value) < MIN_PASSWORD_LENGTH:
        raise BootstrapError(f"{variable} must have at least {MIN_PASSWORD_LENGTH} characters")
    return value


def _ensure_user(
    session: Session, username: str, display_name: str, password: str, role: str
) -> bool:
    if session.scalar(select(User.id).where(User.username == username)) is not None:
        return False
    user = User(username=username, display_name=display_name, password_hash=hash_password(password))
    session.add(user)
    session.flush()
    set_user_roles(session, user, {role})
    audit.record(
        session,
        actor=None,
        action="user.created",
        entity_type="user",
        entity_id=user.id,
        summary={"roles": [role], "source": "bootstrap"},
    )
    return True


def bootstrap(session: Session, settings: Settings, registry: ModuleRegistry) -> BootstrapReport:
    """Safe to run on every start; never changes an existing user's password."""
    report = BootstrapReport(permissions=sync_roles_and_permissions(session, registry))

    admin_password = _password(settings.admin_password, "ADMIN_PASSWORD")
    admin_name = normalize_username(settings.admin_username)
    if admin_password is not None:
        report.admin_created = _ensure_user(
            session, admin_name, "Administrator", admin_password, ADMIN_ROLE
        )
    elif session.scalar(select(User.id).where(User.username == admin_name)) is None:
        log.warning("admin_not_created_admin_password_unset")

    demo_password = _password(settings.demo_password, "DEMO_PASSWORD")
    if demo_password is not None:
        for role_key in DEMO_ROLES:
            role = session.get_one(Role, role_key)
            # One language per name (the platform default): a name that mixes Arabic and
            # English truncates and reorders badly in the user chip; the role itself is shown
            # translated next to it.
            display = role.name.get(settings.locale_default) or role.name["en"]
            if _ensure_user(session, role_key, display, demo_password, role_key):
                report.demo_users_created.append(role_key)
    return report
