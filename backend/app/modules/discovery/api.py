"""/api/m/discovery routes (contract: docs/modules/discovery.md, section API)."""

from __future__ import annotations

import csv
import io
import json
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select

from app.core import audit, jobs
from app.core.db import utcnow
from app.core.dependencies import RegistryDep, SessionDep, SettingsDep
from app.core.errors import not_found
from app.core.pagination import Page
from app.core.security.deps import require
from app.core.security.principal import CurrentUser
from app.modules.discovery import datamap
from app.modules.discovery import permissions as perm
from app.modules.discovery import schemas as s
from app.modules.discovery import service as svc
from app.modules.discovery.ai import domains as ai_domains
from app.modules.discovery.ai.calibration import fitted_models, strength_for
from app.modules.discovery.ai.prompt import PROMPT_VERSION
from app.modules.discovery.ai.runtime import (
    AiRuntime,
    DiscoveryAiSettings,
    build_runtime,
    save_ai_settings,
)
from app.modules.discovery.connection import connection_facts
from app.modules.discovery.connectors import ConnectorError
from app.modules.discovery.evaluation import evaluation_results
from app.modules.discovery.models import (
    CatalogColumn,
    CatalogTable,
    Domain,
    Scan,
    Source,
)
from app.modules.discovery.scan import MODULE, connection_config
from app.modules.discovery.taxonomy import taxonomy

router = APIRouter(tags=["discovery"])

Reader = Annotated[CurrentUser, Depends(require(perm.READ))]
Manager = Annotated[CurrentUser, Depends(require(perm.MANAGE_SOURCES))]
Scanner = Annotated[CurrentUser, Depends(require(perm.SCAN))]
Reviewer = Annotated[CurrentUser, Depends(require(perm.REVIEW))]
Exporter = Annotated[CurrentUser, Depends(require(perm.EXPORT))]
ROLES = ["admin", "privacy_officer", "data_steward", "product_manager", "auditor"]


# ------------------------------------------------------------------ overview & taxonomy
@router.get("/overview")
def overview(
    user: Reader, session: SessionDep, source_id: uuid.UUID | None = None
) -> s.OverviewOut:
    return svc.overview(session, user, source_id)


@router.get("/taxonomy")
def get_taxonomy(user: Reader) -> s.TaxonomyOut:
    tax = taxonomy()
    raw = tax.raw
    return s.TaxonomyOut(
        version=tax.version,
        types=[
            {
                k: t.get(k)
                for k in ("key", "domain", "en", "ar", "pdpl", "flags", "ndmo", "identifier")
            }
            for t in raw["types"]
        ],
        flags=[
            {"key": f["key"], "en": f["en"], "ar": f["ar"], "basis": f.get("basis")}
            for f in raw["special_flags"]
        ],
        domains=list(raw["domains"]),
        pdpl_categories=list(raw["pdpl_categories"]),
        ndmo_levels=list(raw["ndmo_levels"]),
        roles=ROLES,
    )


# ------------------------------------------------------------------ sources
@router.get("/sources")
def list_sources(user: Reader, session: SessionDep) -> list[s.SourceOut]:
    sources = [
        x for x in session.scalars(select(Source).order_by(Source.name)) if svc.can_see(user, x)
    ]
    stats = svc.source_stats(session, [x.id for x in sources])
    return [svc.source_out(session, x, stats.get(x.id)) for x in sources]


@router.post("/sources", status_code=201)
def create_source(
    body: s.SourceIn, user: Manager, session: SessionDep, settings: SettingsDep
) -> s.SourceOut:
    source = svc.create_source(session, settings, user, body)
    session.commit()
    return svc.source_out(session, source)


@router.post("/sources/test-connection")
def test_connection(body: s.ConnectionTestIn, user: Manager) -> s.ConnectionCheckOut:
    if body.kind == "file":
        return s.ConnectionCheckOut(ok=True, read_only=True)
    return s.ConnectionCheckOut(
        **svc.test_config(svc.config_from_input(body.kind, body.connection))
    )


