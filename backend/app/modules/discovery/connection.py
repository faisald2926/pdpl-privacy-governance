"""Facts for "How Mizan reads this database": the real path of one source, from the stored
connection check, the last scan and the platform settings.

Read-only and offline: nothing here connects to the source or calls a model (the AI part is
the configured model and the last scan's AI record). No password, secret or sample value is
returned; the host and role are the same ones the source page already shows.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.contracts import CATALOG_QUERY
from app.core.registry import ModuleRegistry
from app.core.settings_store import load_platform_settings
from app.modules.discovery import schemas as s
from app.modules.discovery.ai.runtime import build_runtime
from app.modules.discovery.connectors.base import ConnectionConfig
from app.modules.discovery.connectors.postgres import EXACT_ROW_LIMIT
from app.modules.discovery.models import CatalogColumn, Correction, Relationship, Scan, Source
from app.modules.discovery.profiling import MASKED_SAMPLES
from app.modules.discovery.scan import MODULE

DRIVERS = {
    "postgresql": "psycopg",
    "mysql": "sqlalchemy",
    "mssql": "sqlalchemy",
    "oracle": "sqlalchemy",
    "file": "csv_xlsx",
}
# The classification pipeline, in order (producer keys as the UI names them).
PRODUCERS = ("checksum", "pattern", "lexicon", "comment", "profile", "content", "table", "memory")
_DEFAULTS = ConnectionConfig(kind="postgresql")


def _last_scan(session: Session, source: Source) -> Scan | None:
    if source.last_scan_id:
        scan = session.get(Scan, source.last_scan_id)
        if scan is not None:
            return scan
    return session.scalars(
        select(Scan)
        .where(Scan.source_id == source.id, Scan.status == "succeeded")
        .order_by(Scan.created_at.desc())
        .limit(1)
    ).first()


def _counts(session: Session, source: Source) -> dict[str, dict[str, int]]:
    rows = session.execute(
        select(CatalogColumn.band, CatalogColumn.review_status, func.count())
        .where(CatalogColumn.source_id == source.id, CatalogColumn.present.is_(True))
        .group_by(CatalogColumn.band, CatalogColumn.review_status)
    ).all()
    bands = {"high": 0, "review": 0, "safe_default": 0}
    review = {"pending": 0, "confirmed": 0, "corrected": 0}
    for band, status, n in rows:
        bands[band] = bands.get(band, 0) + n
        review[status] = review.get(status, 0) + n
    return {"bands": bands, "review": review}


def _consumers(
    session: Session, settings: Settings, registry: ModuleRegistry
) -> list[s.ConsumerOut]:
    out = []
    for spec in registry.modules:
        if spec.key == MODULE or CATALOG_QUERY not in spec.consumes:
            continue
        status = registry.status(session, settings, spec.key)
        out.append(
            s.ConsumerOut(
                key=spec.key,
                name=spec.name,
                enabled=status.state != "disabled",
                state=status.state,
                reason_key=status.reason_key,
            )
        )
    return out


def connection_facts(
    session: Session, settings: Settings, registry: ModuleRegistry | None, source: Source
) -> s.ConnectionFactsOut:
    """`registry` None (a capability caller) leaves out the consuming modules."""
    conn = source.connection or {}
    check = dict(source.connection_check or {})
    scan = _last_scan(session, source)
    stats = dict(scan.stats or {}) if scan else {}
    ai = dict(stats.get("ai") or {})
    runtime = build_runtime(session, settings, probe=False)  # configuration only, no model call
    relationships = dict(
        session.execute(
            select(Relationship.declared, func.count())
            .where(Relationship.source_id == source.id)
            .group_by(Relationship.declared)
        ).all()
    )
    counts = _counts(session, source)
    retention = load_platform_settings(session, settings).retention
    is_file = source.kind == "file"
    file_info = dict(source.file_info or {})
    return s.ConnectionFactsOut(
        source={
            "id": str(source.id),
            "name": source.name,
            "kind": source.kind,
            "owner": source.owner,
            "environment": source.environment,
            "access_limits": source.access_limits,
            "visible_to_roles": list(source.visible_to_roles or []),
        },
        connector={
            "driver": DRIVERS.get(source.kind, source.kind),
            "host": str(conn.get("host", "")),
            "port": conn.get("port"),
            "database": str(conn.get("database", "")),
            "role": str(conn.get("username", "")),
            "sslmode": conn.get("sslmode"),
            "schemas_configured": list(conn.get("schemas") or []),
            "schemas_seen": list(check.get("schemas") or []),
            "connection_status": source.connection_status,
            "checked": bool(check),
            "check_ok": check.get("ok"),
            "read_only_session": None if is_file else True,
            "read_only_verified": bool(check.get("ok") and check.get("read_only")),
            "can_write": bool(check.get("can_write")),
            "write_privileges": list(check.get("write_privileges") or []),
            "warnings": list(check.get("warnings") or []),
            "error": check.get("error"),
            "server_version": check.get("server_version") or "",
            "latency_ms": check.get("latency_ms"),
            "checked_at": check.get("checked_at"),
            "tables_visible": check.get("tables"),
            "connect_timeout_s": _DEFAULTS.connect_timeout_s,
            "statement_timeout_s": _DEFAULTS.statement_timeout_s,
            "has_password": bool(source.secret_encrypted),
        },
        read={
            "sample_size": source.sample_size,
            "masked_samples_kept": MASKED_SAMPLES,
            "exact_stats_up_to_rows": EXACT_ROW_LIMIT,
            "scanned": scan is not None,
            "scan_id": str(scan.id) if scan else None,
            "scan_status": scan.status if scan else None,
            "scanned_at": (scan.finished_at or scan.created_at).isoformat() if scan else None,
            "duration_ms": stats.get("duration_ms"),
            "tables": stats.get("tables"),
            "columns": stats.get("columns"),
            "relationships_declared": int(relationships.get(True, 0)),
            "relationships_inferred": int(relationships.get(False, 0)),
            "file": {
                "filename": file_info.get("filename", ""),
                "format": file_info.get("format", ""),
                "size_bytes": file_info.get("size_bytes", 0),
                "pending_scan": bool(file_info.get("pending_scan")),
            }
            if is_file
            else None,
        },
        classification={
            "producers": list(PRODUCERS),
            "ai": {
                "provider": runtime.provider_name,
                "configured_model": runtime.model,
                "enabled": runtime.provider_name != "none",
                "last_status": ai.get("status"),  # ok | partial | off (from the last scan)
                "last_model": ai.get("model"),
                "last_reason": ai.get("reason"),
                "columns_selected": ai.get("columns_selected"),
                "columns_answered": ai.get("columns_answered"),
                "columns_raised": ai.get("columns_raised"),
            },
            "calibrated_for": ai.get("calibrated_for"),
            "bands": counts["bands"],
            "high_band_last_scan": stats.get("high_band"),
            "needs_review_last_scan": stats.get("needs_review"),
        },
        review={
            **counts["review"],
            "corrections_in_memory": int(
                session.scalar(select(func.count()).select_from(Correction)) or 0
            ),
            "memory_applied_last_scan": stats.get("memory_applied"),
            "reopened_last_scan": stats.get("reopened"),
        },
        consumers=_consumers(session, settings, registry) if registry is not None else [],
        retention={
            "samples_days": retention.samples_days,
            "audit_days": retention.audit_days,
        },
    )
