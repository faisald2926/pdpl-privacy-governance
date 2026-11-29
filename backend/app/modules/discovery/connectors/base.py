"""Connector contract: read-only access to a source system's metadata, statistics and samples.

A connector returns a `Snapshot`: tables, columns, keys, exact (or sampled) column
statistics and up to `sample_size` raw sample rows per table. Raw samples live in memory
only; the scanner masks them before anything is stored.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, Protocol

SourceKind = Literal["postgresql", "mysql", "mssql", "oracle", "file"]
DB_KINDS: tuple[str, ...] = ("postgresql", "mysql", "mssql", "oracle")
ProgressFn = Callable[[float], None]


class ConnectorError(Exception):
    """A failure with a stable, translatable code (`errors.discovery_<code>` in the UI)."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail[:200]


@dataclass(frozen=True)
class ConnectionConfig:
    kind: str
    host: str = ""
    port: int | None = None
    database: str = ""
    username: str = ""
    password: str = ""
    sslmode: str | None = None
    schemas: tuple[str, ...] = ()
    sample_size: int = 500
    connect_timeout_s: int = 8
    statement_timeout_s: int = 60


@dataclass(frozen=True)
class ColumnMeta:
    name: str
    data_type: str
    ordinal: int
    nullable: bool = True
    comment: str | None = None


@dataclass(frozen=True)
class ForeignKeyMeta:
    columns: tuple[str, ...]
    ref_schema: str | None
    ref_table: str
    ref_columns: tuple[str, ...]


@dataclass(frozen=True)
class ColumnStats:
    rows: int
    non_null: int
    distinct: int
    min_length: int | None = None
    max_length: int | None = None
    avg_length: float | None = None


@dataclass
class TableSnapshot:
    schema: str | None
    name: str
    columns: list[ColumnMeta]
    primary_key: tuple[str, ...] = ()
    foreign_keys: list[ForeignKeyMeta] = field(default_factory=list)
    row_estimate: int | None = None
    comment: str | None = None
    stats: dict[str, ColumnStats] = field(default_factory=dict)
    samples: dict[str, list[str | None]] = field(default_factory=dict)  # raw, in memory only
    exact_stats: bool = True
    # In-memory connectors (files) keep each column's distinct values for overlap checks.
    value_sets: dict[str, set[str]] = field(default_factory=dict, repr=False)

    @property
    def key(self) -> str:
        return f"{self.schema}.{self.name}" if self.schema else self.name


@dataclass
class Snapshot:
    database: str
    server_version: str = ""
    tables: list[TableSnapshot] = field(default_factory=list)


@dataclass(frozen=True)
class ConnectionTest:
    ok: bool
    read_only: bool | None = None  # the session is forced read-only
    can_write: bool = False  # the role holds write privileges somewhere
    write_privileges: tuple[str, ...] = ()
    server_version: str = ""
    schemas: tuple[str, ...] = ()
    tables: int = 0
    latency_ms: int = 0
    error: str | None = None
    warnings: tuple[str, ...] = ()


class Connector(Protocol):
    """Implemented by PostgresConnector, SqlAlchemyConnector and FileConnector."""

    def test(self) -> ConnectionTest: ...

    def snapshot(self, progress: ProgressFn | None = None) -> Snapshot: ...

    def overlap(
        self,
        source: TableSnapshot,
        column: str,
        target: TableSnapshot,
        target_column: str,
        limit: int = 200,
    ) -> tuple[int, int]:
        """(distinct values checked, values found in the target column)."""
        ...

    def close(self) -> None: ...
