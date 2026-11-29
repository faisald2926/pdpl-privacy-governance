"""Discovery services: sources, scans, catalog queries, review (with correction memory)."""

from __future__ import annotations

import base64
import binascii
import uuid
from collections import Counter
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Select, and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.core import audit, events
from app.core.config import Settings
from app.core.db import utcnow
from app.core.errors import ApiError, not_found
from app.core.jobs import Job, enqueue
from app.core.security.principal import CurrentUser
from app.core.security.secret_box import SecretBox
from app.modules.discovery import schemas as s
from app.modules.discovery.classification.calibration import default_calibrator
from app.modules.discovery.connectors import ConnectionConfig, ConnectorError, open_connector
from app.modules.discovery.connectors.base import ConnectionTest
from app.modules.discovery.connectors.files import MAX_FILE_BYTES, FileConnector, file_format
from app.modules.discovery.models import (
    CatalogColumn,
    CatalogTable,
    ColumnHistory,
    Correction,
    Domain,
    Relationship,
    Scan,
    Source,
    Upload,
)
from app.modules.discovery.scan import (
    EVENT_CLASSIFICATION_CHANGED,
    JOB_KIND,
    MODULE,
    classification_changed_payload,
    decision_state,
)
from app.modules.discovery.taxonomy import (
    SENSITIVE_FLAGS,
    derive_labels,
    max_ndmo,
    taxonomy,
)

ADMIN_ROLE = "admin"
ColumnRows = Select[CatalogColumn, CatalogTable, str]


def error(status: int, code: str, **params: str | int | float | bool | None) -> ApiError:
    return ApiError(status, f"discovery_{code}", dict(params))


# ------------------------------------------------------------------ visibility
def can_see(user: CurrentUser | None, source: Source) -> bool:
    if user is None or ADMIN_ROLE in user.roles or not source.visible_to_roles:
        return True
    return bool(set(source.visible_to_roles) & set(user.roles))


def visible_source_ids(session: Session, user: CurrentUser | None) -> list[uuid.UUID]:
    return [src.id for src in session.scalars(select(Source)) if can_see(user, src)]


def get_source(session: Session, user: CurrentUser, source_id: uuid.UUID) -> Source:
    source = session.get(Source, source_id)
    if source is None or not can_see(user, source):
        raise not_found("source")
    return source


def get_column(session: Session, user: CurrentUser, column_id: uuid.UUID) -> CatalogColumn:
    col = session.get(CatalogColumn, column_id)
    if col is None:
        raise not_found("column")
    get_source(session, user, col.source_id)
    return col


# ------------------------------------------------------------------ serialisation
def scan_out(session: Session, scan: Scan) -> s.ScanOut:
    status, progress, error_code = scan.status, None, scan.error
    if scan.status not in ("succeeded", "failed") and scan.job_id:
        job = session.get(Job, scan.job_id)
        if job is not None:
            status = (
                "running"
                if job.status == "succeeded" and scan.status != "succeeded"
                else job.status
            )
            progress = job.progress
            if job.status == "failed":
                status, error_code = "failed", job.error
    elif scan.status == "succeeded":
        progress = 1.0
    return s.ScanOut(
        id=scan.id,
        source_id=scan.source_id,
        job_id=scan.job_id,
        status=status,  # type: ignore[arg-type]
        progress=progress,
        stats=s.ScanStats(**(scan.stats or {})),
        error=error_code,
        triggered_by=scan.triggered_by_name,
        created_at=scan.created_at,
        started_at=scan.started_at,
        finished_at=scan.finished_at,
    )


