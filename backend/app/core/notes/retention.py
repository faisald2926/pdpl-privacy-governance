"""Retention of notes, run by the daily `retention.purge` job (`app.core.retention`).

* A live note untouched for `retention.notes_days` (default 1825) is removed (soft delete,
  history entry `expired`).
* A removed note is purged for good, with its history, `retention.notes_deleted_days`
  (default 30) after it was removed.

The retention job records both counts in its audit event.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, insert, update
from sqlalchemy.orm import Session

from app.core.db import rowcount
from app.core.notes.models import Note, NoteRevision
from app.core.settings_store import RetentionSettings


def purge_notes(session: Session, policy: RetentionSettings, now: datetime) -> dict[str, int]:
    expire_before = now - timedelta(days=policy.notes_days)
    purge_before = now - timedelta(days=policy.notes_deleted_days)
    expired = list(
        session.scalars(
            update(Note)
            .where(Note.deleted_at.is_(None), Note.last_activity_at < expire_before)
            .values(deleted_at=now, deleted_by_name=None)
            .returning(Note.id)
        )
    )
    if expired:
        session.execute(
            insert(NoteRevision),
            [
                {"id": uuid.uuid4(), "note_id": note_id, "at": now, "action": "expired"}
                for note_id in expired
            ],
        )
    purged = session.execute(delete(Note).where(Note.deleted_at < purge_before))
    return {"notes_expired": len(expired), "notes_purged": rowcount(purged)}
