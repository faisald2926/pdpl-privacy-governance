"""Seed the assistant's TRAINING platform: three synthetic companies, never Rawabi Retail.

    cd backend
    DATABASE_URL=<a separate dev database> uv run python -m app.cli migrate
    DATABASE_URL=<...> uv run python -m app.cli bootstrap
    DATABASE_URL=<...> uv run python ../ml/eval_tasks/assistant/synth/seed_synth.py

Registers `nawras_telecom`, `manara_schools` and `qafila_logistics` (the generator's training
companies, `data/synthetic`) as read-only Discovery sources and scans them with the rules (no
model), then registers 15 processing activities in Risk, built from the hand-written risk
scenarios (`data/scenarios/risk`, five per company, chosen by sector) and linked to the
company's own catalog columns of the scenario's data types. Each activity gets a realistic state
(approved, submitted, returned with a comment, evidence requested, stale after a
reclassification, draft) and safeguards with owners and due dates, some planned, so the
assistant's tools return every kind of fact they can return. Idempotent per source and activity.
The Rawabi test company is never registered here: the test set's company stays unseen.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
BACKEND = REPO / "backend"
sys.path.insert(0, str(BACKEND))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.contracts.catalog import CATALOG_QUERY, CatalogQuery, DataElementRef  # noqa: E402
from app.core.db import Database  # noqa: E402
from app.core.i18n import l10n  # noqa: E402
from app.core.registry import ModuleRegistry  # noqa: E402
from app.core.security.secret_box import SecretBox  # noqa: E402
from app.modules.discovery.models import Scan, Source  # noqa: E402
from app.modules.discovery.scan import connection_config, run_scan  # noqa: E402
from app.modules.discovery.service import connection_status, test_config  # noqa: E402
from app.modules.risk import service  # noqa: E402
from app.modules.risk.models import Activity  # noqa: E402
from app.modules.risk.seed import Actors, _user  # noqa: E402

SCENARIOS = REPO / "data" / "scenarios" / "risk"


@dataclass(frozen=True)
class Company:
    database: str
    name: str
    owner: str
    description: str
    environment: str
    access_limits: str
    owners: tuple[str, ...]  # activity and safeguard owners (fictional)


COMPANIES = (
    Company(
        "nawras_telecom",
        "Nawras Telecom",
        "Khalid Al-Zahrani, Head of Data Governance / خالد الزهراني، رئيس حوكمة البيانات",
        "Nawras Telecom's billing and subscriber database: subscribers, SIM cards, call records, "
        "invoices, retail shops and staff. قاعدة بيانات الفوترة والمشتركين لشركة نورس للاتصالات.",
        "production",
        "Read-only role mizan_reader; call detail records are restricted to the privacy office. "
        "دور للقراءة فقط؛ سجلات المكالمات لمكتب الخصوصية فقط.",
        ("Reem Al-Qahtani", "Turki Al-Harbi", "Network Security", "Billing Operations"),
    ),
    Company(
        "manara_schools",
        "Manara Schools",
        "Amal Al-Shehri, School Data Officer / أمل الشهري، مسؤولة بيانات المدارس",
        "Manara Private Schools' student information system: students, guardians, grades, "
        "attendance, health notes, fees and teachers. نظام معلومات الطلاب لمدارس المنارة الأهلية.",
        "production",
        "Read-only role mizan_reader; student health notes are visible to the privacy office only. "
        "دور للقراءة فقط؛ الملاحظات الصحية للطلاب لمكتب الخصوصية فقط.",
        ("Huda Al-Mutairi", "Yousef Al-Anazi", "Student Affairs", "IT Services"),
    ),
    Company(
        "qafila_logistics",
        "Qafila Logistics",
        "Fahad Al-Dossary, Operations Data Lead / فهد الدوسري، قائد بيانات العمليات",
        "Qafila Logistics' operations database: shipments, consignees, drivers, vehicles, GPS "
        "pings, warehouses and legacy imports. قاعدة بيانات العمليات لشركة قافلة للخدمات اللوجستية.",
        "staging",
        "Read-only role mizan_reader; driver records are restricted to HR and the privacy office. "
        "دور للقراءة فقط؛ سجلات السائقين للموارد البشرية ومكتب الخصوصية.",
        ("Sultan Al-Shammari", "Noor Al-Ghamdi", "Fleet Management", "HR Operations"),
    ),
)

# scenario id -> (company, Arabic name, department, story)
PLAN: dict[str, tuple[str, str, str, str]] = {
    "RK-001": ("nawras_telecom", "النشرة البريدية للمشتركين", "Marketing", "approve"),
    "RK-017": ("nawras_telecom", "تحليلات الموقع الإلكتروني", "Digital", "submit"),
    "RK-014": ("nawras_telecom", "إثراء بيانات التسويق من وسيط بيانات", "Marketing", "return"),
    "RK-019": ("nawras_telecom", "مراقبة بريد الموظفين لمنع تسرب البيانات", "IT Security", "stale"),
    "RK-012": ("nawras_telecom", "المحفظة الإلكترونية", "Payments", "draft_planned"),
    "RK-008": ("manara_schools", "منصة التعلم للأطفال", "Academics", "approve"),
    "RK-015": ("manara_schools", "خط الإبلاغ عن المخالفات", "Compliance", "submit"),
    "RK-028": ("manara_schools", "التسجيل في الفعاليات", "Student Affairs", "return"),
    "RK-022": ("manara_schools", "سجل زوار الاستقبال", "Security", "draft_planned"),
    "RK-027": ("manara_schools", "تسجيل الديانة في ملفات الموارد البشرية", "HR", "stale"),
    "RK-010": ("qafila_logistics", "تتبع أسطول السائقين", "Fleet", "approve"),
    "RK-023": ("qafila_logistics", "مشاركة موقع التوصيل", "Operations", "draft_planned"),
    "RK-007": ("qafila_logistics", "الحضور بالبصمة", "HR", "submit"),
    "RK-018": ("qafila_logistics", "بطاقات دخول المستودعات", "Operations", "evidence"),
    "RK-024": ("qafila_logistics", "تقييمات أداء السائقين", "HR", "evidence"),
}
# English names where the scenario's title describes the test case rather than an activity.
NAMES_EN = {
    "RK-028": "Event registration",
    "RK-012": "Nawras e-wallet",
    "RK-018": "Warehouse access badges",
    "RK-024": "Driver performance reviews",
    "RK-019": "Employee email monitoring",
}

# Planned safeguards added on top of the scenario's, so a projection exists.
EXTRA_PLANNED = {
    "draft_planned": ["MIT-PSEUDONYMISATION", "MIT-RETENTION-AUTOMATION"],
    "return": ["MIT-PROCESSOR-CONTRACT"],
    "submit": [],
    "approve": [],
    "stale": ["MIT-ACCESS-CONTROL"],
    "evidence": [],
}

RETURN_COMMENT = {
    "RK-014": "Attach the broker's data-sharing agreement and the consent records before approval.",
    "RK-028": "Explain why the registration form asks for more than name and contact details.",
}


@dataclass
class Report:
    sources: list[str] = field(default_factory=list)
    activities: list[str] = field(default_factory=list)


def _env(key: str) -> str:
    value = os.environ.get(key)
    if value:
        return value
    env = REPO / ".env"
    for line in env.read_text(encoding="utf-8").splitlines():
        name, sep, raw = line.partition("=")
        if sep and name.strip() == key:
            return raw.strip()
    return ""


def register_sources(session: Session, report: Report) -> None:
    settings = get_settings()
    for company in COMPANIES:
        source = session.scalars(select(Source).where(Source.name == company.name)).first()
        if source is None:
            source = Source(
                name=company.name,
                kind="postgresql",
                owner=company.owner,
                business_description=company.description,
                environment=company.environment,
                access_limits=company.access_limits,
                visible_to_roles=[],
                connection={
                    "host": _env("TARGET_DB_HOST") or "localhost",
                    "port": int(_env("TARGET_DB_PORT_INTERNAL") or "5434"),
                    "database": company.database,
                    "username": "mizan_reader",
                    "sslmode": "prefer",
                    "schemas": [],
                },
                sample_size=500,
            )
            password = _env("TARGET_DB_READER_PASSWORD")
            if password:
                source.secret_encrypted = SecretBox.from_settings(settings).encrypt(password)
            session.add(source)
            session.flush()
        if source.connection_check is None:
            check = test_config(connection_config(source, settings))
            source.connection_check = check
            source.connection_status = connection_status(check)
        done = session.scalars(
            select(Scan).where(Scan.source_id == source.id, Scan.status == "succeeded")
        ).first()
        if done is None:
            scan = Scan(source_id=source.id, status="queued", stats={}, triggered_by_name="seed")
            session.add(scan)
            session.commit()
            run_scan(session, scan.id, lambda _: None, settings, use_ai=False)
            session.commit()
        report.sources.append(company.name)


def review_some(session: Session) -> None:
    """Per company: a reviewer confirms two columns and a specialist corrects one (kept in the
    correction memory), so the review history is not empty."""
    from app.core.security.principal import CurrentUser
    from app.modules.discovery import schemas as ds
    from app.modules.discovery import service as dsvc
    from app.modules.discovery.models import CatalogColumn, CatalogTable

    steward = CurrentUser(
        id=_user(session, "data_steward").id,  # type: ignore[union-attr]
        username="data_steward",
        display_name="Data steward",
        roles=frozenset({"data_steward"}),
        permissions=frozenset(),
        locale="en",
    )
    for company in COMPANIES:
        source = session.scalars(select(Source).where(Source.name == company.name)).one()
        rows = session.execute(
            select(CatalogColumn, CatalogTable)
            .join(CatalogTable, CatalogTable.id == CatalogColumn.table_id)
            .where(CatalogColumn.source_id == source.id, CatalogColumn.present.is_(True))
            .order_by(CatalogTable.table_name, CatalogColumn.ordinal)
        ).all()
        if any(c.review_status != "pending" for c, _ in rows):
            continue
        personal = [c for c, _ in rows if c.pdpl_category == "personal"]
        internal = [
            c for c, _ in rows if c.pdpl_category == "non_personal" and c.type_key != "unknown"
        ]
        for col in personal[1:3]:
            dsvc.confirm(session, steward, col, "Checked against the data dictionary.")
        target = next((c for c in internal if c.type_key == "internal_reference"), None)
        if target is None and internal:
            target = internal[0]
        if target is not None:
            dsvc.correct(
                session,
                steward,
                target,
                ds.CorrectIn(
                    type_key="free_text_personal",
                    pdpl_category="personal",
                    reason="Agents type customer names and phone numbers into this field. "
                    "يكتب الموظفون أسماء العملاء وأرقامهم في هذا الحقل.",
                    remember=True,
                ),
            )
        session.commit()


def _elements(session: Session) -> dict[str, list[DataElementRef]]:
    registry = ModuleRegistry.discover(get_settings())
    catalog = registry.capability(CATALOG_QUERY, session)
    assert isinstance(catalog, CatalogQuery)  # noqa: S101 - a seed script
    by_system: dict[str, list[DataElementRef]] = {}
    for ref in catalog.elements(personal_only=False):
        by_system.setdefault(ref.system, []).append(ref)
    return by_system


def _pick(elements: list[DataElementRef], types: list[str]) -> list[DataElementRef]:
    """Up to two columns of each scenario data type, then the table's name column if any."""
    chosen: list[DataElementRef] = []
    for type_key in types:
        matches = [e for e in elements if e.type_key == type_key]
        matches.sort(key=lambda e: (e.table, e.column))
        chosen.extend(matches[:2])
    seen: set[str] = set()
    out = []
    for e in chosen:
        if e.id not in seen:
            seen.add(e.id)
            out.append(e)
    return out[:8]