def source_stats(
    session: Session, source_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, s.SourceStats]:
    if not source_ids:
        return {}
    present = and_(CatalogColumn.present.is_(True), CatalogColumn.source_id.in_(source_ids))
    rows = session.execute(
        select(
            CatalogColumn.source_id,
            func.count(),
            func.count().filter(CatalogColumn.pdpl_category != "non_personal"),
            func.count().filter(CatalogColumn.pdpl_category == "sensitive"),
            func.count().filter(CatalogColumn.review_status == "pending"),
            func.count().filter(CatalogColumn.review_status != "pending"),
        )
        .where(present)
        .group_by(CatalogColumn.source_id)
    ).all()
    tables = dict(
        session.execute(
            select(CatalogTable.source_id, func.count())
            .where(CatalogTable.present.is_(True), CatalogTable.source_id.in_(source_ids))
            .group_by(CatalogTable.source_id)
        ).all()
    )
    out = {sid: s.SourceStats(tables=int(tables.get(sid, 0))) for sid in source_ids}
    for sid, columns, personal, sensitive, pending, confirmed in rows:
        out[sid] = s.SourceStats(
            tables=int(tables.get(sid, 0)),
            columns=columns,
            personal=personal,
            sensitive=sensitive,
            pending_review=pending,
            confirmed=confirmed,
        )
    return out


def source_out(session: Session, source: Source, stats: s.SourceStats | None = None) -> s.SourceOut:
    conn = source.connection
    last = session.get(Scan, source.last_scan_id) if source.last_scan_id else None
    latest = session.scalars(
        select(Scan).where(Scan.source_id == source.id).order_by(Scan.created_at.desc()).limit(1)
    ).first()
    if latest is not None and (last is None or latest.created_at > last.created_at):
        last = latest
    file_info = None
    if source.file_info:
        fi = source.file_info
        file_info = s.FileInfoOut(
            filename=fi.get("filename", ""),
            size_bytes=int(fi.get("size_bytes", 0)),
            format=fi.get("format", ""),
            uploaded_at=fi.get("uploaded_at") or source.created_at,
            tables=list(fi.get("tables", [])),
            pending_scan=bool(fi.get("pending_scan")),
        )
    return s.SourceOut(
        id=source.id,
        name=source.name,
        kind=source.kind,  # type: ignore[arg-type]
        owner=source.owner,
        business_description=source.business_description,
        environment=source.environment,  # type: ignore[arg-type]
        access_limits=source.access_limits,
        visible_to_roles=list(source.visible_to_roles or []),
        connection=s.ConnectionOut(
            host=str(conn.get("host", "")),
            port=conn.get("port"),
            database=str(conn.get("database", "")),
            username=str(conn.get("username", "")),
            sslmode=conn.get("sslmode"),
            schemas=list(conn.get("schemas") or []),
            has_password=bool(source.secret_encrypted),
        )
        if conn
        else None,
        file=file_info,
        sample_size=source.sample_size,
        connection_status=source.connection_status,  # type: ignore[arg-type]
        connection_check=s.ConnectionCheckOut(**source.connection_check)
        if source.connection_check
        else None,
        last_scan=scan_out(session, last) if last else None,
        stats=stats or source_stats(session, [source.id]).get(source.id, s.SourceStats()),
        created_at=source.created_at,
        updated_at=source.updated_at,
    )


def type_name(type_key: str) -> dict[str, str]:
    spec = taxonomy().type(type_key)
    return {"en": spec.en, "ar": spec.ar}


def column_summary(col: CatalogColumn, table: CatalogTable, source_name: str) -> s.ColumnSummary:
    reasons = col.reasons or []
    top = next(
        (r for r in reasons if r.get("params", {}).get("supports")), reasons[0] if reasons else None
    )
    return s.ColumnSummary(
        id=col.id,
        source_id=col.source_id,
        source_name=source_name,
        table_id=col.table_id,
        schema_name=table.schema_name,
        table_name=table.table_name,
        column_name=col.column_name,
        data_type=col.data_type,
        type_key=col.type_key,
        type_name=type_name(col.type_key),  # type: ignore[arg-type]
        pdpl_category=col.pdpl_category,  # type: ignore[arg-type]
        special_flags=list(col.special_flags or []),
        ndmo_level=col.ndmo_level,  # type: ignore[arg-type]
        identifier_strength=col.identifier_strength,
        domain_key=col.domain_key,
        certainty=col.certainty,
        band=col.band,  # type: ignore[arg-type]
        calibrated=col.calibrated,
        needs_review=col.needs_review,
        basis=col.basis,
        review_status=col.review_status,  # type: ignore[arg-type]
        reviewed_by=col.reviewed_by_name,
        reviewed_at=col.reviewed_at,
        null_rate=(col.profile or {}).get("null_rate"),
        memory_applied=col.memory_applied,
        top_reason=s.ReasonOut(**top) if top else None,
    )


