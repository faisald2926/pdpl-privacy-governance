"""Demo data for the fictional company Rawabi Retail (روابي للتجزئة). Idempotent per activity key.

Seven processing activities in a realistic mix of states: one approved (payroll), one approved
and then made stale by a catalog reclassification (support tickets, R1), one blocked by
missing information (loyalty analytics, R2), one whose safeguards show a before/after reduction
(app personalisation, R3), one returned by the officer (SMS campaigns) and two drafts.

Data elements point at the Rawabi demo database. When Discovery's `catalog.query` is available
the seed links the real catalog ids (keeping Discovery's basis and review state); otherwise it
uses stable synthetic ids marked `demo:`, which a later run links once the catalog exists.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ai.types import Basis
from app.core.contracts.catalog import (
    CATALOG_QUERY,
    CatalogQuery,
    DataElementRef,
    NdmoLevel,
    PdplCategory,
)
from app.core.i18n import LocalizedText, l10n
from app.core.security.models import User
from app.core.security.principal import CurrentUser
from app.modules.risk import service
from app.modules.risk.models import Activity

log = structlog.get_logger(__name__)

SYSTEM = "rawabi_retail"


@dataclass(frozen=True)
class El:
    path: str  # schema.table.column in the Rawabi demo database
    type_key: str
    pdpl: PdplCategory = "personal"
    flags: tuple[str, ...] = ()
    ndmo: NdmoLevel = "confidential"


@dataclass(frozen=True)
class Safeguard:
    rule_id: str
    owner: str
    status: str
    evidence: str | None
    due_in_days: int


@dataclass(frozen=True)
class Spec:
    key: str
    name: LocalizedText
    purpose: LocalizedText
    description: LocalizedText
    owner: str
    department: str
    systems: list[str]
    internal: list[str]
    measures: list[str]
    facts: dict[str, Any]
    elements: list[El] = field(default_factory=list)
    manual: list[tuple[str, dict[str, Any], Basis]] = field(default_factory=list)
    sources: dict[str, Basis] = field(default_factory=dict)
    safeguards: list[Safeguard] = field(default_factory=list)


@dataclass(frozen=True)
class Actors:
    pm: CurrentUser | None
    dpo: CurrentUser | None


def _user(session: Session, username: str) -> CurrentUser | None:
    user = session.scalar(select(User).where(User.username == username))
    if user is None:
        return None
    return CurrentUser(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        roles=frozenset({username}),
        permissions=frozenset(),
        locale="ar",
    )


def _catalog_index(session: Session) -> dict[str, DataElementRef]:
    """Real catalog elements by `schema.table.column` when Discovery is available."""
    try:
        from app.core.config import get_settings
        from app.core.registry import ModuleRegistry

        registry = ModuleRegistry.discover(get_settings())
        catalog = registry.capability(CATALOG_QUERY, session)
        if not isinstance(catalog, CatalogQuery):
            return {}
        index: dict[str, DataElementRef] = {}
        for ref in catalog.elements(personal_only=False):
            for key in (f"{ref.table}.{ref.column}", f"{ref.system}.{ref.table}.{ref.column}"):
                index[key.lower()] = ref
        return index
    except Exception as exc:  # noqa: BLE001 - the seed falls back to synthetic ids
        log.warning("risk_seed_catalog_unavailable", error_type=type(exc).__name__)
        return {}


def _real(el: El, index: dict[str, DataElementRef]) -> DataElementRef | None:
    _, table, column = el.path.split(".", 2)
    return index.get(el.path.lower()) or index.get(f"{table}.{column}".lower())


def _refs(elements: Sequence[El], index: dict[str, DataElementRef]) -> list[DataElementRef]:
    """The story's labels on each element; a real catalog element keeps its own provenance."""
    refs: list[DataElementRef] = []
    for el in elements:
        schema, table, column = el.path.split(".", 2)
        real = _real(el, index)
        refs.append(
            DataElementRef(
                id=real.id if real else f"demo:{SYSTEM}/{el.path}",
                system=real.system if real else SYSTEM,
                table=real.table if real else f"{schema}.{table}",
                column=real.column if real else column,
                type_key=el.type_key,
                pdpl_category=el.pdpl,
                special_flags=list(el.flags),
                ndmo_level=el.ndmo,
                # Discovery's own basis and review state, not a confirmation it never made.
                basis=real.basis if real else Basis.SPECIALIST_CONFIRMED,
                confirmed=real.confirmed if real else True,
            )
        )
    return refs