def register_activities(session: Session, report: Report) -> None:
    actors = Actors(pm=_user(session, "product_manager"), dpo=_user(session, "privacy_officer"))
    by_system = _elements(session)
    companies = {c.database: c for c in COMPANIES}
    for rk, (database, name_ar, department, story) in PLAN.items():
        company = companies[database]
        path = next(SCENARIOS.glob(f"{rk}-*.json"))
        scenario = json.loads(path.read_text("utf-8"))
        facts = dict(scenario["facts"])
        key = f"{database.split('_')[0]}-{path.stem.split('-', 2)[2]}"
        if session.scalar(select(Activity.id).where(Activity.key == key)) is not None:
            report.activities.append(key)
            continue
        types = [c["type"] for c in facts.get("data_categories", [])]
        elements = _pick(by_system.get(company.name, []), types)
        for drop in ("activity_id", "activity_name", "purpose", "data_categories"):
            facts.pop(drop, None)
        index = list(PLAN).index(rk)
        owner = company.owners[index % 2]
        activity, _ = service.create_activity(
            session,
            key=key,
            name=l10n(NAMES_EN.get(rk, scenario["title"]), name_ar),
            purpose=l10n(scenario["description_en"], scenario["description_ar"]),
            description=l10n(scenario["description_en"], scenario["description_ar"]),
            owner=owner,
            department=department,
            systems=[company.name],
            internal_recipients=[department],
            security_measures=[],
            facts=facts,
            catalog_elements=elements,
            actor=actors.pm,
        )
        assessment = service.assessment_of(session, activity)
        for i, mitigation in enumerate(scenario.get("mitigations", [])):
            evidenced = bool(mitigation.get("evidenced"))
            service.add_mitigation(
                session,
                assessment,
                actor=actors.pm,
                rule_id=mitigation["id"],
                title=None,
                owner=company.owners[2 + i % 2],
                due_date=date.today() + timedelta(days=-20 + 17 * i),
                status="implemented" if evidenced else "in_progress",
                evidence_ref=f"{rk}-EV-{i + 1}" if evidenced else None,
                notes=None,
            )
        for j, rule_id in enumerate(EXTRA_PLANNED[story]):
            if any(m.get("id") == rule_id for m in scenario.get("mitigations", [])):
                continue
            service.add_mitigation(
                session,
                service.assessment_of(session, activity),
                actor=actors.pm,
                rule_id=rule_id,
                title=None,
                owner=company.owners[3 - j % 2],
                due_date=date.today() + timedelta(days=30 + 15 * j),
                status="planned",
                evidence_ref=None,
                notes=None,
            )
        _story(session, activity, actors, story, rk, scenario)
        session.commit()
        report.activities.append(key)


