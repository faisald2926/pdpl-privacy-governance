"""Platform (core) HTTP API, mounted under /api. Contract: docs/api-platform.md."""

from fastapi import APIRouter

from app.platform import (
    admin_roles,
    admin_users,
    ai,
    audit,
    auth,
    dashboard,
    health,
    jobs,
    modules,
    notes,
    settings,
)

api_router = APIRouter()
for _module in (
    health,
    auth,
    modules,
    dashboard,
    settings,
    ai,
    jobs,
    audit,
    admin_users,
    admin_roles,
    notes,
):
    api_router.include_router(_module.router)

__all__ = ["api_router"]