def _relink(session: Session, spec: Spec, index: dict[str, DataElementRef]) -> int:
    """Point an existing activity's `demo:` elements at the real catalog once it exists.

    The first seed falls back to `demo:` ids when Discovery has not scanned yet (its scan was
    queued); running the seed again links them, without touching labels or assessments.
    """
    if not index:
        return 0
    activity = session.scalar(select(Activity).where(Activity.key == spec.key))
    if activity is None:
        return 0
    by_demo_id = {f"demo:{SYSTEM}/{el.path}": el for el in spec.elements}
    linked = 0
    for element in service.elements_of(session, activity.id):
        el = by_demo_id.get(element.catalog_element_id or "")
        real = _real(el, index) if el is not None else None
        if real is None:
            continue
        element.catalog_element_id = real.id
        element.system, element.table_name, element.column_name = (
            real.system,
            real.table,
            real.column,
        )
        element.catalog_basis = real.basis.value
        element.catalog_confirmed = real.confirmed
        linked += 1
    return linked


def _create(
    session: Session, spec: Spec, index: dict[str, DataElementRef], actor: CurrentUser | None
) -> Activity | None:
    if session.scalar(select(Activity.id).where(Activity.key == spec.key)) is not None:
        return None
    activity, _ = service.create_activity(
        session,
        key=spec.key,
        name=spec.name,
        purpose=spec.purpose,
        description=spec.description,
        owner=spec.owner,
        department=spec.department,
        systems=spec.systems,
        internal_recipients=spec.internal,
        security_measures=spec.measures,
        facts=spec.facts,
        fact_sources=spec.sources,
        catalog_elements=_refs(spec.elements, index),
        manual_elements=spec.manual,
        actor=actor,
    )
    for safeguard in spec.safeguards:
        service.add_mitigation(
            session,
            service.assessment_of(session, activity),
            actor=actor,
            rule_id=safeguard.rule_id,
            title=None,
            owner=safeguard.owner,
            due_date=date.today() + timedelta(days=safeguard.due_in_days),
            status=safeguard.status,
            evidence_ref=safeguard.evidence,
            notes=None,
        )
    return activity


def _base_facts(**overrides: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "controller_type": "private_entity",
        "data_subject_categories": ["customers"],
        "large_scale": False,
        "collection_sources": ["data_subject"],
        "transfers_outside_ksa": False,
        "transfer_countries": [],
        "automated_decisions": "none",
        "profiling": False,
        "continuous_monitoring": False,
        "new_technology": False,
        "links_datasets_from_different_sources": False,
        "access_scope": "team",
        "serious_harm_likely": False,
    }
    facts.update(overrides)
    return facts


# ---------------------------------------------------------------------- the seven activities
PAYROLL = Spec(
    key="rawabi-payroll",
    name=l10n("Monthly payroll", "مسير الرواتب الشهري"),
    purpose=l10n(
        "Pay salaries and allowances and report contributions to GOSI.",
        "صرف الرواتب والبدلات والإبلاغ عن الاشتراكات للتأمينات الاجتماعية.",
    ),
    description=l10n(
        "HR prepares the monthly payroll file; the bank executes the transfers.",
        "تُعد الموارد البشرية ملف الرواتب الشهري وينفذ البنك التحويلات.",
    ),
    owner="Hessa Al-Qahtani",
    department="Human Resources",
    systems=["HR system", "Payroll file exchange"],
    internal=["Finance", "Human Resources"],
    measures=["Payroll file encrypted (AES-256)", "Role-based access in the HR system"],
    facts=_base_facts(
        purpose_category="employment_hr",
        legal_basis="another_law",
        data_subject_categories=["employees"],
        data_subjects_count=1200,
        recipients=[
            {"name": "Salary bank (fictional)", "role": "independent_controller", "country": "SA"},
            {"name": "GOSI", "role": "public_entity", "country": "SA"},
        ],
        retention_period="P10Y",
        access_scope="need_to_know",
    ),
    elements=[
        El("hr.employees.full_name_en", "full_name"),
        El("hr.employees.national_id", "national_id", flags=("official_id",), ndmo="secret"),
        El("hr.employees.iban", "iban", flags=("financial",), ndmo="secret"),
        El("hr.payroll.net_pay", "salary_income", flags=("financial",), ndmo="secret"),
        El("hr.payroll.gosi_deduction", "salary_income", flags=("financial",), ndmo="secret"),
    ],
    safeguards=[
        Safeguard(
            "MIT-ENCRYPTION", "IT Security", "implemented", "SEC-2026-014 encryption test", -30
        ),
        Safeguard("MIT-ACCESS-CONTROL", "HR Systems", "implemented", "IAM review Q3-2026", -15),
    ],
)