@router.get("/sources/{source_id}")
def get_source(source_id: uuid.UUID, user: Reader, session: SessionDep) -> s.SourceDetail:
    source = svc.get_source(session, user, source_id)
    scans = session.scalars(
        select(Scan).where(Scan.source_id == source.id).order_by(Scan.created_at.desc()).limit(50)
    )
    return s.SourceDetail(
        **svc.source_out(session, source).model_dump(),
        scans=[svc.scan_out(session, x) for x in scans],
    )


@router.patch("/sources/{source_id}")
def update_source(
    source_id: uuid.UUID,
    body: s.SourcePatch,
    user: Manager,
    session: SessionDep,
    settings: SettingsDep,
) -> s.SourceOut:
    source = svc.update_source(
        session, settings, user, svc.get_source(session, user, source_id), body
    )
    session.commit()
    return svc.source_out(session, source)


@router.delete("/sources/{source_id}", status_code=204)
def delete_source(source_id: uuid.UUID, user: Manager, session: SessionDep) -> Response:
    source = svc.get_source(session, user, source_id)
    columns = session.scalar(select(func.count()).where(CatalogColumn.source_id == source.id)) or 0
    session.delete(source)
    audit.record(
        session,
        actor=user,
        action="discovery.source.deleted",
        entity_type="source",
        entity_id=source_id,
        summary={"columns": columns},
        module=MODULE,
    )
    session.commit()
    return Response(status_code=204)


@router.post("/sources/{source_id}/test")
def test_source(
    source_id: uuid.UUID, user: Manager, session: SessionDep, settings: SettingsDep
) -> s.ConnectionCheckOut:
    source = svc.get_source(session, user, source_id)
    if source.kind == "file":
        return s.ConnectionCheckOut(
            ok=bool(source.file_info),
            read_only=True,
            error=None if source.file_info else "file_missing",
            checked_at=utcnow(),
        )
    try:
        config = connection_config(source, settings)
    except ConnectorError as exc:
        result = s.ConnectionCheckOut(ok=False, error=exc.code, checked_at=utcnow()).model_dump(
            mode="json"
        )
    else:
        result = svc.test_config(config)
    source.connection_check = result
    source.connection_status = svc.connection_status(result)
    audit.record(
        session,
        actor=user,
        action="discovery.source.tested",
        entity_type="source",
        entity_id=source.id,
        summary={"ok": result["ok"], "can_write": result.get("can_write", False)},
        module=MODULE,
    )
    session.commit()
    return s.ConnectionCheckOut(**result)


@router.get("/sources/{source_id}/connection")
def connection_view(
    source_id: uuid.UUID,
    user: Reader,
    session: SessionDep,
    settings: SettingsDep,
    registry: RegistryDep,
) -> s.ConnectionFactsOut:
    """Facts for "How Mizan reads this database": stored check, last scan, settings. Nothing
    connects to the source or to a model; no secret or sample value is returned."""
    source = svc.get_source(session, user, source_id)
    return connection_facts(session, settings, registry, source)


@router.post("/sources/{source_id}/upload")
def upload(
    source_id: uuid.UUID,
    body: s.UploadIn,
    user: Manager,
    session: SessionDep,
    settings: SettingsDep,
) -> s.SourceOut:
    source = svc.get_source(session, user, source_id)
    svc.store_upload(session, settings, user, source, body)
    session.commit()
    return svc.source_out(session, source)


@router.post("/sources/{source_id}/scans", status_code=202)
def start_scan(source_id: uuid.UUID, user: Scanner, session: SessionDep) -> s.ScanOut:
    scan = svc.start_scan(session, user, svc.get_source(session, user, source_id))
    session.commit()
    return svc.scan_out(session, scan)


@router.get("/sources/{source_id}/scans")
def list_scans(source_id: uuid.UUID, user: Reader, session: SessionDep) -> list[s.ScanOut]:
    source = svc.get_source(session, user, source_id)
    scans = session.scalars(
        select(Scan).where(Scan.source_id == source.id).order_by(Scan.created_at.desc()).limit(50)
    )
    return [svc.scan_out(session, x) for x in scans]


