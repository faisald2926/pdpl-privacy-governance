"""AI assistant: grounded, cited answers about the catalog and the risk register.

Ask in Arabic or English; a local model (`assistant.chat`; default the fine-tuned
`mizan-assistant-ft:4b-q4km`, falling back to qwen3:8b when it is not installed; thinking off)
looks the facts up with tools over the `catalog.query` and `risk.query` explore extensions,
with the asking user's permissions, and every answer carries citations with deep links. When AI
is off, unavailable or too slow, a deterministic bilingual router answers the common questions
and says so (status `degraded`, never broken). See docs/modules/assistant.md.
"""

from pathlib import Path

from app.core.contracts import CATALOG_QUERY, RISK_QUERY, ModuleStatus
from app.core.i18n import l10n
from app.core.module_spec import ModuleSpec, PermissionSpec, StatusContext
from app.core.retention import RETENTION_EVENT
from app.modules.assistant import runtime
from app.modules.assistant.api import router
from app.modules.assistant.permissions import MANAGE, USE
from app.modules.assistant.service import dashboard, on_retention_purge


def _status(ctx: StatusContext) -> ModuleStatus:
    catalog = ctx.capability_available(CATALOG_QUERY)
    risk = ctx.capability_available(RISK_QUERY)
    if not catalog and not risk:
        return ModuleStatus.degraded("assistant.status.no_sources")
    problem = runtime.ai_problem(ctx.session, ctx.settings)
    if problem is not None:
        return ModuleStatus.degraded(f"assistant.status.{problem}")
    if not catalog or not risk:
        return ModuleStatus.degraded("assistant.status.partial")
    return ModuleStatus.ready()


module = ModuleSpec(
    key="assistant",
    name=l10n("Assistant", "المساعد"),
    description=l10n(
        "Ask about your data catalog and risk register in Arabic or English; every answer is "
        "looked up, cited and links to the records.",
        "اسأل عن فهرس بياناتك وسجل المخاطر بالعربية أو الإنجليزية، وكل إجابة مبنية على بحث "
        "فعلي ومدعومة بمراجع تنقلك إلى السجلات.",
    ),
    order=3,
    status=_status,
    router=router,
    permissions=[
        PermissionSpec(USE, l10n("Use the assistant", "استخدام المساعد")),
        PermissionSpec(MANAGE, l10n("Manage the assistant", "إدارة المساعد")),
    ],
    default_role_grants={
        "privacy_officer": [USE],
        "data_steward": [USE],
        "product_manager": [USE],
        "auditor": [USE],
    },
    consumes=[CATALOG_QUERY, RISK_QUERY],
    event_handlers={RETENTION_EVENT: on_retention_purge},
    migrations_dir=Path(__file__).resolve().parent / "migrations",
    dashboard=dashboard,
)
