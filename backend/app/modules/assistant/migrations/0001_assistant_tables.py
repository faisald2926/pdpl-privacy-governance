"""Assistant tables: conversations, messages and answer feedback.

Revision ID: 0001_assistant
Revises:
Depends on: core
Create Date: 2026-11-26

Written by hand to match app/modules/assistant/models.py (own branch "assistant" that depends
on the core branch); checked against autogenerate (no diff).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_assistant"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = ("assistant",)
depends_on: str | Sequence[str] | None = "core"


def upgrade() -> None:
    op.create_table(
        "assistant_conversations",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("locale", sa.String(length=2), nullable=False),
        sa.Column(
            "last_message_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("message_count", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assistant_conversations")),
    )
    op.create_index(
        "ix_assistant_conversations_user_last",
        "assistant_conversations",
        ["user_id", "last_message_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_assistant_conversations_last_message_at"),
        "assistant_conversations",
        ["last_message_at"],
        unique=False,
    )
    op.create_table(
        "assistant_messages",
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("engine", sa.String(length=16), nullable=True),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("fallback_reason", sa.String(length=48), nullable=True),
        sa.Column("citations", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("steps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("flags", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("page_context", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("rating", sa.String(length=8), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["assistant_conversations.id"],
            name=op.f("fk_assistant_messages_conversation_id_assistant_conversations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assistant_messages")),
    )
    op.create_index(
        op.f("ix_assistant_messages_conversation_id"),
        "assistant_messages",
        ["conversation_id"],
        unique=False,
    )
    op.create_table(
        "assistant_feedback",
        sa.Column("message_id", sa.Uuid(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("rating", sa.String(length=8), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("engine", sa.String(length=16), nullable=True),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("tools", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["message_id"],
            ["assistant_messages.id"],
            name=op.f("fk_assistant_feedback_message_id_assistant_messages"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assistant_feedback")),
    )
    op.create_index(
        op.f("ix_assistant_feedback_created_at"), "assistant_feedback", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_assistant_feedback_message_id"), "assistant_feedback", ["message_id"], unique=False
    )
    op.create_index(
        op.f("ix_assistant_feedback_user_id"), "assistant_feedback", ["user_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_assistant_feedback_user_id"), table_name="assistant_feedback")
    op.drop_index(op.f("ix_assistant_feedback_message_id"), table_name="assistant_feedback")
    op.drop_index(op.f("ix_assistant_feedback_created_at"), table_name="assistant_feedback")
    op.drop_table("assistant_feedback")
    op.drop_index(op.f("ix_assistant_messages_conversation_id"), table_name="assistant_messages")
    op.drop_table("assistant_messages")
    op.drop_index(
        op.f("ix_assistant_conversations_last_message_at"), table_name="assistant_conversations"
    )
    op.drop_index("ix_assistant_conversations_user_last", table_name="assistant_conversations")
    op.drop_table("assistant_conversations")
