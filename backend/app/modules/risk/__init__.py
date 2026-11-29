"""Privacy risk assessment / DPIA (the Risk module).

A processing-activity register whose entries are scored by the deterministic rules in
`data/risk-rules.yaml` (likelihood x severity, DPIA triggers, safeguards), with completeness
checks, before/after comparisons, versioning and the privacy officer's approval. See
docs/modules/risk.md.
"""

from pathlib import Path

import structlog

from app.core.contracts import CATALOG_QUERY, RISK_QUERY, ModuleStatus
from app.core.i18n import l10n
from app.core.module_spec import ModuleSpec, PermissionSpec, StatusContext
from app.core.notes.targets import risk_note_targets
from app.modules.risk import ai as _ai  # noqa: F401 - registers the risk.* AI tasks
from app.modules.risk.api import router
from app.modules.risk.handlers import on_classification_changed
from app.modules.risk.permissions import APPROVE, EDIT, NOTES, READ
from app.modules.risk.query import RiskQueryService, dashboard
from app.modules.risk.rules import RulesError, active_rules
from app.modules.risk.seed import seed_demo
from app.modules.risk.service import CATALOG_EVENT

log = structlog.get_logger(__name__)

# Fail fast: validate the rules once at startup. Invalid rules keep the module visible but
# unusable (status needs_setup, API 503 `risk_rules_invalid`) instead of producing wrong scores;
# the module still imports so its migrations stay registered.
try:
    active_rules()
    RULES_PROBLEMS: list[str] = []
except RulesError as _exc:
    RULES_PROBLEMS = _exc.problems
    log.error("risk_rules_invalid", problems=_exc.problems[:20])


# Notes on the register: readers of the register read them; the activity owner and the privacy
# officer write them. Each target links to the page that shows its notes.
NOTE_TARGETS = risk_note_targets(
    read=READ,
    write=NOTES,
    hrefs={
        "activity": "/m/risk/activities/{id}?tab=notes",
        "assessment": "/m/risk/assessments/{id}?tab=notes",
    },
)


def _status(ctx: StatusContext) -> ModuleStatus:
    if RULES_PROBLEMS:
        return ModuleStatus.needs_setup("risk.status.rules_invalid", problems=len(RULES_PROBLEMS))
    if not ctx.capability_available(CATALOG_QUERY):
        return ModuleStatus.degraded("risk.status.catalog_missing")
    return ModuleStatus.ready()


module = ModuleSpec(
    key="risk",
    name=l10n("Privacy risk assessment", "تقييم مخاطر الخصوصية"),
    description=l10n(
        "Collects how personal data is used, scores risk before and after controls, "
        "and routes impact assessments to the specialist for approval.",
        "يجمع معلومات استخدام البيانات الشخصية، ويقيّم المخاطر قبل الضوابط وبعدها، "
        "ويحيل تقييمات الأثر إلى المختص لاعتمادها.",
    ),
    order=2,
    status=_status,
    router=router,
    permissions=[
        PermissionSpec(READ, l10n("View risk assessments", "عرض تقييمات المخاطر")),
        PermissionSpec(EDIT, l10n("Prepare risk assessments", "إعداد تقييمات المخاطر")),
        PermissionSpec(APPROVE, l10n("Approve risk assessments", "اعتماد تقييمات المخاطر")),
        PermissionSpec(
            NOTES,
            l10n(
                "Write notes on activities and assessments",
                "كتابة ملاحظات على الأنشطة والتقييمات",
            ),
        ),
    ],
    default_role_grants={
        "privacy_officer": [READ, APPROVE, NOTES],
        "product_manager": [READ, EDIT, NOTES],
        "auditor": [READ],
    },
    provides={RISK_QUERY: RiskQueryService},
    consumes=[CATALOG_QUERY],
    event_handlers={CATALOG_EVENT: on_classification_changed},
    migrations_dir=Path(__file__).resolve().parent / "migrations",
    seed_demo=seed_demo,
    dashboard=dashboard,
    note_targets=NOTE_TARGETS,
)
