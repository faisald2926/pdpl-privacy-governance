"""`catalog.query`: read access to the data catalog (provided by Discovery)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from app.core.ai.types import Basis
from app.core.i18n import LocalizedText

CATALOG_QUERY = "catalog.query"

PdplCategory = Literal["non_personal", "personal", "sensitive"]
NdmoLevel = Literal["public", "confidential", "secret", "top_secret"]


class DataElementRef(BaseModel):
    """One catalogued field, with its current classification (labels from data/taxonomy)."""

    model_config = ConfigDict(frozen=True)

    id: str
    system: str
    table: str
    column: str
    type_key: str | None = None
    domain: str | None = None
    pdpl_category: PdplCategory
    special_flags: list[str] = Field(default_factory=list)
    ndmo_level: NdmoLevel
    basis: Basis
    confirmed: bool


class CatalogSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    systems: int
    elements: int
    personal: int
    sensitive: int
    pending_review: int


@runtime_checkable
class CatalogQuery(Protocol):
    # `viewer_roles`: the roles of the person a call is made for; a source whose
    # `visible_to_roles` shares none of them is left out. `None` = no filtering (system callers).
    def summary(self) -> CatalogSummary: ...

    def elements(
        self,
        *,
        system: str | None = None,
        personal_only: bool = False,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[DataElementRef]: ...

    def element(
        self, element_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> DataElementRef | None: ...


# --- Explore extension (additive). Provided by the same object as `catalog.query`; consumers
# check `isinstance(provider, CatalogExploreQuery)` and treat a provider without it as degraded.
# Read-only, no raw or masked sample values. `viewer_roles`: the roles of the person on whose
# behalf the call is made; sources whose `visible_to_roles` excludes all of them are left out
# (None = no filtering, for system callers only).


class SourceRef(BaseModel):
    """An information asset in the asset register: a registered source system."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    kind: str  # postgresql | mysql | mssql | oracle | file
    owner: str = ""
    business_description: str = ""
    environment: str = ""
    access_limits: str = ""
    connection_status: str = "untested"  # untested | ok | warning | failed
    read_only: bool | None = None  # None = not verified
    last_scan_at: datetime | None = None
    tables: int = 0
    columns: int = 0
    personal: int = 0
    sensitive: int = 0
    pending_review: int = 0


class ValueReasonRef(BaseModel):
    """One reason a table's value score is reduced (a quality defect or a usage restriction)."""

    model_config = ConfigDict(frozen=True)

    key: str  # quality finding or restriction kind, e.g. consistency_format, consent_unknown
    impact: int = 0  # points taken off the value score
    column: str | None = None
    rate: float | None = None  # share of the sampled values, 0..1
    count: int | None = None
    check: str | None = None  # the format or checksum that failed, e.g. phone


class RestrictionRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: str
    column: str | None = None
    severity: str | None = None
    rate: float | None = None
    types: list[str] = Field(default_factory=list)  # special-category types, when given


class TableRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    source_id: str
    system: str
    schema_name: str = ""
    table: str
    row_estimate: int | None = None
    column_count: int = 0
    domain: str | None = None
    subject: str = "unknown"  # whose data the rows are about (taxonomy subject)
    pdpl_max: PdplCategory = "non_personal"
    ndmo_max: NdmoLevel = "public"
    personal_columns: int = 0
    sensitive_columns: int = 0
    pending_review: int = 0
    value_score: int | None = None  # 0-100, from the value assessment
    value_statement: LocalizedText | None = None
    restrictions: list[str] = Field(default_factory=list)  # restriction keys
    # Added in Phase 7 for the assistant (all optional, additive): what the value & quality page
    # and the data map show about a table. Aggregate numbers only, never a sample value.
    has_primary_key: bool | None = None
    primary_key: list[str] = Field(default_factory=list)
    value_level: str | None = None  # e.g. high | reduced | low
    value_reasons: list[ValueReasonRef] = Field(default_factory=list)  # biggest impact first
    quality_scores: dict[str, float | None] = Field(default_factory=dict)  # dimension -> 0..1
    restriction_details: list[RestrictionRef] = Field(default_factory=list)


class ColumnDetail(DataElementRef):
    """A catalogued field with what a reviewer sees, minus any sample values."""

    data_type: str = ""
    is_primary_key: bool = False
    is_foreign_key: bool = False
    identifier_strength: str = "none"
    certainty: float = 0.0
    band: str = "safe_default"
    needs_review: bool = True
    review_status: str = "pending"
    meaning: LocalizedText | None = None
    reasons: list[LocalizedText] = Field(default_factory=list)
    quality: dict[str, float | int | None] = Field(default_factory=dict)


class RelationshipRef(BaseModel):
    """A join path between two tables: declared (FK) or inferred (with its evidence)."""

    model_config = ConfigDict(frozen=True)

    id: str
    source_id: str
    from_table_id: str
    from_table: str
    from_columns: list[str]
    to_table_id: str
    to_table: str
    to_columns: list[str]
    declared: bool
    confidence: float = 1.0
    evidence: LocalizedText | None = None


class DomainRef(BaseModel):
    """A logical data domain: its elements, the reasons for grouping and a description."""

    model_config = ConfigDict(frozen=True)

    id: str
    source_id: str
    key: str
    name: LocalizedText
    description: LocalizedText | None = None
    basis: Basis = Basis.RULE
    table_ids: list[str] = Field(default_factory=list)
    related_keys: list[str] = Field(default_factory=list)
    personal: int = 0
    sensitive: int = 0


