"""MySQL, SQL Server and Oracle through SQLAlchemy, when their driver is installed.

The platform ships without these drivers (`pymysql`, `pyodbc`, `oracledb`): until one is
installed the connector answers `driver_missing`, and the UI says so. Sessions are set
read-only where the database supports it and every transaction is rolled back.
"""

from __future__ import annotations

import importlib.util
import time
from typing import Any

from sqlalchemy import String, cast, create_engine, func, inspect, select, text
from sqlalchemy.engine import URL, Connection, Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql import column as sql_column
from sqlalchemy.sql import table as sql_table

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

# kind -> (SQLAlchemy driver name, Python module, default port, read-only statement)
DRIVERS: dict[str, tuple[str, str, int, str | None]] = {
    "mysql": ("mysql+pymysql", "pymysql", 3306, "SET SESSION TRANSACTION READ ONLY"),
    "mssql": ("mssql+pyodbc", "pyodbc", 1433, None),
    "oracle": ("oracle+oracledb", "oracledb", 1521, "SET TRANSACTION READ ONLY"),
}


def driver_available(kind: str) -> bool:
    spec = DRIVERS.get(kind)
    return spec is not None and importlib.util.find_spec(spec[1]) is not None


class SqlAlchemyConnector:
    def __init__(self, config: ConnectionConfig) -> None:
        if config.kind not in DRIVERS:
            raise ConnectorError("unsupported_kind")
        if not driver_available(config.kind):
            raise ConnectorError("driver_missing", DRIVERS[config.kind][1])
        driver, _, default_port, self._read_only_sql = DRIVERS[config.kind]
        self.config = config
        url = URL.create(
            driver,
            username=config.username,
            password=config.password,
            host=config.host,
            port=config.port or default_port,
            database=config.database,
        )
        self._engine: Engine = create_engine(url, pool_pre_ping=True, pool_size=1, max_overflow=0)

    def __enter__(self) -> SqlAlchemyConnector:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _connect(self) -> Connection:
        try:
            conn = self._engine.connect()
        except SQLAlchemyError as exc:
            raise ConnectorError("unreachable", type(exc).__name__) from exc
        if self._read_only_sql:
            conn.execute(text(self._read_only_sql))
        return conn

    def test(self) -> ConnectionTest:
        started = time.monotonic()
        try:
            with self._connect() as conn:
                version = ".".join(str(p) for p in (conn.dialect.server_version_info or ()))
                schemas = inspect(conn).get_schema_names()
                can_write, privileges = self._write_privileges(conn)
                conn.rollback()
        except ConnectorError as exc:
            return ConnectionTest(ok=False, error=exc.code)
        except SQLAlchemyError:
            return ConnectionTest(ok=False, error="connection_failed")
        warnings = ["role_can_write"] if can_write else []
        if can_write is None:
            warnings = ["write_check_unavailable"]
        return ConnectionTest(
            ok=True,
            read_only=self._read_only_sql is not None,
            can_write=bool(can_write),
            write_privileges=tuple(privileges),
            server_version=version,
            schemas=tuple(schemas),
            latency_ms=int((time.monotonic() - started) * 1000),
            warnings=tuple(warnings),
        )

    def _write_privileges(self, conn: Connection) -> tuple[bool | None, list[str]]:
        if self.config.kind != "mysql":
            return None, []
        grants = [str(r[0]).upper() for r in conn.execute(text("SHOW GRANTS"))]
        writes = [
            g
            for g in grants
            if any(p in g for p in ("ALL PRIVILEGES", "INSERT", "UPDATE", "DELETE"))
        ]
        return bool(writes), [f"grants:{len(writes)}"] if writes else []

    def snapshot(self, progress: ProgressFn | None = None) -> Snapshot:
        snapshot = Snapshot(database=self.config.database)
        with self._connect() as conn:
            inspector = inspect(conn)
            default = inspector.default_schema_name
            schemas = list(self.config.schemas) or ([default] if default else [])
            listed = [(s, t) for s in schemas for t in inspector.get_table_names(schema=s)]
            for index, (schema, name) in enumerate(listed):
                cols = inspector.get_columns(name, schema=schema)
                pk = (
                    inspector.get_pk_constraint(name, schema=schema).get("constrained_columns")
                    or []
                )
                fks = [
                    ForeignKeyMeta(
                        tuple(fk["constrained_columns"]),
                        fk.get("referred_schema") or schema,
                        fk["referred_table"],
                        tuple(fk["referred_columns"]),
                    )
                    for fk in inspector.get_foreign_keys(name, schema=schema)
                ]
                table = TableSnapshot(
                    schema=schema,
                    name=name,
                    columns=[
                        ColumnMeta(
                            c["name"],
                            str(c["type"]),
                            i + 1,
                            bool(c.get("nullable", True)),
                            c.get("comment"),
                        )
                        for i, c in enumerate(cols)
                    ],
                    primary_key=tuple(pk),
                    foreign_keys=fks,
                )
                self._profile(conn, table)
                snapshot.tables.append(table)
                if progress:
                    progress((index + 1) / max(len(listed), 1))
            conn.rollback()
        return snapshot

    def _profile(self, conn: Connection, table: TableSnapshot) -> None:
        names = [c.name for c in table.columns]
        t = sql_table(table.name, *[sql_column(n) for n in names], schema=table.schema)
        parts: list[Any] = [func.count()]
        for n in names:
            parts += [func.count(t.c[n]), func.count(cast(t.c[n], String).distinct())]
        row = conn.execute(select(*parts).select_from(t)).one()
        rows = int(row[0])
        table.row_estimate = rows
        for i, n in enumerate(names):
            table.stats[n] = ColumnStats(
                rows=rows, non_null=int(row[1 + 2 * i]), distinct=int(row[2 + 2 * i])
            )
        sample = conn.execute(
            select(*[cast(t.c[n], String) for n in names])
            .select_from(t)
            .limit(self.config.sample_size)
        )
        fetched = sample.all()
        for i, n in enumerate(names):
            table.samples[n] = [r[i] for r in fetched]

    def overlap(
        self,
        source: TableSnapshot,
        column: str,
        target: TableSnapshot,
        target_column: str,
        limit: int = 200,
    ) -> tuple[int, int]:
        src = sql_table(source.name, sql_column(column), schema=source.schema)
        dst = sql_table(target.name, sql_column(target_column), schema=target.schema)
        try:
            with self._connect() as conn:
                values = [
                    r[0]
                    for r in conn.execute(
                        select(src.c[column])
                        .where(src.c[column].is_not(None))
                        .distinct()
                        .limit(limit)
                    )
                ]
                if not values:
                    return 0, 0
                found = conn.execute(
                    select(func.count(dst.c[target_column].distinct())).where(
                        dst.c[target_column].in_(values)
                    )
                ).scalar_one()
                conn.rollback()
        except SQLAlchemyError:
            return 0, 0
        return len(values), int(found)

    def close(self) -> None:
        self._engine.dispose()
