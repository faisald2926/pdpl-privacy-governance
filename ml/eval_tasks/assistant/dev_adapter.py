"""DEV-ONLY ADAPTER, NOT PRODUCT CODE.

Explore-extension providers (`CatalogExploreQuery`, `RiskExploreQuery`) built directly on the
Discovery and Risk tables, for the assistant's evaluation and local browser checks while the
real implementations are being written by the Discovery and Risk packages (Phase 7). It lives
in the evaluation folder on purpose: the product's assistant module only ever sees the
contracts in `app.core.contracts`. Once the real providers are merged, run the evaluation with
`--providers real` and delete nothing here: this file is not imported by the product.

Read-only. No sample values are read: masked samples and profiles are never selected.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ai.types import Basis
from app.core.contracts.catalog import (
    ColumnDetail,
    DomainRef,
    PdplCategory,
    RelationshipRef,
    SourceRef,
    TableRef,
)
from app.core.contracts.risk import (
    ActivityElementRef,
    ActivityRef,
    AssessmentDetail,
    AssessmentRef,
    AssessmentStatus,
    ComparisonRef,
    MitigationRef,
    RiskItemRef,
)
from app.core.i18n import LocalizedText
from app.core.security.principal import CurrentUser
from app.modules.discovery.capability import DiscoveryCatalog
from app.modules.discovery.models import (
    CatalogColumn,
    CatalogTable,
    Domain,
    Relationship,
    Scan,
    Source,
)
from app.modules.risk import views as risk_views
from app.modules.risk.models import Activity, ActivityElement, Assessment
from app.modules.risk.query import RiskQueryService, to_ref

_SYSTEM_USER = CurrentUser(
    id=uuid.UUID(int=0),
    username="dev-adapter",
    display_name="dev adapter",
    roles=frozenset({"admin"}),
    permissions=frozenset({"risk.read", "risk.edit", "risk.approve"}),
    locale="en",
)


def _l10n(value: Any) -> LocalizedText | None:
    if isinstance(value, dict) and (value.get("en") or value.get("ar")):
        return LocalizedText(en=str(value.get("en", "")), ar=str(value.get("ar", "")))
    return None


def _reason(key: str, params: dict[str, Any]) -> LocalizedText:
    """A readable re-review reason (the Risk UI translates the key; this is a dev stand-in)."""
    element = str(params.get("element", "")).split(".", 1)[-1]
    old, new = params.get("old"), params.get("new")
    if key.startswith("catalog") and element:
        return LocalizedText(
            en=f"The catalog raised {element} from {old} to {new}.",
            ar=f"رفع الفهرس تصنيف {element} من {old} إلى {new}.",
        )
    return LocalizedText(en=key.replace("_", " "), ar=key.replace("_", " "))


def _uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


class DevCatalog(DiscoveryCatalog):
    """`catalog.query` (the real base methods) + `CatalogExploreQuery` (dev only)."""

    def __init__(self, session: Session) -> None:
        super().__init__(session)
        self.session = session

    # ---------------------------------------------------------------- helpers
    def _visible_sources(self, viewer_roles: frozenset[str] | None) -> dict[uuid.UUID, Source]:
        sources = self.session.scalars(select(Source)).all()
        out = {}
        for source in sources:
            roles = set(source.visible_to_roles or [])
            if (
                viewer_roles is None
                or "admin" in viewer_roles
                or not roles
                or roles & set(viewer_roles)
            ):
                out[source.id] = source
        return out

    @staticmethod
    def _table_label(table: CatalogTable) -> str:
        return f"{table.schema_name}.{table.table_name}" if table.schema_name else table.table_name

    def _pending_by_table(self) -> dict[uuid.UUID, int]:
        rows = self.session.execute(
            select(CatalogColumn.table_id, func.count())
            .where(
                CatalogColumn.present.is_(True),
                CatalogColumn.needs_review.is_(True),
                CatalogColumn.review_status == "pending",
            )
            .group_by(CatalogColumn.table_id)
        ).all()
        return {table_id: int(n) for table_id, n in rows}

    def _table_ref(self, table: CatalogTable, source: Source, pending: int) -> TableRef:
        value = table.value or {}
        return TableRef(
            id=str(table.id),
            source_id=str(source.id),
            system=source.name,
            schema_name=table.schema_name or "",
            table=table.table_name,
            row_estimate=table.row_estimate,
            column_count=table.column_count,
            domain=table.domain_key,
            subject=table.subject,
            pdpl_max=table.pdpl_max,  # type: ignore[arg-type]
            ndmo_max=table.ndmo_max,  # type: ignore[arg-type]
            personal_columns=table.personal_columns,
            sensitive_columns=table.sensitive_columns,
            pending_review=pending,
            value_score=value.get("score"),
            value_statement=_l10n(value.get("statement")),
            restrictions=[
                str(r.get("kind")) for r in (table.restrictions or []) if isinstance(r, dict)
            ],
        )

    # ---------------------------------------------------------------- explore
    def sources(self, *, viewer_roles: frozenset[str] | None = None) -> list[SourceRef]:
        out = []
        for source in self._visible_sources(viewer_roles).values():
            counts = self.session.execute(
                select(
                    func.count(),
                    func.count().filter(CatalogColumn.pdpl_category != "non_personal"),
                    func.count().filter(CatalogColumn.pdpl_category == "sensitive"),
                    func.count().filter(
                        CatalogColumn.needs_review.is_(True),
                        CatalogColumn.review_status == "pending",
                    ),
                ).where(CatalogColumn.source_id == source.id, CatalogColumn.present.is_(True))
            ).one()
            tables = self.session.scalar(
                select(func.count())
                .select_from(CatalogTable)
                .where(CatalogTable.source_id == source.id, CatalogTable.present.is_(True))
            )
            check = source.connection_check or {}
            last_scan = (
                self.session.get(Scan, source.last_scan_id) if source.last_scan_id else None
            )
            out.append(
                SourceRef(
                    id=str(source.id),
                    name=source.name,
                    kind=source.kind,
                    owner=source.owner or "",
                    business_description=source.business_description or "",
                    environment=source.environment or "",
                    access_limits=source.access_limits or "",
                    connection_status=source.connection_status,
                    read_only=(
                        None if not check else "role_can_write" not in (check.get("warnings") or [])
                    ),
                    last_scan_at=last_scan.finished_at if last_scan else None,
                    tables=int(tables or 0),
                    columns=int(counts[0]),
                    personal=int(counts[1]),
                    sensitive=int(counts[2]),
                    pending_review=int(counts[3]),
                )
            )
        return out

    def tables(
        self,
        *,
        source_id: str | None = None,
        q: str | None = None,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[TableRef]:
        sources = self._visible_sources(viewer_roles)
        pending = self._pending_by_table()
        query = select(CatalogTable).where(CatalogTable.present.is_(True))
        rows = self.session.scalars(query).all()
        out = []
        for table in rows:
            source = sources.get(table.source_id)
            if source is None or (source_id and str(source.id) != source_id):
                continue
            if q and q.lower() not in self._table_label(table).lower():
                continue
            out.append(self._table_ref(table, source, pending.get(table.id, 0)))
        return sorted(out, key=lambda t: (t.system, t.schema_name, t.table))

    def table(
        self, table_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> TableRef | None:
        key = _uuid(table_id)
        table = self.session.get(CatalogTable, key) if key else None
        if table is None:
            return None
        source = self._visible_sources(viewer_roles).get(table.source_id)
        if source is None:
            return None
        return self._table_ref(table, source, self._pending_by_table().get(table.id, 0))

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
        sources = self._visible_sources(viewer_roles)
        query = (
            select(CatalogColumn, CatalogTable)
            .join(CatalogTable, CatalogTable.id == CatalogColumn.table_id)
            .where(CatalogColumn.present.is_(True), CatalogColumn.source_id.in_(list(sources)))
        )
        if table_id:
            key = _uuid(table_id)
            if key is None:
                return []
            query = query.where(CatalogColumn.table_id == key)
        if pdpl_category:
            query = query.where(CatalogColumn.pdpl_category == pdpl_category)
        if needs_review is not None:
            query = query.where(CatalogColumn.needs_review.is_(needs_review))
        query = query.order_by(
            CatalogTable.schema_name, CatalogTable.table_name, CatalogColumn.ordinal
        )
        out: list[ColumnDetail] = []
        for column, table in self.session.execute(query).all():
            label = self._table_label(table)
            if q and q.lower() not in f"{label}.{column.column_name}".lower():
                continue
            try:
                basis = Basis(column.basis)
            except ValueError:
                basis = Basis.RULE
            out.append(
                ColumnDetail(
                    id=str(column.id),
                    system=sources[column.source_id].name,
                    table=label,
                    column=column.column_name,
                    type_key=column.type_key,
                    domain=column.domain_key,
                    pdpl_category=column.pdpl_category,  # type: ignore[arg-type]
                    special_flags=list(column.special_flags or []),
                    ndmo_level=column.ndmo_level,  # type: ignore[arg-type]
                    basis=basis,
                    confirmed=column.review_status in ("confirmed", "corrected"),
                    data_type=column.data_type,
                    is_primary_key=column.is_primary_key,
                    is_foreign_key=column.is_foreign_key,
                    identifier_strength=column.identifier_strength,
                    certainty=column.certainty,
                    band=column.band,
                    needs_review=column.needs_review,
                    review_status=column.review_status,
                    meaning=_l10n(column.meaning),
                )
            )
            if len(out) >= limit:
                break
        return out

    def relationships(
        self,
        *,
        source_id: str | None = None,
        table_id: str | None = None,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[RelationshipRef]:
        sources = self._visible_sources(viewer_roles)
        tables = {
            t.id: t
            for t in self.session.scalars(
                select(CatalogTable).where(CatalogTable.source_id.in_(list(sources)))
            )
        }
        out = []
        for rel in self.session.scalars(
            select(Relationship).where(Relationship.source_id.in_(list(sources)))
        ):
            if source_id and str(rel.source_id) != source_id:
                continue
            if table_id and table_id not in (str(rel.from_table_id), str(rel.to_table_id)):
                continue
            left, right = tables.get(rel.from_table_id), tables.get(rel.to_table_id)
            if left is None or right is None:
                continue
            evidence = rel.evidence or {}
            text = None
            if not rel.declared and evidence:
                text = LocalizedText(
                    en=(
                        f"name similarity {evidence.get('name_score')}, value overlap "
                        f"{evidence.get('overlap')}, orphan rate {evidence.get('orphan_rate')}"
                    ),
                    ar=(
                        f"تشابه الاسم {evidence.get('name_score')}، وتطابق القيم "
                        f"{evidence.get('overlap')}، ونسبة القيم اليتيمة "
                        f"{evidence.get('orphan_rate')}"
                    ),
                )
            out.append(
                RelationshipRef(
                    id=str(rel.id),
                    source_id=str(rel.source_id),
                    from_table_id=str(rel.from_table_id),
                    from_table=self._table_label(left),
                    from_columns=list(rel.from_columns or []),
                    to_table_id=str(rel.to_table_id),
                    to_table=self._table_label(right),
                    to_columns=list(rel.to_columns or []),
                    declared=rel.declared,
                    confidence=rel.confidence,
                    evidence=text,
                )
            )
        return out

    def domains(
        self, *, source_id: str | None = None, viewer_roles: frozenset[str] | None = None
    ) -> list[DomainRef]:
        sources = self._visible_sources(viewer_roles)
        out = []
        for domain in self.session.scalars(
            select(Domain).where(Domain.source_id.in_(list(sources))).order_by(Domain.key)
        ):
            if source_id and str(domain.source_id) != source_id:
                continue
            description = domain.description or domain.generated or {}
            meaning = _l10n(description.get("meaning"))
            stats = domain.stats or {}
            try:
                basis = Basis(domain.basis)
            except ValueError:
                basis = Basis.RULE
            out.append(
                DomainRef(
                    id=str(domain.id),
                    source_id=str(domain.source_id),
                    key=domain.key,
                    name=_l10n(domain.name) or LocalizedText(en=domain.key, ar=domain.key),
                    description=meaning,
                    basis=basis,
                    table_ids=[
                        str(t.get("id")) for t in (domain.tables or []) if isinstance(t, dict)
                    ],
                    related_keys=[
                        str(r.get("key")) for r in (domain.related or []) if isinstance(r, dict)
                    ],
                    personal=int(stats.get("personal", 0) or 0),
                    sensitive=int(stats.get("sensitive", 0) or 0),
                )
            )
        return out


class DevRisk(RiskQueryService):
    """`risk.query` + `RiskExploreQuery` over the risk_* tables (dev only)."""

    def _activity_ref(self, activity: Activity) -> ActivityRef:
        assessment = self.session.scalar(
            select(Assessment).where(Assessment.activity_id == activity.id)
        )
        elements = self.session.scalars(
            select(ActivityElement).where(ActivityElement.activity_id == activity.id)
        ).all()
        return ActivityRef(
            id=str(activity.id),
            key=activity.key,
            name=_l10n(activity.name) or LocalizedText(en=activity.key, ar=activity.key),
            purpose=_l10n(activity.purpose),
            description=_l10n(activity.description),
            owner=activity.owner,
            department=activity.department,
            systems=list(activity.systems or []),
            internal_recipients=list(activity.internal_recipients or []),
            security_measures=list(activity.security_measures or []),
            facts=dict(activity.facts or {}),
            # Stored as {path: {"basis", "at", "by", ...}}; the contract wants {path: basis}.
            fact_basis={
                k: str(v.get("basis", "declared")) if isinstance(v, dict) else str(v)
                for k, v in (activity.fact_basis or {}).items()
            },
            elements=[
                ActivityElementRef(
                    label=e.label,
                    type_key=e.type_key,
                    pdpl_category=e.pdpl_category,
                    flags=list(e.flags or []),
                    basis=e.basis,
                    catalog_element_id=e.catalog_element_id,
                    system=e.system,
                    table=e.table_name,
                    column=e.column_name,
                )
                for e in elements
            ],
            assessment_id=str(assessment.id) if assessment else None,
        )

    def activities(self, *, q: str | None = None) -> list[ActivityRef]:
        rows = self.session.scalars(select(Activity).order_by(Activity.key)).all()
        refs = [self._activity_ref(a) for a in rows]
        if q:
            needle = q.lower()
            refs = [r for r in refs if needle in f"{r.name.en} {r.name.ar} {r.key}".lower()]
        return refs

    def activity(self, activity_id: str) -> ActivityRef | None:
        key = _uuid(activity_id)
        activity = self.session.get(Activity, key) if key else None
        return self._activity_ref(activity) if activity else None

    def activities_using(self, catalog_element_ids: list[str]) -> list[ActivityRef]:
        wanted = set(catalog_element_ids)
        return [
            a
            for a in self.activities()
            if any(e.catalog_element_id in wanted for e in a.elements)
        ]

    def assessment_detail(self, assessment_id: str) -> AssessmentDetail | None:
        key = _uuid(assessment_id)
        assessment = self.session.get(Assessment, key) if key else None
        if assessment is None:
            return None
        activity = self.session.get(Activity, assessment.activity_id)
        if activity is None:
            return None
        base: AssessmentRef = to_ref(activity, assessment)
        view = risk_views.assessment_detail(self.session, assessment, activity, _SYSTEM_USER)
        factors = {f.id: f for f in view.factors if f.present}
        risks = []
        for risk in view.risks:
            ids = [*risk.severity_factors, *risk.likelihood_factors]
            risks.append(
                RiskItemRef(
                    key=risk.key,
                    title=risk.title,
                    inherent_level=risk.inherent_level,  # type: ignore[arg-type]
                    residual_level=risk.residual_level,  # type: ignore[arg-type]
                    factors=[factors[i].explanation for i in ids if i in factors],
                    explanation=risk.description,
                )
            )
        result = view.result
        explanation = LocalizedText(
            en=f"{result.inherent_explanation.en} {result.residual_explanation.en}".strip(),
            ar=f"{result.inherent_explanation.ar} {result.residual_explanation.ar}".strip(),
        )
        return AssessmentDetail(
            **base.model_dump(),
            explanation=explanation,
            risks=risks,
            assumptions=[a.text for a in view.assumptions],
            mitigations=[
                MitigationRef(
                    id=str(m.id),
                    title=m.title,
                    rule_id=m.rule_id,
                    owner=m.owner,
                    due_date=m.due_date,
                    status=m.status,
                    evidenced=m.evidenced,
                    risk_keys=list(m.risk_keys),
                )
                for m in view.mitigations
            ],
            comparisons=[
                ComparisonRef(
                    created_at=c.created_at,
                    trigger=c.trigger,
                    from_version=c.from_version,
                    to_version=c.to_version,
                    change=c.change,
                    before_level=c.before.residual_level,  # type: ignore[arg-type]
                    after_level=c.after.residual_level,  # type: ignore[arg-type]
                    explanation=c.explanation,
                )
                for c in sorted(view.comparisons, key=lambda c: c.created_at, reverse=True)
            ],
            re_review_reasons=[_reason(r.key, r.params) for r in view.re_review_reasons],
        )

    def assessments(self, *, status: AssessmentStatus | None = None) -> list[AssessmentRef]:
        return super().assessments(status=status)


def dev_capabilities() -> dict[str, Any]:
    """Capability overrides for `ModuleRegistry.override_capabilities` (dev only)."""
    from app.core.contracts import CATALOG_QUERY, RISK_QUERY

    return {CATALOG_QUERY: DevCatalog, RISK_QUERY: DevRisk}