@router.get("/scans/{scan_id}")
def get_scan(scan_id: uuid.UUID, user: Reader, session: SessionDep) -> s.ScanOut:
    scan = session.get(Scan, scan_id)
    if scan is None:
        raise not_found("scan")
    svc.get_source(session, user, scan.source_id)
    return svc.scan_out(session, scan)


# ------------------------------------------------------------------ catalog
@router.get("/sources/{source_id}/tables")
def list_tables(source_id: uuid.UUID, user: Reader, session: SessionDep) -> list[s.TableSummary]:
    source = svc.get_source(session, user, source_id)
    tables = session.scalars(
        select(CatalogTable)
        .where(CatalogTable.source_id == source.id, CatalogTable.present.is_(True))
        .order_by(CatalogTable.schema_name, CatalogTable.table_name)
    ).all()
    pending = svc.pending_by_table(session, [source.id])
    return [svc.table_summary(t, pending.get(t.id, 0)) for t in tables]


@router.get("/tables/{table_id}")
def get_table(table_id: uuid.UUID, user: Reader, session: SessionDep) -> s.TableDetail:
    table = session.get(CatalogTable, table_id)
    if table is None:
        raise not_found("table")
    source = svc.get_source(session, user, table.source_id)
    columns = session.scalars(
        select(CatalogColumn)
        .where(CatalogColumn.table_id == table.id, CatalogColumn.present.is_(True))
        .order_by(CatalogColumn.ordinal)
    ).all()
    pending = sum(1 for c in columns if c.review_status == "pending")
    return s.TableDetail(
        **svc.table_summary(table, pending).model_dump(),
        comment=table.comment,
        primary_key=list(table.primary_key or []),
        quality=table.quality or {},
        value=table.value or {},
        restrictions=list(table.restrictions or []),
        columns=[svc.column_summary(c, table, source.name) for c in columns],
        relationships=svc.relationships_for(session, table),
    )


ListParam = Annotated[list[str] | None, Query()]


# ------------------------------------------------------------------ data map
def _scope(session: SessionDep, user: CurrentUser, source_id: uuid.UUID | None) -> list[uuid.UUID]:
    ids = svc.visible_source_ids(session, user)
    if source_id is None:
        return ids
    if source_id not in ids:
        raise not_found("source")
    return [source_id]


@router.get("/map")
def data_map(user: Reader, session: SessionDep, source_id: uuid.UUID | None = None) -> s.DataMapOut:
    """Tables, declared and inferred relationships, domains and insights for the data map."""
    return datamap.map_out(datamap.load(session, _scope(session, user, source_id)))


@router.get("/map/path")
def map_path(
    from_table_id: uuid.UUID, to_table_id: uuid.UUID, user: Reader, session: SessionDep
) -> s.PathOut:
    """The cheapest join chain between two tables (declared keys preferred)."""
    sources = set()
    for table_id in (from_table_id, to_table_id):
        table = session.get(CatalogTable, table_id)
        if table is None or not table.present:
            raise not_found("table")
        sources.add(svc.get_source(session, user, table.source_id).id)
    return datamap.path_out(datamap.load(session, sorted(sources)), from_table_id, to_table_id)


@router.get("/map/linkability")
def map_linkability(
    column_id: uuid.UUID, user: Reader, session: SessionDep, source_id: uuid.UUID | None = None
) -> s.LinkabilityOut:
    """What personal data one identifier column can be joined to (re-identification reach)."""
    col = svc.get_column(session, user, column_id)
    scope = _scope(session, user, source_id)
    if col.source_id not in scope:
        raise not_found("column")
    result = datamap.linkability_out(datamap.load(session, scope), column_id)
    if result is None:
        raise not_found("column")
    return result


