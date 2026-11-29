"""Core notes: notes and AI-drafted notes on module objects, with their edit history.

Revision ID: 0003_core_notes
Revises: 0002_core_drop_api_keys
Create Date: 2026-11-26

Written by hand to match `app.core.notes.models`.
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_core_notes"
down_revision: str | Sequence[str] | None = "0002_core_drop_api_keys"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamp(name: str, *, nullable: bool = False, default: bool = True) -> sa.Column[Any]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=sa.text("now()") if default else None,
        nullable=nullable,
    )


def upgrade() -> None:
    op.create_table(
        "core_notes",
        sa.Column("target_ref", sa.String(length=240), nullable=False),
        sa.Column("target_module", sa.String(length=64), nullable=False),
        sa.Column("target_kind", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.String(length=160), nullable=False),
        sa.Column("target_label", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("read_permission", sa.String(length=100), nullable=False),
        sa.Column("write_permission", sa.String(length=100), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("basis", sa.String(length=16), nullable=True),
        sa.Column("generator", sa.String(length=16), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("draft", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("author_id", sa.Uuid(), nullable=True),
        sa.Column("author_name", sa.String(length=100), nullable=True),
        _timestamp("edited_at", nullable=True, default=False),
        _timestamp("confirmed_at", nullable=True, default=False),
        sa.Column("confirmed_by_id", sa.Uuid(), nullable=True),
        sa.Column("confirmed_by_name", sa.String(length=100), nullable=True),
        sa.Column("pinned", sa.Boolean(), server_default="false", nullable=False),
        _timestamp("pinned_at", nullable=True, default=False),
        _timestamp("deleted_at", nullable=True, default=False),
        sa.Column("deleted_by_name", sa.String(length=100), nullable=True),
        _timestamp("last_activity_at"),
        sa.Column("id", sa.Uuid(), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.CheckConstraint("kind IN ('note', 'ai_note')", name=op.f("ck_core_notes_kind")),
        sa.CheckConstraint(
            "(kind = 'note' AND basis IS NULL) OR "
            "(kind = 'ai_note' AND basis IN ('ai_suggested', 'confirmed'))",
            name=op.f("ck_core_notes_basis"),
        ),
        sa.CheckConstraint(
            "generator IS NULL OR generator IN ('model', 'template')",
            name=op.f("ck_core_notes_generator"),
        ),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["core_users.id"],
            name=op.f("fk_core_notes_author_id_core_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_core_notes")),
    )
    op.create_index(op.f("ix_core_notes_author_id"), "core_notes", ["author_id"])
    op.create_index(op.f("ix_core_notes_deleted_at"), "core_notes", ["deleted_at"])
    op.create_index(op.f("ix_core_notes_last_activity_at"), "core_notes", ["last_activity_at"])
    op.create_index("ix_core_notes_module_kind", "core_notes", ["target_module", "target_kind"])
    op.create_index(
        "ix_core_notes_target_live",
        "core_notes",
        ["target_ref"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_core_notes_unconfirmed",
        "core_notes",
        ["created_at"],
        postgresql_where=sa.text("basis = 'ai_suggested' AND deleted_at IS NULL"),
    )
    op.create_table(
        "core_note_revisions",
        sa.Column("note_id", sa.Uuid(), nullable=False),
        _timestamp("at"),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("actor_name", sa.String(length=100), nullable=True),
        sa.Column("action", sa.String(length=24), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("basis", sa.String(length=16), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["note_id"],
            ["core_notes.id"],
            name=op.f("fk_core_note_revisions_note_id_core_notes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_core_note_revisions")),
    )
    op.create_index(op.f("ix_core_note_revisions_note_id"), "core_note_revisions", ["note_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_core_note_revisions_note_id"), table_name="core_note_revisions")
    op.drop_table("core_note_revisions")
    op.drop_index("ix_core_notes_unconfirmed", table_name="core_notes")
    op.drop_index("ix_core_notes_target_live", table_name="core_notes")
    op.drop_index("ix_core_notes_module_kind", table_name="core_notes")
    op.drop_index(op.f("ix_core_notes_last_activity_at"), table_name="core_notes")
    op.drop_index(op.f("ix_core_notes_deleted_at"), table_name="core_notes")
    op.drop_index(op.f("ix_core_notes_author_id"), table_name="core_notes")
    op.drop_table("core_notes")
