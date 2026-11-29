"""Assistant tables: per-user conversations, their messages, and answer feedback.

What is stored: the user's question *after masking* (e-mails, phones, IDs, IBANs and card
numbers replaced by tags before anything else sees it), the final answer, its citations and the
tool steps (names and timings, never tool data). Conversations expire after the retention
period (module setting, default: the platform's samples period) and users can delete them.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPrimaryKey


class Conversation(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "assistant_conversations"
    __table_args__ = (Index("ix_assistant_conversations_user_last", "user_id", "last_message_at"),)

    user_id: Mapped[uuid.UUID]
    title: Mapped[str] = mapped_column(String(200))  # the first (masked) question, shortened
    locale: Mapped[str] = mapped_column(String(2), default="ar")
    last_message_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    message_count: Mapped[int] = mapped_column(default=0)


class Message(UUIDPrimaryKey, Base):
    __tablename__ = "assistant_messages"

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("assistant_conversations.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    role: Mapped[str] = mapped_column(String(16))  # user | assistant
    content: Mapped[str] = mapped_column(Text, default="")
    engine: Mapped[str | None] = mapped_column(String(16))  # ai | fallback (assistant only)
    model: Mapped[str | None] = mapped_column(String(120))
    fallback_reason: Mapped[str | None] = mapped_column(String(48))
    citations: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    steps: Mapped[list[Any]] = mapped_column(JSONB, default=list)  # [{tool, status, ms}]
    flags: Mapped[list[str]] = mapped_column(default=list)  # masked:<kind>, legal_guard, ...
    page_context: Mapped[dict[str, Any] | None]
    latency_ms: Mapped[int | None]
    rating: Mapped[str | None] = mapped_column(String(8))  # up | down (latest feedback)


class Feedback(UUIDPrimaryKey, Base):
    """Thumbs up/down on an answer, kept for evaluation (no question or answer text)."""

    __tablename__ = "assistant_feedback"

    message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("assistant_messages.id", ondelete="SET NULL"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    rating: Mapped[str] = mapped_column(String(8))  # up | down
    comment: Mapped[str | None] = mapped_column(Text)  # masked, at most 500 characters
    engine: Mapped[str | None] = mapped_column(String(16))
    model: Mapped[str | None] = mapped_column(String(120))
    tools: Mapped[list[str]] = mapped_column(default=list)