@router.get("/columns")
def list_columns(
    user: Reader,
    session: SessionDep,
    source_id: uuid.UUID | None = None,
    table_id: uuid.UUID | None = None,
    q: str | None = None,
    pdpl: ListParam = None,
    flag: ListParam = None,
    ndmo: ListParam = None,
    status: ListParam = None,
    band: ListParam = None,
    domain: str | None = None,
    type: str | None = None,
    certainty_min: Annotated[float | None, Query(ge=0, le=1)] = None,
    certainty_max: Annotated[float | None, Query(ge=0, le=1)] = None,
    needs_review: bool | None = None,
    sort: str = "table",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[s.ColumnSummary]:
    stmt = svc.columns_query(
        svc.visible_source_ids(session, user),
        source_id=source_id,
        table_id=table_id,
        q=q,
        pdpl=pdpl or [],
        flag=flag or [],
        ndmo=ndmo or [],
        status=status or [],
        band=band or [],
        domain=domain,
        type_key=type,
        certainty_min=certainty_min,
        certainty_max=certainty_max,
        needs_review=needs_review,
        sort=sort,
    )
    items, total = svc.page_rows(session, stmt, page, page_size)
    return Page[s.ColumnSummary](items=items, total=total, page=page, page_size=page_size)


@router.get("/columns/{column_id}")
def get_column(column_id: uuid.UUID, user: Reader, session: SessionDep) -> s.ColumnDetail:
    return svc.column_detail(session, svc.get_column(session, user, column_id))


@router.post("/columns/bulk-confirm")
def bulk_confirm(body: s.BulkConfirmIn, user: Reviewer, session: SessionDep) -> s.BulkConfirmOut:
    visible = set(svc.visible_source_ids(session, user))
    confirmed, skipped = 0, []
    columns = {
        c.id: c
        for c in session.scalars(select(CatalogColumn).where(CatalogColumn.id.in_(body.ids)))
    }
    for column_id in body.ids:
        col = columns.get(column_id)
        if col is None or col.source_id not in visible:
            skipped.append({"id": str(column_id), "reason": "not_found"})
        elif col.review_status != "pending":
            skipped.append({"id": str(column_id), "reason": "already_reviewed"})
        elif col.band != "high":
            skipped.append({"id": str(column_id), "reason": "not_high_band"})
        else:
            svc.confirm(session, user, col, "bulk confirmation (high band)")
            confirmed += 1
    if confirmed:
        audit.record(
            session,
            actor=user,
            action="discovery.column.bulk_confirmed",
            entity_type="column",
            entity_id="bulk",
            summary={"confirmed": confirmed, "skipped": len(skipped)},
            module=MODULE,
        )
    session.commit()
    return s.BulkConfirmOut(confirmed=confirmed, skipped=skipped)


@router.post("/columns/{column_id}/confirm")
def confirm(
    column_id: uuid.UUID, body: s.ConfirmIn, user: Reviewer, session: SessionDep
) -> s.ColumnDetail:
    col = svc.get_column(session, user, column_id)
    if col.review_status == "confirmed":
        raise svc.error(409, "not_reviewable")
    svc.confirm(session, user, col, body.reason)
    audit.record(
        session,
        actor=user,
        action="discovery.column.confirmed",
        entity_type="column",
        entity_id=col.id,
        summary={"type_key": col.type_key, "pdpl_category": col.pdpl_category},
        module=MODULE,
    )
    session.commit()
    return svc.column_detail(session, col)


@router.post("/columns/{column_id}/correct")
def correct(
    column_id: uuid.UUID, body: s.CorrectIn, user: Reviewer, session: SessionDep
) -> s.ColumnDetail:
    col = svc.get_column(session, user, column_id)
    before = (col.type_key, col.pdpl_category)
    svc.correct(session, user, col, body)
    audit.record(
        session,
        actor=user,
        action="discovery.column.corrected",
        entity_type="column",
        entity_id=col.id,
        summary={
            "from": list(before),
            "to": [col.type_key, col.pdpl_category],
            "remembered": body.remember,
        },
        module=MODULE,
    )
    session.commit()
    return svc.column_detail(session, col)


# ------------------------------------------------------------------ review
@router.get("/review")
def review_queue(
    user: Reader,
    session: SessionDep,
    source_id: uuid.UUID | None = None,
    band: ListParam = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[s.ColumnSummary]:
    stmt = svc.columns_query(
        svc.visible_source_ids(session, user),
        source_id=source_id,
        status=["pending"],
        band=band or [],
        sort="certainty",
    )
    items, total = svc.page_rows(session, stmt, page, page_size)
    return Page[s.ColumnSummary](items=items, total=total, page=page, page_size=page_size)


@router.get("/review/summary")
def review_summary(
    user: Reader, session: SessionDep, source_id: uuid.UUID | None = None
) -> s.ReviewSummary:
    ids = [i for i in svc.visible_source_ids(session, user) if source_id is None or i == source_id]
    rows = session.execute(
        select(
            CatalogColumn.source_id, CatalogColumn.review_status, CatalogColumn.band, func.count()
        )
        .where(CatalogColumn.source_id.in_(ids), CatalogColumn.present.is_(True))
        .group_by(CatalogColumn.source_id, CatalogColumn.review_status, CatalogColumn.band)
    ).all()
    names = dict(session.execute(select(Source.id, Source.name).where(Source.id.in_(ids))).all())
    total: dict[str, int] = {
        "pending": 0,
        "needs_review": 0,
        "high_ready": 0,
        "safe_default": 0,
        "confirmed": 0,
        "corrected": 0,
    }
    per_source: dict[uuid.UUID, dict[str, Any]] = {}
    for sid, status, band, n in rows:
        entry = per_source.setdefault(
            sid,
            {
                "source_id": str(sid),
                "source_name": names.get(sid, ""),
                "pending": 0,
                "high_ready": 0,
            },
        )
        if status == "pending":
            total["pending"] += n
            entry["pending"] += n
            if band == "high":
                total["high_ready"] += n
                entry["high_ready"] += n
            else:
                total["needs_review"] += n
            if band == "safe_default":
                total["safe_default"] += n
        else:
            total[status] = total.get(status, 0) + n
    return s.ReviewSummary(**total, by_source=list(per_source.values()))


# ------------------------------------------------------------------ domains
@router.get("/domains")
def list_domains(
    user: Reader, session: SessionDep, source_id: uuid.UUID | None = None
) -> list[s.DomainOut]:
    ids = [i for i in svc.visible_source_ids(session, user) if source_id is None or i == source_id]
    names = dict(session.execute(select(Source.id, Source.name).where(Source.id.in_(ids))).all())
    domains = session.scalars(select(Domain).where(Domain.source_id.in_(ids))).all()
    ordered = sorted(domains, key=lambda d: (-int((d.stats or {}).get("personal", 0)), d.key))
    return [svc.domain_out(d, names.get(d.source_id, "")) for d in ordered]


@router.patch("/domains/{domain_id}")
def update_domain(
    domain_id: uuid.UUID, body: s.DomainPatch, user: Reviewer, session: SessionDep
) -> s.DomainOut:
    domain = session.get(Domain, domain_id)
    if domain is None:
        raise not_found("domain")
    source = svc.get_source(session, user, domain.source_id)
    if body.reset:
        domain.description = dict(domain.generated or {})
        domain.basis = "rule"
    else:
        if body.name is not None:
            domain.name = body.name.model_dump()
        if body.description is not None:
            domain.description = body.description.model_dump()
        domain.basis = "specialist_confirmed"
    domain.edited_by, domain.edited_by_name, domain.edited_at = user.id, user.username, utcnow()
    audit.record(
        session,
        actor=user,
        action="discovery.domain.updated",
        entity_type="domain",
        entity_id=domain.id,
        summary={"key": domain.key, "reset": body.reset},
        module=MODULE,
    )
    session.commit()
    return svc.domain_out(domain, source.name)


@router.post("/domains/draft", status_code=202)
def draft_domains(
    body: s.DraftDomainsIn, user: Reviewer, session: SessionDep, settings: SettingsDep
) -> s.JobRef:
    """Queue AI drafts (`discovery.describe_domain`) for a source's domains; a description a
    specialist confirmed is never overwritten."""
    source = svc.get_source(session, user, body.source_id)
    runtime = build_runtime(session, settings)
    if not runtime.connected:
        raise svc.error(409, "ai_unavailable", reason=runtime.reason)
    job = jobs.enqueue(
        session,
        ai_domains.JOB_KIND,
        {"source_id": str(source.id), "domain_ids": [str(i) for i in body.domain_ids]},
        max_attempts=2,
        created_by=user.id,
    )
    audit.record(
        session,
        actor=user,
        action="discovery.domain.ai_draft_requested",
        entity_type="source",
        entity_id=source.id,
        summary={"domains": len(body.domain_ids) or "all", "model": runtime.describe_model},
        module=MODULE,
    )
    session.commit()
    return s.JobRef(job_id=job.id, kind=job.kind)


# ------------------------------------------------------------------ AI layer & evaluation
def _ai_status(runtime: AiRuntime) -> s.AiStatusOut:
    return s.AiStatusOut(
        provider=runtime.provider_name,
        connected=runtime.connected,
        reason=runtime.reason,
        model=runtime.model,
        describe_model=runtime.describe_model,
        calibrated_for=runtime.calibrated_for,
        strength=strength_for(runtime.model),
        fitted_models=fitted_models(),
        settings=s.AiSettingsIn(**runtime.settings.model_dump()),
        prompt_version=PROMPT_VERSION,
    )


@router.get("/ai/status")
def ai_status(user: Reader, session: SessionDep, settings: SettingsDep) -> s.AiStatusOut:
    """Is the model connected, which model classifies, and what certainties are calibrated for."""
    return _ai_status(build_runtime(session, settings))


@router.put("/ai/settings")
def update_ai_settings(
    body: s.AiSettingsIn, user: Manager, session: SessionDep, settings: SettingsDep
) -> s.AiStatusOut:
    save_ai_settings(session, DiscoveryAiSettings(**body.model_dump()), updated_by=user.id)
    audit.record(
        session,
        actor=user,
        action="discovery.ai_settings.updated",
        entity_type="setting",
        entity_id="discovery.ai",
        summary=body.model_dump(),
        module=MODULE,
    )
    session.commit()
    return _ai_status(build_runtime(session, settings))


@router.get("/evaluation")
def evaluation(user: Reader) -> s.EvaluationOut:
    """The committed model-evaluation results (rules vs rules + each local model)."""
    return s.EvaluationOut(**evaluation_results())


# ------------------------------------------------------------------ value & quality
@router.get("/quality")
def quality(
    user: Reader, session: SessionDep, source_id: uuid.UUID | None = None
) -> list[s.TableQualityOut]:
    ids = [i for i in svc.visible_source_ids(session, user) if source_id is None or i == source_id]
    names = dict(session.execute(select(Source.id, Source.name).where(Source.id.in_(ids))).all())
    tables = session.scalars(
        select(CatalogTable).where(CatalogTable.source_id.in_(ids), CatalogTable.present.is_(True))
    ).all()
    out = [
        s.TableQualityOut(
            table_id=t.id,
            source_id=t.source_id,
            source_name=names.get(t.source_id, ""),
            schema_name=t.schema_name,
            table_name=t.table_name,
            row_estimate=t.row_estimate,
            pdpl_max=t.pdpl_max,  # type: ignore[arg-type]
            quality=t.quality or {},
            value=t.value or {},
            restrictions=list(t.restrictions or []),
        )
        for t in tables
    ]
    return sorted(out, key=lambda x: (int(x.value.get("score", 100)), x.table_name))


# ------------------------------------------------------------------ export & report
EXPORT_FIELDS = [
    "source",
    "schema",
    "table",
    "column",
    "data_type",
    "type_key",
    "type_en",
    "type_ar",
    "pdpl_category",
    "special_flags",
    "ndmo_level",
    "identifier_strength",
    "domain",
    "certainty",
    "band",
    "calibrated",
    "basis",
    "review_status",
    "reviewed_by",
    "reviewed_at",
]


def _export_rows(
    session: SessionDep, user: CurrentUser, source_id: uuid.UUID | None
) -> list[dict[str, Any]]:
    stmt = svc.columns_query(svc.visible_source_ids(session, user), source_id=source_id)
    rows = []
    for col, table, name in session.execute(stmt).all():
        spec = taxonomy().type(col.type_key)
        rows.append(
            {
                "source": name,
                "schema": table.schema_name,
                "table": table.table_name,
                "column": col.column_name,
                "data_type": col.data_type,
                "type_key": col.type_key,
                "type_en": spec.en,
                "type_ar": spec.ar,
                "pdpl_category": col.pdpl_category,
                "special_flags": list(col.special_flags or []),
                "ndmo_level": col.ndmo_level,
                "identifier_strength": col.identifier_strength,
                "domain": col.domain_key,
                "certainty": col.certainty,
                "band": col.band,
                "calibrated": col.calibrated,
                "basis": col.basis,
                "review_status": col.review_status,
                "reviewed_by": col.reviewed_by_name,
                "reviewed_at": col.reviewed_at.isoformat() if col.reviewed_at else None,
            }
        )
    return rows


def _cell(value: Any) -> str:
    text = ";".join(value) if isinstance(value, list) else "" if value is None else str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@") else text  # CSV formula injection guard


def _audit_export(session: SessionDep, user: CurrentUser, fmt: str, rows: int) -> None:
    audit.record(
        session,
        actor=user,
        action="discovery.catalog.exported",
        entity_type="catalog",
        entity_id=fmt,
        summary={"format": fmt, "rows": rows},
        module=MODULE,
    )
    session.commit()


@router.get("/export.csv")
def export_csv(user: Exporter, session: SessionDep, source_id: uuid.UUID | None = None) -> Response:
    rows = _export_rows(session, user, source_id)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(EXPORT_FIELDS)
    for row in rows:
        writer.writerow([_cell(row[f]) for f in EXPORT_FIELDS])
    _audit_export(session, user, "csv", len(rows))
    return Response(
        content="﻿" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="data-catalog.csv"'},
    )


@router.get("/export.json")
def export_json(
    user: Exporter, session: SessionDep, source_id: uuid.UUID | None = None
) -> Response:
    rows = _export_rows(session, user, source_id)
    _audit_export(session, user, "json", len(rows))
    payload = {
        "generated_at": utcnow().isoformat(),
        "taxonomy_version": taxonomy().version,
        "columns": rows,
    }
    return Response(
        content=json.dumps(payload, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="data-catalog.json"'},
    )


@router.get("/report")
def report(
    user: Exporter, session: SessionDep, source_id: uuid.UUID | None = None
) -> dict[str, Any]:
    ids = [i for i in svc.visible_source_ids(session, user) if source_id is None or i == source_id]
    sources = session.scalars(select(Source).where(Source.id.in_(ids)).order_by(Source.name)).all()
    names = {x.id: x.name for x in sources}
    tables = session.scalars(
        select(CatalogTable)
        .where(CatalogTable.source_id.in_(ids), CatalogTable.present.is_(True))
        .order_by(CatalogTable.schema_name, CatalogTable.table_name)
    ).all()
    columns: dict[uuid.UUID, list[s.ColumnSummary]] = {}
    for col, table, name in session.execute(svc.columns_query(ids)).all():
        columns.setdefault(table.id, []).append(svc.column_summary(col, table, name))
    view = svc.overview(session, user, source_id)
    pending = svc.pending_by_table(session, ids)
    del names
    return {
        "generated_at": utcnow().isoformat(),
        "source": svc.source_out(session, sources[0]).model_dump(mode="json")
        if source_id and sources
        else None,
        "sources": [svc.source_out(session, x).model_dump(mode="json") for x in sources],
        "summary": {
            "tables": len(tables),
            "columns": view.kpis["columns"],
            "personal": view.kpis["personal"],
            "sensitive": view.kpis["sensitive"],
            "pending_review": view.kpis["pending_review"],
            "confirmed": view.kpis["confirmed"],
            "by_pdpl": view.by_pdpl,
            "by_ndmo": view.by_ndmo,
            "calibrated": view.calibrated,
        },
        "tables": [
            {
                **svc.table_summary(t, pending.get(t.id, 0)).model_dump(mode="json"),
                "columns": [c.model_dump(mode="json") for c in columns.get(t.id, [])],
                "value": t.value or {},
                "restrictions": list(t.restrictions or []),
            }
            for t in tables
        ],
    }
