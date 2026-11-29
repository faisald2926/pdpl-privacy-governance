"""Fake provider module: a capability, handlers, routers, an AI task and a dashboard."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import settings_store
from app.core.ai.tasks import AiTask, ai_tasks
from app.core.contracts import (
    CATALOG_QUERY,
    CatalogSummary,
    DashboardSummary,
    DataElementRef,
    Kpi,
    ModuleStatus,
)
from app.core.events import EventEnvelope
from app.core.i18n import l10n
from app.core.jobs import JobContext
from app.core.module_spec import ModuleSpec, PermissionSpec
from app.core.security.deps import require
from app.core.security.principal import CurrentUser

# Test hooks: how many times the event handler should still fail, and what it saw.
behaviour: dict[str, Any] = {"fail_times": 0, "calls": []}


class FakeCatalog:
    def __init__(self, session: Session) -> None:
        self.session = session

    def summary(self) -> CatalogSummary:
        return CatalogSummary(systems=1, elements=2, personal=1, sensitive=0, pending_review=1)

    def elements(
        self, *, system: str | None = None, personal_only: bool = False
    ) -> list[DataElementRef]:
        return []

    def element(self, element_id: str) -> DataElementRef | None:
        return None


def on_thing(session: Session, event: EventEnvelope) -> None:
    behaviour["calls"].append(("alpha", event.payload.get("n")))
    settings_store.set_value(session, f"alpha.seen.{event.id}", {"n": event.payload.get("n")})
    if behaviour["fail_times"] > 0:
        behaviour["fail_times"] -= 1
        raise RuntimeError("simulated handler failure")


def do_work(session: Session, context: JobContext) -> dict[str, Any]:
    context.set_progress(0.5)
    return {"doubled": int(context.payload["n"]) * 2}


def _dashboard(session: Session, user: CurrentUser) -> DashboardSummary:
    return DashboardSummary(
        kpis=[Kpi(key="elements", label=l10n("Elements", "العناصر"), value=2)], pending_reviews=3
    )


router = APIRouter()


@router.get("/ping")
def ping(_: Annotated[CurrentUser, Depends(require("alpha.read"))]) -> dict[str, str]:
    return {"pong": "alpha"}


class Classification(BaseModel):
    label: str


CLASSIFY = ai_tasks.register(
    AiTask(
        key="alpha.classify",
        module="alpha",
        name=l10n("Classify", "تصنيف"),
        default_model="fake-model:1b",
        output=Classification,
    )
)


module = ModuleSpec(
    key="alpha",
    name=l10n("Alpha", "ألفا"),
    description=l10n("Fake provider", "وحدة تجريبية"),
    order=1,
    status=lambda _ctx: ModuleStatus.ready(),
    router=router,
    permissions=[PermissionSpec("alpha.read", l10n("Read alpha", "قراءة ألفا"))],
    default_role_grants={"auditor": ["alpha.read"]},
    provides={CATALOG_QUERY: FakeCatalog},
    event_handlers={"alpha.thing.happened": on_thing},
    job_handlers={"alpha.work": do_work},
    dashboard=_dashboard,
)
