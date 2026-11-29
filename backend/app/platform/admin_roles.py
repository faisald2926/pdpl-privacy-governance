"""Roles and permission grants (declared in code, granted in the database)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select

from app.core import audit
from app.core.dependencies import SessionDep
from app.core.errors import ApiError, not_found
from app.core.i18n import LocalizedText
from app.core.security.deps import require
from app.core.security.models import Permission, Role
from app.core.security.principal import CurrentUser
from app.core.security.rbac import ADMIN_ROLE, set_role_permissions

router = APIRouter(prefix="/admin", tags=["admin"])

RoleAdmin = Annotated[CurrentUser, Depends(require("admin.roles.manage"))]


class RoleOut(BaseModel):
    key: str
    name: LocalizedText
    description: LocalizedText
    permissions: list[str]
    is_system: bool

    @classmethod
    def of(cls, role: Role) -> RoleOut:
        return cls(
            key=role.key,
            name=LocalizedText.model_validate(role.name),
            description=LocalizedText.model_validate(role.description),
            permissions=[p.key for p in role.permissions],
            is_system=role.is_system,
        )


class PermissionOut(BaseModel):
    key: str
    module: str
    name: LocalizedText


class RolePermissionsIn(BaseModel):
    permissions: list[str]


@router.get("/roles")
def list_roles(_: RoleAdmin, session: SessionDep) -> list[RoleOut]:
    return [RoleOut.of(role) for role in session.scalars(select(Role).order_by(Role.key))]


@router.get("/permissions")
def list_permissions(_: RoleAdmin, session: SessionDep) -> list[PermissionOut]:
    rows = session.scalars(select(Permission).order_by(Permission.module, Permission.key))
    return [
        PermissionOut(key=p.key, module=p.module, name=LocalizedText.model_validate(p.name))
        for p in rows
    ]


@router.put("/roles/{key}/permissions")
def put_role_permissions(
    key: str, body: RolePermissionsIn, admin: RoleAdmin, session: SessionDep
) -> RoleOut:
    role = session.get(Role, key)
    if role is None:
        raise not_found("role")
    if role.key == ADMIN_ROLE:
        raise ApiError(409, "role_immutable")
    wanted = set(body.permissions)
    known = set(session.scalars(select(Permission.key).where(Permission.key.in_(wanted))))
    if wanted - known:
        raise ApiError(
            422, "unknown_permission", {"permissions": ", ".join(sorted(wanted - known))}
        )
    before = {p.key for p in role.permissions}
    set_role_permissions(session, role, wanted)
    audit.record(
        session,
        actor=admin,
        action="role.permissions_updated",
        entity_type="role",
        entity_id=role.key,
        summary={"granted": sorted(wanted - before), "revoked": sorted(before - wanted)},
    )
    session.commit()
    return RoleOut.of(role)
