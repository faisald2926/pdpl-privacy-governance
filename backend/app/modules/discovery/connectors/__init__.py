"""Read-only source connectors: PostgreSQL (psycopg), other SQLAlchemy dialects when their
driver is installed, and CSV/XLSX uploads (parsed in memory)."""

from __future__ import annotations

from app.modules.discovery.connectors.base import (
    DB_KINDS,
    ConnectionConfig,
    ConnectionTest,
    Connector,
    ConnectorError,
    Snapshot,
    TableSnapshot,
)


def open_connector(
    config: ConnectionConfig, file_bytes: bytes | None = None, filename: str = ""
) -> Connector:
    """The connector for a source kind (raises ConnectorError for unsupported kinds)."""
    if config.kind == "postgresql":
        from app.modules.discovery.connectors.postgres import PostgresConnector

        return PostgresConnector(config)
    if config.kind == "file":
        from app.modules.discovery.connectors.files import FileConnector

        if file_bytes is None:
            raise ConnectorError("file_missing")
        return FileConnector(file_bytes, filename, sample_size=config.sample_size)
    if config.kind in DB_KINDS:
        from app.modules.discovery.connectors.sqla import SqlAlchemyConnector

        return SqlAlchemyConnector(config)
    raise ConnectorError("unsupported_kind")


__all__ = [
    "DB_KINDS",
    "ConnectionConfig",
    "ConnectionTest",
    "Connector",
    "ConnectorError",
    "Snapshot",
    "TableSnapshot",
    "open_connector",
]
