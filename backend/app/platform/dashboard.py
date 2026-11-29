"""Home page: each enabled module's KPIs and pending reviews, plus recent activity."""

from __future__ import annotations

import structlog
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from app.core.audit import AuditEvent
from app.core.contracts.common import Kpi, ModuleState
from app.core.dependencies import RegistryDep, SessionDep, SettingsDep
from app.core.logging import exception_fields
from app.core.security.deps import CurrentUserDep
from app.platform.schemas import AuditItem

log = structlog.get_logger(__name__)

router = APIRouter(prefix="/platform", tags=["platform"])

RECENT_ACTIVITY = 10


class ModuleDashboard(BaseModel):
    key: str
    status: ModuleState
    kpis: list[Kpi]
    pending_reviews: int


class DashboardOut(BaseModel):
    modules: list[ModuleDashboard]
    pending_total: int
    recent_activity: list[AuditItem]


@router.get("/dashboard")
def dashboard(
    user: CurrentUserDep, session: SessionDep, settings: SettingsDep, registry: RegistryDep
) -> DashboardOut:
    modules: list[ModuleDashboard] = []
    for spec in registry.enabled_modules(session):
        if not registry.module_permissions(spec.key) & user.permissions:
            continue
        status = registry.status(session, settings, spec.key)
        entry = ModuleDashboard(key=spec.key, status=status.state, kpis=[], pending_reviews=0)
        if spec.dashboard is not None and status.state in ("ready", "degraded"):
            try:
                with session.begin_nested():
                    summary = spec.dashboard(session, user)
            except Exception as exc:  # noqa: BLE001 - one failing module must not break the page
                log.error("module_dashboard_failed", module=spec.key, **exception_fields(exc))
                continue
            entry = entry.model_copy(
                update={"kpis": summary.kpis, "pending_reviews": summary.pending_reviews}
            )
        modules.append(entry)

    # Without audit.read a user sees only their own recent actions.
    activity = select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(RECENT_ACTIVITY)
    if not user.has("audit.read"):
        activity = activity.where(AuditEvent.actor_id == user.id)
    return DashboardOut(
        modules=modules,
        pending_total=sum(m.pending_reviews for m in modules),
        recent_activity=[AuditItem.of(event) for event in session.scalars(activity)],
    )
