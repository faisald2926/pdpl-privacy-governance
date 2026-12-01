"""`catalog.query` for other modules (Risk, the assistant): the reviewed data catalog.

`DiscoveryCatalog` implements both `CatalogQuery` and its explore extension
`CatalogExploreQuery` (sources, tables, columns, relationships and domains). Rules:

- **Visibility**: `viewer_roles` are the roles of the person a call is made for. A source is
  left out when its `visible_to_roles` is set and shares no role with them, so a consumer never
  shows more than the Discovery pages show that person. An `admin` sees every source, as in
  the Discovery API. `None` means no filtering (system callers only).
- **No values**: nothing returned carries a raw or masked sample value; profiles and samples
  are never read here. Quality is reduced to its numeric scores.
- **Reasons** are bilingual sentences (`reason_text`), the same ones the UI shows.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.ai.types import Basis
from app.core.contracts.catalog import (
    CatalogSummary,
    ColumnDetail,
    ColumnHistoryRef,
    ConnectionFactsRef,
    CorrectionMemoryRef,
    DataElementRef,
    DomainRef,
    LinkabilityRef,
    LinkReachRef,
    LinkTierTotals,
    MapInsightsRef,
    MapTableRef,
    PdplCategory,
    RelationshipRef,
    RestrictionRef,
    SourceRef,
    TableRef,
    ValueReasonRef,
)
from app.core.i18n import LocalizedText
from app.modules.discovery import datamap
from app.modules.discovery import graph as g
from app.modules.discovery.models import (
    CatalogColumn,
    CatalogTable,
    ColumnHistory,
    Correction,
    Domain,
    Relationship,
    Scan,
    Source,
)
from app.modules.discovery.reason_text import reasons_text
from app.modules.discovery.service import ADMIN_ROLE

CONNECTION_STATES = {"untested", "ok", "warning", "failed"}


def _basis(value: str) -> Basis:
    try:
        return Basis(value)
    except ValueError:
        return Basis.RULE


def _table_name(table: CatalogTable) -> str:
    return f"{table.schema_name}.{table.table_name}" if table.schema_name else table.table_name


def _ref(col: CatalogColumn, table: CatalogTable, source: str) -> DataElementRef:
    return DataElementRef(
        id=str(col.id),
        system=source,
        table=_table_name(table),
        column=col.column_name,
        type_key=col.type_key,
        domain=col.domain_key,
        pdpl_category=col.pdpl_category,  # type: ignore[arg-type]
        special_flags=list(col.special_flags or []),
        ndmo_level=col.ndmo_level,  # type: ignore[arg-type]
        basis=_basis(col.basis),
        confirmed=col.review_status in ("confirmed", "corrected"),
    )


def visible_to(source: Source, viewer_roles: frozenset[str] | None) -> bool:
    if viewer_roles is None or ADMIN_ROLE in viewer_roles or not source.visible_to_roles:
        return True
    return bool(set(source.visible_to_roles) & viewer_roles)


def _uuid(value: str | None) -> uuid.UUID | None:
    if value is None:
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _l10n(value: Any) -> LocalizedText | None:
    if isinstance(value, dict) and (value.get("en") or value.get("ar")):
        return LocalizedText(en=str(value.get("en", "")), ar=str(value.get("ar", "")))
    return None


def _numeric_quality(quality: dict[str, Any] | None) -> dict[str, float | int | None]:
    """Only the numeric dimension scores and the sample size, never issue details."""
    quality = quality or {}
    out: dict[str, float | int | None] = {}
    for key, value in (quality.get("scores") or {}).items():
        if value is None or isinstance(value, int | float):
            out[str(key)] = value
    if isinstance(quality.get("sample"), int):
        out["sample"] = quality["sample"]
    return out


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def _value_reasons(reasons: Any) -> list[ValueReasonRef]:
    """The value score's reasons, aggregate numbers only (no sample value is ever stored here)."""
    out = []
    for r in reasons if isinstance(reasons, list) else []:
        if not isinstance(r, dict) or not r.get("key"):
            continue
        raw = r.get("params")
        params: dict[str, Any] = raw if isinstance(raw, dict) else {}
        count = params.get("count")
        out.append(
            ValueReasonRef(
                key=str(r["key"]),
                impact=int(r.get("impact") or 0),
                column=str(params["column"]) if params.get("column") else None,
                rate=_num(params.get("rate")),
                count=count if isinstance(count, int) else None,
                check=str(params["check"]) if params.get("check") else None,
            )
        )
    return sorted(out, key=lambda r: -r.impact)


