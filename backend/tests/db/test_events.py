"""Outbox dispatch: every handler of every enabled module, at least once, idempotently."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core import settings_store
from app.core.db import Database, utcnow
from app.core.events import Event, EventDelivery, EventDispatcher, backoff_seconds, publish
from app.core.registry import ModuleRegistry, discover_modules
from tests.fake_modules import alpha, beta


@pytest.fixture
def fakes() -> ModuleRegistry:
    alpha.behaviour.update(fail_times=0, calls=[])
    beta.seen.clear()
    return ModuleRegistry(discover_modules("tests.fake_modules"))


def dispatcher(db: Database, registry: ModuleRegistry, **kwargs: float) -> EventDispatcher:
    return EventDispatcher(db, resolve=registry.event_handlers, **kwargs)  # type: ignore[arg-type]


def make_due(db: Database) -> None:
    with db.transaction() as s:
        s.execute(update(Event).values(available_at=func.now()))


def deliveries(session: Session) -> dict[str, tuple[str, int]]:
    session.expire_all()
    return {d.handler: (d.status, d.attempts) for d in session.scalars(select(EventDelivery))}


def test_publish_validates_the_type(session: Session) -> None:
    with pytest.raises(ValueError, match="invalid event type"):
        publish(session, "NoDots", {})


def test_event_reaches_every_enabled_handler(
    session: Session, clean_db: Database, fakes: ModuleRegistry
) -> None:
    event_id = publish(session, "alpha.thing.happened", {"n": 1}, source_module="alpha")
    session.commit()
    assert dispatcher(clean_db, fakes).dispatch_pending() == 1
    assert alpha.behaviour["calls"] == [("alpha", 1)]
    assert beta.seen == [str(event_id)]
    assert deliveries(session) == {"alpha": ("done", 1), "beta": ("done", 1)}
    assert session.get_one(Event, event_id).dispatched_at is not None
    assert dispatcher(clean_db, fakes).dispatch_pending() == 0


def test_failed_handler_is_retried_alone(
    session: Session, clean_db: Database, fakes: ModuleRegistry
) -> None:
    alpha.behaviour["fail_times"] = 1
    event_id = publish(session, "alpha.thing.happened", {"n": 7})
    session.commit()
    work = dispatcher(clean_db, fakes, base_backoff_s=30)

    assert work.dispatch_pending() == 1
    assert deliveries(session) == {"alpha": ("failed", 1), "beta": ("done", 1)}
    event = session.get_one(Event, event_id)
    assert event.dispatched_at is None
    assert event.last_error == "handler_failed"
    assert event.available_at > utcnow()
    # The failed handler's database writes were rolled back with its savepoint.
    assert settings_store.get_value(session, f"alpha.seen.{event_id}") is None
    assert work.dispatch_pending() == 0  # backing off

    make_due(clean_db)
    assert work.dispatch_pending() == 1
    assert deliveries(session) == {"alpha": ("done", 2), "beta": ("done", 1)}
    assert beta.seen == [str(event_id)]  # not delivered twice
    assert settings_store.get_value(session, f"alpha.seen.{event_id}") == {"n": 7}
    assert session.get_one(Event, event_id).dispatched_at is not None


def test_handler_is_marked_dead_after_max_attempts(
    session: Session, clean_db: Database, fakes: ModuleRegistry
) -> None:
    alpha.behaviour["fail_times"] = 99
    event_id = publish(session, "alpha.thing.happened", {"n": 1})
    session.commit()
    work = dispatcher(clean_db, fakes, max_delivery_attempts=2)
    work.dispatch_pending()
    make_due(clean_db)
    work.dispatch_pending()
    assert deliveries(session)["alpha"] == ("dead", 2)
    assert session.get_one(Event, event_id).dispatched_at is not None


def test_disabled_module_does_not_receive_events(
    session: Session, clean_db: Database, fakes: ModuleRegistry
) -> None:
    fakes.set_enabled(session, "beta", False, updated_by=None)
    publish(session, "alpha.thing.happened", {"n": 1})
    session.commit()
    dispatcher(clean_db, fakes).dispatch_pending()
    assert beta.seen == []
    assert set(deliveries(session)) == {"alpha"}


def test_event_without_subscribers_is_marked_dispatched(
    session: Session, clean_db: Database, fakes: ModuleRegistry
) -> None:
    event_id = publish(session, "nobody.listens", {})
    session.commit()
    assert dispatcher(clean_db, fakes).dispatch_pending() == 1
    assert session.get_one(Event, event_id).dispatched_at is not None


def test_backoff_is_exponential_and_capped() -> None:
    assert [backoff_seconds(n, base=5, cap=60) for n in range(1, 6)] == [5, 10, 20, 40, 60]
