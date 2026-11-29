"""Roles and permissions: declared in code (core + modules), granted in the database.

`sync_roles_and_permissions` is idempotent. A permission's default grants are applied once,
when the permission is first seen; after that the admin's edits are authoritative. The
`admin` role always holds every permission.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import structlog
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.db import rowcount
from app.core.i18n import LocalizedText, l10n
from app.core.module_spec import PermissionSpec
from app.core.registry import ModuleRegistry
from app.core.security.models import Permission, Role, User, role_permissions, user_roles

log = structlog.get_logger(__name__)

CORE = "core"
ADMIN_ROLE = "admin"


@dataclass(frozen=True)
class RoleSpec:
    key: str
    name: LocalizedText
    description: LocalizedText


SYSTEM_ROLES: tuple[RoleSpec, ...] = (
    RoleSpec(
        ADMIN_ROLE,
        l10n("Administrator", "مدير المنصة"),
        l10n(
            "Manages users, roles, modules and settings.",
            "يدير المستخدمين والأدوار والوحدات والإعدادات.",
        ),
    ),
    RoleSpec(
        "privacy_officer",
        l10n("Privacy officer", "مسؤول حماية البيانات"),
        l10n(
            "The specialist who reviews and approves results.",
            "المختص الذي يراجع النتائج ويعتمدها.",
        ),
    ),
    RoleSpec(
        "data_steward",
        l10n("Data steward", "أمين البيانات"),
        l10n(
            "Connects data sources, runs discovery and proposes classifications.",
            "يربط مصادر البيانات ويشغّل الاستكشاف ويقترح التصنيفات.",
        ),
    ),
    RoleSpec(
        "product_manager",
        l10n("Product manager", "مدير المنتج"),
        l10n(
            "Describes processing activities and prepares their risk assessments.",
            "يصف أنشطة المعالجة ويُعدّ تقييمات مخاطرها.",
        ),
    ),
    RoleSpec(
        "auditor",
        l10n("Auditor", "المدقق"),
        l10n("Read-only access plus the audit log.", "صلاحية اطلاع فقط مع سجل التدقيق."),
    ),
)

CORE_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec(
        "platform.modules.manage", l10n("Enable or disable modules", "تفعيل الوحدات وتعطيلها")
    ),
    PermissionSpec(
        "platform.settings.manage", l10n("Change platform settings", "تعديل إعدادات المنصة")
    ),
    PermissionSpec("admin.users.manage", l10n("Manage users", "إدارة المستخدمين")),
    PermissionSpec(
        "admin.roles.manage", l10n("Manage roles and permissions", "إدارة الأدوار والصلاحيات")
    ),
    PermissionSpec("audit.read", l10n("Read the audit log", "الاطلاع على سجل التدقيق")),
    PermissionSpec("jobs.read", l10n("List background jobs", "عرض المهام الخلفية")),
    PermissionSpec(
        "notes.moderate",
        l10n(
            "Moderate notes: edit or remove anyone's notes, read notes of removed modules",
            "الإشراف على الملاحظات: تعديل ملاحظات الآخرين أو حذفها وقراءة ملاحظات الوحدات المزالة",
        ),
    ),
)

CORE_DEFAULT_GRANTS: dict[str, set[str]] = {
    "privacy_officer": {"audit.read", "jobs.read", "notes.moderate"},
    "auditor": {"audit.read"},
}


@dataclass(frozen=True)
class SyncReport:
    added: list[str]
    removed: list[str]
    granted: int


def declared_permissions(registry: ModuleRegistry) -> dict[str, tuple[str, PermissionSpec]]:
    catalog = {spec.key: (CORE, spec) for spec in CORE_PERMISSIONS}
    for module_key, spec in registry.permission_catalog():
        if spec.key in catalog:
            log.warning("permission_declared_twice", permission=spec.key, module=module_key)
            continue
        catalog[spec.key] = (module_key, spec)
    return catalog


def _grant(session: Session, role_key: str, permission_keys: set[str]) -> int:
    if not permission_keys:
        return 0
    stmt = (
        insert(role_permissions)
        .values([{"role_key": role_key, "permission_key": key} for key in sorted(permission_keys)])
        .on_conflict_do_nothing()
    )
    return rowcount(session.execute(stmt))


def _sync_roles(session: Session) -> None:
    for spec in SYSTEM_ROLES:
        role = session.get(Role, spec.key)
        if role is None:
            role = Role(key=spec.key)
            session.add(role)
        role.name = spec.name.model_dump()
        role.description = spec.description.model_dump()
        role.is_system = True
    session.flush()


def _sync_permissions(
    session: Session, declared: dict[str, tuple[str, PermissionSpec]]
) -> tuple[list[str], list[str]]:
    existing = {p.key: p for p in session.scalars(select(Permission))}
    for key, (module, perm) in declared.items():
        row = existing.get(key)
        if row is None:
            session.add(Permission(key=key, module=module, name=perm.name.model_dump()))
        else:
            row.module = module
            row.name = perm.name.model_dump()
    removed = sorted(set(existing) - set(declared))
    if removed:
        session.execute(delete(Permission).where(Permission.key.in_(removed)))
    session.flush()
    return sorted(set(declared) - set(existing)), removed


def _default_grants(registry: ModuleRegistry) -> dict[str, set[str]]:
    grants = {role_key: set(perms) for role_key, perms in CORE_DEFAULT_GRANTS.items()}
    for role_key, perms in registry.default_role_grants().items():
        grants.setdefault(role_key, set()).update(perms)
    return grants


def sync_roles_and_permissions(session: Session, registry: ModuleRegistry) -> SyncReport:
    _sync_roles(session)
    declared = declared_permissions(registry)
    added, removed = _sync_permissions(session, declared)
    role_keys = set(session.scalars(select(Role.key)))
    granted = 0
    for role_key, perms in _default_grants(registry).items():
        if role_key not in role_keys:
            log.warning("default_grant_for_unknown_role", role=role_key)
            continue
        granted += _grant(session, role_key, perms & set(added))
    granted += _grant(session, ADMIN_ROLE, set(declared))
    session.expire_all()
    return SyncReport(added=added, removed=removed, granted=granted)


def permissions_of_user(session: Session, user_id: uuid.UUID) -> frozenset[str]:
    stmt = (
        select(role_permissions.c.permission_key)
        .join(user_roles, user_roles.c.role_key == role_permissions.c.role_key)
        .where(user_roles.c.user_id == user_id)
        .distinct()
    )
    return frozenset(session.scalars(stmt))


def set_role_permissions(session: Session, role: Role, permission_keys: set[str]) -> None:
    """Replace a role's grants (callers validate the keys and refuse the admin role)."""
    session.execute(delete(role_permissions).where(role_permissions.c.role_key == role.key))
    _grant(session, role.key, permission_keys)
    session.flush()
    session.refresh(role)


def set_user_roles(session: Session, user: User, role_keys: set[str]) -> None:
    user.roles = list(session.scalars(select(Role).where(Role.key.in_(role_keys))))
    session.flush()


def count_active_admins(session: Session, *, excluding: uuid.UUID | None = None) -> int:
    stmt = (
        select(User.id)
        .join(user_roles, user_roles.c.user_id == User.id)
        .where(user_roles.c.role_key == ADMIN_ROLE, User.is_active.is_(True))
    )
    if excluding is not None:
        stmt = stmt.where(User.id != excluding)
    return len(session.scalars(stmt).all())
