"""Fake consumer module: degrades without `catalog.query`; its dashboard always fails."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.contracts import CATALOG_QUERY, DashboardSummary, ModuleStatus
from app.core.events import EventEnvelope
from app.core.i18n import l10n
from app.core.module_spec import ModuleSpec, PermissionSpec, StatusContext
from app.core.security.principal import CurrentUser

seen: list[str] = []


def _status(context: StatusContext) -> ModuleStatus:
    if not context.capability_available(CATALOG_QUERY):
        return ModuleStatus.degraded("beta.status.catalog_missing")
    return ModuleStatus.ready()


def on_thing(session: Session, event: EventEnvelope) -> None:
    seen.append(str(event.id))


def _dashboard(session: Session, user: CurrentUser) -> DashboardSummary:
    raise RuntimeError("simulated dashboard failure")


module = ModuleSpec(
    key="beta",
    name=l10n("Beta", "بيتا"),
    description=l10n("Fake consumer", "وحدة مستهلكة تجريبية"),
    order=2,
    status=_status,
    permissions=[PermissionSpec("beta.read", l10n("Read beta", "قراءة بيتا"))],
    default_role_grants={"auditor": ["beta.read"]},
    consumes=[CATALOG_QUERY],
    event_handlers={"alpha.thing.happened": on_thing},
    dashboard=_dashboard,
)