def column_detail(session: Session, col: CatalogColumn) -> s.ColumnDetail:
    table = session.get_one(CatalogTable, col.table_id)
    source = session.get_one(Source, col.source_id)
    history = session.scalars(
        select(ColumnHistory)
        .where(ColumnHistory.column_id == col.id)
        .order_by(ColumnHistory.at.desc())
    ).all()
    memo = session.scalars(
        select(Correction).where(Correction.fingerprint == col.fingerprint)
    ).first()
    summary = column_summary(col, table, source.name)
    return s.ColumnDetail(
        **summary.model_dump(),
        ordinal=col.ordinal,
        nullable=col.nullable,
        is_primary_key=col.is_primary_key,
        is_foreign_key=col.is_foreign_key,
        references=col.references,
        comment=col.comment,
        meaning=col.meaning or None,  # type: ignore[arg-type]
        reasons=[s.ReasonOut(**r) for r in col.reasons or []],
        signals=[s.SignalOut(**sig) for sig in col.signals or []],
        alternatives=[s.Alternative(**a) for a in col.alternatives or []],
        contains=list(col.contains or []),
        machine=col.machine or {},
        profile=col.profile or {},
        masked_samples=list(col.masked_samples or []),
        quality=col.quality or {},
        review_reason=col.review_reason,
        history=[
            s.HistoryItem(
                id=h.id,
                at=h.at,
                actor=h.actor_name,
                action=h.action,
                before=h.before,
                after=h.after,
                reason=h.reason,
            )
            for h in history
        ],
        memory={
            "corrected_by": memo.corrected_by_name,
            "corrected_at": memo.updated_at.isoformat(),
            "reason": memo.reason,
            "type_key": memo.type_key,
        }
        if memo
        else None,
        calibrated_for=(col.machine or {}).get("calibrated_for") if col.calibrated else None,
    )


def table_summary(table: CatalogTable, pending: int) -> s.TableSummary:
    value = table.value or {}
    return s.TableSummary(
        id=table.id,
        source_id=table.source_id,
        schema_name=table.schema_name,
        table_name=table.table_name,
        row_estimate=table.row_estimate,
        column_count=table.column_count,
        subject=table.subject,
        domain_key=table.domain_key,
        pdpl_max=table.pdpl_max,  # type: ignore[arg-type]
        ndmo_max=table.ndmo_max,  # type: ignore[arg-type]
        personal_columns=table.personal_columns,
        sensitive_columns=table.sensitive_columns,
        pending_review=pending,
        value_score=value.get("score"),
        value_level=value.get("level"),
        present=table.present,
    )


def pending_by_table(session: Session, source_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, int]:
    return dict(
        session.execute(
            select(CatalogColumn.table_id, func.count())
            .where(
                CatalogColumn.source_id.in_(source_ids),
                CatalogColumn.review_status == "pending",
                CatalogColumn.present.is_(True),
            )
            .group_by(CatalogColumn.table_id)
        ).all()
    )


# ------------------------------------------------------------------ sources
def _connection_dict(conn: s.ConnectionIn) -> dict[str, Any]:
    return {
        "host": conn.host.strip(),
        "port": conn.port,
        "database": conn.database.strip(),
        "username": conn.username.strip(),
        "sslmode": conn.sslmode,
        "schemas": [x.strip() for x in conn.schemas if x.strip()],
    }


