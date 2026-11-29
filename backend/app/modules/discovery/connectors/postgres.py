"""PostgreSQL connector (psycopg 3), strictly read-only.

Every session runs with `default_transaction_read_only=on` and a statement timeout, so even
a role that can write cannot change anything through this connector; `test()` still reports
the role's write privileges so the UI can warn. Statistics are exact up to
`EXACT_ROW_LIMIT` rows and computed on a TABLESAMPLE above it.
"""

from __future__ import annotations

import time
from types import TracebackType
from typing import Any

import psycopg
from psycopg import sql

from app.modules.discovery.connectors.base import (
    ColumnMeta,
    ColumnStats,
    ConnectionConfig,
    ConnectionTest,
    ConnectorError,
    ForeignKeyMeta,
    ProgressFn,
    Snapshot,
    TableSnapshot,
)

EXACT_ROW_LIMIT = 250_000
SAMPLE_VALUE_CHARS = 2000
SYSTEM_SCHEMAS = ("pg_catalog", "information_schema", "pg_toast")
UNSAMPLED_TYPES = ("bytea",)

_TABLES = """
SELECT n.nspname, c.relname, c.oid, GREATEST(c.reltuples, 0)::bigint,
       obj_description(c.oid, 'pg_class')
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p', 'm', 'f')
  AND n.nspname NOT IN ('pg_catalog', 'information_schema')
  AND n.nspname NOT LIKE 'pg_toast%%' AND n.nspname NOT LIKE 'pg_temp%%'
  AND NOT c.relispartition
  AND has_table_privilege(c.oid, 'SELECT')
ORDER BY n.nspname, c.relname
"""
_COLUMNS = """
SELECT a.attrelid, a.attname, format_type(a.atttypid, a.atttypmod), a.attnum, NOT a.attnotnull,
       col_description(a.attrelid, a.attnum)
FROM pg_attribute a
WHERE a.attrelid = ANY(%s) AND a.attnum > 0 AND NOT a.attisdropped
ORDER BY a.attrelid, a.attnum
"""
_KEYS = """
SELECT con.conrelid, con.contype,
       ARRAY(SELECT att.attname FROM unnest(con.conkey) WITH ORDINALITY k(n, i)
             JOIN pg_attribute att ON att.attrelid = con.conrelid AND att.attnum = k.n
             ORDER BY k.i),
       fn.nspname, fc.relname,
       ARRAY(SELECT att.attname FROM unnest(con.confkey) WITH ORDINALITY k(n, i)
             JOIN pg_attribute att ON att.attrelid = con.confrelid AND att.attnum = k.n
             ORDER BY k.i)
FROM pg_constraint con
LEFT JOIN pg_class fc ON fc.oid = con.confrelid
LEFT JOIN pg_namespace fn ON fn.oid = fc.relnamespace
WHERE con.conrelid = ANY(%s) AND con.contype IN ('p', 'f')
"""
_WRITE_PRIVILEGES = """
SELECT
  (SELECT rolsuper FROM pg_roles WHERE rolname = current_user),
  (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE c.relkind IN ('r', 'p') AND n.nspname NOT IN ('pg_catalog', 'information_schema')
      AND n.nspname NOT LIKE 'pg_toast%%'
      AND (has_table_privilege(c.oid, 'INSERT') OR has_table_privilege(c.oid, 'UPDATE')
           OR has_table_privilege(c.oid, 'DELETE') OR has_table_privilege(c.oid, 'TRUNCATE'))),
  (SELECT count(*) FROM pg_namespace n
    WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_%%'
      AND has_schema_privilege(n.oid, 'CREATE')),
  has_database_privilege(current_database(), 'CREATE'),
  current_setting('default_transaction_read_only')
"""


def _map_error(exc: Exception) -> ConnectorError:
    text = str(exc).lower()
    if "password authentication failed" in text or "authentication" in text:
        return ConnectorError("auth_failed")
    if "does not exist" in text and "database" in text:
        return ConnectorError("database_not_found")
    if "timeout" in text or "timed out" in text:
        return ConnectorError("timeout")
    if "could not translate host" in text or "connection refused" in text or "connect" in text:
        return ConnectorError("unreachable")
    return ConnectorError("connection_failed", type(exc).__name__)