SUPPORT_TICKETS = Spec(
    key="rawabi-support-tickets",
    name=l10n("Customer support tickets", "تذاكر دعم العملاء"),
    purpose=l10n("Answer customer support requests.", "الرد على طلبات دعم العملاء."),
    description=l10n(
        "Customers write to the help desk; agents answer in the ticketing tool.",
        "يكتب العملاء إلى مكتب المساعدة ويرد الموظفون عبر نظام التذاكر.",
    ),
    owner="Faris Al-Otaibi",
    department="Customer Care",
    systems=["Help desk"],
    internal=["Customer Care"],
    measures=["Single sign-on for agents"],
    facts=_base_facts(
        purpose_category="service_delivery",
        legal_basis="previous_agreement",
        data_subjects_count=50000,
        recipients=[{"name": "Helpdesk SaaS (fictional)", "role": "processor", "country": "SA"}],
        retention_period="P3Y",
    ),
    elements=[
        El("support.tickets.customer_id", "username_or_account"),
        El("crm.customers.full_name_en", "full_name"),
        El("crm.customers.email", "email"),
        # As first catalogued: ordinary free text (the scan later finds health details).
        El("support.tickets.body", "free_text_personal"),
    ],
)

LOYALTY = Spec(
    key="rawabi-loyalty-analytics",
    name=l10n("Loyalty analytics", "تحليلات برنامج الولاء"),
    purpose=l10n(
        "Segment loyalty members to target offers.", "تقسيم أعضاء برنامج الولاء لاستهداف العروض."
    ),
    description=l10n(
        "Marketing analyses points, tiers and purchases to build segments.",
        "يحلل التسويق النقاط والفئات والمشتريات لبناء الشرائح.",
    ),
    owner="Nora Al-Harbi",
    department="Marketing",
    systems=["Loyalty platform", "Sales data mart"],
    internal=["Marketing"],
    measures=[],
    facts={
        "purpose_category": "analytics",
        "legal_basis": "undetermined",
        "controller_type": "private_entity",
        "data_subject_categories": ["customers"],
        "collection_sources": ["data_subject"],
        "automated_decisions": "none",
        "profiling": True,
        "continuous_monitoring": False,
        "new_technology": False,
        "links_datasets_from_different_sources": False,
        "access_scope": "team",
        "serious_harm_likely": False,
    },
    elements=[
        El("loyalty.members.tier", "loyalty_points"),
        El("loyalty.members.points_balance", "loyalty_points"),
        El("sales.order_items.product_id", "purchase_history"),
        El("crm.customers.email", "email"),
        El("crm.customers.mobile", "phone"),
    ],
)

PERSONALISATION = Spec(
    key="rawabi-app-personalisation",
    name=l10n("App personalisation", "تخصيص تجربة التطبيق"),
    purpose=l10n(
        "Recommend products in the mobile app from browsing and purchases.",
        "اقتراح المنتجات في تطبيق الجوال بناءً على التصفح والمشتريات.",
    ),
    description=l10n(
        "App events and orders are analysed in a cloud analytics platform hosted in Ireland.",
        "تُحلل أحداث التطبيق والطلبات في منصة تحليلات سحابية مستضافة في أيرلندا.",
    ),
    owner="Majed Al-Shammari",
    department="Digital",
    systems=["Mobile app", "Cloud analytics platform"],
    internal=["Digital", "Data & Analytics"],
    measures=["TLS everywhere"],
    facts=_base_facts(
        purpose_category="profiling_personalisation",
        legal_basis="consent",
        data_subjects_count=400000,
        recipients=[
            {"name": "Cloud analytics platform (fictional)", "role": "processor", "country": "IE"}
        ],
        transfers_outside_ksa=True,
        transfer_countries=["IE"],
        retention_period="P2Y",
        profiling=True,
    ),
    elements=[
        El("app.events.event_name", "online_behavior"),
        El("app.events.lat", "geolocation", flags=("location",), ndmo="secret"),
        El("app.devices.device_id", "device_id"),
        El("sales.order_items.product_id", "purchase_history"),
        El("crm.customers.email", "email"),
    ],
    # First only encryption was evidenced; then the team added three more safeguards (R3).
    safeguards=[
        Safeguard(
            "MIT-ENCRYPTION", "Cloud team", "implemented", "Cloud KMS configuration export", -40
        ),
        Safeguard(
            "MIT-TRANSFER-SAFEGUARDS", "Legal", "implemented", "SCC annex signed 2026-10-02", -10
        ),
        Safeguard(
            "MIT-PSEUDONYMISATION",
            "Data & Analytics",
            "implemented",
            "Tokenisation design DA-77",
            -5,
        ),
        Safeguard("MIT-ACCESS-CONTROL", "Digital", "implemented", "Access review AR-2026-11", -2),
        Safeguard("MIT-CONSENT-OPTOUT", "Digital", "in_progress", None, 21),
    ],
)

