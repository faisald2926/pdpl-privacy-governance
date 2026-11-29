"""Tables of the notes service: `core_notes` and their edit history `core_note_revisions`.

A note belongs to one object (`target_ref` = "<module>:<kind>:<id>"). It is written by a person
(`kind = note`) or drafted by the platform (`kind = ai_note`: by a local model, or by the
deterministic template when AI is off). A draft stays `basis = ai_suggested` until a person
confirms or edits it (`basis = confirmed`). Deleting is soft (`deleted_at`); the retention
job purges deleted notes, with their history, after the configured period.

The read/write permissions and the label of the target are kept as snapshots, so a note whose
module was removed stays readable (read-only) and recognisable instead of being lost.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPrimaryKey

NOTE_KINDS = ("note", "ai_note")
NOTE_BASES = ("ai_suggested", "confirmed")
GENERATORS = ("model", "template")


class Note(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "core_notes"
    __table_args__ = (
        CheckConstraint("kind IN ('note', 'ai_note')", name="kind"),
        CheckConstraint(
            "(kind = 'note' AND basis IS NULL) OR "
            "(kind = 'ai_note' AND basis IN ('ai_suggested', 'confirmed'))",
            name="basis",
        ),
        CheckConstraint(
            "generator IS NULL OR generator IN ('model', 'template')", name="generator"
        ),
        # The thread of one object, live notes only (the common read).
        Index(
            "ix_core_notes_target_live",
            "target_ref",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_core_notes_module_kind", "target_module", "target_kind"),
        Index(
            "ix_core_notes_unconfirmed",
            "created_at",
            postgresql_where=text("basis = 'ai_suggested' AND deleted_at IS NULL"),
        ),
    )

    target_ref: Mapped[str] = mapped_column(String(240))
    target_module: Mapped[str] = mapped_column(String(64))
    target_kind: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str] = mapped_column(String(160))
    target_label: Mapped[dict[str, Any] | None]  # {"en", "ar"} snapshot (names, never values)
    read_permission: Mapped[str] = mapped_column(String(100))  # snapshots of the target's
    write_permission: Mapped[str] = mapped_column(String(100))  # permissions at write time

    kind: Mapped[str] = mapped_column(String(16), default="note")
    body: Mapped[str] = mapped_column(Text)
    basis: Mapped[str | None] = mapped_column(String(16))
    generator: Mapped[str | None] = mapped_column(String(16))  # model | template (drafts)
    model: Mapped[str | None] = mapped_column(String(100))
    # Draft metadata: fallback reason, guard counts, prompt version. Never prompt or facts text.
    draft: Mapped[dict[str, Any] | None]

    author_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("core_users.id", ondelete="SET NULL"), index=True
    )
    author_name: Mapped[str | None] = mapped_column(String(100))
    edited_at: Mapped[datetime | None]
    confirmed_at: Mapped[datetime | None]
    confirmed_by_id: Mapped[uuid.UUID | None]
    confirmed_by_name: Mapped[str | None] = mapped_column(String(100))
    pinned: Mapped[bool] = mapped_column(default=False, server_default="false")
    pinned_at: Mapped[datetime | None]
    deleted_at: Mapped[datetime | None] = mapped_column(index=True)
    deleted_by_name: Mapped[str | None] = mapped_column(String(100))
    # Last change of the content or state (retention counts from here).
    last_activity_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)


class NoteRevision(UUIDPrimaryKey, Base):
    """One entry of a note's history: who did what, and the body after a content change."""

    __tablename__ = "core_note_revisions"

    note_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("core_notes.id", ondelete="CASCADE"), index=True
    )
    at: Mapped[datetime] = mapped_column(server_default=func.now())
    actor_id: Mapped[uuid.UUID | None]
    actor_name: Mapped[str | None] = mapped_column(String(100))
    # created | drafted | edited | confirmed | pinned | unpinned | deleted | expired
    action: Mapped[str] = mapped_column(String(24))
    body: Mapped[str | None] = mapped_column(Text)
    basis: Mapped[str | None] = mapped_column(String(16))
