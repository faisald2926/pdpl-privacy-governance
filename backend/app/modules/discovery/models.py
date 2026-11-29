"""Discovery tables (prefix `discovery_`). Only metadata, labels and masked samples are stored;
an uploaded file is kept encrypted until its scan has run, then deleted."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Float, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPrimaryKey


class Source(UUIDPrimaryKey, Timestamps, Base):
    """An information asset: a read-only database connection or an uploaded file."""

    __tablename__ = "discovery_sources"

    name: Mapped[str] = mapped_column(String(120), unique=True)
    kind: Mapped[str] = mapped_column(String(16))  # postgresql | mysql | mssql | oracle | file
    owner: Mapped[str] = mapped_column(String(160), default="")
    business_description: Mapped[str] = mapped_column(Text, default="")
    environment: Mapped[str] = mapped_column(String(16), default="production")
    access_limits: Mapped[str] = mapped_column(Text, default="")
    visible_to_roles: Mapped[list[str]] = mapped_column(default=list)  # empty = every reader
    connection: Mapped[dict[str, Any] | None]  # host, port, database, username, sslmode, schemas
    secret_encrypted: Mapped[str | None] = mapped_column(Text)  # Fernet (core SecretBox)
    sample_size: Mapped[int] = mapped_column(default=500)
    connection_status: Mapped[str] = mapped_column(String(16), default="untested")
    connection_check: Mapped[dict[str, Any] | None]
    file_info: Mapped[dict[str, Any] | None]
    last_scan_id: Mapped[uuid.UUID | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("core_users.id", ondelete="SET NULL")
    )


class Upload(UUIDPrimaryKey, Base):
    """An uploaded CSV/XLSX awaiting its scan (encrypted; deleted after a successful scan)."""

    __tablename__ = "discovery_uploads"

    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("discovery_sources.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    content_encrypted: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Scan(UUIDPrimaryKey, Base):
    __tablename__ = "discovery_scans"

    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("discovery_sources.id", ondelete="CASCADE"), index=True
    )
    job_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(String(16), default="queued")
    stats: Mapped[dict[str, Any]] = mapped_column(default=dict)
    error: Mapped[str | None] = mapped_column(String(200))
    triggered_by: Mapped[uuid.UUID | None]
    triggered_by_name: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class CatalogTable(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "discovery_tables"
    __table_args__ = (UniqueConstraint("source_id", "schema_name", "table_name"),)

    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("discovery_sources.id", ondelete="CASCADE"), index=True
    )
    schema_name: Mapped[str] = mapped_column(String(128), default="")
    table_name: Mapped[str] = mapped_column(String(256))
    row_estimate: Mapped[int | None] = mapped_column(BigInteger)
    column_count: Mapped[int] = mapped_column(default=0)
    primary_key: Mapped[list[str]] = mapped_column(default=list)
    foreign_keys: Mapped[dict[str, Any]] = mapped_column(default=dict)  # {"declared": [...]}
    comment: Mapped[str | None] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(String(16), default="unknown")
    domain_key: Mapped[str | None] = mapped_column(String(32))
    pdpl_max: Mapped[str] = mapped_column(String(16), default="non_personal")
    ndmo_max: Mapped[str] = mapped_column(String(16), default="public")
    personal_columns: Mapped[int] = mapped_column(default=0)
    sensitive_columns: Mapped[int] = mapped_column(default=0)
    quality: Mapped[dict[str, Any]] = mapped_column(default=dict)
    value: Mapped[dict[str, Any]] = mapped_column(default=dict)
    restrictions: Mapped[list[Any]] = mapped_column(JSONB, default=list)  # list of objects (JSONB)
    present: Mapped[bool] = mapped_column(default=True)
    last_scan_id: Mapped[uuid.UUID | None]


class CatalogColumn(UUIDPrimaryKey, Timestamps, Base):
    """A data element: one column with its classification, profile and review state."""

    __tablename__ = "discovery_columns"
    __table_args__ = (
        UniqueConstraint("table_id", "column_name"),
        Index("ix_discovery_columns_review", "source_id", "review_status", "band"),
    )

    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("discovery_sources.id", ondelete="CASCADE"), index=True
    )
    table_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("discovery_tables.id", ondelete="CASCADE"), index=True
    )
    column_name: Mapped[str] = mapped_column(String(256))
    ordinal: Mapped[int] = mapped_column(default=0)
    data_type: Mapped[str] = mapped_column(String(128), default="")
    nullable: Mapped[bool] = mapped_column(default=True)
    is_primary_key: Mapped[bool] = mapped_column(default=False)
    is_foreign_key: Mapped[bool] = mapped_column(default=False)
    references: Mapped[str | None] = mapped_column(String(400))
    comment: Mapped[str | None] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(32), index=True)

    type_key: Mapped[str] = mapped_column(String(40), default="unknown")
    pdpl_category: Mapped[str] = mapped_column(String(16), default="personal", index=True)
    special_flags: Mapped[list[str]] = mapped_column(default=list)
    ndmo_level: Mapped[str] = mapped_column(String(16), default="confidential")
    identifier_strength: Mapped[str] = mapped_column(String(16), default="none")
    domain_key: Mapped[str] = mapped_column(String(32), default="technical")
    certainty: Mapped[float] = mapped_column(Float, default=0.0)
    band: Mapped[str] = mapped_column(String(16), default="safe_default")
    needs_review: Mapped[bool] = mapped_column(default=True)
    calibrated: Mapped[bool] = mapped_column(default=False)
    basis: Mapped[str] = mapped_column(String(24), default="rule")
    reasons: Mapped[list[Any]] = mapped_column(JSONB, default=list)  # [{key, params}] (JSONB)
    signals: Mapped[list[Any]] = mapped_column(
        JSONB, default=list
    )  # [{source, producer, ...}] (JSONB)
    alternatives: Mapped[list[Any]] = mapped_column(
        JSONB, default=list
    )  # [{type_key, score, pdpl}]
    contains: Mapped[list[str]] = mapped_column(default=list)
    meaning: Mapped[dict[str, Any]] = mapped_column(default=dict)  # {"en", "ar"}
    machine: Mapped[dict[str, Any]] = mapped_column(default=dict)  # latest machine decision
    memory_applied: Mapped[bool] = mapped_column(default=False)

    profile: Mapped[dict[str, Any]] = mapped_column(default=dict)
    masked_samples: Mapped[list[str]] = mapped_column(default=list)
    quality: Mapped[dict[str, Any]] = mapped_column(default=dict)

    review_status: Mapped[str] = mapped_column(String(16), default="pending")
    reviewed_by: Mapped[uuid.UUID | None]
    reviewed_by_name: Mapped[str | None] = mapped_column(String(100))
    reviewed_at: Mapped[datetime | None]
    review_reason: Mapped[str | None] = mapped_column(Text)
    present: Mapped[bool] = mapped_column(default=True)
    last_scan_id: Mapped[uuid.UUID | None]


class ColumnHistory(UUIDPrimaryKey, Base):
    __tablename__ = "discovery_column_history"

    column_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("discovery_columns.id", ondelete="CASCADE"), index=True
    )
    at: Mapped[datetime] = mapped_column(server_default=func.now())
    actor_id: Mapped[uuid.UUID | None]
    actor_name: Mapped[str | None] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(
        String(32)
    )  # classified | reclassified | confirmed | corrected | memory_applied
    before: Mapped[dict[str, Any] | None]
    after: Mapped[dict[str, Any] | None]
    reason: Mapped[str | None] = mapped_column(Text)
    scan_id: Mapped[uuid.UUID | None]


class Correction(UUIDPrimaryKey, Timestamps, Base):
    """Correction memory: a specialist's decision, applied to the same fingerprint on rescans."""

    __tablename__ = "discovery_corrections"

    fingerprint: Mapped[str] = mapped_column(String(32), unique=True)
    column_label: Mapped[str] = mapped_column(String(400), default="")
    type_key: Mapped[str] = mapped_column(String(40))
    pdpl_category: Mapped[str] = mapped_column(String(16))
    special_flags: Mapped[list[str]] = mapped_column(default=list)
    ndmo_level: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(Text, default="")
    evidence_digest: Mapped[str] = mapped_column(String(32), default="")
    corrected_by: Mapped[uuid.UUID | None]
    corrected_by_name: Mapped[str | None] = mapped_column(String(100))


