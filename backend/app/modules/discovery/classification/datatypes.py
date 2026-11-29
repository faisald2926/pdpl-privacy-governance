"""Inputs and outputs of the pure classification pipeline (no database, no web stack)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from app.core.ai.calibration import Calibrator
from app.core.ai.types import Band, Basis, Signal

ParamValue = str | int | float | bool | None
Params = dict[str, ParamValue]
Phase = Literal["column", "table"]


@dataclass(frozen=True)
class ColumnProfile:
    """What the scanner knows about one column. `values` are raw samples kept in memory only;
    they never leave the pipeline (evidence carries counts and masked shapes, not values)."""

    key: str  # unique within one call, e.g. "schema.table.column"
    table: str
    column: str
    data_type: str = ""
    schema: str | None = None
    nullable: bool = True
    is_primary_key: bool = False
    is_foreign_key: bool = False
    references: str | None = None  # "schema.table.column" of a declared or inferred FK target
    comment: str | None = None  # declared column comment / data-dictionary description
    row_count: int | None = None
    null_rate: float | None = None
    distinct_ratio: float | None = None
    values: tuple[str, ...] = ()
    fingerprint: str | None = None

    @property
    def table_key(self) -> str:
        return f"{self.schema}.{self.table}" if self.schema else self.table


@dataclass(frozen=True)
class TableInfo:
    """Optional table metadata (comments, row counts)."""

    comment: str | None = None
    row_count: int | None = None


@dataclass(frozen=True)
class CorrectionMemo:
    """A specialist's earlier decision for the same column fingerprint."""

    type_key: str
    pdpl_category: str
    special_flags: tuple[str, ...]
    ndmo_level: str
    reason: str = ""
    corrected_by: str | None = None
    evidence_digest: str = ""  # machine evidence at correction time (detects stale memory)


@dataclass(frozen=True)
class TypeEvidence:
    """One producer's opinion that a column holds a taxonomy type."""

    producer: str  # "checksum", "pattern", "lexicon", "comment", "profile", "content", ...
    rule: str  # e.g. "saudi_id_luhn", "name:nid"
    type_key: str
    strength: float  # 0..1
    basis: Basis
    reason_key: str  # i18n key under `discovery:reasons.*`
    params: Params = field(default_factory=dict)
    hard: bool = False  # checksum-validated: a floor nothing may go below
    flags: tuple[str, ...] = ()  # extra special flags (e.g. health found in free text)
    contains: tuple[str, ...] = ()  # other types found inside (free text, JSON)
    ai: bool = False  # produced by a model (its signal source starts with "llm:")
    # The PDPL category this evidence supports when it is not its type's default (a model's
    # answer whose stated category and type disagree). Such evidence does not vote for a type.
    category: str | None = None

    @property
    def source(self) -> str:
        return f"llm:{self.rule}" if self.ai else f"rule:{self.producer}:{self.rule}"


@dataclass(frozen=True)
class TableView:
    """A table as the producers see it: its profiles and, in the table phase, the preliminary
    type of every column."""

    key: str
    schema: str | None
    name: str
    columns: tuple[ColumnProfile, ...]
    info: TableInfo | None = None
    preliminary: Mapping[str, str] = field(default_factory=dict)  # column key -> type key
    # Preliminary types of every column in the batch ("schema.table.column" -> type key), so a
    # key can inherit the identifier type of the table it references.
    batch_preliminary: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ClassificationContext:
    source_name: str = ""
    source_description: str = ""
    tables: Mapping[str, TableInfo] = field(default_factory=dict)  # table key -> info
    corrections: Mapping[str, CorrectionMemo] = field(default_factory=dict)  # fingerprint -> memo
    calibrator: Calibrator | None = None
    as_of_year: int = 2026


class SignalProducer(Protocol):
    """A pluggable evidence source. `phase="column"` producers see one column; `"table"`
    producers also see the preliminary types of the sibling columns (table context)."""

    @property
    def name(self) -> str: ...

    @property
    def phase(self) -> Phase: ...

    def produce(
        self, column: ColumnProfile, table: TableView, context: ClassificationContext
    ) -> Sequence[TypeEvidence]: ...


@dataclass(frozen=True)
class Reason:
    key: str
    params: Params = field(default_factory=dict)


@dataclass(frozen=True)
class TypeScore:
    type_key: str
    score: float
    pdpl: str


@dataclass(frozen=True)
class ColumnDecision:
    """The pipeline's verdict for one column (a human still confirms it)."""

    key: str
    type_key: str
    pdpl_category: str
    special_flags: tuple[str, ...]
    ndmo_level: str
    identifier_strength: str
    domain_key: str
    certainty: float
    band: Band
    needs_review: bool
    calibrated: bool
    basis: Basis
    reasons: tuple[Reason, ...]
    evidence: tuple[TypeEvidence, ...]
    signals: tuple[Signal, ...]
    alternatives: tuple[TypeScore, ...]
    contains: tuple[str, ...] = ()
    meaning_en: str = ""
    meaning_ar: str = ""
    memory_applied: bool = False
    evidence_digest: str = ""
