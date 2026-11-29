"""Job queue: claim, success with progress, retry with exponential backoff, final failure."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.core.db import Database, utcnow
from app.core.jobs import Job, JobContext, JobError, JobHandler, JobRunner, enqueue


def runner(db: Database, handlers: dict[str, JobHandler], **kwargs: Any) -> JobRunner:
    return JobRunner(db, resolve=handlers.get, worker_id="test-worker", **kwargs)


def reload(session: Session, job: Job) -> Job:
    session.expire_all()
    return session.get_one(Job, job.id)


def db_now(session: Session) -> datetime:
    """The database clock (the one the queue compares `run_after` with), outside any snapshot."""
    return session.scalars(select(func.clock_timestamp())).one()


def make_due(db: Database, job: Job) -> None:
    with db.transaction() as s:
        s.execute(update(Job).where(Job.id == job.id).values(run_after=func.now()))


def test_success_records_result_and_progress(session: Session, clean_db: Database) -> None:
    progress_seen: list[float | None] = []

    def handler(handler_session: Session, context: JobContext) -> dict[str, Any]:
        context.set_progress(0.4)
        with clean_db.session() as observer:  # progress is visible while the job runs
            progress_seen.append(observer.get_one(Job, context.id).progress)
        context.set_progress(7.0)  # clamped
        return {"n": context.payload["n"] + 1, "attempt": context.attempt}

    job = enqueue(session, "test.ok", {"n": 1})
    session.commit()
    assert runner(clean_db, {"test.ok": handler}).run_next()
    done = reload(session, job)
    assert (done.status, done.attempts, done.progress) == ("succeeded", 1, 1.0)
    assert done.result == {"n": 2, "attempt": 1}
    assert done.finished_at is not None
    assert done.locked_by is None
    assert progress_seen == [0.4]


def test_nothing_to_do(clean_db: Database) -> None:
    assert not runner(clean_db, {}).run_next()


def test_failure_retries_with_exponential_backoff(session: Session, clean_db: Database) -> None:
    calls: list[int] = []

    def flaky(handler_session: Session, context: JobContext) -> None:
        calls.append(context.attempt)
        handler_session.execute(text("SELECT 1"))
        raise RuntimeError("transient")

    job = enqueue(session, "test.flaky", {}, max_attempts=3)
    session.commit()
    work = runner(clean_db, {"test.flaky": flaky}, base_backoff_s=10, max_backoff_s=600)

    expected_delays = [10, 20]
    for attempt, delay in enumerate(expected_delays, start=1):
        before = db_now(session)
        assert work.run_next()
        state = reload(session, job)
        assert (state.status, state.attempts) == ("retrying", attempt)
        assert state.error == "internal_error:RuntimeError"
        assert before + timedelta(seconds=delay) <= state.run_after
        assert state.run_after <= db_now(session) + timedelta(seconds=delay)
        assert not work.run_next()  # not due yet
        make_due(clean_db, job)

    assert work.run_next()
    final = reload(session, job)
    assert (final.status, final.attempts) == ("failed", 3)
    assert final.finished_at is not None
    assert calls == [1, 2, 3]


def test_handler_work_is_rolled_back_on_failure(session: Session, clean_db: Database) -> None:
    from app.core import settings_store

    def writes_then_fails(handler_session: Session, context: JobContext) -> None:
        settings_store.set_value(handler_session, "test.partial", {"x": 1})
        raise RuntimeError("after writing")

    enqueue(session, "test.partial", {}, max_attempts=1)
    session.commit()
    runner(clean_db, {"test.partial": writes_then_fails}).run_next()
    assert settings_store.get_value(session, "test.partial") is None


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (JobError("source_unreachable"), "retrying"),
        (JobError("bad_input", retryable=False), "failed"),
    ],
)
def test_job_errors(session: Session, clean_db: Database, error: JobError, status: str) -> None:
    def fails(handler_session: Session, context: JobContext) -> None:
        raise error

    job = enqueue(session, "test.err", {})
    session.commit()
    runner(clean_db, {"test.err": fails}).run_next()
    state = reload(session, job)
    assert (state.status, state.error) == (status, error.code)


def test_unknown_kind_fails_without_retry(session: Session, clean_db: Database) -> None:
    job = enqueue(session, "nobody.handles", {})
    session.commit()
    runner(clean_db, {}).run_next()
    state = reload(session, job)
    assert (state.status, state.error, state.attempts) == ("failed", "unknown_job_kind", 1)


def test_run_after_and_order(session: Session, clean_db: Database) -> None:
    order: list[str] = []
    record: Callable[[Session, JobContext], None] = lambda s, c: order.append(c.payload["name"])  # noqa: E731
    enqueue(session, "test.order", {"name": "later"}, run_after=utcnow() + timedelta(hours=1))
    enqueue(session, "test.order", {"name": "first"})
    enqueue(session, "test.order", {"name": "second"})
    session.commit()
    work = runner(clean_db, {"test.order": record})
    while work.run_next():
        pass
    assert order == ["first", "second"]


def test_dedupe_key_returns_the_existing_job(session: Session) -> None:
    first = enqueue(session, "test.daily", {}, dedupe_key="test.daily:2026-11-23")
    second = enqueue(session, "test.daily", {"other": 1}, dedupe_key="test.daily:2026-11-23")
    session.commit()
    assert first.id == second.id
    assert second.payload == {}


def test_stale_running_job_is_requeued(session: Session, clean_db: Database) -> None:
    job = enqueue(session, "test.stuck", {})
    session.commit()
    work = runner(clean_db, {}, lease_seconds=60)
    claimed = work.claim()
    assert claimed is not None
    assert claimed.id == job.id
    assert work.reap_stale() == 0  # lease still fresh
    with clean_db.transaction() as s:
        s.execute(
            update(Job).where(Job.id == job.id).values(locked_at=utcnow() - timedelta(minutes=5))
        )
    assert work.reap_stale() == 1
    state = reload(session, job)
    assert (state.status, state.error, state.locked_by) == ("retrying", "lease_expired", None)
