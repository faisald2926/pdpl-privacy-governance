"""Fake capability providers and a scripted chat model for the Assistant tests.

`FakeCatalog` and `FakeRisk` implement the explore extensions of `catalog.query` and
`risk.query` over a small Rawabi-like world. They honour `viewer_roles` (the HR source is shared
with data stewards only) and record every call, so tests can check that the tools pass the
asking user's roles. `FakeChatModel` replays scripted turns.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any, ClassVar

from sqlalchemy.orm import Session

from app.core.ai.types import Basis
from app.core.contracts.catalog import (
    CatalogSummary,
    ColumnDetail,
    ConnectionFactsRef,
    DataElementRef,
    DomainRef,
    LinkabilityRef,
    LinkReachRef,
    LinkTierTotals,
    MapInsightsRef,
    MapTableRef,
    PdplCategory,
    RelationshipRef,
    SourceRef,
    TableRef,
)
from app.core.contracts.risk import (
    ActionBoardRef,
    ActionItemRef,
    ActivityElementRef,
    ActivityRef,
    AssessmentDetail,
    AssessmentRef,
    AssessmentStatus,
    ComparisonRef,
    DpiaTriggerRef,
    EvidenceRequestRef,
    MitigationRef,
    RiskItemRef,
    UncoveredRiskRef,
)
from app.core.i18n import LocalizedText
from app.modules.assistant.llm import ModelTurn, ToolCall


def t(en: str, ar: str) -> LocalizedText:
    return LocalizedText(en=en, ar=ar)


SOURCES = [
    SourceRef(
        id="s-rawabi",
        name="Rawabi Retail",
        kind="postgresql",
        owner="Data Office",
        environment="production",
        access_limits="Read-only role mizan_reader",
        connection_status="ok",
        read_only=True,
        tables=5,
        columns=20,
        personal=12,
        sensitive=1,
        pending_review=3,
    ),
    SourceRef(id="s-hr", name="HR Vault", kind="postgresql", owner="HR", tables=1, columns=3),
]
VISIBLE_TO = {"s-hr": {"data_steward"}}


def _table(
    tid: str,
    source: str,
    schema: str,
    name: str,
    *,
    pdpl: PdplCategory = "personal",
    personal: int = 0,
    sensitive: int = 0,
    value: int | None = None,
) -> TableRef:
    return TableRef(
        id=tid,
        source_id=source,
        system="Rawabi Retail" if source == "s-rawabi" else "HR Vault",
        schema_name=schema,
        table=name,
        column_count=4,
        domain="customer",
        subject="person",
        pdpl_max=pdpl,
        personal_columns=personal,
        sensitive_columns=sensitive,
        value_score=value,
        value_statement=t("value reduced: 18% of IDs fail checksum", "انخفضت القيمة")
        if value is not None and value < 60
        else None,
        restrictions=["missing_consent_marketing"] if value is not None and value < 60 else [],
    )


TABLES = [
    _table("t-cust", "s-rawabi", "crm", "customers", personal=4, value=55),
    _table("t-ord", "s-rawabi", "sales", "orders", personal=1, value=80),
    _table("t-items", "s-rawabi", "sales", "order_items", personal=1),
    _table("t-loy", "s-rawabi", "loyalty", "members", personal=2, sensitive=0),
    _table("t-city", "s-rawabi", "ref", "cities", pdpl="non_personal"),
    _table("t-emp", "s-hr", "hr", "employees", personal=2, sensitive=1),
]


def _col(
    cid: str,
    table: str,
    column: str,
    type_key: str,
    pdpl: PdplCategory = "personal",
    *,
    flags: list[str] | None = None,
    ndmo: str = "confidential",
    strength: str = "none",
    certainty: float = 0.95,
    needs_review: bool = False,
    confirmed: bool = True,
) -> ColumnDetail:
    return ColumnDetail.model_validate(
        {
            "id": cid,
            "system": "HR Vault" if table.startswith("hr.") else "Rawabi Retail",
            "table": table,
            "column": column,
            "type_key": type_key,
            "pdpl_category": pdpl,
            "special_flags": flags or [],
            "ndmo_level": ndmo,
            "basis": Basis.RULE,
            "confirmed": confirmed,
            "identifier_strength": strength,
            "certainty": certainty,
            "band": "high" if certainty > 0.9 else "review",
            "needs_review": needs_review,
            "review_status": "confirmed" if confirmed else "pending",
        }
    )


COLUMNS = [
    _col("c-cust-id", "crm.customers", "customer_id", "username_or_account", strength="direct"),
    _col("c-cust-nid", "crm.customers", "national_id", "national_id", ndmo="secret"),
    _col("c-cust-email", "crm.customers", "email", "email"),
    _col("c-cust-mobile", "crm.customers", "mobile", "phone"),
    _col("c-ord-id", "sales.orders", "order_id", "internal_reference", "non_personal"),
    _col("c-ord-cust", "sales.orders", "customer_id", "username_or_account"),
    _col("c-ord-total", "sales.orders", "total_amount", "transaction_amount", "non_personal"),
    _col("c-items-order", "sales.order_items", "order_id", "internal_reference", "non_personal"),
    _col("c-items-prod", "sales.order_items", "product_id", "purchase_history"),
    _col("c-loy-cust", "loyalty.members", "customer_id", "username_or_account"),
    _col(
        "c-loy-nid",
        "loyalty.members",
        "cust_nid",
        "national_id",
        ndmo="secret",
        certainty=0.55,
        needs_review=True,
        confirmed=False,
    ),
    _col("c-city-name", "ref.cities", "name_en", "public_info", "non_personal", ndmo="public"),
    _col("c-emp-nid", "hr.employees", "national_id", "national_id", ndmo="secret"),
    _col("c-emp-iban", "hr.employees", "iban", "iban", flags=["financial"], ndmo="secret"),
]

RELATIONSHIPS = [
    RelationshipRef(
        id="r1",
        source_id="s-rawabi",
        from_table_id="t-ord",
        from_table="sales.orders",
        from_columns=["customer_id"],
        to_table_id="t-cust",
        to_table="crm.customers",
        to_columns=["customer_id"],
        declared=True,
    ),
    RelationshipRef(
        id="r2",
        source_id="s-rawabi",
        from_table_id="t-items",
        from_table="sales.order_items",
        from_columns=["order_id"],
        to_table_id="t-ord",
        to_table="sales.orders",
        to_columns=["order_id"],
        declared=True,
    ),
    RelationshipRef(
        id="r3",
        source_id="s-rawabi",
        from_table_id="t-loy",
        from_table="loyalty.members",
        from_columns=["customer_id"],
        to_table_id="t-cust",
        to_table="crm.customers",
        to_columns=["customer_id"],
        declared=False,
        confidence=0.86,
        evidence=t("name similarity and 98% value overlap", "تشابه الاسم وتطابق 98% من القيم"),
    ),
]

DOMAINS = [
    DomainRef(
        id="d-customer",
        source_id="s-rawabi",
        key="customer",
        name=t("Customer", "العملاء"),
        description=t("Who our customers are.", "من هم عملاؤنا."),
        table_ids=["t-cust", "t-loy"],
        related_keys=["sales"],
        personal=6,
    )
]


class FakeCatalog:
    """`catalog.query` with the explore extension over the world above."""

    calls: ClassVar[list[tuple[str, frozenset[str] | None]]] = []

    def __init__(self, session: Session | None = None) -> None:
        self.session = session

    def _visible(self, roles: frozenset[str] | None) -> set[str]:
        visible = set()
        for source in SOURCES:
            allowed = VISIBLE_TO.get(source.id)
            if roles is None or not allowed or allowed & set(roles) or "admin" in roles:
                visible.add(source.id)
        return visible

    def _note(self, name: str, roles: frozenset[str] | None) -> set[str]:
        FakeCatalog.calls.append((name, roles))
        return self._visible(roles)

    # base contract
    def summary(self) -> CatalogSummary:
        return CatalogSummary(systems=2, elements=14, personal=10, sensitive=1, pending_review=1)

    def elements(
        self,
        *,
        system: str | None = None,
        personal_only: bool = False,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[DataElementRef]:
        return []

    def element(
        self, element_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> DataElementRef | None:
        return None

    # explore extension
    def sources(self, *, viewer_roles: frozenset[str] | None = None) -> list[SourceRef]:
        visible = self._note("sources", viewer_roles)
        return [s for s in SOURCES if s.id in visible]

    def tables(
        self,
        *,
        source_id: str | None = None,
        q: str | None = None,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[TableRef]:
        visible = self._note("tables", viewer_roles)
        return [
            tb
            for tb in TABLES
            if tb.source_id in visible and (source_id is None or tb.source_id == source_id)
        ]

    def table(
        self, table_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> TableRef | None:
        return next(
            (tb for tb in self.tables(viewer_roles=viewer_roles) if tb.id == table_id), None
        )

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
        visible_tables = {
            f"{tb.schema_name}.{tb.table}": tb.id for tb in self.tables(viewer_roles=viewer_roles)
        }
        FakeCatalog.calls.append(("columns", viewer_roles))
        out = [
            c
            for c in COLUMNS
            if c.table in visible_tables
            and (table_id is None or visible_tables[c.table] == table_id)
            and (pdpl_category is None or c.pdpl_category == pdpl_category)
            and (needs_review is None or c.needs_review == needs_review)
        ]
        return out[:limit]

    def relationships(
        self,
        *,
        source_id: str | None = None,
        table_id: str | None = None,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[RelationshipRef]:
        visible = self._note("relationships", viewer_roles)
        return [r for r in RELATIONSHIPS if r.source_id in visible]

    def domains(
        self, *, source_id: str | None = None, viewer_roles: frozenset[str] | None = None
    ) -> list[DomainRef]:
        visible = self._note("domains", viewer_roles)
        return [d for d in DOMAINS if d.source_id in visible]


class InsightCatalog(FakeCatalog):
    """`catalog.query` with the explore and insight extensions (map insights, linkability
    tiers, the connection view)."""

    def map_insights(
        self, *, source_id: str | None = None, viewer_roles: frozenset[str] | None = None
    ) -> MapInsightsRef:
        self._note("map_insights", viewer_roles)
        return MapInsightsRef(
            tables=5,
            declared=2,
            inferred=1,
            hubs=[
                MapTableRef(table_id="t-cust", table="crm.customers", neighbours=2),
                MapTableRef(table_id="t-ord", table="sales.orders", neighbours=2),
            ],
            isolated=[MapTableRef(table_id="t-city", table="ref.cities")],
            personal_without_pk=[MapTableRef(table_id="t-loy", table="loyalty.members")],
            most_linkable=self.linkability("c-cust-nid", viewer_roles=viewer_roles),
        )

    def linkability(
        self, column_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> LinkabilityRef | None:
        if column_id not in ("c-cust-nid", "c-loy-nid"):
            return None
        own = column_id == "c-cust-nid"
        return LinkabilityRef(
            column_id=column_id,
            column="crm.customers.national_id" if own else "loyalty.members.cust_nid",
            table_id="t-cust" if own else "t-loy",
            type_key="national_id",
            identifier_strength="direct",
            matched_by_value=True,
            direct=[
                LinkReachRef(table_id="t-cust", table="crm.customers", hops=0, personal_columns=4),
                LinkReachRef(
                    table_id="t-ord",
                    table="sales.orders",
                    hops=1,
                    via="sales.orders(customer_id) -> crm.customers(customer_id)",
                    ownership=True,
                    personal_columns=1,
                ),
            ],
            value_match=[
                LinkReachRef(
                    table_id="t-loy",
                    table="loyalty.members",
                    hops=0,
                    matched_columns=["cust_nid"],
                    personal_columns=2,
                )
            ],
            indirect=[
                LinkReachRef(
                    table_id="t-items", table="sales.order_items", hops=2, personal_columns=1
                )
            ],
            totals={
                "direct": LinkTierTotals(tables=2, personal=5, sensitive=0),
                "value_match": LinkTierTotals(tables=1, personal=2, sensitive=0),
                "indirect": LinkTierTotals(tables=1, personal=1, sensitive=0),
            },
        )

    def connection_facts(
        self, source_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> ConnectionFactsRef | None:
        if source_id not in self._note("connection_facts", viewer_roles):
            return None
        source = next(s for s in SOURCES if s.id == source_id)
        return ConnectionFactsRef(
            source_id=source.id,
            source=source.name,
            kind=source.kind,
            connector={
                "driver": "psycopg",
                "database": "rawabi_retail",
                "role": "mizan_reader",
                "sslmode": "prefer",
                "read_only_session": True,
                "read_only_verified": True,
                "can_write": False,
                "checked_at": "2026-11-26T19:44:32Z",
            },
            read={
                "sample_size": 500,
                "masked_samples_kept": 6,
                "tables": 5,
                "columns": 20,
                "scanned_at": "2026-11-26T19:49:33Z",
            },
            classification={
                "producers": ["checksum", "pattern", "lexicon"],
                "ai": {
                    "provider": "ollama",
                    "configured_model": "mizan-qwen3-ft:4b-q4km",
                    "last_model": "mizan-qwen3-ft:4b-q4km",
                    "columns_selected": 12,
                    "columns_answered": 12,
                    "columns_raised": 1,
                },
            },
            review={"pending": 1, "confirmed": 12, "corrected": 1, "corrections_in_memory": 1},
            retention={"samples_days": 30, "audit_days": 365},
        )


class BaseOnlyCatalog:
    """A provider without the explore extension (an older Discovery)."""

    def __init__(self, session: Session | None = None) -> None:
        self.session = session

    def summary(self) -> CatalogSummary:
        return CatalogSummary(systems=0, elements=0, personal=0, sensitive=0, pending_review=0)

    def elements(
        self,
        *,
        system: str | None = None,
        personal_only: bool = False,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[DataElementRef]:
        return []

    def element(
        self, element_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> DataElementRef | None:
        return None


# ---------------------------------------------------------------- risk
def _activity(
    aid: str,
    key: str,
    name: LocalizedText,
    facts: dict[str, Any],
    *,
    fact_basis: dict[str, str] | None = None,
) -> ActivityRef:
    return ActivityRef(
        id=aid,
        key=key,
        name=name,
        purpose=t("Purpose of " + name.en, "غرض " + name.ar),
        owner="Nora Al-Harbi",
        department="Marketing",
        systems=["Loyalty platform"],
        facts=facts,
        fact_basis=fact_basis or {},
        elements=[
            ActivityElementRef(
                label="crm.customers.email",
                type_key="email",
                pdpl_category="personal",
                basis="observed",
                catalog_element_id="c-cust-email",
                system="Rawabi Retail",
                table="crm.customers",
                column="email",
            )
        ],
        assessment_id=f"as-{aid}",
    )


ACTIVITIES = [
    _activity(
        "a-loyalty",
        "rawabi-loyalty-analytics",
        t("Loyalty analytics", "تحليلات برنامج الولاء"),
        {"purpose_category": "analytics", "profiling": True},
    ),
    _activity(
        "a-sms",
        "rawabi-sms-campaigns",
        t("SMS marketing campaigns", "حملات التسويق بالرسائل النصية"),
        {"transfers_outside_ksa": False, "retention_period": "P2Y"},
        fact_basis={"retention_period": "ai_suggested"},
    ),
    _activity(
        "a-app",
        "rawabi-app-personalisation",
        t("App personalisation", "تخصيص تجربة التطبيق"),
        {"transfers_outside_ksa": True, "transfer_countries": ["IE"]},
    ),
    _activity(
        "a-delivery",
        "rawabi-delivery-tracking",
        t("Home delivery with live tracking", "التوصيل المنزلي مع التتبع المباشر"),
        {
            "transfers_outside_ksa": True,
            "recipients": [{"name": "Maps provider", "role": "sub_processor", "country": "US"}],
        },
    ),
]

LEVELS: dict[str, tuple[str, str, AssessmentStatus, str, list[str]]] = {
    "a-loyalty": ("high", "high", "incomplete", "draft", ["legal_basis", "retention_period"]),
    "a-sms": ("high", "medium", "draft", "returned", []),
    "a-app": ("high", "low", "in_review", "submitted", []),
    "a-delivery": ("very_high", "very_high", "draft", "draft", []),
}


def _ref(activity: ActivityRef) -> AssessmentRef:
    inherent, residual, status, workflow, missing = LEVELS[activity.id]
    return AssessmentRef.model_validate(
        {
            "id": f"as-{activity.id}",
            "title": activity.name.en,
            "status": status,
            "inherent_level": inherent,
            "residual_level": residual,
            "dpia_required": True,
            "activity_id": activity.id,
            "activity_key": activity.key,
            "name": activity.name,
            "version": 3,
            "workflow_status": workflow,
            "missing_facts": missing,
        }
    )


class FakeRisk:
    """`risk.query` with the explore extension."""

    def __init__(self, session: Session | None = None) -> None:
        self.session = session

    def assessment(self, assessment_id: str) -> AssessmentRef | None:
        return next((r for r in self.assessments() if r.id == assessment_id), None)

    def assessments(self, *, status: AssessmentStatus | None = None) -> list[AssessmentRef]:
        refs = [_ref(a) for a in ACTIVITIES]
        return [r for r in refs if status is None or r.status == status]

    def activities(self, *, q: str | None = None) -> list[ActivityRef]:
        return list(ACTIVITIES)

    def activity(self, activity_id: str) -> ActivityRef | None:
        return next((a for a in ACTIVITIES if a.id == activity_id), None)

    def activities_using(self, catalog_element_ids: list[str]) -> list[ActivityRef]:
        return []

    def assessment_detail(self, assessment_id: str) -> AssessmentDetail | None:
        ref = self.assessment(assessment_id)
        if ref is None:
            return None
        mitigations = []
        if ref.activity_id == "a-sms":
            mitigations = [
                MitigationRef(
                    id="m1",
                    title=t(
                        "Processor agreement with the SMS gateway", "اتفاقية معالجة مع البوابة"
                    ),
                    owner="Procurement",
                    due_date=date(2026, 12, 15),
                    status="in_progress",
                    evidenced=False,
                ),
                MitigationRef(
                    id="m2",
                    title=t("Consent and opt-out", "الموافقة وإلغاء الاشتراك"),
                    status="implemented",
                    evidenced=True,
                ),
            ]
        comparisons = []
        if ref.activity_id == "a-app":
            comparisons = [
                ComparisonRef(
                    created_at=datetime(2026, 11, 20, tzinfo=UTC),
                    trigger="mitigation_added",
                    from_version=2,
                    to_version=3,
                    change="lowered",
                    before_level="high",
                    after_level="low",
                    explanation=t(
                        "Residual risk lowered from high to low after pseudonymisation.",
                        "انخفضت المخاطر المتبقية من مرتفعة إلى منخفضة بعد الترميز.",
                    ),
                )
            ]
        return AssessmentDetail(
            **ref.model_dump(),
            explanation=t("Large-scale profiling.", "تنميط واسع النطاق."),
            risks=[
                RiskItemRef(
                    key="beyond_expectations",
                    title=t("Use beyond people's expectations", "استخدام يتجاوز التوقعات"),
                    inherent_level="high",
                    residual_level=ref.residual_level,
                    factors=[t("Profiling for marketing.", "التنميط للتسويق.")],
                )
            ],
            assumptions=[t("Legal basis unknown: counted as present.", "الأساس غير معروف.")],
            mitigations=mitigations,
            comparisons=comparisons,
        )


class ActionRisk(FakeRisk):
    """`risk.query` with the explore and action extensions (the action board)."""

    def assessment_detail(self, assessment_id: str) -> AssessmentDetail | None:
        detail = super().assessment_detail(assessment_id)
        if detail is None or detail.activity_id != "a-loyalty":
            return detail
        return detail.model_copy(
            update={
                "dpia_screening": [
                    DpiaTriggerRef(
                        id="DPIA-T03",
                        present=True,
                        citation="IR Art. 25(1)(c)",
                        explanation=t("Profiling at large scale.", "تنميط على نطاق واسع."),
                    ),
                    DpiaTriggerRef(id="DPIA-T01", present=False, citation="IR Art. 25(1)(a)"),
                ],
                "evidence_requests": [
                    EvidenceRequestRef(
                        id="e1",
                        fact_path="legal_basis",
                        label=t("Legal basis", "الأساس النظامي"),
                        requested_from="Nora Al-Harbi",
                        status="open",
                        created_at=datetime(2026, 11, 21, tzinfo=UTC),
                    )
                ],
            }
        )

    def action_board(self) -> ActionBoardRef:
        sms = t("SMS marketing campaigns", "حملات التسويق بالرسائل النصية")
        return ActionBoardRef(
            items=[
                ActionItemRef(
                    id="m1",
                    activity_id="a-sms",
                    activity=sms,
                    activity_owner="Nora Al-Harbi",
                    assessment_id="as-a-sms",
                    title=t(
                        "Processor agreement with the SMS gateway", "اتفاقية معالجة مع البوابة"
                    ),
                    owner="Procurement",
                    due_date=date(2026, 11, 1),
                    status="in_progress",
                    overdue=True,
                    risk_level="medium",
                    risks=[t("Sharing with third parties", "المشاركة مع أطراف ثالثة")],
                ),
                ActionItemRef(
                    id="m2",
                    activity_id="a-sms",
                    activity=sms,
                    activity_owner="Nora Al-Harbi",
                    assessment_id="as-a-sms",
                    title=t("Consent and opt-out", "الموافقة وإلغاء الاشتراك"),
                    owner="Marketing",
                    due_date=date(2026, 10, 1),
                    status="implemented",
                    evidenced=True,
                    applied=True,
                    risk_level="medium",
                ),
            ],
            uncovered=[
                UncoveredRiskRef(
                    activity_id="a-delivery",
                    activity=t(
                        "Home delivery with live tracking", "التوصيل المنزلي مع التتبع المباشر"
                    ),
                    activity_owner="Saad Al-Dosari",
                    assessment_id="as-a-delivery",
                    risk_key="monitoring",
                    risk=t("Intrusive monitoring", "مراقبة تدخلية"),
                    inherent_level="very_high",
                    residual_level="high",
                    suggested=[t("Location minimisation", "تقليل بيانات الموقع")],
                )
            ],
            counts={"planned": 0, "in_progress": 1, "implemented": 1, "overdue": 1, "uncovered": 1},
            as_of=date(2026, 11, 27),
        )


class OldRisk:
    """`risk.query` without the explore extension."""

    def __init__(self, session: Session | None = None) -> None:
        self.session = session

    def assessment(self, assessment_id: str) -> AssessmentRef | None:
        return None

    def assessments(self, *, status: AssessmentStatus | None = None) -> list[AssessmentRef]:
        return []


# ---------------------------------------------------------------- the model
Script = ModelTurn | Exception | Callable[[list[dict[str, Any]]], ModelTurn]


class FakeChatModel:
    """Replays `script`, one item per call: a turn, an exception to raise, or a function."""

    def __init__(self, script: list[Script], name: str = "qwen3:8b") -> None:
        self.script = list(script)
        self._name = name
        self.calls: list[dict[str, Any]] = []

    @property
    def name(self) -> str:
        return self._name

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        on_delta: Callable[[str], None],
        cancel: threading.Event,
        timeout: float,
    ) -> ModelTurn:
        self.calls.append({"messages": [dict(m) for m in messages], "tools": tools})
        if not self.script:
            raise AssertionError("FakeChatModel: script exhausted")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        turn = item(messages) if callable(item) else item
        for word in turn.content.split(" "):
            if word:
                on_delta(word + " ")
        return turn


def call(name: str, **arguments: Any) -> ModelTurn:
    return ModelTurn(tool_calls=[ToolCall(name=name, arguments=arguments)])


def say(text: str) -> ModelTurn:
    return ModelTurn(content=text)
