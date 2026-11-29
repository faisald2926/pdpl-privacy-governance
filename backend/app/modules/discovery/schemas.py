"""HTTP contract of /api/m/discovery (documented in docs/modules/discovery.md, section API)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.i18n import LocalizedText

SourceKind = Literal["postgresql", "mysql", "mssql", "oracle", "file"]
Environment = Literal["production", "staging", "development", "test", "other"]
ReviewStatus = Literal["pending", "confirmed", "corrected"]
Band = Literal["high", "review", "safe_default"]
PdplCategory = Literal["non_personal", "personal", "sensitive"]
NdmoLevel = Literal["public", "confidential", "secret", "top_secret"]
ScanStatus = Literal["queued", "running", "succeeded", "failed", "retrying"]


class ReasonOut(BaseModel):
    key: str
    params: dict[str, Any] = Field(default_factory=dict)


# ------------------------------------------------------------------ sources
class ConnectionIn(BaseModel):
    host: str = Field(min_length=1, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=128)
    username: str = Field(min_length=1, max_length=128)
    password: str | None = Field(default=None, max_length=512)  # omitted on update = keep
    sslmode: Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"] | None = (
        None
    )
    schemas: list[str] = Field(default_factory=list, max_length=50)


class ConnectionOut(BaseModel):
    host: str
    port: int | None
    database: str
    username: str
    sslmode: str | None
    schemas: list[str]
    has_password: bool


class SourceIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    kind: SourceKind
    owner: str = Field(default="", max_length=160)
    business_description: str = Field(default="", max_length=4000)
    environment: Environment = "production"
    access_limits: str = Field(default="", max_length=4000)
    visible_to_roles: list[str] = Field(default_factory=list, max_length=10)
    connection: ConnectionIn | None = None
    sample_size: int = Field(default=500, ge=50, le=5000)

    @field_validator("name")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()


class SourcePatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    owner: str | None = Field(default=None, max_length=160)
    business_description: str | None = Field(default=None, max_length=4000)
    environment: Environment | None = None
    access_limits: str | None = Field(default=None, max_length=4000)
    visible_to_roles: list[str] | None = Field(default=None, max_length=10)
    connection: ConnectionIn | None = None
    sample_size: int | None = Field(default=None, ge=50, le=5000)


class ConnectionTestIn(BaseModel):
    kind: SourceKind
    connection: ConnectionIn


class ConnectionCheckOut(BaseModel):
    ok: bool
    read_only: bool | None = None
    can_write: bool = False
    write_privileges: list[str] = Field(default_factory=list)
    server_version: str = ""
    schemas: list[str] = Field(default_factory=list)
    tables: int = 0
    latency_ms: int = 0
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)
    checked_at: datetime | None = None


class FileInfoOut(BaseModel):
    filename: str
    size_bytes: int
    format: str
    uploaded_at: datetime
    tables: list[str] = Field(default_factory=list)
    pending_scan: bool


class UploadIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=4)


class SourceStats(BaseModel):
    tables: int = 0
    columns: int = 0
    personal: int = 0
    sensitive: int = 0
    pending_review: int = 0
    confirmed: int = 0


class ScanStats(BaseModel):
    model_config = ConfigDict(extra="allow")

    tables: int = 0
    columns: int = 0
    personal: int = 0
    sensitive: int = 0
    needs_review: int = 0
    high_band: int = 0
    relationships_inferred: int = 0
    memory_applied: int = 0
    changed: int = 0
    duration_ms: int = 0


class ScanOut(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    job_id: uuid.UUID | None
    status: ScanStatus
    progress: float | None
    stats: ScanStats
    error: str | None
    triggered_by: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class SourceOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: SourceKind
    owner: str
    business_description: str
    environment: Environment
    access_limits: str
    visible_to_roles: list[str]
    connection: ConnectionOut | None
    file: FileInfoOut | None
    sample_size: int
    connection_status: Literal["untested", "ok", "warning", "error"]
    connection_check: ConnectionCheckOut | None
    last_scan: ScanOut | None
    stats: SourceStats
    created_at: datetime
    updated_at: datetime


class SourceDetail(SourceOut):
    scans: list[ScanOut]


# ------------------------------------------------------------------ catalog
class TableSummary(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    schema_name: str
    table_name: str
    row_estimate: int | None
    column_count: int
    subject: str
    domain_key: str | None
    pdpl_max: PdplCategory
    ndmo_max: NdmoLevel
    personal_columns: int
    sensitive_columns: int
    pending_review: int
    value_score: int | None
    value_level: str | None
    present: bool


class ColumnSummary(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    source_name: str
    table_id: uuid.UUID
    schema_name: str
    table_name: str
    column_name: str
    data_type: str
    type_key: str
    type_name: LocalizedText
    pdpl_category: PdplCategory
    special_flags: list[str]
    ndmo_level: NdmoLevel
    identifier_strength: str
    domain_key: str
    certainty: float
    band: Band
    calibrated: bool
    needs_review: bool
    basis: str
    review_status: ReviewStatus
    reviewed_by: str | None
    reviewed_at: datetime | None
    null_rate: float | None
    memory_applied: bool
    top_reason: ReasonOut | None


class SignalOut(BaseModel):
    source: str
    producer: str
    rule: str
    type_key: str
    pdpl: PdplCategory
    strength: float
    hard: bool
    basis: str
    reason: ReasonOut
    supports: bool
    contains: list[str] = Field(default_factory=list)
    model: str | None = None  # the model that produced an AI signal


class HistoryItem(BaseModel):
    id: uuid.UUID
    at: datetime
    actor: str | None
    action: str
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    reason: str | None


class Alternative(BaseModel):
    type_key: str
    score: float
    pdpl: PdplCategory


class ColumnDetail(ColumnSummary):
    ordinal: int
    nullable: bool
    is_primary_key: bool
    is_foreign_key: bool
    references: str | None
    comment: str | None
    meaning: LocalizedText | None
    reasons: list[ReasonOut]
    signals: list[SignalOut]
    alternatives: list[Alternative]
    contains: list[str]
    machine: dict[str, Any]
    profile: dict[str, Any]
    masked_samples: list[str]
    quality: dict[str, Any]
    review_reason: str | None
    history: list[HistoryItem]
    memory: dict[str, Any] | None
    calibrated_for: str | None = None  # "rules", a model name, or None (uncalibrated)


class RelationshipOut(BaseModel):
    id: uuid.UUID
    from_table: str
    from_columns: list[str]
    to_table_id: uuid.UUID
    to_table: str
    to_columns: list[str]
    declared: bool
    confidence: float
    evidence: dict[str, Any]


class TableDetail(TableSummary):
    comment: str | None
    primary_key: list[str]
    quality: dict[str, Any]
    value: dict[str, Any]
    restrictions: list[dict[str, Any]]
    columns: list[ColumnSummary]
    relationships: list[RelationshipOut]


# ------------------------------------------------------------------ review
class ConfirmIn(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class CorrectIn(BaseModel):
    type_key: str = Field(min_length=2, max_length=40)
    pdpl_category: PdplCategory | None = None
    special_flags: list[str] | None = None
    ndmo_level: NdmoLevel | None = None
    reason: str = Field(min_length=3, max_length=1000)
    remember: bool = True


class BulkConfirmIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


class BulkConfirmOut(BaseModel):
    confirmed: int
    skipped: list[dict[str, str]]


class ReviewSummary(BaseModel):
    pending: int
    needs_review: int
    high_ready: int
    safe_default: int
    confirmed: int
    corrected: int
    by_source: list[dict[str, Any]]


# ------------------------------------------------------------------ domains
class DomainDescription(BaseModel):
    meaning: LocalizedText
    contents: LocalizedText
    boundaries: LocalizedText
    relations: LocalizedText


class DomainOut(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    source_name: str
    key: str
    name: LocalizedText
    description: DomainDescription
    basis: str
    edited_by: str | None
    edited_at: datetime | None
    stats: dict[str, Any]
    tables: list[dict[str, Any]]
    related: list[dict[str, Any]]
    ai_model: str | None = None  # the model that drafted an `ai_suggested` description


class DomainPatch(BaseModel):
    name: LocalizedText | None = None
    description: DomainDescription | None = None
    reset: bool = False  # back to the generated description


# ------------------------------------------------------------------ value & quality, overview
class TableQualityOut(BaseModel):
    table_id: uuid.UUID
    source_id: uuid.UUID
    source_name: str
    schema_name: str
    table_name: str
    row_estimate: int | None
    pdpl_max: PdplCategory
    quality: dict[str, Any]
    value: dict[str, Any]
    restrictions: list[dict[str, Any]]


class OverviewOut(BaseModel):
    kpis: dict[str, Any]
    by_pdpl: dict[str, int]
    by_ndmo: dict[str, int]
    by_flag: dict[str, int]
    by_domain: list[dict[str, Any]]
    review_preview: list[ColumnSummary]
    sources: list[SourceOut]
    recent_scans: list[ScanOut]
    calibrated: bool
    calibrated_for: str | None = None
    ai: dict[str, Any] | None = None  # the AI pass of the latest finished scan
    # Live counts behind the six catalog-building steps shown on the overview page.
    journey: dict[str, int] = Field(default_factory=dict)


# ------------------------------------------------------------------ AI layer
class AiSettingsIn(BaseModel):
    invocation: Literal["selective", "all"]
    batch_size: int = Field(ge=1, le=12)
    describe_domains: bool


class AiStatusOut(BaseModel):
    provider: str
    connected: bool
    reason: str | None
    model: str
    describe_model: str
    calibrated_for: str | None
    strength: float
    fitted_models: list[str]
    settings: AiSettingsIn
    prompt_version: str


class DraftDomainsIn(BaseModel):
    source_id: uuid.UUID
    domain_ids: list[uuid.UUID] = Field(default_factory=list)


class JobRef(BaseModel):
    job_id: uuid.UUID
    kind: str


class EvaluationOut(BaseModel):
    available: bool
    protocol: dict[str, Any]
    datasets: list[dict[str, Any]]
    approaches: list[dict[str, Any]]


class TaxonomyOut(BaseModel):
    version: str
    types: list[dict[str, Any]]
    flags: list[dict[str, Any]]
    domains: list[dict[str, Any]]
    pdpl_categories: list[dict[str, Any]]
    ndmo_levels: list[dict[str, Any]]
    roles: list[str]


# ------------------------------------------------------------------ data map
class MapSource(BaseModel):
    id: uuid.UUID
    name: str
    kind: str


class MapDomain(BaseModel):
    id: uuid.UUID | None  # the domain record (None when no domain row exists yet)
    source_id: uuid.UUID
    key: str  # "" groups tables without a domain
    name: LocalizedText
    basis: str
    tables: int
    personal: int
    sensitive: int


class MapNode(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    schema_name: str
    table_name: str
    subject: str
    domain_key: str | None
    pdpl_max: PdplCategory
    ndmo_max: NdmoLevel
    column_count: int
    personal_columns: int  # personal or sensitive (live labels)
    sensitive_columns: int
    pending_review: int
    row_estimate: int | None
    value_score: int | None
    value_level: str | None
    has_primary_key: bool
    degree: int  # distinct tables joined to this one


class MapEdge(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    from_table_id: uuid.UUID  # the table holding the key
    from_columns: list[str]
    to_table_id: uuid.UUID  # the referenced table
    to_columns: list[str]
    declared: bool
    confidence: float
    ownership: bool  # the key has the same name as the key it points to
    evidence: dict[str, float]  # inferred: name_score, overlap, checked, orphan_rate


class MapColumn(BaseModel):
    id: uuid.UUID
    table_id: uuid.UUID
    name: str
    type_key: str
    pdpl_category: PdplCategory
    identifier_strength: str
    is_primary_key: bool
    is_foreign_key: bool


class LinkTotals(BaseModel):
    tables: int = 0
    personal: int = 0
    sensitive: int = 0


class MapHub(BaseModel):
    table_id: uuid.UUID
    degree: int


class MostLinkable(BaseModel):
    column_id: uuid.UUID
    table_id: uuid.UUID
    totals: dict[str, LinkTotals]  # direct | value_match | indirect


class MapInsights(BaseModel):
    tables: int
    declared: int
    inferred: int
    hubs: list[MapHub]
    isolated: list[uuid.UUID]
    personal_without_pk: list[uuid.UUID]
    most_linkable: MostLinkable | None


class DataMapOut(BaseModel):
    generated_at: datetime
    sources: list[MapSource]
    domains: list[MapDomain]
    nodes: list[MapNode]
    edges: list[MapEdge]
    columns: list[MapColumn]
    insights: MapInsights


class PathHop(BaseModel):
    edge_id: uuid.UUID
    start_table_id: uuid.UUID  # as walked
    end_table_id: uuid.UUID
    key_table_id: uuid.UUID  # the table holding the key
    key_columns: list[str]
    ref_table_id: uuid.UUID
    ref_columns: list[str]
    declared: bool
    confidence: float
    forward: bool  # walked from the key to the referenced table


class PathOut(BaseModel):
    from_table_id: uuid.UUID
    to_table_id: uuid.UUID
    found: bool
    hops: list[PathHop]


class LinkReach(BaseModel):
    table_id: uuid.UUID
    hops: int
    via_edge_id: uuid.UUID | None
    column_ids: list[uuid.UUID] = Field(default_factory=list)


class LinkabilityOut(BaseModel):
    column_id: uuid.UUID
    table_id: uuid.UUID
    type_key: str
    matched_by_value: bool  # the identifier type is one that can be matched on its value
    direct: list[LinkReach]
    value_match: list[LinkReach]
    indirect: list[LinkReach]
    totals: dict[str, LinkTotals]


# ------------------------------------------------------------------ connection view
class ConsumerOut(BaseModel):
    key: str
    name: LocalizedText
    enabled: bool
    state: str  # ready | needs_setup | degraded | disabled
    reason_key: str | None = None


class ConnectionFactsOut(BaseModel):
    """What "How Mizan reads this database" shows. Never a password or a sample value."""

    source: dict[str, Any]  # id, name, kind, owner, environment, access limits
    connector: dict[str, Any]  # driver, host, port, database, role, sslmode, schemas, check
    read: dict[str, Any]  # sample size, last scan counts, masked samples kept, file info
    classification: dict[str, Any]  # producers, AI (model, status), bands, calibration
    review: dict[str, Any]  # pending, confirmed, corrected, corrections in memory
    consumers: list[ConsumerOut]  # modules that read the catalog through catalog.query
    retention: dict[str, int]  # samples_days, audit_days (platform settings)