def create_source(
    session: Session, settings: Settings, user: CurrentUser, body: s.SourceIn
) -> Source:
    if session.scalar(select(Source.id).where(func.lower(Source.name) == body.name.lower())):
        raise error(409, "name_taken")
    if body.kind != "file" and body.connection is None:
        raise ApiError(422, "validation_error", {"field": "connection"})
    source = Source(
        name=body.name,
        kind=body.kind,
        owner=body.owner,
        business_description=body.business_description,
        environment=body.environment,
        access_limits=body.access_limits,
        visible_to_roles=list(body.visible_to_roles),
        sample_size=body.sample_size,
        created_by=user.id,
    )
    if body.kind != "file" and body.connection is not None:
        source.connection = _connection_dict(body.connection)
        if body.connection.password:
            source.secret_encrypted = SecretBox.from_settings(settings).encrypt(
                body.connection.password
            )
    session.add(source)
    session.flush()
    audit.record(
        session,
        actor=user,
        action="discovery.source.created",
        entity_type="source",
        entity_id=source.id,
        summary={"kind": source.kind, "environment": source.environment},
        module=MODULE,
    )
    return source


def update_source(
    session: Session, settings: Settings, user: CurrentUser, source: Source, body: s.SourcePatch
) -> Source:
    changed = sorted(
        k
        for k, v in body.model_dump(exclude_unset=True).items()
        if k != "connection" and v is not None
    )
    if (
        body.name
        and body.name.lower() != source.name.lower()
        and session.scalar(select(Source.id).where(func.lower(Source.name) == body.name.lower()))
    ):
        raise error(409, "name_taken")
    for field in (
        "name",
        "owner",
        "business_description",
        "environment",
        "access_limits",
        "sample_size",
    ):
        value = getattr(body, field)
        if value is not None:
            setattr(source, field, value)
    if body.visible_to_roles is not None:
        source.visible_to_roles = list(body.visible_to_roles)
    if body.connection is not None and source.kind != "file":
        source.connection = _connection_dict(body.connection)
        if body.connection.password:
            source.secret_encrypted = SecretBox.from_settings(settings).encrypt(
                body.connection.password
            )
        source.connection_status = "untested"
        changed.append("connection")
    audit.record(
        session,
        actor=user,
        action="discovery.source.updated",
        entity_type="source",
        entity_id=source.id,
        summary={"fields": changed},
        module=MODULE,
    )
    return source


def check_out(result: ConnectionTest) -> dict[str, Any]:
    return s.ConnectionCheckOut(
        ok=result.ok,
        read_only=result.read_only,
        can_write=result.can_write,
        write_privileges=list(result.write_privileges),
        server_version=result.server_version,
        schemas=list(result.schemas),
        tables=result.tables,
        latency_ms=result.latency_ms,
        error=result.error,
        warnings=list(result.warnings),
        checked_at=utcnow(),
    ).model_dump(mode="json")


def test_config(config: ConnectionConfig) -> dict[str, Any]:
    try:
        connector = open_connector(config)
    except ConnectorError as exc:
        return check_out(ConnectionTest(ok=False, error=exc.code))
    try:
        return check_out(connector.test())
    finally:
        connector.close()


def config_from_input(kind: str, conn: s.ConnectionIn, sample_size: int = 500) -> ConnectionConfig:
    return ConnectionConfig(
        kind=kind,
        host=conn.host,
        port=conn.port,
        database=conn.database,
        username=conn.username,
        password=conn.password or "",
        sslmode=conn.sslmode,
        schemas=tuple(conn.schemas),
        sample_size=sample_size,
    )


def connection_status(check: dict[str, Any]) -> str:
    if not check.get("ok"):
        return "error"
    return "warning" if check.get("can_write") or check.get("warnings") else "ok"