@runtime_checkable
class CatalogExploreQuery(Protocol):
    def sources(self, *, viewer_roles: frozenset[str] | None = None) -> list[SourceRef]: ...

    def tables(
        self,
        *,
        source_id: str | None = None,
        q: str | None = None,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[TableRef]: ...

    def table(
        self, table_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> TableRef | None: ...

    def columns(
        self,
        *,
        table_id: str | None = None,
        q: str | None = None,
        pdpl_category: PdplCategory | None = None,
        needs_review: bool | None = None,
        limit: int = 200,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[ColumnDetail]: ...

    def relationships(
        self,
        *,
        source_id: str | None = None,
        table_id: str | None = None,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[RelationshipRef]: ...

    def domains(
        self, *, source_id: str | None = None, viewer_roles: frozenset[str] | None = None
    ) -> list[DomainRef]: ...


# --- Insight extension (additive, Phase 7). Provided by the same object as `catalog.query`;
# consumers check `isinstance(provider, CatalogInsightQuery)` and treat a provider without it as
# not offering these facts. What the data map's insights and linkability trace and the source's
# "How Mizan reads it" view show, with the same `viewer_roles` rule. No values, no secrets.


class LinkReachRef(BaseModel):
    """A table one tier of the linkability trace reaches."""

    model_config = ConfigDict(frozen=True)

    table_id: str
    table: str
    hops: int
    via: str | None = None  # the join that reached it: "a.t(col) -> b.u(col)"
    ownership: bool | None = None  # the join is an ownership key (the row belongs to the record)
    matched_columns: list[str] = Field(default_factory=list)  # value match: same identifier type
    personal_columns: int = 0
    sensitive_columns: int = 0


class LinkTierTotals(BaseModel):
    model_config = ConfigDict(frozen=True)

    tables: int = 0
    personal: int = 0
    sensitive: int = 0


class LinkabilityRef(BaseModel):
    """Discovery's linkability trace of one identifier column, in three tiers: `direct` (rows
    tied to the identified record through ownership keys), `value_match` (tables holding the same
    natural identifier type, matched by type only) and `indirect` (any other join)."""

    model_config = ConfigDict(frozen=True)

    column_id: str
    column: str  # schema.table.column
    table_id: str
    type_key: str | None = None
    identifier_strength: str = "none"
    matched_by_value: bool = False  # the type is one the value-match tier looks for
    direct: list[LinkReachRef] = Field(default_factory=list)
    value_match: list[LinkReachRef] = Field(default_factory=list)
    indirect: list[LinkReachRef] = Field(default_factory=list)
    totals: dict[str, LinkTierTotals] = Field(default_factory=dict)  # per tier


class MapTableRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    table_id: str
    table: str
    neighbours: int = 0


class MapInsightsRef(BaseModel):
    """The data map's insights for the sources the viewer may see (or one source)."""

    model_config = ConfigDict(frozen=True)

    tables: int = 0
    declared: int = 0
    inferred: int = 0
    hubs: list[MapTableRef] = Field(default_factory=list)  # most distinct neighbours (>= 2)
    isolated: list[MapTableRef] = Field(default_factory=list)  # no relationship at all
    personal_without_pk: list[MapTableRef] = Field(default_factory=list)
    most_linkable: LinkabilityRef | None = None


class ConnectionFactsRef(BaseModel):
    """What "How Mizan reads this database" shows for one source: the stored connection check,
    the last scan and the configuration. Never a password, secret or sample value."""

    model_config = ConfigDict(frozen=True)

    source_id: str
    source: str
    kind: str
    connector: dict[str, Any] = Field(default_factory=dict)
    read: dict[str, Any] = Field(default_factory=dict)
    classification: dict[str, Any] = Field(default_factory=dict)
    review: dict[str, Any] = Field(default_factory=dict)
    retention: dict[str, Any] = Field(default_factory=dict)


@runtime_checkable
class CatalogInsightQuery(Protocol):
    def map_insights(
        self, *, source_id: str | None = None, viewer_roles: frozenset[str] | None = None
    ) -> MapInsightsRef: ...

    def linkability(
        self, column_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> LinkabilityRef | None: ...

    def connection_facts(
        self, source_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> ConnectionFactsRef | None: ...


# ---------------------------------------------------------------- review history (Phase 8)
class ColumnHistoryRef(BaseModel):
    """One recorded change of a column's classification, as the column page's history shows."""

    model_config = ConfigDict(frozen=True)

    column_id: str
    column: str  # schema.table.column
    at: datetime
    action: str  # classified | reclassified | confirmed | corrected | memory_applied
    actor: str | None = None
    before: dict[str, Any] | None = None  # type_key, pdpl_category, special_flags, ndmo, band
    after: dict[str, Any] | None = None
    reason: str | None = None


class CorrectionMemoryRef(BaseModel):
    """A specialist's correction kept in memory and re-applied to the same column on rescans."""

    model_config = ConfigDict(frozen=True)

    column: str  # the column it was recorded on (schema.table.column)
    type_key: str
    pdpl_category: str
    special_flags: list[str] = Field(default_factory=list)
    reason: str = ""
    corrected_by: str | None = None
    at: datetime | None = None
    applied_to: list[str] = Field(default_factory=list)  # visible columns it applies to now


@runtime_checkable
class CatalogHistoryQuery(Protocol):
    """Optional extension (Phase 8): columns' review history and the correction memory."""

    def column_history(
        self, column_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> list[ColumnHistoryRef]: ...

    def review_events(
        self,
        *,
        actions: list[str] | None = None,
        limit: int = 50,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[ColumnHistoryRef]:
        """History entries across the visible columns, newest first; by default every action
        except the first classification."""
        ...

    def correction_memory(
        self, *, viewer_roles: frozenset[str] | None = None
    ) -> list[CorrectionMemoryRef]: ...
