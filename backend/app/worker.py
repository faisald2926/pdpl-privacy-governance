"""Background worker: runs queued jobs and dispatches outbox events (`python -m app.worker`)."""

from __future__ import annotations

import os
import signal
import socket
import tempfile
import threading
import time
from pathlib import Path
from types import FrameType

import structlog

from app.core.config import Settings, get_settings
from app.core.db import Database
from app.core.events import EventDispatcher
from app.core.jobs import JobHandler, JobRunner
from app.core.logging import configure_logging, exception_fields
from app.core.notes.jobs import BULK_JOB, make_bulk_draft_handler
from app.core.registry import ModuleRegistry
from app.core.retention import RETENTION_JOB, make_retention_handler, schedule_daily_purge

log = structlog.get_logger(__name__)

HEARTBEAT_FILE = Path(tempfile.gettempdir()) / "mizan-worker.alive"
MAINTENANCE_INTERVAL_S = 60.0
ERROR_BACKOFF_S = 5.0


class Worker:
    def __init__(self, settings: Settings, db: Database, registry: ModuleRegistry) -> None:
        self._db = db
        self._settings = settings
        core_handlers: dict[str, JobHandler] = {
            RETENTION_JOB: make_retention_handler(settings),
            BULK_JOB: make_bulk_draft_handler(settings, registry),
        }
        self.jobs = JobRunner(
            db,
            resolve=lambda kind: core_handlers.get(kind) or registry.job_handler(kind),
            worker_id=f"{socket.gethostname()}:{os.getpid()}",
            lease_seconds=settings.job_lease_seconds,
        )
        self.events = EventDispatcher(db, resolve=registry.event_handlers)
        self._stop = threading.Event()
        self._next_maintenance = 0.0

    def stop(self) -> None:
        self._stop.set()

    def maintenance(self) -> None:
        """Schedule today's retention purge and recover jobs from dead workers."""
        with self._db.transaction() as session:
            schedule_daily_purge(session)
        reaped = self.jobs.reap_stale()
        if reaped:
            log.warning("stale_jobs_requeued", count=reaped)

    def run_once(self) -> bool:
        """One pass; returns True when there was work (so the loop does not sleep)."""
        now = time.monotonic()
        if now >= self._next_maintenance:
            self.maintenance()
            self._next_maintenance = now + MAINTENANCE_INTERVAL_S
        ran_job = self.jobs.run_next()
        dispatched = self.events.dispatch_pending()
        return ran_job or dispatched > 0

    def run_forever(self) -> None:
        log.info("worker_started")
        while not self._stop.is_set():
            try:
                busy = self.run_once()
                HEARTBEAT_FILE.touch()
            except Exception as exc:  # noqa: BLE001 - e.g. database restart: back off and retry
                log.error("worker_loop_failed", **exception_fields(exc))
                self._stop.wait(ERROR_BACKOFF_S)
                continue
            if not busy:
                self._stop.wait(self._settings.worker_poll_interval_s)
        log.info("worker_stopped")


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    db = Database(settings.database_url, pool_size=2)
    worker = Worker(settings, db, ModuleRegistry.discover(settings))

    def request_stop(signum: int, _: FrameType | None) -> None:
        log.info("worker_stopping", signal=signum)
        worker.stop()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    try:
        worker.run_forever()
    finally:
        db.dispose()


if __name__ == "__main__":
    main()