class PostgresConnector:
    def __init__(self, config: ConnectionConfig) -> None:
        self.config = config
        self._conn: psycopg.Connection[Any] | None = None

    # ------------------------------------------------------------ lifecycle
    def __enter__(self) -> PostgresConnector:
        self.connect()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def connect(self) -> psycopg.Connection[Any]:
        if self._conn is not None:
            return self._conn
        c = self.config
        options = (
            "-c default_transaction_read_only=on"
            f" -c statement_timeout={c.statement_timeout_s * 1000}"
            " -c idle_in_transaction_session_timeout=120000"
        )
        try:
            self._conn = psycopg.connect(
                host=c.host,
                port=c.port or 5432,
                dbname=c.database,
                user=c.username,
                password=c.password,
                connect_timeout=c.connect_timeout_s,
                sslmode=c.sslmode or "prefer",
                options=options,
                application_name="mizan-discovery",
            )
        except psycopg.Error as exc:
            raise _map_error(exc) from exc
        self._conn.read_only = True
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None

    def _rows(
        self, query: str | sql.Composed, params: tuple[Any, ...] | None = None
    ) -> list[tuple[Any, ...]]:
        conn = self.connect()
        try:
            with conn.cursor() as cur:
                cur.execute(query, params)
                rows = cur.fetchall()
            conn.rollback()  # end the read-only transaction
        except psycopg.Error as exc:
            conn.rollback()
            raise _map_error(exc) from exc
        return rows

    # ------------------------------------------------------------ test
    def test(self) -> ConnectionTest:
        started = time.monotonic()
        try:
            version = str(self._rows("SHOW server_version")[0][0])
            superuser, writable_tables, create_schemas, create_db, default_ro = self._rows(
                _WRITE_PRIVILEGES
            )[0]
            tables = self._rows(_TABLES)
        except ConnectorError as exc:
            return ConnectionTest(
                ok=False, error=exc.code, latency_ms=int((time.monotonic() - started) * 1000)
            )
        privileges = []
        if superuser:
            privileges.append("superuser")
        if writable_tables:
            privileges.append(f"write_tables:{writable_tables}")
        if create_schemas:
            privileges.append(f"create_in_schemas:{create_schemas}")
        if create_db:
            privileges.append("create_schema_in_database")
        warnings = []
        if privileges:
            warnings.append("role_can_write")
        if str(default_ro).lower() != "on":
            warnings.append("role_not_default_read_only")
        return ConnectionTest(
            ok=True,
            read_only=True,
            can_write=bool(privileges),
            write_privileges=tuple(privileges),
            server_version=version,
            schemas=tuple(sorted({str(t[0]) for t in tables})),
            tables=len(self._filter(tables)),
            latency_ms=int((time.monotonic() - started) * 1000),
            warnings=tuple(warnings),
        )

    def _filter(self, tables: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
        wanted = set(self.config.schemas)
        return [t for t in tables if not wanted or t[0] in wanted]

    # ------------------------------------------------------------ snapshot
    def snapshot(self, progress: ProgressFn | None = None) -> Snapshot:
        version = str(self._rows("SHOW server_version")[0][0])
        listed = self._filter(self._rows(_TABLES))
        oids = [int(t[2]) for t in listed]
        columns: dict[int, list[ColumnMeta]] = {}
        for relid, name, data_type, ordinal, nullable, comment in self._rows(_COLUMNS, (oids,)):
            columns.setdefault(int(relid), []).append(
                ColumnMeta(
                    name=name,
                    data_type=data_type,
                    ordinal=int(ordinal),
                    nullable=bool(nullable),
                    comment=comment,
                )
            )
        pks: dict[int, tuple[str, ...]] = {}
        fks: dict[int, list[ForeignKeyMeta]] = {}
        for relid, kind, cols, ref_schema, ref_table, ref_cols in self._rows(_KEYS, (oids,)):
            if kind == "p":
                pks[int(relid)] = tuple(cols)
            elif ref_table:
                fks.setdefault(int(relid), []).append(
                    ForeignKeyMeta(tuple(cols), ref_schema, ref_table, tuple(ref_cols or ()))
                )
        snapshot = Snapshot(database=self.config.database, server_version=version)
        total = max(len(listed), 1)
        for index, (schema, name, oid, estimate, comment) in enumerate(listed):
            table = TableSnapshot(
                schema=schema,
                name=name,
                columns=columns.get(int(oid), []),
                primary_key=pks.get(int(oid), ()),
                foreign_keys=fks.get(int(oid), []),
                row_estimate=int(estimate),
                comment=comment,
            )
            if table.columns:
                self._profile(table)
            snapshot.tables.append(table)
            if progress:
                progress((index + 1) / total)
        return snapshot

    def _from(self, table: TableSnapshot) -> sql.Composable:
        ident = (
            sql.Identifier(table.schema, table.name) if table.schema else sql.Identifier(table.name)
        )
        estimate = table.row_estimate or 0
        if estimate > EXACT_ROW_LIMIT:
            percent = max(0.5, min(100.0, 100.0 * EXACT_ROW_LIMIT / estimate))
            return sql.SQL("{} TABLESAMPLE SYSTEM ({})").format(
                ident, sql.Literal(round(percent, 3))
            )
        return ident

    def _profile(self, table: TableSnapshot) -> None:
        source = self._from(table)
        table.exact_stats = (table.row_estimate or 0) <= EXACT_ROW_LIMIT
        parts: list[sql.Composable] = [sql.SQL("count(*)")]
        for col in table.columns:
            ident = sql.Identifier(col.name)
            as_text = sql.SQL("({}::text)").format(ident)
            parts += [
                sql.SQL("count({})").format(ident),
                sql.SQL("count(DISTINCT {})").format(as_text),
                sql.SQL("min(length({}))").format(as_text),
                sql.SQL("max(length({}))").format(as_text),
                sql.SQL("avg(length({}))").format(as_text),
            ]
        row = self._rows(sql.SQL("SELECT {} FROM {}").format(sql.SQL(", ").join(parts), source))[0]
        rows = int(row[0])
        if not table.exact_stats and table.row_estimate:
            scale = table.row_estimate / max(rows, 1)
        else:
            scale = 1.0
            table.row_estimate = rows
        for index, col in enumerate(table.columns):
            base = 1 + index * 5
            non_null, distinct, min_len, max_len, avg_len = row[base : base + 5]
            table.stats[col.name] = ColumnStats(
                rows=int(rows * scale),
                non_null=int(int(non_null) * scale),
                distinct=int(distinct),
                min_length=int(min_len) if min_len is not None else None,
                max_length=int(max_len) if max_len is not None else None,
                avg_length=float(avg_len) if avg_len is not None else None,
            )
        selects: list[sql.Composable] = []
        for col in table.columns:
            if col.data_type.split("(")[0] in UNSAMPLED_TYPES:
                selects.append(sql.SQL("NULL::text"))
            else:
                selects.append(
                    sql.SQL("left({}::text, {})").format(
                        sql.Identifier(col.name), sql.Literal(SAMPLE_VALUE_CHARS)
                    )
                )
        limit = sql.Literal(self.config.sample_size)
        if table.exact_stats:
            query = sql.SQL("SELECT {} FROM {} ORDER BY random() LIMIT {}").format(
                sql.SQL(", ").join(selects), source, limit
            )
        else:
            query = sql.SQL("SELECT {} FROM {} LIMIT {}").format(
                sql.SQL(", ").join(selects), source, limit
            )
        sample = self._rows(query)
        for index, col in enumerate(table.columns):
            table.samples[col.name] = [r[index] for r in sample]

    # ------------------------------------------------------------ relationships
    def overlap(
        self,
        source: TableSnapshot,
        column: str,
        target: TableSnapshot,
        target_column: str,
        limit: int = 2000,
    ) -> tuple[int, int]:
        """Rows checked and rows whose value exists in the target key (orphans = the rest)."""
        src = (
            sql.Identifier(source.schema, source.name)
            if source.schema
            else sql.Identifier(source.name)
        )
        dst = (
            sql.Identifier(target.schema, target.name)
            if target.schema
            else sql.Identifier(target.name)
        )
        query = sql.SQL(
            "SELECT count(*), "
            "count(*) FILTER (WHERE EXISTS (SELECT 1 FROM {dst} t WHERE t.{tc} = s.v)) "
            "FROM (SELECT {sc} AS v FROM {src} WHERE {sc} IS NOT NULL LIMIT {limit}) s"
        ).format(
            dst=dst,
            tc=sql.Identifier(target_column),
            sc=sql.Identifier(column),
            src=src,
            limit=sql.Literal(limit),
        )
        try:
            checked, found = self._rows(query)[0]
        except ConnectorError:
            return 0, 0
        return int(checked), int(found)
