"""Postgres-backed job queue (`FOR UPDATE SKIP LOCKED`), run by the worker.

A handler's work and the job's `succeeded` status commit together. Failures are retried with
exponential backoff until `max_attempts`; a worker that dies mid-job loses its lease and the
job is retried. Progress updates are committed separately so the UI can poll them.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal, get_args

import structlog
from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    String,
    case,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base, Database, Timestamps, UUIDPrimaryKey, rowcount
from app.core.events import backoff_seconds
from app.core.i18n import MessageParams
from app.core.jsonutil import to_json_object
from app.core.logging import exception_fields

log = structlog.get_logger(__name__)

JobStatus = Literal["queued", "running", "succeeded", "failed", "retrying"]
RUNNABLE: tuple[JobStatus, ...] = ("queued", "retrying")


class Job(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "core_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ({})".format(", ".join(f"'{s}'" for s in get_args(JobStatus))),
            name="status",
        ),
        # The worker's queue: runnable jobs by due time.
        Index("ix_core_jobs_status_run_after", "status", "run_after"),
    )

    kind: Mapped[str] = mapped_column(String(100), index=True)
    payload: Mapped[dict[str, Any]]
    status: Mapped[str] = mapped_column(String(16), default="queued")
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(default=5)
    run_after: Mapped[datetime] = mapped_column(server_default=func.now())
    locked_by: Mapped[str | None] = mapped_column(String(100))
    locked_at: Mapped[datetime | None]
    progress: Mapped[float | None] = mapped_column(Float)
    result: Mapped[dict[str, Any] | None]
    error: Mapped[str | None] = mapped_column(String(200))
    dedupe_key: Mapped[str | None] = mapped_column(String(200), unique=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("core_users.id", ondelete="SET NULL")
    )
    finished_at: Mapped[datetime | None]


class JobError(Exception):
    """A failure with a safe, translatable message key. `retryable=False` fails the job at once."""

    def __init__(
        self, code: str, params: MessageParams | None = None, *, retryable: bool = True
    ) -> None:
        super().__init__(code)
        self.code = code
        self.params = params or {}
        self.retryable = retryable


@dataclass
class JobContext:
    """What a job handler receives besides its session."""

    id: uuid.UUID
    kind: str
    payload: dict[str, Any]
    attempt: int
    _report: Callable[[float], None] = field(repr=False)

    def set_progress(self, fraction: float) -> None:
        """Report progress in [0, 1]; committed immediately and also renews the lease."""
        self._report(min(max(fraction, 0.0), 1.0))


# A handler returns a JSON-able result (or None) and raises JobError for expected failures.
# The runner commits its work together with the `succeeded` status; it should not commit itself.
JobHandler = Callable[[Session, JobContext], dict[str, Any] | None]
JobResolver = Callable[[str], JobHandler | None]


def enqueue(
    session: Session,
    kind: str,
    payload: dict[str, Any] | None = None,
    *,
    run_after: datetime | None = None,
    max_attempts: int = 5,
    created_by: uuid.UUID | None = None,
    dedupe_key: str | None = None,
) -> Job:
    """Queue a job in the caller's transaction. With `dedupe_key`, an existing job is returned."""
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "kind": kind,
        "payload": to_json_object(payload),
        "status": "queued",
        "max_attempts": max_attempts,
        "created_by": created_by,
        "dedupe_key": dedupe_key,
    }
    if run_after is not None:
        values["run_after"] = run_after
    stmt = insert(Job).values(**values)
    if dedupe_key is not None:
        stmt = stmt.on_conflict_do_nothing(index_elements=[Job.dedupe_key])
    inserted = session.execute(stmt.returning(Job.id)).scalar_one_or_none()
    if inserted is None:  # a job with this dedupe key already exists
        return session.scalars(select(Job).where(Job.dedupe_key == dedupe_key)).one()
    return session.get_one(Job, inserted)


@dataclass(frozen=True)
class ClaimedJob:
    id: uuid.UUID
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int