SMS = Spec(
    key="rawabi-sms-campaigns",
    name=l10n("SMS marketing campaigns", "حملات التسويق بالرسائل النصية"),
    purpose=l10n(
        "Send promotional SMS to opted-in customers.", "إرسال رسائل ترويجية للعملاء الموافقين."
    ),
    description=l10n(
        "Audiences are built from purchase history and sent through an SMS gateway.",
        "تُبنى الشرائح من سجل المشتريات وتُرسل عبر بوابة رسائل.",
    ),
    owner="Nora Al-Harbi",
    department="Marketing",
    systems=["Campaign manager", "SMS gateway"],
    internal=["Marketing"],
    measures=["Opt-out keyword in every message"],
    facts=_base_facts(
        purpose_category="marketing",
        legal_basis="consent",
        data_subjects_count=420000,
        large_scale=True,
        recipients=[{"name": "SMS gateway (fictional)", "role": "processor", "country": "SA"}],
        retention_period="P2Y",
        profiling=True,
        links_datasets_from_different_sources=True,
    ),
    elements=[
        El("marketing.audience_members.mobile", "phone"),
        El("marketing.consents.status", "consent_or_preference"),
        El("crm.customers.full_name_en", "full_name"),
        El("sales.order_items.product_id", "purchase_history"),
    ],
    safeguards=[
        Safeguard(
            "MIT-CONSENT-OPTOUT", "Marketing", "implemented", "Consent screen v3 + STOP test", -20
        ),
        Safeguard("MIT-PROCESSOR-CONTRACT", "Procurement", "in_progress", None, 14),
    ],
)

DELIVERY = Spec(
    key="rawabi-delivery-tracking",
    name=l10n("Home delivery with live tracking", "التوصيل المنزلي مع التتبع المباشر"),
    purpose=l10n(
        "Deliver orders and show customers the driver's live location.",
        "توصيل الطلبات وعرض موقع السائق المباشر للعميل.",
    ),
    description=l10n(
        "Driver phones send GPS points every 30 seconds; a maps provider renders the route.",
        "ترسل هواتف السائقين نقاط الموقع كل 30 ثانية ويعرض مزود الخرائط المسار.",
    ),
    owner="Saad Al-Dosari",
    department="Logistics",
    systems=["Delivery app", "Dispatch console"],
    internal=["Logistics", "Customer Care"],
    measures=["Driver app requires login"],
    facts=_base_facts(
        purpose_category="service_delivery",
        legal_basis="previous_agreement",
        data_subject_categories=["customers", "employees"],
        data_subjects_count=350000,
        large_scale=True,
        recipients=[
            {"name": "Last-mile courier partner (fictional)", "role": "processor", "country": "SA"},
            {"name": "Maps provider (fictional)", "role": "sub_processor", "country": "US"},
        ],
        transfers_outside_ksa=True,
        transfer_countries=["US"],
        retention_period="P1Y",
        automated_decisions="assistive",
        continuous_monitoring=True,
        access_scope="organisation_wide",
    ),
    elements=[
        El("delivery.shipments.recipient_name", "full_name"),
        El("delivery.shipments.recipient_mobile", "phone"),
        El("delivery.shipments.drop_geo", "geolocation", flags=("location",), ndmo="secret"),
        El("delivery.tracking_points.lat", "geolocation", flags=("location",), ndmo="secret"),
        El("delivery.drivers.iqama_no", "iqama_number", flags=("official_id",), ndmo="secret"),
    ],
    safeguards=[
        Safeguard("MIT-ACCESS-CONTROL", "Logistics IT", "in_progress", None, -3),
        Safeguard("MIT-RETENTION-AUTOMATION", "Logistics IT", "planned", None, 30),
        Safeguard("MIT-TRANSFER-SAFEGUARDS", "Legal", "planned", None, 45),
    ],
)

