"""Data discovery & classification (the Discovery module).

Sources (read-only DB connections or CSV/XLSX uploads) are scanned as background jobs; a
pure, offline-testable pipeline (`classification.classify_columns`) classifies every column
through the core referee; specialists review, correct (remembered on rescans) and export
the catalog. Provides the `catalog.query` capability.
"""

from datetime import datetime
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.contracts import CATALOG_QUERY, DashboardSummary, Kpi, ModuleStatus
from app.core.events import EventEnvelope
from app.core.i18n import l10n
from app.core.module_spec import ModuleSpec, PermissionSpec, StatusContext
from app.core.notes.targets import catalog_note_targets
from app.core.security.principal import CurrentUser
from app.modules.discovery import ai as _ai  # noqa: F401 - registers the AI tasks
from app.modules.discovery.ai import domains as ai_domains
from app.modules.discovery.api import router
from app.modules.discovery.capability import catalog_query
from app.modules.discovery.models import CatalogColumn, Source, Upload
from app.modules.discovery.permissions import EXPORT, MANAGE_SOURCES, READ, REVIEW, SCAN
from app.modules.discovery.scan import JOB_KIND, make_job_handler
from app.modules.discovery.seed import seed_demo
from app.modules.discovery.service import visible_source_ids

SETUP_ROUTE = "/m/discovery/sources/new"

# Notes on catalog objects: anyone who reads the catalog reads them; reviewers (privacy officer,
# data steward) write and confirm AI drafts. Each target links to the view that shows its notes.
NOTE_TARGETS = catalog_note_targets(
    read=READ,
    write=REVIEW,
    hrefs={
        "source": "/m/discovery/sources/{id}",
        "table": "/m/discovery/catalog?table_id={id}",
        "column": "/m/discovery/catalog?column_id={id}",
        "domain": "/m/discovery/domains?domain={id}",
    },
)


def _status(context: StatusContext) -> ModuleStatus:
    if not context.session.scalar(select(func.count()).select_from(Source)):
        return ModuleStatus.needs_setup("discovery.status.not_configured", setup_route=SETUP_ROUTE)
    return ModuleStatus.ready()


def _dashboard(session: Session, user: CurrentUser) -> DashboardSummary:
    ids = visible_source_ids(session, user)
    total, personal, sensitive, pending = session.execute(
        select(
            func.count(),
            func.count().filter(CatalogColumn.pdpl_category != "non_personal"),
            func.count().filter(CatalogColumn.pdpl_category == "sensitive"),
            func.count().filter(CatalogColumn.review_status == "pending"),
        ).where(CatalogColumn.source_id.in_(ids), CatalogColumn.present.is_(True))
    ).one()
    share = round((total - pending) / total, 3) if total else 0.0
    return DashboardSummary(
        kpis=[
            Kpi(key="sources", label=l10n("Sources", "المصادر"), value=len(ids)),
            Kpi(key="columns", label=l10n("Columns", "الأعمدة"), value=total),
            Kpi(
                key="personal",
                label=l10n("Personal", "شخصية"),
                value=personal,
                tone="warning" if personal else None,
            ),
            Kpi(
                key="sensitive",
                label=l10n("Sensitive", "حساسة"),
                value=sensitive,
                tone="danger" if sensitive else None,
            ),
            Kpi(
                key="pending_review",
                label=l10n("Pending review", "بانتظار المراجعة"),
                value=pending,
                tone="warning" if pending else "good",
            ),
            Kpi(
                key="confirmed_share",
                label=l10n("Confirmed", "معتمدة"),
                value=round(share * 100),
                unit="%",
                tone="good" if share >= 0.8 else "neutral",
            ),
        ],
        pending_reviews=pending,
    )


def _purge(session: Session, event: EventEnvelope) -> None:
    """Retention: drop masked samples and uploaded files older than the samples period."""
    cutoff = datetime.fromisoformat(str(event.payload["samples_before"]))
    session.execute(
        update(CatalogColumn).where(CatalogColumn.updated_at < cutoff).values(masked_samples=[])
    )
    session.query(Upload).filter(Upload.created_at < cutoff).delete()


module = ModuleSpec(
    key="discovery",
    name=l10n("Data discovery & classification", "استكشاف البيانات وتصنيفها"),
    description=l10n(
        "Explores databases, classifies every field by type, meaning and sensitivity, "
        "and builds a reviewed data catalog.",
        "يستكشف قواعد البيانات ويصنّف كل حقل حسب نوعه ومعناه وحساسيته، "
        "ويبني فهرس بيانات معتمدًا بعد المراجعة.",
    ),
    order=1,
    status=_status,
    router=router,
    permissions=[
        PermissionSpec(READ, l10n("View the data catalog", "عرض فهرس البيانات")),
        PermissionSpec(MANAGE_SOURCES, l10n("Manage data sources", "إدارة مصادر البيانات")),
        PermissionSpec(SCAN, l10n("Run discovery scans", "تشغيل فحوص الاستكشاف")),
        PermissionSpec(
            REVIEW, l10n("Review and confirm classifications", "مراجعة التصنيفات واعتمادها")
        ),
        PermissionSpec(EXPORT, l10n("Export the data catalog", "تصدير فهرس البيانات")),
    ],
    default_role_grants={
        "privacy_officer": [READ, REVIEW],
        "data_steward": [READ, MANAGE_SOURCES, SCAN, REVIEW, EXPORT],
        "auditor": [READ],
    },
    provides={CATALOG_QUERY: catalog_query},
    event_handlers={"core.retention.purge": _purge},
    job_handlers={
        JOB_KIND: make_job_handler(),
        ai_domains.JOB_KIND: ai_domains.make_job_handler(),
    },
    migrations_dir=Path(__file__).parent / "migrations",
    seed_demo=seed_demo,
    dashboard=_dashboard,
    note_targets=NOTE_TARGETS,
)