def _restrictions(rows: Any) -> list[RestrictionRef]:
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not r.get("kind"):
            continue
        raw = r.get("params")
        params: dict[str, Any] = raw if isinstance(raw, dict) else {}
        types = params.get("types")
        out.append(
            RestrictionRef(
                kind=str(r["kind"]),
                column=str(r["column"]) if r.get("column") else None,
                severity=str(r["severity"]) if r.get("severity") else None,
                rate=_num(params.get("rate")),
                types=[str(t) for t in types] if isinstance(types, list) else [],
            )
        )
    return out


def relationship_evidence(rel: Relationship) -> LocalizedText:
    if rel.declared:
        return LocalizedText(
            en="Declared foreign key in the source database.",
            ar="مفتاح خارجي معرَّف في قاعدة البيانات المصدر.",
        )
    ev = rel.evidence or {}
    name = round(float(ev.get("name_score", 0)) * 100)
    overlap = round(float(ev.get("overlap", 0)) * 100)
    checked = int(ev.get("checked", 0))
    orphans = round(float(ev.get("orphan_rate", 0)) * 100)
    return LocalizedText(
        en=(
            f"Inferred, not declared: names match at {name}%, and {overlap}% of {checked:,} "
            f"distinct key values were found in the referenced table ({orphans}% orphans)."
        ),
        ar=(
            f"علاقة مستنتجة غير معرَّفة: تطابق الأسماء {name}%، ووُجد {overlap}% من "
            f"{checked:,} قيمة مفتاح مميزة في الجدول المشار إليه (القيم اليتيمة {orphans}%)."
        ),
    )


