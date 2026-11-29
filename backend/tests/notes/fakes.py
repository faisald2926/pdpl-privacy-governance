"""A small fictional world for the notes tests: explore capabilities and two fake modules.

`catalogx` provides `catalog.query` (with the explore extension) and declares the catalog note
targets; `riskx` provides `risk.query` (with the explore extension) and the risk targets. No
sample values anywhere: the explore DTOs carry none.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.core.ai.providers import AiInvalidOutputError, AiUnavailableError, ModelInfo
from app.core.ai.providers import ProviderHealth as _Health
from app.core.ai.types import Basis
from app.core.contracts.catalog import (
    CATALOG_QUERY,
    CatalogSummary,
    ColumnDetail,
    DataElementRef,
    DomainRef,
    RelationshipRef,
    SourceRef,
    TableRef,
)
from app.core.contracts.common import ModuleStatus
from app.core.contracts.risk import (
    RISK_QUERY,
    ActivityElementRef,
    ActivityRef,
    AssessmentDetail,
    AssessmentRef,
    AssessmentStatus,
    MitigationRef,
    RiskItemRef,
)
from app.core.i18n import l10n
from app.core.module_spec import ModuleSpec, PermissionSpec
from app.core.notes.targets import catalog_note_targets, risk_note_targets

PUBLIC = "src-rawabi"
SECRET = "src-vault"
CUSTOMERS, ORDERS, LOYALTY, VAULT = "t-customers", "t-orders", "t-loyalty", "t-vault"

SOURCES = [
    SourceRef(
        id=PUBLIC,
        name="Rawabi Retail",
        kind="postgresql",
        owner="Data Office",
        environment="production",
        connection_status="ok",
        read_only=True,
        tables=3,
        columns=9,
        personal=6,
        sensitive=1,
        pending_review=2,
    ),
    SourceRef(id=SECRET, name="HR Vault", kind="postgresql", tables=1, columns=2, personal=2),
]
VISIBLE_TO = {SECRET: {"privacy_officer"}}  # sources restricted to some roles


def _col(table: str, name: str, type_key: str, pdpl: str, **extra: Any) -> ColumnDetail:
    return ColumnDetail(
        id=f"c-{table}-{name}",
        system="Rawabi Retail",
        table=table,
        column=name,
        type_key=type_key,
        pdpl_category=pdpl,  # type: ignore[arg-type]
        ndmo_level=extra.pop("ndmo", "confidential"),
        basis=Basis.RULE,
        confirmed=extra.pop("confirmed", False),
        **extra,
    )


TABLES = {
    CUSTOMERS: TableRef(
        id=CUSTOMERS,
        source_id=PUBLIC,
        system="Rawabi Retail",
        schema_name="public",
        table="customers",
        row_estimate=1200,
        column_count=4,
        domain="identity",
        subject="customer",
        pdpl_max="sensitive",
        ndmo_max="secret",
        personal_columns=3,
        sensitive_columns=1,
        pending_review=2,
        value_score=80,
    ),
    ORDERS: TableRef(
        id=ORDERS,
        source_id=PUBLIC,
        system="Rawabi Retail",
        schema_name="public",
        table="orders",
        row_estimate=5400,
        column_count=3,
        domain="commerce",
        subject="customer",
        pdpl_max="personal",
        personal_columns=2,
        value_statement=l10n("Order history for disputes.", "سجل الطلبات لمعالجة النزاعات."),
    ),
    LOYALTY: TableRef(
        id=LOYALTY,
        source_id=PUBLIC,
        system="Rawabi Retail",
        table="loyalty_points",
        column_count=2,
        personal_columns=1,
    ),
    VAULT: TableRef(
        id=VAULT, source_id=SECRET, system="HR Vault", table="salaries", column_count=2
    ),
}
COLUMNS = {
    CUSTOMERS: [
        _col("customers", "customer_id", "customer_id", "personal", is_primary_key=True),
        _col(
            "customers",
            "national_id",
            "national_id",
            "personal",
            ndmo="secret",
            identifier_strength="direct",
        ),
        _col(
            "customers",
            "health_notes",
            "health_condition",
            "sensitive",
            special_flags=["health"],
            ndmo="secret",
        ),
        _col("customers", "created_at", "timestamp", "non_personal", ndmo="public"),
    ],
    ORDERS: [
        _col("orders", "order_id", "order_id", "non_personal", is_primary_key=True),
        _col("orders", "customer_id", "customer_id", "personal", is_foreign_key=True),
        _col("orders", "delivery_address", "address", "personal"),
    ],
    LOYALTY: [
        _col("loyalty_points", "customer_id", "customer_id", "personal", is_foreign_key=True),
        _col("loyalty_points", "points", "amount", "non_personal"),
    ],
    VAULT: [_col("salaries", "employee_id", "employee_id", "personal")],
}
RELATIONSHIPS = [
    RelationshipRef(
        id="r1",
        source_id=PUBLIC,
        from_table_id=ORDERS,
        from_table="orders",
        from_columns=["customer_id"],
        to_table_id=CUSTOMERS,
        to_table="customers",
        to_columns=["customer_id"],
        declared=True,
    )
]
DOMAINS = [
    DomainRef(
        id="d-customers",
        source_id=PUBLIC,
        key="customers",
        name=l10n("Customers", "العملاء"),
        description=l10n("Who our customers are.", "من هم عملاؤنا."),
        table_ids=[CUSTOMERS, LOYALTY],
        related_keys=["commerce"],
        personal=4,
        sensitive=1,
    ),
    DomainRef(id="d-hr", source_id=SECRET, key="hr", name=l10n("HR", "الموارد البشرية")),
]


def _visible(source_id: str, roles: frozenset[str] | None) -> bool:
    allowed = VISIBLE_TO.get(source_id)
    return roles is None or allowed is None or bool(allowed & roles)


class FakeExplore:
    """`catalog.query` + `CatalogExploreQuery` over the fixtures above."""

    def __init__(self, session: Session | None = None) -> None:
        self.session = session

    # CatalogQuery
    def summary(self) -> CatalogSummary:
        return CatalogSummary(systems=2, elements=10, personal=7, sensitive=1, pending_review=2)

    def elements(
        self, *, system: str | None = None, personal_only: bool = False
    ) -> list[DataElementRef]:
        return [c for cols in COLUMNS.values() for c in cols]

    def element(self, element_id: str) -> DataElementRef | None:
        return next((c for cols in COLUMNS.values() for c in cols if c.id == element_id), None)

    # CatalogExploreQuery
    def sources(self, *, viewer_roles: frozenset[str] | None = None) -> list[SourceRef]:
        return [s for s in SOURCES if _visible(s.id, viewer_roles)]

    def tables(
        self,
        *,
        source_id: str | None = None,
        q: str | None = None,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[TableRef]:
        return [
            t
            for t in TABLES.values()
            if (source_id is None or t.source_id == source_id)
            and _visible(t.source_id, viewer_roles)
        ]

    def table(
        self, table_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> TableRef | None:
        found = TABLES.get(table_id)
        return found if found and _visible(found.source_id, viewer_roles) else None

    def columns(
        self,
        *,
        table_id: str | None = None,
        q: str | None = None,
        pdpl_category: str | None = None,
        needs_review: bool | None = None,
        limit: int = 200,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[ColumnDetail]:
        if table_id is None or self.table(table_id, viewer_roles=viewer_roles) is None:
            return []
        return COLUMNS.get(table_id, [])[:limit]

    def relationships(
        self,
        *,
        source_id: str | None = None,
        table_id: str | None = None,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[RelationshipRef]:
        return [r for r in RELATIONSHIPS if table_id in (None, r.from_table_id, r.to_table_id)]

    def domains(
        self, *, source_id: str | None = None, viewer_roles: frozenset[str] | None = None
    ) -> list[DomainRef]:
        return [
            d
            for d in DOMAINS
            if (source_id is None or d.source_id == source_id)
            and _visible(d.source_id, viewer_roles)
        ]


ACTIVITY = ActivityRef(
    id="act-loyalty",
    key="loyalty_programme",
    name=l10n("Loyalty programme", "برنامج الولاء"),
    purpose=l10n("Reward repeat customers.", "مكافأة العملاء المتكررين."),
    owner="Marketing",
    systems=["Rawabi Retail"],
    internal_recipients=["Marketing team"],
    facts={"retention": {"period_months": 24}, "profiling": True},
    fact_basis={"retention.period_months": "declared"},
    elements=[
        ActivityElementRef(
            label="Customer name",
            type_key="full_name",
            pdpl_category="personal",
            table="customers",
            column="customer_id",
        ),
        ActivityElementRef(
            label="Health notes",
            type_key="health_condition",
            pdpl_category="sensitive",
            flags=["health"],
        ),
    ],
    assessment_id="as-loyalty",
)
ASSESSMENT = AssessmentDetail(
    id="as-loyalty",
    title="Loyalty programme",
    name=l10n("Loyalty programme", "برنامج الولاء"),
    status="in_review",
    inherent_level="high",
    residual_level="medium",
    dpia_required=True,
    activity_id="act-loyalty",
    version=2,
    missing_facts=["retention.deletion_method"],
    risks=[RiskItemRef(key="profiling", title=l10n("Profiling", "التنميط"))],
    mitigations=[
        MitigationRef(
            id="m1",
            title=l10n("Encrypt health notes", "تشفير الملاحظات الصحية"),
            status="planned",
            due_date=date(2026, 12, 31),
        )
    ],
)


class FakeRisk:
    """`risk.query` + `RiskExploreQuery`."""

    def __init__(self, session: Session | None = None) -> None:
        self.session = session

    def assessment(self, assessment_id: str) -> AssessmentRef | None:
        return ASSESSMENT if assessment_id == ASSESSMENT.id else None

    def assessments(self, *, status: AssessmentStatus | None = None) -> list[AssessmentRef]:
        return [ASSESSMENT]

    def activities(self, *, q: str | None = None) -> list[ActivityRef]:
        return [ACTIVITY]

    def activity(self, activity_id: str) -> ActivityRef | None:
        return ACTIVITY if activity_id == ACTIVITY.id else None

    def assessment_detail(self, assessment_id: str) -> AssessmentDetail | None:
        return ASSESSMENT if assessment_id == ASSESSMENT.id else None

    def activities_using(self, catalog_element_ids: list[str]) -> list[ActivityRef]:
        return []


CATALOG_MODULE = ModuleSpec(
    key="catalogx",
    name=l10n("Catalog", "الفهرس"),
    description=l10n("Fake catalog", "فهرس تجريبي"),
    order=1,
    status=lambda _ctx: ModuleStatus.ready(),
    permissions=[
        PermissionSpec("catalogx.read", l10n("Read", "قراءة")),
        PermissionSpec("catalogx.review", l10n("Review", "مراجعة")),
    ],
    default_role_grants={
        "privacy_officer": ["catalogx.read", "catalogx.review"],
        "data_steward": ["catalogx.read", "catalogx.review"],
        "auditor": ["catalogx.read"],
    },
    provides={CATALOG_QUERY: FakeExplore},
    note_targets=catalog_note_targets(
        read="catalogx.read",
        write="catalogx.review",
        hrefs={"table": "/m/catalogx/tables?focus={id}"},
    ),
)
RISK_MODULE = ModuleSpec(
    key="riskx",
    name=l10n("Risk", "المخاطر"),
    description=l10n("Fake risk", "مخاطر تجريبية"),
    order=2,
    status=lambda _ctx: ModuleStatus.ready(),
    permissions=[
        PermissionSpec("riskx.read", l10n("Read", "قراءة")),
        PermissionSpec("riskx.edit", l10n("Edit", "تحرير")),
    ],
    default_role_grants={
        "privacy_officer": ["riskx.read", "riskx.edit"],
        "product_manager": ["riskx.read", "riskx.edit"],
        "auditor": ["riskx.read"],
    },
    provides={RISK_QUERY: FakeRisk},
    note_targets=risk_note_targets(read="riskx.read", write="riskx.edit"),
)


class ScriptedProvider:
    """An LLMProvider that answers from a script: a dict, or an exception to raise."""

    name = "ollama"
    base_url = "http://fake"

    def __init__(self, answer: Mapping[str, Any] | Exception) -> None:
        self.answer = answer
        self.calls: list[dict[str, Any]] = []

    def generate_json(
        self,
        task: str,
        prompt: str,
        schema: Mapping[str, Any],
        model: str,
        timeout: float,
        *,
        system: str | None = None,
    ) -> dict[str, Any]:
        self.calls.append({"task": task, "prompt": prompt, "schema": schema, "model": model})
        if isinstance(self.answer, Exception):
            raise self.answer
        return dict(self.answer)

    def list_models(self) -> list[ModelInfo]:
        return []

    def health(self) -> _Health:
        return _Health(connected=True)


GOOD_ANSWER = {
    "about_ar": "يضم الجدول customers بيانات العملاء في النظام Rawabi Retail.",
    "about_en": "The customers table holds customer records in Rawabi Retail.",
    "privacy_points_ar": ["العمود health_notes حساس.", "يرتبط الجدول orders به."],
    "privacy_points_en": [
        "The health_notes column is sensitive.",
        "It has 1200 rows.",
        "The payments_archive table copies these rows.",
    ],
    "open_questions_ar": ["كم تُحفظ هذه البيانات؟"],
    "open_questions_en": ["What is the legal basis for keeping national_id?"],
}
BAD_ANSWER = {
    "about_ar": "الجدول متوافق مع النظام.",
    "about_en": "This table is fully compliant.",
    "privacy_points_ar": [],
    "privacy_points_en": ["It has 99999 rows."],
    "open_questions_ar": [],
    "open_questions_en": [],
}
UNAVAILABLE = AiUnavailableError("ai_timeout")
INVALID = AiInvalidOutputError("ai_invalid_output")