def store_upload(
    session: Session, settings: Settings, user: CurrentUser, source: Source, body: s.UploadIn
) -> None:
    if source.kind != "file":
        raise error(409, "not_a_file_source")
    try:
        data = base64.b64decode(body.content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise error(422, "file_unreadable") from exc
    if len(data) > MAX_FILE_BYTES:
        raise error(413, "file_too_large")
    try:
        fmt = file_format(body.filename, data)
        tables = [name for name, _ in FileConnector(data, body.filename).tables()]
    except ConnectorError as exc:
        raise error(422, exc.code) from exc
    session.query(Upload).filter(Upload.source_id == source.id).delete()
    box = SecretBox.from_settings(settings)
    session.add(
        Upload(
            source_id=source.id,
            filename=body.filename[:255],
            size_bytes=len(data),
            content_encrypted=box.encrypt(base64.b64encode(data).decode("ascii")),
        )
    )
    source.file_info = {
        "filename": body.filename[:255],
        "size_bytes": len(data),
        "format": fmt,
        "uploaded_at": utcnow().isoformat(),
        "tables": tables[:50],
        "pending_scan": True,
    }
    source.connection_status = "ok"
    audit.record(
        session,
        actor=user,
        action="discovery.source.file_uploaded",
        entity_type="source",
        entity_id=source.id,
        summary={"format": fmt, "size_bytes": len(data), "tables": len(tables)},
        module=MODULE,
    )


def start_scan(session: Session, user: CurrentUser | None, source: Source) -> Scan:
    active = session.scalars(
        select(Scan).where(Scan.source_id == source.id, Scan.status.in_(("queued", "running")))
    ).all()
    for scan in active:
        job = session.get(Job, scan.job_id) if scan.job_id else None
        if job is not None and job.status in ("queued", "running", "retrying"):
            raise error(409, "scan_in_progress")
        scan.status = "failed" if job is None or job.status == "failed" else scan.status
    if source.kind == "file" and not session.scalar(
        select(Upload.id).where(Upload.source_id == source.id)
    ):
        raise error(409, "file_missing")
    scan = Scan(
        source_id=source.id,
        status="queued",
        stats={},
        triggered_by=user.id if user else None,
        triggered_by_name=user.username if user else "system",
    )
    session.add(scan)
    session.flush()
    job = enqueue(
        session,
        JOB_KIND,
        {"scan_id": str(scan.id), "source_id": str(source.id)},
        max_attempts=3,
        created_by=user.id if user else None,
    )
    scan.job_id = job.id
    audit.record(
        session,
        actor=user,
        action="discovery.scan.started",
        entity_type="source",
        entity_id=source.id,
        summary={"scan_id": str(scan.id)},
        module=MODULE,
    )
    return scan


# ------------------------------------------------------------------ review
def _record(
    session: Session,
    col: CatalogColumn,
    user: CurrentUser,
    action: str,
    before: dict[str, Any],
    reason: str | None,
) -> None:
    session.add(
        ColumnHistory(
            column_id=col.id,
            actor_id=user.id,
            actor_name=user.username,
            action=action,
            before=before,
            after=decision_state(col),
            reason=reason,
        )
    )


def confirm(session: Session, user: CurrentUser, col: CatalogColumn, reason: str | None) -> None:
    before = decision_state(col)
    col.review_status = "confirmed"
    col.needs_review = False
    col.reviewed_by = user.id
    col.reviewed_by_name = user.username
    col.reviewed_at = utcnow()
    col.review_reason = reason
    col.basis = "specialist_confirmed"
    _record(session, col, user, "confirmed", before, reason)


def correct(session: Session, user: CurrentUser, col: CatalogColumn, body: s.CorrectIn) -> None:
    tax = taxonomy()
    if body.type_key not in tax.types:
        raise error(422, "unknown_type", type_key=body.type_key)
    unknown_flags = set(body.special_flags or []) - set(tax.flags)
    if unknown_flags:
        raise error(422, "unknown_flag", flag=sorted(unknown_flags)[0])
    pdpl, flags, ndmo = derive_labels(body.type_key, tuple(body.special_flags or ()))
    if body.special_flags is not None:
        flags = tuple(sorted(set(body.special_flags)))
    if body.pdpl_category is not None:
        pdpl = body.pdpl_category
    if set(flags) & SENSITIVE_FLAGS:  # the sensitive floor holds for specialists too
        pdpl = "sensitive"
    if body.ndmo_level is not None:
        ndmo = body.ndmo_level
    if pdpl == "sensitive":
        ndmo = max_ndmo(ndmo, "secret")
    before = decision_state(col)
    spec = tax.type(body.type_key)
    col.type_key = body.type_key
    col.pdpl_category = pdpl
    col.special_flags = list(flags)
    col.ndmo_level = ndmo
    col.identifier_strength = spec.identifier
    col.domain_key = spec.domain
    col.meaning = {"en": spec.en, "ar": spec.ar}
    col.review_status = "corrected"
    col.needs_review = False
    col.basis = "specialist_confirmed"
    col.reviewed_by = user.id
    col.reviewed_by_name = user.username
    col.reviewed_at = utcnow()
    col.review_reason = body.reason
    _record(session, col, user, "corrected", before, body.reason)
    if body.remember and col.fingerprint:
        table = session.get_one(CatalogTable, col.table_id)
        values = {
            "column_label": ".".join(
                x for x in (table.schema_name, table.table_name, col.column_name) if x
            ),
            "type_key": body.type_key,
            "pdpl_category": pdpl,
            "special_flags": list(flags),
            "ndmo_level": ndmo,
            "reason": body.reason,
            "evidence_digest": str((col.machine or {}).get("evidence_digest", "")),
            "corrected_by": user.id,
            "corrected_by_name": user.username,
        }
        memo = session.scalars(
            select(Correction).where(Correction.fingerprint == col.fingerprint)
        ).first()
        if memo is None:
            session.add(Correction(fingerprint=col.fingerprint, **values))
        else:
            for key, value in values.items():
                setattr(memo, key, value)
    source = session.get(Source, col.source_id)
    change = classification_changed_payload(
        col.id, before, decision_state(col), system=source.name if source else None
    )
    if change is not None:
        events.publish(session, EVENT_CLASSIFICATION_CHANGED, change, source_module=MODULE)


# ------------------------------------------------------------------ catalog queries
def columns_query(  # noqa: PLR0912 - flat rule list
    source_ids: Sequence[uuid.UUID],
    *,
    source_id: uuid.UUID | None = None,
    table_id: uuid.UUID | None = None,
    q: str | None = None,
    pdpl: Sequence[str] = (),
    flag: Sequence[str] = (),
    ndmo: Sequence[str] = (),
    status: Sequence[str] = (),
    band: Sequence[str] = (),
    domain: str | None = None,
    type_key: str | None = None,
    certainty_min: float | None = None,
    certainty_max: float | None = None,
    needs_review: bool | None = None,
    sort: str = "table",
) -> ColumnRows:
    stmt = (
        select(CatalogColumn, CatalogTable, Source.name)
        .join(CatalogTable, CatalogTable.id == CatalogColumn.table_id)
        .join(Source, Source.id == CatalogColumn.source_id)
        .where(CatalogColumn.present.is_(True), CatalogColumn.source_id.in_(source_ids))
    )
    if source_id:
        stmt = stmt.where(CatalogColumn.source_id == source_id)
    if table_id:
        stmt = stmt.where(CatalogColumn.table_id == table_id)
    if q:
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(CatalogColumn.column_name).like(like),
                func.lower(CatalogTable.table_name).like(like),
                func.lower(CatalogColumn.type_key).like(like),
            )
        )
    if pdpl:
        stmt = stmt.where(CatalogColumn.pdpl_category.in_(pdpl))
    if ndmo:
        stmt = stmt.where(CatalogColumn.ndmo_level.in_(ndmo))
    if status:
        stmt = stmt.where(CatalogColumn.review_status.in_(status))
    if band:
        stmt = stmt.where(CatalogColumn.band.in_(band))
    for f in flag:
        stmt = stmt.where(CatalogColumn.special_flags.contains([f]))
    if domain:
        stmt = stmt.where(CatalogColumn.domain_key == domain)
    if type_key:
        stmt = stmt.where(CatalogColumn.type_key == type_key)
    if certainty_min is not None:
        stmt = stmt.where(CatalogColumn.certainty >= certainty_min)
    if certainty_max is not None:
        stmt = stmt.where(CatalogColumn.certainty <= certainty_max)
    if needs_review is not None:
        stmt = stmt.where(CatalogColumn.needs_review.is_(needs_review))
    severity = case(
        {"non_personal": 0, "personal": 1, "sensitive": 2}, value=CatalogColumn.pdpl_category
    )
    orders: dict[str, list[Any]] = {
        "certainty": [CatalogColumn.certainty.asc()],
        "-certainty": [CatalogColumn.certainty.desc()],
        "name": [CatalogColumn.column_name.asc()],
        "pdpl": [severity.asc()],
        "-pdpl": [severity.desc()],
    }
    order = orders.get(
        sort,
        [
            CatalogTable.schema_name.asc(),
            CatalogTable.table_name.asc(),
            CatalogColumn.ordinal.asc(),
        ],
    )
    return stmt.order_by(*order, CatalogColumn.id)