class Relationship(UUIDPrimaryKey, Base):
    __tablename__ = "discovery_relationships"

    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("discovery_sources.id", ondelete="CASCADE"), index=True
    )
    from_table_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("discovery_tables.id", ondelete="CASCADE")
    )
    from_columns: Mapped[list[str]] = mapped_column(default=list)
    to_table_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("discovery_tables.id", ondelete="CASCADE")
    )
    to_columns: Mapped[list[str]] = mapped_column(default=list)
    declared: Mapped[bool] = mapped_column(default=False)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    evidence: Mapped[dict[str, Any]] = mapped_column(default=dict)
    last_scan_id: Mapped[uuid.UUID | None]


class Domain(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "discovery_domains"
    __table_args__ = (UniqueConstraint("source_id", "key"),)

    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("discovery_sources.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[str] = mapped_column(String(48))
    name: Mapped[dict[str, Any]] = mapped_column(default=dict)
    description: Mapped[dict[str, Any]] = mapped_column(
        default=dict
    )  # meaning/contents/boundaries/relations
    generated: Mapped[dict[str, Any]] = mapped_column(default=dict)  # last templated description
    basis: Mapped[str] = mapped_column(String(24), default="rule")
    edited_by: Mapped[uuid.UUID | None]
    edited_by_name: Mapped[str | None] = mapped_column(String(100))
    edited_at: Mapped[datetime | None]
    stats: Mapped[dict[str, Any]] = mapped_column(default=dict)
    tables: Mapped[list[Any]] = mapped_column(JSONB, default=list)  # [{id, schema, name, columns}]
    related: Mapped[list[Any]] = mapped_column(JSONB, default=list)  # [{key, via, columns}]
