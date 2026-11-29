"""Drop core_api_keys: the machine API (/api/ext/<module>) left with the Consent module.

Revision ID: 0002_core_drop_api_keys
Revises: 0001_core
Create Date: 2026-11-26

Only Consent's external API used API keys. The downgrade recreates the empty table as
0001_core defined it (the keys themselves are not recoverable: only their hashes were stored).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_core_drop_api_keys"
down_revision: str | Sequence[str] | None = "0001_core"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table("core_api_keys")


def downgrade() -> None:
    op.create_table(
        "core_api_keys",
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("prefix", sa.String(length=16), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("scopes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["core_users.id"],
            name=op.f("fk_core_api_keys_created_by_core_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_core_api_keys")),
        sa.UniqueConstraint("prefix", name=op.f("uq_core_api_keys_prefix")),
    )