def page_rows(
    session: Session, stmt: ColumnRows, page: int, page_size: int
) -> tuple[list[s.ColumnSummary], int]:
    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = session.execute(stmt.limit(page_size).offset((page - 1) * page_size)).all()
    return [column_summary(col, table, name) for col, table, name in rows], int(total)


def overview(session: Session, user: CurrentUser, source_id: uuid.UUID | None) -> s.OverviewOut:
    ids = visible_source_ids(session, user)
    if source_id:
        ids = [i for i in ids if i == source_id]
    sources = session.scalars(select(Source).where(Source.id.in_(ids)).order_by(Source.name)).all()
    stats = source_stats(session, ids)
    cols = session.execute(
        select(
            CatalogColumn.pdpl_category,
            CatalogColumn.ndmo_level,
            CatalogColumn.special_flags,
            CatalogColumn.domain_key,
            CatalogColumn.review_status,
            CatalogColumn.band,
        ).where(CatalogColumn.source_id.in_(ids), CatalogColumn.present.is_(True))
    ).all()
    by_pdpl = Counter(c[0] for c in cols)
    by_ndmo = Counter(c[1] for c in cols)
    by_flag: Counter[str] = Counter(f for c in cols for f in (c[2] or []))
    by_domain = Counter(c[3] for c in cols)
    pending = sum(1 for c in cols if c[4] == "pending")
    high_ready = sum(1 for c in cols if c[4] == "pending" and c[5] == "high")
    confirmed = len(cols) - pending
    tax = taxonomy()
    preview_stmt = columns_query(ids, status=["pending"], sort="certainty")
    preview, _ = page_rows(session, preview_stmt.where(CatalogColumn.band != "high"), 1, 5)
    recent = session.scalars(
        select(Scan).where(Scan.source_id.in_(ids)).order_by(Scan.created_at.desc()).limit(5)
    ).all()
    finished = next((x for x in recent if x.status == "succeeded"), None)
    ai = dict((finished.stats or {}).get("ai") or {}) if finished else None
    return s.OverviewOut(
        kpis={
            "sources": len(sources),
            "tables": sum(x.tables for x in stats.values()),
            "columns": len(cols),
            "personal": by_pdpl["personal"] + by_pdpl["sensitive"],
            "sensitive": by_pdpl["sensitive"],
            "pending_review": pending,
            "high_ready": high_ready,
            "confirmed": confirmed,
            "confirmed_share": round(confirmed / len(cols), 4) if cols else 0.0,
        },
        by_pdpl={k: by_pdpl.get(k, 0) for k in ("non_personal", "personal", "sensitive")},
        by_ndmo={k: by_ndmo.get(k, 0) for k in ("public", "confidential", "secret", "top_secret")},
        by_flag=dict(by_flag.most_common()),
        by_domain=[
            {
                "key": k,
                "columns": n,
                "name": {
                    "en": tax.domains.get(k, {}).get("en", k),
                    "ar": tax.domains.get(k, {}).get("ar", k),
                },
            }
            for k, n in by_domain.most_common()
        ],
        review_preview=preview,
        sources=[source_out(session, src, stats.get(src.id)) for src in sources],
        recent_scans=[scan_out(session, x) for x in recent],
        calibrated=default_calibrator().calibrated,
        calibrated_for=(ai or {}).get("calibrated_for")
        if ai
        else ("rules" if default_calibrator().calibrated else None),
        ai=ai,
        journey=journey_counts(session, list(sources), cols),
    )


