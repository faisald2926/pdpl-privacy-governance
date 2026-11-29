"""Identity and access tables: users, sessions, roles, permissions and API keys."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, Column, ForeignKey, String, Table, func, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, Timestamps, UUIDPrimaryKey

role_permissions = Table(
    "core_role_permissions",
    Base.metadata,
    Column("role_key", ForeignKey("core_roles.key", ondelete="CASCADE"), primary_key=True),
    Column(
        "permission_key",
        ForeignKey("core_permissions.key", ondelete="CASCADE"),
        primary_key=True,
    ),
)

user_roles = Table(
    "core_user_roles",
    Base.metadata,
    Column("user_id", ForeignKey("core_users.id", ondelete="CASCADE"), primary_key=True),
    Column("role_key", ForeignKey("core_roles.key", ondelete="CASCADE"), primary_key=True),
)


class Permission(Base):
    __tablename__ = "core_permissions"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    module: Mapped[str] = mapped_column(String(64))  # "core" or the declaring module key
    name: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Role(Timestamps, Base):
    __tablename__ = "core_roles"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[dict[str, Any]]
    description: Mapped[dict[str, Any]]
    is_system: Mapped[bool] = mapped_column(default=False, server_default=true())
    permissions: Mapped[list[Permission]] = relationship(
        secondary=role_permissions, lazy="selectin", order_by=Permission.key
    )


class User(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "core_users"
    __table_args__ = (
        CheckConstraint("locale IN ('ar', 'en')", name="locale"),
        CheckConstraint("theme IN ('light', 'dark', 'system')", name="theme"),
    )

    username: Mapped[str] = mapped_column(String(64), unique=True)  # stored lower-case
    display_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
    locale: Mapped[str] = mapped_column(String(2), default="ar", server_default="ar")
    theme: Mapped[str] = mapped_column(String(10), default="system", server_default="system")
    failed_login_count: Mapped[int] = mapped_column(default=0, server_default="0")
    locked_until: Mapped[datetime | None]
    last_login_at: Mapped[datetime | None]
    password_changed_at: Mapped[datetime | None]
    roles: Mapped[list[Role]] = relationship(secondary=user_roles, lazy="selectin")

    @property
    def role_keys(self) -> list[str]:
        return sorted(role.key for role in self.roles)


class UserSession(UUIDPrimaryKey, Base):
    """A login session; its id is the JWT `jti`, so logout can revoke one token."""

    __tablename__ = "core_sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("core_users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(index=True)
    revoked_at: Mapped[datetime | None]
