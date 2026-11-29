"""Audit log browsing and chain verification."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select

from app.core.audit import AuditEvent, verify_chain
from app.core.dependencies import SessionDep
from app.core.pagination import Page, PageQuery, paginate
from app.core.security.deps import require
from app.core.security.principal import CurrentUser
from app.platform.schemas import AuditItem

router = APIRouter(prefix="/audit", tags=["audit"])

AuditReader = Annotated[CurrentUser, Depends(require("audit.read"))]


class VerifyOut(BaseModel):
    valid: bool
    checked: int
    first_broken_id: str | None


def _start_of(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)


@router.get("")
def list_audit(
    _: AuditReader,
    session: SessionDep,
    page: PageQuery,
    actor: str | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    module: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> Page[AuditItem]:
    """Newest first. `action` matches a prefix (`auth.`); dates are inclusive UTC days."""
    stmt = select(AuditEvent).order_by(AuditEvent.seq.desc())
    if actor:
        stmt = stmt.where(AuditEvent.actor_name == actor.strip().lower())
    if action:
        stmt = stmt.where(AuditEvent.action.startswith(action, autoescape=True))
    if entity_type:
        stmt = stmt.where(AuditEvent.entity_type == entity_type)
    if module:
        stmt = stmt.where(AuditEvent.module == module)
    if date_from:
        stmt = stmt.where(AuditEvent.at >= _start_of(date_from))
    if date_to:
        stmt = stmt.where(AuditEvent.at < _start_of(date_to + timedelta(days=1)))
    return paginate(session, stmt, page, AuditItem.of)


@router.get("/verify")
def verify(_: AuditReader, session: SessionDep) -> VerifyOut:
    result = verify_chain(session)
    return VerifyOut(
        valid=result.valid, checked=result.checked, first_broken_id=result.first_broken_id
    )