def _story(
    session: Session, activity: Activity, actors: Actors, story: str, rk: str, scenario: Any
) -> None:
    assessment = service.assessment_of(session, activity)
    if story in ("approve", "stale"):
        service.submit(session, assessment, actors.pm, "Ready for review")
        service.approve(
            session, assessment, actors.dpo, version=assessment.version, comment="Approved."
        )
        if story == "stale":
            element = next(
                (e for e in service.elements_of(session, activity.id) if e.catalog_element_id),
                None,
            )
            if element is not None and element.catalog_element_id:
                service.handle_reclassification(
                    session,
                    element_id=element.catalog_element_id,
                    change=service.Reclassification(
                        type_key=element.type_key,
                        pdpl_category="sensitive",
                        flags=["health"],
                        ndmo_level="secret",
                    ),
                    sensitivity_raised=True,
                    event_id=f"synth:{element.catalog_element_id}",
                )
    elif story == "submit":
        service.submit(session, assessment, actors.pm, "Ready for review")
    elif story == "return":
        service.submit(session, assessment, actors.pm, None)
        service.return_for_changes(session, assessment, actors.dpo, RETURN_COMMENT[rk])
    elif story == "evidence":
        missing = scenario.get("expected_missing_fields") or []
        if missing:
            service.request_evidence(
                session,
                activity,
                missing[:5],
                "Please complete these facts so the assessment can be finalised.",
                actors.pm,
            )


