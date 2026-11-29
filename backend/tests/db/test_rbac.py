"""Roles and permissions: seeded from core + module defaults, admin edits are kept."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.bootstrap import DEMO_ROLES
from app.core.registry import ModuleRegistry, discover_modules
from app.core.security.models import Permission, Role
from app.core.security.rbac import (
    CORE_PERMISSIONS,
    permissions_of_user,
    set_role_permissions,
    sync_roles_and_permissions,
)
from tests.conftest import UserFactory


def grants(session: Session, role: str) -> set[str]:
    return {p.key for p in session.get_one(Role, role).permissions}


EXPECTED = {
    "privacy_officer": {
        "audit.read",
        "jobs.read",
        "notes.moderate",
        "discovery.read",
        "discovery.review",
        "risk.read",
        "risk.approve",
        "risk.notes",
        "assistant.use",
    },
    "data_steward": {
        "discovery.read",
        "discovery.manage_sources",
        "discovery.scan",
        "discovery.review",
        "discovery.export",
        "assistant.use",
    },
    "product_manager": {"risk.read", "risk.edit", "risk.notes", "assistant.use"},
    "auditor": {"audit.read", "discovery.read", "risk.read", "assistant.use"},
}


def test_sync_seeds_roles_permissions_and_default_grants(seeded: Session) -> None:
    roles = set(seeded.scalars(select(Role.key)))
    assert roles == {"admin", *DEMO_ROLES}
    permissions = {p.key: p.module for p in seeded.scalars(select(Permission))}
    assert {p.key for p in CORE_PERMISSIONS} <= set(permissions)
    assert permissions["risk.approve"] == "risk"
    assert permissions["audit.read"] == "core"
    for role, expected in EXPECTED.items():
        assert grants(seeded, role) == expected, role
    assert grants(seeded, "admin") == set(permissions)


def test_sync_is_idempotent_and_keeps_admin_edits(
    seeded: Session, registry: ModuleRegistry
) -> None:
    officer = seeded.get_one(Role, "privacy_officer")
    set_role_permissions(seeded, officer, {"audit.read"})  # admin revoked the defaults
    seeded.commit()
    report = sync_roles_and_permissions(seeded, registry)
    seeded.commit()
    assert report.added == []
    assert report.removed == []
    assert grants(seeded, "privacy_officer") == {"audit.read"}


def test_new_permission_gets_its_default_grants_once(seeded: Session) -> None:
    without_risk = ModuleRegistry([m for m in discover_modules() if m.key != "risk"])
    report = sync_roles_and_permissions(seeded, without_risk)
    seeded.commit()
    assert set(report.removed) == {"risk.read", "risk.edit", "risk.approve", "risk.notes"}
    assert "risk.read" not in grants(seeded, "auditor")

    full = ModuleRegistry(discover_modules())
    report = sync_roles_and_permissions(seeded, full)
    seeded.commit()
    assert set(report.added) == {"risk.read", "risk.edit", "risk.approve", "risk.notes"}
    assert "risk.read" in grants(seeded, "auditor")
    assert "risk.approve" in grants(seeded, "privacy_officer")


def test_effective_permissions_are_the_union_of_roles(
    make_user: UserFactory, seeded: Session
) -> None:
    user = make_user("multi", "auditor", "data_steward")
    assert permissions_of_user(seeded, user.id) == EXPECTED["auditor"] | EXPECTED["data_steward"]
    nobody = make_user("nobody")
    assert permissions_of_user(seeded, nobody.id) == frozenset()