class DiscoveryCatalog:
    """Implements `CatalogQuery`, `CatalogExploreQuery` and its insight and history extensions
    (app.core.contracts.catalog)."""

    def __init__(self, session: Session) -> None:
        self._session = session

    # ------------------------------------------------------------ CatalogQuery
    def summary(self) -> CatalogSummary:
        s = self._session
        present = CatalogColumn.present.is_(True)
        row = s.execute(
            select(
                func.count(),
                func.count().filter(CatalogColumn.pdpl_category != "non_personal"),
                func.count().filter(CatalogColumn.pdpl_category == "sensitive"),
                func.count().filter(CatalogColumn.review_status == "pending"),
            ).where(present)
        ).one()
        return CatalogSummary(
            systems=s.scalar(select(func.count()).select_from(Source)) or 0,
            elements=row[0],
            personal=row[1],
            sensitive=row[2],
            pending_review=row[3],
        )

    def elements(
        self,
        *,
        system: str | None = None,
        personal_only: bool = False,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[DataElementRef]:
        stmt = (
            select(CatalogColumn, CatalogTable, Source.name)
            .join(CatalogTable, CatalogTable.id == CatalogColumn.table_id)
            .join(Source, Source.id == CatalogColumn.source_id)
            .where(CatalogColumn.present.is_(True))
            .order_by(
                Source.name,
                CatalogTable.schema_name,
                CatalogTable.table_name,
                CatalogColumn.ordinal,
            )
        )
        if system:
            stmt = stmt.where(Source.name == system)
        if personal_only:
            stmt = stmt.where(CatalogColumn.pdpl_category != "non_personal")
        if viewer_roles is not None:
            stmt = stmt.where(Source.id.in_(list(self._sources(viewer_roles))))
        return [_ref(c, t, n) for c, t, n in self._session.execute(stmt).all()]

    def element(
        self, element_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> DataElementRef | None:
        key = _uuid(element_id)
        if key is None:
            return None
        row = self._session.execute(
            select(CatalogColumn, CatalogTable, Source.name)
            .join(CatalogTable, CatalogTable.id == CatalogColumn.table_id)
            .join(Source, Source.id == CatalogColumn.source_id)
            .where(CatalogColumn.id == key)
        ).first()
        if row is None:
            return None
        if viewer_roles is not None and row[0].source_id not in self._sources(viewer_roles):
            return None
        return _ref(*row)

    # ------------------------------------------------------------ CatalogExploreQuery
    def _sources(self, viewer_roles: frozenset[str] | None) -> dict[uuid.UUID, Source]:
        return {
            x.id: x
            for x in self._session.scalars(select(Source).order_by(Source.name))
            if visible_to(x, viewer_roles)
        }

    def _scoped(
        self, viewer_roles: frozenset[str] | None, source_id: str | None
    ) -> dict[uuid.UUID, Source]:
        sources = self._sources(viewer_roles)
        if source_id is None:
            return sources
        key = _uuid(source_id)
        return {key: sources[key]} if key in sources else {}

    def _live_counts(self, table_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, tuple[int, ...]]:
        ids = list(table_ids)
        if not ids:
            return {}
        rows = self._session.execute(
            select(
                CatalogColumn.table_id,
                func.count().filter(CatalogColumn.pdpl_category != "non_personal"),
                func.count().filter(CatalogColumn.pdpl_category == "sensitive"),
                func.count().filter(CatalogColumn.review_status == "pending"),
            )
            .where(CatalogColumn.table_id.in_(ids), CatalogColumn.present.is_(True))
            .group_by(CatalogColumn.table_id)
        ).all()
        return {r[0]: (int(r[1]), int(r[2]), int(r[3])) for r in rows}

    def sources(self, *, viewer_roles: frozenset[str] | None = None) -> list[SourceRef]:
        sources = self._sources(viewer_roles)
        if not sources:
            return []
        ids = list(sources)
        cols = {
            r[0]: r[1:]
            for r in self._session.execute(
                select(
                    CatalogColumn.source_id,
                    func.count(),
                    func.count().filter(CatalogColumn.pdpl_category != "non_personal"),
                    func.count().filter(CatalogColumn.pdpl_category == "sensitive"),
                    func.count().filter(CatalogColumn.review_status == "pending"),
                )
                .where(CatalogColumn.source_id.in_(ids), CatalogColumn.present.is_(True))
                .group_by(CatalogColumn.source_id)
            ).all()
        }
        tables = dict(
            self._session.execute(
                select(CatalogTable.source_id, func.count())
                .where(CatalogTable.source_id.in_(ids), CatalogTable.present.is_(True))
                .group_by(CatalogTable.source_id)
            ).all()
        )
        scans = {
            x.id: x.finished_at
            for x in self._session.scalars(
                select(Scan).where(Scan.id.in_([s.last_scan_id for s in sources.values()]))
            )
        }
        out = []
        for source in sources.values():
            columns, personal, sensitive, pending = cols.get(source.id, (0, 0, 0, 0))
            check = source.connection_check or {}
            status = source.connection_status
            out.append(
                SourceRef(
                    id=str(source.id),
                    name=source.name,
                    kind=source.kind,
                    owner=source.owner,
                    business_description=source.business_description,
                    environment=source.environment,
                    access_limits=source.access_limits,
                    connection_status=status if status in CONNECTION_STATES else "failed",
                    read_only=(bool(check.get("read_only")) and not check.get("can_write"))
                    if check.get("ok")
                    else None,
                    last_scan_at=scans.get(source.last_scan_id) if source.last_scan_id else None,
                    tables=int(tables.get(source.id, 0)),
                    columns=int(columns),
                    personal=int(personal),
                    sensitive=int(sensitive),
                    pending_review=int(pending),
                )
            )
        return out

    def _table_ref(
        self, table: CatalogTable, source: Source, counts: dict[uuid.UUID, tuple[int, ...]]
    ) -> TableRef:
        personal, sensitive, pending = counts.get(table.id, (0, 0, 0))
        value = table.value or {}
        return TableRef(
            id=str(table.id),
            source_id=str(table.source_id),
            system=source.name,
            schema_name=table.schema_name,
            table=table.table_name,
            row_estimate=table.row_estimate,
            column_count=table.column_count,
            domain=table.domain_key,
            subject=table.subject,
            pdpl_max=table.pdpl_max,  # type: ignore[arg-type]
            ndmo_max=table.ndmo_max,  # type: ignore[arg-type]
            personal_columns=personal,
            sensitive_columns=sensitive,
            pending_review=pending,
            value_score=value.get("score"),
            value_statement=_l10n(value.get("statement")),
            restrictions=sorted(
                {str(r.get("kind")) for r in table.restrictions or [] if isinstance(r, dict)}
                - {"None"}
            ),
            has_primary_key=bool(table.primary_key),
            primary_key=[str(c) for c in table.primary_key or []],
            value_level=value.get("level"),
            value_reasons=_value_reasons(value.get("reasons")),
            quality_scores={
                str(k): _num(v) for k, v in ((table.quality or {}).get("scores") or {}).items()
            },
            restriction_details=_restrictions(table.restrictions),
        )

    def tables(
        self,
        *,
        source_id: str | None = None,
        q: str | None = None,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[TableRef]:
        sources = self._scoped(viewer_roles, source_id)
        if not sources:
            return []
        stmt = (
            select(CatalogTable)
            .where(CatalogTable.source_id.in_(list(sources)), CatalogTable.present.is_(True))
            .order_by(CatalogTable.schema_name, CatalogTable.table_name)
        )
        if q and q.strip():
            like = f"%{q.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(CatalogTable.table_name).like(like),
                    func.lower(CatalogTable.schema_name + "." + CatalogTable.table_name).like(like),
                )
            )
        tables = list(self._session.scalars(stmt))
        counts = self._live_counts(t.id for t in tables)
        return [self._table_ref(t, sources[t.source_id], counts) for t in tables]

    def table(
        self, table_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> TableRef | None:
        key = _uuid(table_id)
        table = self._session.get(CatalogTable, key) if key else None
        if table is None or not table.present:
            return None
        source = self._sources(viewer_roles).get(table.source_id)
        if source is None:
            return None
        return self._table_ref(table, source, self._live_counts([table.id]))

    def columns(
        self,
        *,
        table_id: str | None = None,
        q: str | None = None,
        pdpl_category: PdplCategory | None = None,
        needs_review: bool | None = None,
        limit: int = 200,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[ColumnDetail]:
        sources = self._sources(viewer_roles)
        if not sources:
            return []
        stmt = (
            select(CatalogColumn, CatalogTable, Source.name)
            .join(CatalogTable, CatalogTable.id == CatalogColumn.table_id)
            .join(Source, Source.id == CatalogColumn.source_id)
            .where(CatalogColumn.present.is_(True), CatalogColumn.source_id.in_(list(sources)))
        )
        if table_id is not None:
            stmt = stmt.where(CatalogColumn.table_id == _uuid(table_id))
        if q and q.strip():
            like = f"%{q.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(CatalogColumn.column_name).like(like),
                    func.lower(CatalogTable.table_name).like(like),
                    func.lower(CatalogColumn.type_key).like(like),
                )
            )
        if pdpl_category is not None:
            stmt = stmt.where(CatalogColumn.pdpl_category == pdpl_category)
        if needs_review is not None:
            stmt = stmt.where(CatalogColumn.needs_review.is_(needs_review))
        stmt = stmt.order_by(
            Source.name, CatalogTable.schema_name, CatalogTable.table_name, CatalogColumn.ordinal
        ).limit(max(1, min(int(limit), 1000)))
        out = []
        for col, table, source_name in self._session.execute(stmt).all():
            base = _ref(col, table, source_name)
            out.append(
                ColumnDetail(
                    **base.model_dump(),
                    data_type=col.data_type,
                    is_primary_key=col.is_primary_key,
                    is_foreign_key=col.is_foreign_key,
                    identifier_strength=col.identifier_strength,
                    certainty=col.certainty,
                    band=col.band,
                    needs_review=col.needs_review,
                    review_status=col.review_status,
                    meaning=_l10n(col.meaning),
                    reasons=reasons_text(col.reasons),
                    quality=_numeric_quality(col.quality),
                )
            )
        return out

    def relationships(
        self,
        *,
        source_id: str | None = None,
        table_id: str | None = None,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[RelationshipRef]:
        sources = self._scoped(viewer_roles, source_id)
        if not sources:
            return []
        stmt = select(Relationship).where(Relationship.source_id.in_(list(sources)))
        if table_id is not None:
            key = _uuid(table_id)
            stmt = stmt.where(
                or_(Relationship.from_table_id == key, Relationship.to_table_id == key)
            )
        rels = list(self._session.scalars(stmt))
        ids = {r.from_table_id for r in rels} | {r.to_table_id for r in rels}
        names = {
            t.id: _table_name(t)
            for t in self._session.scalars(select(CatalogTable).where(CatalogTable.id.in_(ids)))
        }
        rels.sort(key=lambda r: (names.get(r.from_table_id, ""), not r.declared, str(r.id)))
        return [
            RelationshipRef(
                id=str(r.id),
                source_id=str(r.source_id),
                from_table_id=str(r.from_table_id),
                from_table=names.get(r.from_table_id, ""),
                from_columns=list(r.from_columns or []),
                to_table_id=str(r.to_table_id),
                to_table=names.get(r.to_table_id, ""),
                to_columns=list(r.to_columns or []),
                declared=r.declared,
                confidence=float(r.confidence),
                evidence=relationship_evidence(r),
            )
            for r in rels
        ]

    def domains(
        self, *, source_id: str | None = None, viewer_roles: frozenset[str] | None = None
    ) -> list[DomainRef]:
        sources = self._scoped(viewer_roles, source_id)
        if not sources:
            return []
        rows = self._session.scalars(
            select(Domain).where(Domain.source_id.in_(list(sources))).order_by(Domain.key)
        )
        out = []
        for d in rows:
            stats = d.stats or {}
            description = d.description or d.generated or {}
            out.append(
                DomainRef(
                    id=str(d.id),
                    source_id=str(d.source_id),
                    key=d.key,
                    name=_l10n(d.name) or LocalizedText(en=d.key, ar=d.key),
                    description=_l10n(description.get("meaning")),
                    basis=_basis(d.basis),
                    table_ids=[str(t["id"]) for t in d.tables or [] if isinstance(t, dict)],
                    related_keys=[
                        str(r["key"]) for r in d.related or [] if isinstance(r, dict) and "key" in r
                    ],
                    personal=int(stats.get("personal", 0)),
                    sensitive=int(stats.get("sensitive", 0)),
                )
            )
        return out

    # ------------------------------------------------------------ CatalogInsightQuery
    def _map(self, viewer_roles: frozenset[str] | None, source_id: str | None) -> datamap.MapData:
        return datamap.load(self._session, sorted(self._scoped(viewer_roles, source_id)))

    def map_insights(
        self, *, source_id: str | None = None, viewer_roles: frozenset[str] | None = None
    ) -> MapInsightsRef:
        data = self._map(viewer_roles, source_id)
        if not data.tables:
            return MapInsightsRef()
        graph = data.graph
        found = g.insights(graph)

        def ref(table_id: str, neighbours: int = 0) -> MapTableRef:
            return MapTableRef(
                table_id=table_id, table=graph.nodes[table_id].name, neighbours=neighbours
            )

        return MapInsightsRef(
            tables=found.tables,
            declared=found.declared,
            inferred=found.inferred,
            hubs=[ref(t, d) for t, d in found.hubs],
            isolated=[ref(t) for t in found.isolated],
            personal_without_pk=[ref(t, graph.degree(t)) for t in found.personal_without_pk],
            most_linkable=_linkability_ref(graph, found.most_linkable)
            if found.most_linkable
            else None,
        )

    def linkability(
        self, column_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> LinkabilityRef | None:
        key = _uuid(column_id)
        column = self._session.get(CatalogColumn, key) if key else None
        if column is None or not column.present:
            return None
        if column.source_id not in self._sources(viewer_roles):
            return None
        data = self._map(viewer_roles, None)
        link = g.linkability(data.graph, str(column.id))
        return _linkability_ref(data.graph, link) if link is not None else None

    def connection_facts(
        self, source_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> ConnectionFactsRef | None:
        # Imported here: the connection view pulls in the scan and AI runtime modules.
        from app.core.config import get_settings
        from app.modules.discovery.connection import connection_facts

        key = _uuid(source_id)
        source = self._scoped(viewer_roles, source_id).get(key) if key else None
        if source is None:
            return None
        facts = connection_facts(self._session, get_settings(), None, source)
        hidden = {"host", "port", "has_password", "error"}
        return ConnectionFactsRef(
            source_id=str(source.id),
            source=source.name,
            kind=source.kind,
            connector={k: v for k, v in facts.connector.items() if k not in hidden},
            read=facts.read,
            classification=facts.classification,
            review=facts.review,
            retention=dict(facts.retention),
        )

    # ------------------------------------------------------------ CatalogHistoryQuery (Phase 8)
    def column_history(
        self, column_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> list[ColumnHistoryRef]:
        key = _uuid(column_id)
        column = self._session.get(CatalogColumn, key) if key else None
        if column is None or column.source_id not in self._sources(viewer_roles):
            return []
        table = self._session.get(CatalogTable, column.table_id)
        if table is None:
            return []
        rows = self._session.scalars(
            select(ColumnHistory)
            .where(ColumnHistory.column_id == column.id)
            .order_by(ColumnHistory.at.desc())
        )
        return [_history_ref(h, column, table) for h in rows]

    def review_events(
        self,
        *,
        actions: list[str] | None = None,
        limit: int = 50,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[ColumnHistoryRef]:
        sources = self._sources(viewer_roles)
        if not sources:
            return []
        stmt = (
            select(ColumnHistory, CatalogColumn, CatalogTable)
            .join(CatalogColumn, CatalogColumn.id == ColumnHistory.column_id)
            .join(CatalogTable, CatalogTable.id == CatalogColumn.table_id)
            .where(CatalogColumn.source_id.in_(list(sources)), CatalogColumn.present.is_(True))
        )
        if actions:
            stmt = stmt.where(ColumnHistory.action.in_(actions))
        else:
            stmt = stmt.where(ColumnHistory.action != "classified")
        stmt = stmt.order_by(ColumnHistory.at.desc()).limit(max(1, min(int(limit), 500)))
        return [_history_ref(h, c, t) for h, c, t in self._session.execute(stmt).all()]

    def correction_memory(
        self, *, viewer_roles: frozenset[str] | None = None
    ) -> list[CorrectionMemoryRef]:
        sources = self._sources(viewer_roles)
        if not sources:
            return []
        visible: dict[str, list[str]] = {}
        rows = self._session.execute(
            select(CatalogColumn.fingerprint, CatalogColumn.column_name, CatalogTable)
            .join(CatalogTable, CatalogTable.id == CatalogColumn.table_id)
            .where(CatalogColumn.source_id.in_(list(sources)), CatalogColumn.present.is_(True))
        ).all()
        for fingerprint, name, table in rows:
            visible.setdefault(fingerprint, []).append(f"{_table_name(table)}.{name}")
        out = []
        for c in self._session.scalars(select(Correction).order_by(Correction.created_at)):
            if c.fingerprint not in visible:
                continue  # recorded on a column this person may not see
            out.append(
                CorrectionMemoryRef(
                    column=c.column_label,
                    type_key=c.type_key,
                    pdpl_category=c.pdpl_category,
                    special_flags=list(c.special_flags or []),
                    reason=c.reason,
                    corrected_by=c.corrected_by_name,
                    at=c.created_at,
                    applied_to=sorted(visible[c.fingerprint]),
                )
            )
        return out


_HISTORY_KEYS = ("type_key", "pdpl_category", "special_flags", "ndmo_level", "band")


def _history_ref(h: ColumnHistory, column: CatalogColumn, table: CatalogTable) -> ColumnHistoryRef:
    def keep(state: dict[str, Any] | None) -> dict[str, Any] | None:
        if not state:
            return None
        return {k: state[k] for k in _HISTORY_KEYS if k in state}

    return ColumnHistoryRef(
        column_id=str(column.id),
        column=f"{_table_name(table)}.{column.column_name}",
        at=h.at,
        action=h.action,
        actor=h.actor_name,
        before=keep(h.before),
        after=keep(h.after),
        reason=h.reason,
    )


def _edge_text(graph: g.Graph, edge_id: str | None) -> tuple[str | None, bool | None]:
    if not edge_id or edge_id not in graph.edge_by_id:
        return None, None
    edge = graph.edge_by_id[edge_id]
    left = f"{graph.nodes[edge.from_id].name}({', '.join(edge.from_columns)})"
    right = f"{graph.nodes[edge.to_id].name}({', '.join(edge.to_columns)})"
    return f"{left} -> {right}", edge.ownership


def _linkability_ref(graph: g.Graph, link: g.Linkability) -> LinkabilityRef:
    names = {c.id: c.name for c in graph.columns.values()}

    def reach(items: list[g.Reach]) -> list[LinkReachRef]:
        out = []
        for r in items:
            node = graph.nodes[r.table_id]
            via, ownership = _edge_text(graph, r.via)
            out.append(
                LinkReachRef(
                    table_id=r.table_id,
                    table=node.name,
                    hops=r.hops,
                    via=via,
                    ownership=ownership,
                    matched_columns=[names.get(c, c) for c in r.column_ids],
                    personal_columns=node.personal,
                    sensitive_columns=node.sensitive,
                )
            )
        return out

    column = link.column
    return LinkabilityRef(
        column_id=column.id,
        column=f"{graph.nodes[column.table_id].name}.{column.name}",
        table_id=column.table_id,
        type_key=column.type_key,
        identifier_strength=column.identifier_strength,
        matched_by_value=column.type_key in g.VALUE_MATCH_TYPES,
        direct=reach(link.direct),
        value_match=reach(link.value_match),
        indirect=reach(link.indirect),
        totals={
            tier: LinkTierTotals(tables=t.tables, personal=t.personal, sensitive=t.sensitive)
            for tier, t in link.totals.items()
        },
    )


def catalog_query(session: Session) -> DiscoveryCatalog:
    return DiscoveryCatalog(session)
