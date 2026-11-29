"""Tamper-evident audit log: append-only, hash-chained `core_audit_events`.

Each row stores `prev_hash` and `hash = sha256(prev_hash + canonical(row))`. Writers take a
transaction-scoped advisory lock so the chain never forks. A database trigger rejects
UPDATE/DELETE/TRUNCATE; only the retention purge may delete (and it moves the chain anchor).
Summaries describe a change (field names, counts, keys) and never contain raw data values.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import BigInteger, Identity, String, delete, func, select, text
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core import settings_store
from app.core.db import Base, rowcount, utcnow
from app.core.jsonutil import canonical_json, to_json_object
from app.core.request_context import current_request_id
from app.core.security.principal import CurrentUser

GENESIS_HASH = "0" * 64
ANCHOR_KEY = "audit.anchor"
# Arbitrary constant identifying the audit-chain advisory lock.
_CHAIN_LOCK_ID = 0x4D495A41  # "MIZA"

Actor = CurrentUser | None
# "api_key" may still appear in audit rows written before the machine API was removed.
ActorKind = Literal["user", "system"]


class AuditEvent(Base):
    __tablename__ = "core_audit_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), unique=True)
    at: Mapped[datetime] = mapped_column(index=True)
    actor_kind: Mapped[str] = mapped_column(String(16))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    actor_name: Mapped[str | None] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(100), index=True)
    module: Mapped[str | None] = mapped_column(String(64), index=True)
    entity_type: Mapped[str] = mapped_column(String(64), index=True)
    entity_id: Mapped[str] = mapped_column(String(100))
    summary: Mapped[dict[str, Any]]
    request_id: Mapped[str | None] = mapped_column(String(64))
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)


def _actor_fields(actor: Actor) -> tuple[ActorKind, uuid.UUID | None, str | None]:
    if isinstance(actor, CurrentUser):
        return "user", actor.id, actor.username
    return "system", None, None


def _hashable(event: AuditEvent) -> dict[str, Any]:
    return {
        "id": str(event.id),
        "at": event.at.astimezone(UTC).isoformat(),
        "actor_kind": event.actor_kind,
        "actor_id": str(event.actor_id) if event.actor_id else None,
        "actor_name": event.actor_name,
        "action": event.action,
        "module": event.module,
        "entity_type": event.entity_type,
        "entity_id": event.entity_id,
        "summary": event.summary,
        "request_id": event.request_id,
    }


def compute_hash(prev_hash: str, event: AuditEvent) -> str:
    payload = f"{prev_hash}\n{canonical_json(_hashable(event))}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _anchor_hash(session: Session) -> str:
    anchor = settings_store.get_value(session, ANCHOR_KEY)
    return str(anchor["hash"]) if anchor else GENESIS_HASH


def record(
    session: Session,
    *,
    actor: Actor,
    action: str,
    entity_type: str,
    entity_id: str | uuid.UUID,
    summary: dict[str, Any] | None = None,
    module: str | None = None,
) -> AuditEvent:
    """Append one event in the caller's transaction.

    Record it last in the transaction: the chain lock is held until commit.
    """
    session.execute(select(func.pg_advisory_xact_lock(_CHAIN_LOCK_ID)))
    last = session.scalar(select(AuditEvent.hash).order_by(AuditEvent.seq.desc()).limit(1))
    prev_hash = last or _anchor_hash(session)
    kind, actor_id, actor_name = _actor_fields(actor)
    event = AuditEvent(
        id=uuid.uuid4(),
        at=utcnow(),
        actor_kind=kind,
        actor_id=actor_id,
        actor_name=actor_name,
        action=action,
        module=module,
        entity_type=entity_type,
        entity_id=str(entity_id),
        summary=to_json_object(summary),
        request_id=current_request_id(),
        prev_hash=prev_hash,
    )
    event.hash = compute_hash(prev_hash, event)
    session.add(event)
    session.flush()
    return event


@dataclass(frozen=True)
class ChainVerification:
    valid: bool
    checked: int
    first_broken_id: str | None


def verify_chain(session: Session) -> ChainVerification:
    """Recompute every hash in order; report the first row whose link or content is broken."""
    expected_prev = _anchor_hash(session)
    checked = 0
    rows = session.scalars(
        select(AuditEvent).order_by(AuditEvent.seq).execution_options(yield_per=500)
    )
    for event in rows:
        checked += 1
        if event.prev_hash != expected_prev or compute_hash(event.prev_hash, event) != event.hash:
            return ChainVerification(valid=False, checked=checked, first_broken_id=str(event.id))
        expected_prev = event.hash
    return ChainVerification(valid=True, checked=checked, first_broken_id=None)


def purge_before(session: Session, cutoff: datetime) -> int:
    """Delete events older than `cutoff` (retention) and move the chain anchor past them."""
    session.execute(select(func.pg_advisory_xact_lock(_CHAIN_LOCK_ID)))
    last_deleted = session.execute(
        select(AuditEvent.seq, AuditEvent.hash)
        .where(AuditEvent.at < cutoff)
        .order_by(AuditEvent.seq.desc())
        .limit(1)
    ).first()
    if last_deleted is None:
        return 0
    session.execute(text("SET LOCAL mizan.audit_purge = 'on'"))
    deleted = session.execute(delete(AuditEvent).where(AuditEvent.seq <= last_deleted.seq))
    session.execute(text("SET LOCAL mizan.audit_purge = 'off'"))
    settings_store.set_value(
        session, ANCHOR_KEY, {"seq": last_deleted.seq, "hash": last_deleted.hash}
    )
    return rowcount(deleted)