AI_SUGGESTED = {"RK-017": "retention_period", "RK-022": "retention_period", "RK-023": "recipients"}


def mark_ai_suggestions(session: Session) -> None:
    """One fact per company answered by the AI and not yet confirmed by a specialist."""
    for rk, path in AI_SUGGESTED.items():
        database = PLAN[rk][0]
        stem = next(SCENARIOS.glob(f"{rk}-*.json")).stem.split("-", 2)[2]
        activity = session.scalar(
            select(Activity).where(Activity.key == f"{database.split('_')[0]}-{stem}")
        )
        if activity is None:
            continue
        basis = dict(activity.fact_basis or {})
        meta = basis.get(path)
        if isinstance(meta, dict) and meta.get("basis") == "ai_suggested":
            continue
        basis[path] = {
            **(meta if isinstance(meta, dict) else {}),
            "basis": "ai_suggested",
            "model": "qwen3:8b",
        }
        activity.fact_basis = basis
    session.commit()


def main() -> None:
    settings = get_settings()
    if "rawabi" in settings.database_url.lower():
        raise SystemExit("refusing: this seeds the training platform only")
    db = Database(settings.database_url)
    report = Report()
    with db.session() as session:
        if session.scalars(select(Source).where(Source.name == "Rawabi Retail")).first():
            raise SystemExit("refusing: Rawabi Retail (the test company) is registered here")
        register_sources(session, report)
        review_some(session)
        register_activities(session, report)
        mark_ai_suggestions(session)
        session.commit()
    print(json.dumps({"sources": report.sources, "activities": report.activities}, indent=1))


if __name__ == "__main__":
    main()