def journey_counts(session: Session, sources: list[Source], cols: Sequence[Any]) -> dict[str, int]:
    """Live counts for the six steps from a source to a reviewed catalog (overview page)."""
    ids = [x.id for x in sources]
    rels = Counter(
        session.scalars(select(Relationship.declared).where(Relationship.source_id.in_(ids)))
    )
    domains = session.scalars(select(Domain).where(Domain.source_id.in_(ids))).all()
    tables = session.scalars(
        select(CatalogTable).where(CatalogTable.source_id.in_(ids), CatalogTable.present.is_(True))
    ).all()
    described = sum(
        1 for d in domains if ((d.description or d.generated or {}).get("meaning") or {}).get("en")
    )
    corrections = session.scalar(select(func.count()).select_from(Correction)) or 0
    return {
        "sources": len(sources),
        "sources_with_owner": sum(1 for x in sources if x.owner.strip()),
        "sources_with_limits": sum(1 for x in sources if x.access_limits.strip()),
        "tables": len(tables),
        "columns": len(cols),
        "relationships_declared": rels.get(True, 0),
        "relationships_inferred": rels.get(False, 0),
        "domains": len(domains),
        "domains_described": described,
        "domains_ai_suggested": sum(1 for d in domains if d.basis == "ai_suggested"),
        "domains_confirmed": sum(1 for d in domains if d.basis == "specialist_confirmed"),
        "tables_valued": sum(1 for t in tables if (t.value or {}).get("score") is not None),
        "tables_reduced_value": sum(  # below the "high" value level
            1 for t in tables if (t.value or {}).get("level") in ("medium", "reduced", "low")
        ),
        "tables_restricted": sum(1 for t in tables if t.restrictions),
        "pending": sum(1 for c in cols if c[4] == "pending"),
        "corrected": sum(1 for c in cols if c[4] == "corrected"),
        "confirmed": sum(1 for c in cols if c[4] == "confirmed"),
        "corrections_in_memory": int(corrections),
    }


