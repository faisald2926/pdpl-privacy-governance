"""Transactional outbox: modules publish events in their own transaction; the worker delivers them.

Delivery is at-least-once, per (event, handler). A handler's database work and its delivery
record commit in the same transaction, so a handler that succeeded is never called again
for the same event; one that failed is retried with exponential backoff, then marked dead.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import ForeignKey, Index, String, func, select, text, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base, Database, UUIDPrimaryKey
from app.core.jsonutil import to_json_object
from app.core.logging import exception_fields

log = structlog.get_logger(__name__)

EVENT_TYPE_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")


class Event(UUIDPrimaryKey, Base):
    __tablename__ = "core_events"
    __table_args__ = (
        # The dispatcher's queue: undelivered events by due time.
        Index(
            "ix_core_events_pending",
            "available_at",
            postgresql_where=text("dispatched_at IS NULL"),
        ),
    )

    type: Mapped[str] = mapped_column(String(100), index=True)
    payload: Mapped[dict[str, Any]]
    source_module: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    available_at: Mapped[datetime] = mapped_column(server_default=func.now())
    dispatched_at: Mapped[datetime | None] = mapped_column(index=True)
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(String(200))


class EventDelivery(Base):
    """Bookkeeping that makes handlers effectively idempotent."""

    __tablename__ = "core_event_deliveries"

    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("core_events.id", ondelete="CASCADE"), primary_key=True
    )
    handler: Mapped[str] = mapped_column(String(150), primary_key=True)
    status: Mapped[str] = mapped_column(String(16))  # done | failed | dead
    attempts: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str | None] = mapped_column(String(200))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


@dataclass(frozen=True)
class EventEnvelope:
    """What a handler receives."""

    id: uuid.UUID
    type: str
    payload: dict[str, Any]
    created_at: datetime


# Runs inside the dispatcher's transaction (in a savepoint): it must not commit or roll back.
EventHandler = Callable[[Session, EventEnvelope], None]
# Returns the (handler name, handler) pairs subscribed to an event type right now.
HandlerResolver = Callable[[Session, str], Sequence[tuple[str, EventHandler]]]


def publish(
    session: Session,
    event_type: str,
    payload: dict[str, Any] | None = None,
    *,
    source_module: str | None = None,
) -> uuid.UUID:
    """Write an event to the outbox in the caller's transaction."""
    if not EVENT_TYPE_PATTERN.match(event_type):
        raise ValueError(f"invalid event type: {event_type!r}")
    event = Event(type=event_type, payload=to_json_object(payload), source_module=source_module)
    session.add(event)
    session.flush()
    return event.id


def backoff_seconds(attempt: int, *, base: float, cap: float) -> float:
    """Exponential backoff: base, 2*base, 4*base, ... capped."""
    return float(min(base * 2 ** max(attempt - 1, 0), cap))


class EventDispatcher:
    def __init__(
        self,
        db: Database,
        resolve: HandlerResolver,
        *,
        batch_size: int = 20,
        max_delivery_attempts: int = 8,
        base_backoff_s: float = 5.0,
        max_backoff_s: float = 3600.0,
    ) -> None:
        self._db = db
        self._resolve = resolve
        self._batch_size = batch_size
        self._max_attempts = max_delivery_attempts
        self._base = base_backoff_s
        self._cap = max_backoff_s

    def dispatch_pending(self) -> int:
        """Process up to one batch of due events; returns how many were processed."""
        processed = 0
        for _ in range(self._batch_size):
            with self._db.session() as session:
                event = session.scalars(
                    select(Event)
                    .where(Event.dispatched_at.is_(None), Event.available_at <= func.now())
                    .order_by(Event.available_at, Event.created_at)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                ).first()
                if event is None:
                    break
                self._deliver(session, event)
                session.commit()
                processed += 1
        return processed

    def _deliver(self, session: Session, event: Event) -> None:
        envelope = EventEnvelope(
            id=event.id, type=event.type, payload=dict(event.payload), created_at=event.created_at
        )
        deliveries = {
            d.handler: d
            for d in session.scalars(
                select(EventDelivery).where(EventDelivery.event_id == event.id)
            )
        }
        retry_needed = False
        for name, handler in self._resolve(session, event.type):
            delivery = deliveries.get(name)
            if delivery is not None and delivery.status in ("done", "dead"):
                continue
            if delivery is None:
                delivery = EventDelivery(
                    event_id=event.id, handler=name, status="failed", attempts=0
                )
                session.add(delivery)
            delivery.attempts += 1
            try:
                with session.begin_nested():
                    handler(session, envelope)
            except Exception as exc:  # noqa: BLE001 - a handler failure must not stop the others
                fields = exception_fields(exc)
                dead = delivery.attempts >= self._max_attempts
                delivery.status = "dead" if dead else "failed"
                delivery.last_error = fields["error_type"]
                retry_needed = retry_needed or not dead
                log.warning(
                    "event_handler_failed",
                    event_id=str(event.id),
                    event_type=event.type,
                    handler=name,
                    attempt=delivery.attempts,
                    dead=dead,
                    **fields,
                )
            else:
                delivery.status = "done"
                delivery.last_error = None
        # Timestamps come from the database clock, the same clock the queue query compares to.
        attempts = event.attempts + 1
        values: dict[str, object] = {"attempts": attempts}
        if retry_needed:
            delay = backoff_seconds(attempts, base=self._base, cap=self._cap)
            values |= {
                "available_at": func.now() + timedelta(seconds=delay),
                "last_error": "handler_failed",
            }
        else:
            values |= {"dispatched_at": func.now(), "last_error": None}
        session.execute(update(Event).where(Event.id == event.id).values(**values))
