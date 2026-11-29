"""Daily `retention.purge` job: deletes data past its retention period.

Core purges finished job payloads, dispatched events and expired sessions after the samples
period, audit events after the audit period, and notes by the notes periods
(`app.core.notes.retention`). Modules purge their own masked samples by handling the
`core.retention.purge` event this job publishes.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import delete, or_
from sqlalchemy.orm import Session

from app.core import audit
from app.core.config import Settings
from app.core.db import rowcount, utcnow
from app.core.events import Event, publish
from app.core.jobs import Job, JobContext, JobHandler, enqueue
from app.core.notes.retention import purge_notes
from app.core.security.models import UserSession
from app.core.settings_store import load_platform_settings

RETENTION_JOB = "retention.purge"
RETENTION_EVENT = "core.retention.purge"


def schedule_daily_purge(session: Session) -> Job:
    """Enqueue today's purge once (idempotent across workers via the dedupe key)."""
    today = utcnow().date().isoformat()
    return enqueue(
        session, RETENTION_JOB, {}, dedupe_key=f"{RETENTION_JOB}:{today}", max_attempts=3
    )


def make_retention_handler(settings: Settings) -> JobHandler:
    def purge(session: Session, context: JobContext) -> dict[str, Any]:
        policy = load_platform_settings(session, settings).retention
        now = utcnow()
        samples_before = now - timedelta(days=policy.samples_days)
        audit_before = now - timedelta(days=policy.audit_days)

        jobs = session.execute(
            delete(Job).where(
                Job.status.in_(("succeeded", "failed")), Job.finished_at < samples_before
            )
        )
        context.set_progress(0.25)
        events = session.execute(delete(Event).where(Event.dispatched_at < samples_before))
        sessions = session.execute(
            delete(UserSession).where(
                or_(UserSession.expires_at < now, UserSession.revoked_at.is_not(None))
            )
        )
        context.set_progress(0.5)
        notes = purge_notes(session, policy, now)
        audit_deleted = audit.purge_before(session, audit_before)
        summary = {
            **notes,
            "jobs": rowcount(jobs),
            "events": rowcount(events),
            "sessions": rowcount(sessions),
            "audit_events": audit_deleted,
            "samples_days": policy.samples_days,
            "audit_days": policy.audit_days,
            "notes_days": policy.notes_days,
            "notes_deleted_days": policy.notes_deleted_days,
        }
        publish(
            session,
            RETENTION_EVENT,
            {
                "samples_before": samples_before.isoformat(),
                "audit_before": audit_before.isoformat(),
            },
            source_module="core",
        )
        audit.record(
            session,
            actor=None,
            action="retention.purged",
            entity_type="platform",
            entity_id="retention",
            summary=summary,
        )
        return summary

    return purge