CCTV = Spec(
    key="rawabi-store-cctv",
    name=l10n("CCTV in stores", "كاميرات المراقبة في الفروع"),
    purpose=l10n(
        "Prevent theft and protect staff and customers in stores.",
        "منع السرقة وحماية الموظفين والعملاء في الفروع.",
    ),
    description=l10n(
        "Cameras record shop floors and entrances; a security contractor monitors live feeds.",
        "تسجل الكاميرات صالات البيع والمداخل وتراقب شركة أمن البث المباشر.",
    ),
    owner="Abdullah Al-Mutairi",
    department="Loss Prevention",
    systems=["Video management system"],
    internal=["Loss Prevention"],
    measures=["Recorder room locked"],
    facts=_base_facts(
        purpose_category="security_fraud_prevention",
        legal_basis="legitimate_interest",
        data_subject_categories=["customers", "employees", "public"],
        data_subjects_count=2000000,
        large_scale=True,
        recipients=[
            {"name": "Security contractor (fictional)", "role": "processor", "country": "SA"}
        ],
        # Suggested by the fact-extraction seam from the description; not confirmed yet.
        retention_period="P30D",
        continuous_monitoring=True,
    ),
    sources={"retention_period": Basis.AI_SUGGESTED},
    # Video systems are not in the catalog: categories declared by hand (degraded-mode path).
    manual=[
        ("CCTV footage (faces, movements)", {"type": "photo"}, Basis.DECLARED),
        ("Incident reports (free text)", {"type": "free_text_personal"}, Basis.DECLARED),
    ],
    safeguards=[
        Safeguard("MIT-ACCESS-CONTROL", "Loss Prevention", "planned", None, 20),
        # Reported as done, but nobody attached the evidence: shown, never counted (RISK-P-003).
        Safeguard("MIT-ENCRYPTION", "IT Security", "implemented", None, -10),
    ],
)


# ---------------------------------------------------------------------- workflow stories
def _approve(session: Session, activity: Activity, actors: Actors, comment: str | None) -> None:
    assessment = service.assessment_of(session, activity)
    service.submit(session, assessment, actors.pm, "Ready for review")
    service.approve(session, assessment, actors.dpo, version=assessment.version, comment=comment)


def _payroll_story(session: Session, activity: Activity, actors: Actors, _: Spec) -> None:
    _approve(session, activity, actors, "Approved: controls evidenced.")


def _tickets_story(session: Session, activity: Activity, actors: Actors, _: Spec) -> None:
    _approve(session, activity, actors, None)
    # Discovery reclassifies the ticket body: customers describe their illnesses (R1).
    body = next(e for e in service.elements_of(session, activity.id) if e.column_name == "body")
    if body.catalog_element_id is None:  # pragma: no cover - always linked
        return
    service.handle_reclassification(
        session,
        element_id=body.catalog_element_id,
        change=service.Reclassification(
            type_key="free_text_personal",
            pdpl_category="sensitive",
            flags=["health"],
            ndmo_level="secret",
        ),
        sensitivity_raised=True,
        event_id=f"seed:{body.catalog_element_id}",
    )


def _loyalty_story(session: Session, activity: Activity, actors: Actors, _: Spec) -> None:
    service.request_evidence(
        session,
        activity,
        [
            "legal_basis",
            "recipients",
            "data_subjects_count",
            "transfers_outside_ksa",
            "retention_period",
        ],
        "Please complete these facts so the assessment can be finalised.",
        actors.pm,
    )


def _personalisation_story(session: Session, activity: Activity, actors: Actors, _: Spec) -> None:
    service.submit(
        session, service.assessment_of(session, activity), actors.pm, "Safeguards evidenced"
    )


def _sms_story(session: Session, activity: Activity, actors: Actors, _: Spec) -> None:
    assessment = service.assessment_of(session, activity)
    service.submit(session, assessment, actors.pm, None)
    service.return_for_changes(
        session,
        assessment,
        actors.dpo,
        "Attach the signed processor agreement with the SMS gateway (IR Art. 17) before approval.",
    )


def _no_story(session: Session, activity: Activity, actors: Actors, _: Spec) -> None:
    return None


Story = Callable[[Session, Activity, Actors, Spec], None]
SEED: tuple[tuple[Spec, Story], ...] = (
    (PAYROLL, _payroll_story),
    (SUPPORT_TICKETS, _tickets_story),
    (LOYALTY, _loyalty_story),
    (PERSONALISATION, _personalisation_story),
    (SMS, _sms_story),
    (DELIVERY, _no_story),
    (CCTV, _no_story),
)


def seed_demo(session: Session) -> None:
    actors = Actors(pm=_user(session, "product_manager"), dpo=_user(session, "privacy_officer"))
    index = _catalog_index(session)
    linked = 0
    for spec, story in SEED:
        activity = _create(session, spec, index, actors.pm)
        if activity is not None:
            story(session, activity, actors, spec)
        else:
            linked += _relink(session, spec, index)
    if linked:
        log.info("risk_seed_relinked_catalog", elements=linked)
    session.flush()