class JobRunner:
    def __init__(
        self,
        db: Database,
        resolve: JobResolver,
        *,
        worker_id: str,
        lease_seconds: int = 900,
        base_backoff_s: float = 2.0,
        max_backoff_s: float = 600.0,
    ) -> None:
        self._db = db
        self._resolve = resolve
        self._worker_id = worker_id
        self._lease = timedelta(seconds=lease_seconds)
        self._base = base_backoff_s
        self._cap = max_backoff_s

    def claim(self) -> ClaimedJob | None:
        """Atomically take the oldest due job."""
        due = (
            select(Job.id)
            .where(Job.status.in_(RUNNABLE), Job.run_after <= func.now())
            .order_by(Job.run_after, Job.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
            .scalar_subquery()
        )
        stmt = (
            update(Job)
            .where(Job.id == due)
            .values(
                status="running",
                attempts=Job.attempts + 1,
                locked_by=self._worker_id,
                locked_at=func.now(),
            )
            .returning(Job.id, Job.kind, Job.payload, Job.attempts, Job.max_attempts)
        )
        with self._db.transaction() as session:
            row = session.execute(stmt).first()
        if row is None:
            return None
        return ClaimedJob(
            id=row.id,
            kind=row.kind,
            payload=dict(row.payload),
            attempts=row.attempts,
            max_attempts=row.max_attempts,
        )

    def run_next(self) -> bool:
        """Run one due job if there is one; returns whether a job was run."""
        claimed = self.claim()
        if claimed is None:
            return False
        handler = self._resolve(claimed.kind)
        if handler is None:
            self._fail(claimed, "unknown_job_kind", retryable=False)
            return True
        context = JobContext(
            id=claimed.id,
            kind=claimed.kind,
            payload=claimed.payload,
            attempt=claimed.attempts,
            _report=lambda fraction: self._report_progress(claimed.id, fraction),
        )
        log.info("job_started", job_id=str(claimed.id), kind=claimed.kind, attempt=claimed.attempts)
        try:
            with self._db.session() as session:
                result = handler(session, context)
                self._mark_succeeded(session, claimed.id, result)
                session.commit()
        except JobError as exc:
            self._fail(claimed, exc.code, retryable=exc.retryable)
        except Exception as exc:  # noqa: BLE001 - any handler failure is recorded, not raised
            log.warning(
                "job_crashed", job_id=str(claimed.id), kind=claimed.kind, **exception_fields(exc)
            )
            self._fail(claimed, f"internal_error:{type(exc).__name__}", retryable=True)
        else:
            log.info("job_succeeded", job_id=str(claimed.id), kind=claimed.kind)
        return True

    def reap_stale(self) -> int:
        """Return jobs whose worker stopped renewing its lease to the queue (or fail them)."""
        stmt = (
            update(Job)
            .where(Job.status == "running", Job.locked_at < func.now() - self._lease)
            .values(
                status=case((Job.attempts >= Job.max_attempts, "failed"), else_="retrying"),
                locked_by=None,
                locked_at=None,
                error="lease_expired",
                run_after=func.now(),
            )
        )
        with self._db.transaction() as session:
            return rowcount(session.execute(stmt))

    def _mark_succeeded(
        self, session: Session, job_id: uuid.UUID, result: dict[str, Any] | None
    ) -> None:
        session.execute(
            update(Job)
            .where(Job.id == job_id, Job.locked_by == self._worker_id)
            .values(
                status="succeeded",
                result=to_json_object(result) if result is not None else None,
                progress=1.0,
                error=None,
                locked_by=None,
                locked_at=None,
                finished_at=func.now(),
            )
        )

    def _fail(self, claimed: ClaimedJob, error: str, *, retryable: bool) -> None:
        final = not retryable or claimed.attempts >= claimed.max_attempts
        delay = backoff_seconds(claimed.attempts, base=self._base, cap=self._cap)
        values: dict[str, Any] = {
            "status": "failed" if final else "retrying",
            "error": error[:200],
            "locked_by": None,
            "locked_at": None,
        }
        if final:
            values["finished_at"] = func.now()
        else:
            values["run_after"] = func.now() + timedelta(seconds=delay)
        with self._db.transaction() as session:
            session.execute(
                update(Job)
                .where(Job.id == claimed.id, Job.locked_by == self._worker_id)
                .values(**values)
            )
        log.info(
            "job_failed" if final else "job_retry_scheduled", job_id=str(claimed.id), error=error
        )

    def _report_progress(self, job_id: uuid.UUID, fraction: float) -> None:
        with self._db.transaction() as session:
            session.execute(
                update(Job)
                .where(Job.id == job_id, Job.locked_by == self._worker_id)
                .values(progress=fraction, locked_at=func.now())
            )