def relationships_for(session: Session, table: CatalogTable) -> list[s.RelationshipOut]:
    rels = session.scalars(
        select(Relationship).where(
            or_(Relationship.from_table_id == table.id, Relationship.to_table_id == table.id)
        )
    ).all()
    ids = {r.from_table_id for r in rels} | {r.to_table_id for r in rels}
    names = {
        t.id: (f"{t.schema_name}.{t.table_name}" if t.schema_name else t.table_name)
        for t in session.scalars(select(CatalogTable).where(CatalogTable.id.in_(ids)))
    }
    return [
        s.RelationshipOut(
            id=r.id,
            from_table=names.get(r.from_table_id, ""),
            from_columns=list(r.from_columns),
            to_table_id=r.to_table_id,
            to_table=names.get(r.to_table_id, ""),
            to_columns=list(r.to_columns),
            declared=r.declared,
            confidence=r.confidence,
            evidence=r.evidence or {},
        )
        for r in rels
    ]


def domain_out(domain: Domain, source_name: str) -> s.DomainOut:
    generated = domain.generated or {}
    description = domain.description or generated
    empty = {"en": "", "ar": ""}
    return s.DomainOut(
        id=domain.id,
        source_id=domain.source_id,
        source_name=source_name,
        key=domain.key,
        name=domain.name or {"en": domain.key, "ar": domain.key},  # type: ignore[arg-type]
        description=s.DomainDescription(
            meaning=description.get("meaning", empty),
            contents=description.get("contents", empty),
            boundaries=description.get("boundaries", empty),
            relations=description.get("relations", empty),
        ),
        basis=domain.basis,
        edited_by=domain.edited_by_name,
        edited_at=domain.edited_at,
        stats=domain.stats or {},
        tables=list(domain.tables or []),
        related=list(domain.related or []),
        ai_model=(domain.stats or {}).get("ai_model") if domain.basis == "ai_suggested" else None,
    )
