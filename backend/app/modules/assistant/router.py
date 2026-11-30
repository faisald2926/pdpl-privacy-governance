"""Deterministic fallback: a bilingual intent router with template answers.

Used when the AI is off, unreachable, times out or answers outside the contract. It recognises
the most common questions from phrase patterns plus entity matching (tables, columns, activities
and taxonomy types), calls the same tools as the model, and renders a template answer with the
same citations. The UI labels these answers "answered without AI".
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.core.contracts.catalog import TableRef
from app.core.contracts.risk import ActivityRef
from app.modules.assistant import knowledge
from app.modules.assistant.citations import Citation, dedupe
from app.modules.assistant.guards import asks_legal
from app.modules.assistant.router_views import (
    render_actions,
    render_activity,
    render_assumptions,
    render_closest,
    render_column,
    render_connection,
    render_dpia,
    render_evidence,
    render_history,
    render_insights,
    render_not_found,
    render_owner,
    render_projection,
    render_re_review,
    render_register,
    render_tiers,
)
from app.modules.assistant.taxonomy import concept_flags, concept_types, type_name
from app.modules.assistant.text import Lang, contains_any, fold_ar
from app.modules.assistant.tools import ToolContext, ToolResult, run_tool
from app.modules.assistant.tools.catalog import flag_label
from app.modules.assistant.tools.entities import catalog_index, closest, risk_index
from app.modules.assistant.tools.match import match_types, norm_tokens
from app.modules.assistant.tools.resolve import (
    activities_in_text,
    column_label,
    table_label,
    tables_in_text,
)
from app.modules.assistant.tools.risk import activity_name

StepFn = Callable[[str, str], None]  # (tool name, status)
_QUALIFIED = re.compile(r"[\w؀-ۿ]+\.[\w؀-ۿ]+\.[\w؀-ۿ]+")

LEVELS = {
    "en": {"low": "low", "medium": "medium", "high": "high", "very_high": "very high"},
    # Feminine: the levels always qualify "المخاطر".
    "ar": {"low": "منخفضة", "medium": "متوسطة", "high": "مرتفعة", "very_high": "مرتفعة جدًا"},
}
CATEGORIES = {
    "en": {"non_personal": "non-personal", "personal": "personal", "sensitive": "sensitive"},
    "ar": {"non_personal": "غير شخصية", "personal": "شخصية", "sensitive": "حساسة"},
}
WORKFLOW = {
    "en": {
        "draft": "draft",
        "submitted": "submitted for approval",
        "approved": "approved",
        "returned": "returned by the privacy officer",
    },
    "ar": {
        "draft": "مسودة",
        "submitted": "مُرسل للاعتماد",
        "approved": "معتمد",
        "returned": "أعاده مسؤول الخصوصية",
    },
}

NDMO = {
    "en": {
        "public": "public",
        "confidential": "confidential",
        "secret": "secret",
        "top_secret": "top secret",
    },
    "ar": {"public": "عام", "confidential": "مقيد", "secret": "سري", "top_secret": "سري للغاية"},
}
MITIGATION = {
    "en": {"planned": "planned", "in_progress": "in progress", "implemented": "implemented"},
    "ar": {"planned": "مخطط له", "in_progress": "قيد التنفيذ", "implemented": "منفذ"},
}
CONNECTION = {
    "en": {"ok": "OK", "warning": "OK with warnings", "failed": "failed", "untested": "untested"},
    "ar": {"ok": "سليم", "warning": "سليم مع تنبيهات", "failed": "فاشل", "untested": "لم يُختبر"},
}

# ---------------------------------------------------------------- intent phrases
LEGAL = (
    "compliant",
    "compliance",
    "comply",
    "lawful",
    "legal?",
    "is it legal",
    "allowed under",
    "permitted under",
    "violate",
    "ممتثل",
    "امتثال",
    "متوافق مع",
    "نظامي؟",
    "هل هو نظامي",
    "هل هي نظامية",
    "قانوني",
    "يجوز",
    "مخالف",
)
JOIN = (
    "connected",
    "connect",
    "related",
    "relate",
    "join",
    "link between",
    "linked to",
    "path between",
    "relationship",
    "مرتبط",
    "يرتبط",
    "ترتبط",
    "علاقة",
    "العلاقة",
    "الربط بين",
    "صلة",
    "يتصل",
)
LINKABILITY = (
    "linkab",
    "re-identif",
    "reidentif",
    "reachable",
    "be reached",
    "reach from",
    "can be linked",
    "be linked",
    "be matched",
    "re-identify",
    "يمكن ربطه",
    "be joined",
    "what can we link",
    "exposure",
    "يمكن ربطها",
    "يمكن ربط",
    "إعادة التعرف",
    "الوصول إليها",
    "يمكن الوصول",
    "قابلية الربط",
)
ATTENTION = (
    "incomplete",
    "blocked",
    "cannot be finalis",
    "cannot be finaliz",
    "from being finalis",
    "from being finaliz",
    "متعثر",
    "missing facts",
    "need attention",
    "needs attention",
    "not complete",
    "غير مكتمل",
    "غير المكتمل",
    "ناقصة",
    "تحتاج متابعة",
    "stale",
    "re-review",
    "need review again",
    "متقادم",
    "إعادة مراجعة",
    "إعادة المراجعة",
)
RE_REVIEW = ("re-review", "stale", "review again", "إعادة مراجعة", "إعادة المراجعة", "متقادم")
TRANSFERS = (
    "outside the kingdom",
    "outside saudi",
    "outside ksa",
    "abroad",
    "cross-border",
    "cross border",
    "other countries",
    "another country",
    "خارج المملكة",
    "خارج السعودية",
    "عبر الحدود",
    "دول أخرى",
    "دولة أخرى",
    "إلى الخارج",
)
MISSING = (
    "missing",
    "before i can approve",
    "before approv",
    "before i approve",
    "blocking",
    "what is needed",
    "what's needed",
    "complete the assessment",
    "ناقص",
    "الناقص",
    "ينقص",
    "قبل الاعتماد",
    "قبل أن أعتمد",
    "قبل ان اعتمد",
    "يمنع اعتماد",
    "لاعتماد",
    "مطلوب",
)
BEFORE_AFTER = (
    "before and after",
    "before/after",
    "what changed",
    "comparison",
    "compare",
    "قبل وبعد",
    "مقارنة",
    "ماذا تغير",
    "ما الذي تغير",
    "how did the risk",
    "risk change",
    "changed",
    "change as",
    "تغيرت",
    "تغيّرت",
    "كيف تغير",
    "كيف تغيّر",
)
HIGH_RISK = ("high risk", "high-risk", "riskiest", "مخاطر مرتفعة", "عالية المخاطر", "الأعلى خطورة")
WHERE = (
    "where",
    "which table",
    "which tables",
    "which system",
    "which columns",
    "do we keep",
    "do we store",
    "do we have",
    "find",
    "أين",
    "اين",
    "أي الجداول",
    "اي الجداول",
    "نحتفظ",
    "نخزن",
    "نحفظ",
    "توجد",
    "يوجد",
)
REVIEW = (
    "review",
    "pending",
    "uncertain",
    "low certainty",
    "need a specialist",
    "مراجعة",
    "بانتظار",
    "غير مؤكد",
    "تحتاج مراجعة",
)
VALUE = ("value", "quality", "low value", "قيمة", "جودة")
DOMAINS = ("domain", "domains", "نطاق", "النطاقات", "نطاقات")
SOURCES = (
    "sources",
    "source",
    "databases",
    "systems do we",
    "connected systems",
    "information assets",
    "data source",
    "مصدر",
    "مصادر",
    "المصادر",
    "قواعد البيانات",
    "الأنظمة",
    "الأصول المعلوماتية",
)
PLATFORM = (
    "athar",
    "منصة أثر",
    # The earlier name: questions that still say "Mizan" mean this platform.
    "mizan",
    "ميزان",
    "the platform",
    "المنصة",
    "this tool",
    "this assistant",
    "المساعد",
    "how does",
    "how do you",
    "كيف يعمل",
    "كيف تعمل",
)
# Phase 7 intents: the action board, map insights, the connection view, one column, the parts
# of an assessment and owners.
OVERDUE = ("overdue", "late", "past due", "past their due", "متأخر", "المتأخرة", "تأخر", "فات موعد")
ACTIONS = (
    "action board",
    "actions",
    "safeguard",
    "mitigation",
    "due date",
    "deadline",
    "due ",
    "to-do",
    "لوحة الإجراءات",
    "الإجراءات",
    "إجراء",
    "ضابط",
    "ضوابط",
    "الضوابط",
    "موعد",
    "استحقاق",
)
UNCOVERED = (
    "without a safeguard",
    "without safeguard",
    "no safeguard",
    "without an action",
    "without action",
    "no action",
    "uncovered",
    "not covered",
    "بلا ضابط",
    "دون ضابط",
    "بدون ضابط",
    "بلا إجراء",
    "دون إجراء",
    "بدون إجراء",
    "ليس لها إجراء",
    "لا ضابط",
)
INSIGHTS = (
    "most connected",
    "hub",
    "isolated",
    "not connected to any",
    "no relationship",
    "primary key",
    "most linkable",
    "الأكثر ارتباط",
    "معزول",
    "المعزولة",
    "مفتاح أساسي",
    "المفتاح الأساسي",
    "الأكثر قابلية للربط",
    "بلا علاقات",
)
CONNECTION_FACTS = (
    "read-only",
    "read only",
    "readonly",
    "sample",
    "rows does",
    "which role",
    "database role",
    "connection",
    "write privilege",
    "how does athar read",
    "how athar reads",
    "how does mizan read",
    "how mizan reads",
    "which model",
    "last scan",
    "latest scan",
    "classifier",
    "للقراءة فقط",
    "قراءة فقط",
    "عينة",
    "العينات",
    "الدور",
    "الاتصال",
    "كيف يقرأ",
    "أي نموذج",
    "آخر فحص",
    "اخر فحص",
    "النموذج المحلي",
    "المصنف",
)
# Phase 8 intents: review history and corrections, register-wide evidence requests and AI
# suggestions, the projected residual level, a column name shared by several tables.
HISTORY = (
    "review history",
    "change history",
    "classification history",
    "history of",
    "corrected",
    "correction",
    "specialist correct",
    "reviewer correct",
    "who confirmed",
    "confirmed by",
    "reclassified",
    "reclassification",
    "سجل المراجعة",
    "سجل التغييرات",
    "تاريخ التصنيف",
    "صحح",
    "صحّح",
    "تصحيح",
    "أعيد تصنيف",
    "اعيد تصنيف",
    "أعاد تصنيف",
    "من أكد",
)
UNCONFIRMED = (
    "ai suggest",
    "suggested by ai",
    "suggested by the ai",
    "ai-suggested",
    "not confirmed",
    "unconfirmed",
    "not yet confirmed",
    "اقترحها الذكاء",
    "اقتراحات الذكاء",
    "اقترح الذكاء",
    "لم يؤكد",
    "لم تؤكد",
    "غير مؤكدة",
)
OPEN_EVIDENCE = (
    "evidence request",
    "evidence requests",
    "requested evidence",
    "open requests",
    "طلبات الأدلة",
    "طلب دليل",
    "طلبات دليل",
    "طلبات أدلة",
)
PROJECTED = (
    "would lower",
    "would reduce",
    "would bring",
    "would drop",
    "would it drop",
    "projected",
    "once the planned",
    "if the planned",
    "what if",
    "if we",
    "if they",
    "lower the risk",
    "reduce the risk",
    "يخفض",
    "يخفّض",
    "تخفيض",
    "تنخفض",
    "المتوقعة",
    "المتوقع",
    "لو ",
    "إذا تم",
    "اذا تم",
)
COLUMN_WORDS = ("column", "field", "عمود", "العمود", "حقل", "الحقل")
COLUMN_DETAIL = (
    "classified",
    "classification",
    "certainty",
    "why is",
    "meaning",
    "band",
    "صُنّف",
    "صنف",
    "تصنيف",
    "اليقين",
    "لماذا",
    "معنى",
)
DPIA = ("dpia", "impact assessment", "تقييم الأثر", "تقييم أثر")
EVIDENCE = (
    "evidence request",
    "requested evidence",
    "evidence was requested",
    "طلب دليل",
    "طلبات الأدلة",
    "طلبات دليل",
    "طلب الأدلة",
)
ASSUMPTIONS = ("assumption", "assumed", "assume", "افتراض", "الافتراضات", "مفترض")
OWNER = (
    "who owns",
    "owner",
    "owned by",
    "responsible",
    "in charge",
    "مالك",
    "من يملك",
    "المسؤول عن",
    "مسؤول عن",
    "يملك",
)
FACT_WORDS = (
    "recipient",
    "receive",
    "who gets",
    "shared with",
    "share the data",
    "legal ground",
    "يستلم",
    "تستلم",
    "يتلقى",
    "تتلقى",
    "تُشارك",
    "تشارك",
    "retention",
    "legal basis",
    "purpose",
    "systems",
    "transfer",
    "data subjects",
    "المستلم",
    "الاحتفاظ",
    "الأساس النظامي",
    "الغرض",
    "الأنظمة",
    "أصحاب البيانات",
)
USED_BY = (
    "which activities use",
    "used by",
    "uses this table",
    "activities use",
    "تستخدم",
    "يستخدم",
)
RISK_WORDS = (
    "risk",
    "assessment",
    "approve",
    "approval",
    "residual",
    "inherent",
    "activity",
    "مخاطر",
    "خطر",
    "تقييم",
    "اعتماد",
    "نشاط",
    "المتبقية",
    "الكامنة",
)
CATALOG_WORDS = (
    "table",
    "column",
    "classified",
    "joined",
    "personal data",
    "sensitive",
    "جدول",
    "عمود",
    "أعمدة",
    "حساس",
    "شخصية",
)


@dataclass(frozen=True)
class Lookup:
    """One tool call the router made, with its result (reused by the AI engine as a plan)."""

    tool: str
    args: dict[str, Any]
    result: ToolResult


@dataclass
class Routed:
    intent: str
    content: str
    citations: list[Citation] = field(default_factory=list)
    lookups: list[Lookup] = field(default_factory=list)


@dataclass
class _Run:
    ctx: ToolContext
    on_step: StepFn
    citations: list[Citation] = field(default_factory=list)
    lookups: list[Lookup] = field(default_factory=list)

    def tool(self, name: str, **args: Any) -> ToolResult:
        self.on_step(name, "running")
        result = run_tool(self.ctx, name, args)
        self.on_step(name, "done" if result.ok else "error")
        if result.ok:
            self.citations.extend(result.citations)
        self.lookups.append(Lookup(name, dict(args), result))
        return result


def _t(lang: Lang, en: str, ar: str) -> str:
    return ar if lang == "ar" else en


def _level(value: str | None, lang: Lang) -> str:
    if not value:
        return _t(lang, "not assessed", "غير مقيّم")
    return LEVELS[lang].get(value, value)


def _unavailable_text(ctx: ToolContext, module: str) -> str:
    reason = ctx.unavailable("discovery" if module == "discovery" else "risk")
    lang = ctx.lang
    name = (
        _t(lang, "Discovery", "الاكتشاف")
        if module == "discovery"
        else _t(lang, "Risk assessment", "تقييم المخاطر")
    )
    why = {
        "module_off": _t(lang, "it is not installed or is turned off", "غير مثبتة أو متوقفة"),
        "no_permission": _t(
            lang, "you do not have permission to read it", "ليست لديك صلاحية الاطلاع عليها"
        ),
        "explore_missing": _t(
            lang,
            "the installed version does not offer the explore interface yet",
            "النسخة المثبتة لا توفر واجهة الاستكشاف بعد",
        ),
    }.get(reason or "module_off", "")
    return _t(
        lang,
        f"I can't answer this: the {name} module is unavailable because {why}.",
        f"لا أستطيع الإجابة عن هذا السؤال: وحدة {name} غير متاحة لأن الوحدة {why}.",
    )


def _error_text(result: ToolResult, lang: Lang) -> str:
    code = result.data.get("error")
    if code == "ambiguous":
        options = ", ".join(str(c) for c in result.data.get("candidates", []))
        return _t(lang, f"Which one do you mean: {options}?", f"أيها تقصد: {options}؟")
    if code == "not_found":
        ref = result.data.get("ref", "")
        return _t(
            lang,
            f"I could not find “{ref}” in what you can see.",
            f"لم أجد «{ref}» ضمن ما يحق لك الاطلاع عليه.",
        )
    if code == "no_assessment":
        return _t(
            lang,
            "This activity has no assessment yet.",
            "لا يوجد تقييم لهذا النشاط بعد.",
        )
    return _t(lang, "I could not look this up right now.", "تعذر علي البحث عن ذلك الآن.")


# ---------------------------------------------------------------- renderers
def _count(lang: Lang, n: int, one: str, many: str, ar_noun: str) -> str:
    """'3 tables' in English; 'الجداول (3)'-style neutral counting in Arabic."""
    if lang == "ar":
        return f"{ar_noun} ({n})"
    return f"{n} {one if n == 1 else many}"


def _sep(lang: Lang) -> str:
    return "، " if lang == "ar" else ", "


def _ndmo(level: str, lang: Lang) -> str:
    return NDMO[lang].get(level, level)


def _status(value: object, lang: Lang) -> str:
    return {
        "confirmed": _t(lang, "confirmed by a reviewer", "أكّده مراجع"),
        "needs_review": _t(lang, "awaiting review", "بانتظار المراجعة"),
        "pending": _t(lang, "not yet confirmed", "لم يُؤكد بعد"),
    }.get(str(value), str(value))


def _render_columns(data: dict[str, Any], lang: Lang, concept: str) -> str:
    count = int(data.get("count", 0))
    closest = data.get("closest_columns_not_a_match")
    if data.get("read_as") and count:
        # The words were read as a kind of data by similarity: say so before listing it.
        listed = _render_columns({**data, "read_as": None}, lang, str(data["read_as"]))
        asked = (
            concept if concept != data["read_as"] else _t(lang, "what you asked for", "ما سألت عنه")
        )
        return (
            _t(
                lang,
                f"I found no column that holds exactly {asked}; the closest kind of data in "
                f"the catalog is {data['read_as']}.",
                f"لم أجد عمودًا يحتوي على {asked} تحديدًا؛ وأقرب نوع بيانات في الفهرس هو "
                f"{data['read_as']}.",
            )
            + "\n"
            + listed
        )
    if closest:
        names = ", ".join(f"`{row['column']}`" for row in closest[:6])
        return _t(
            lang,
            f"I found no column that holds {concept or 'this'} exactly in the sources you can "
            f"see. The closest names are: {names}.",
            f"لم أجد عمودًا يحتوي على {concept or 'ذلك'} تحديدًا ضمن المصادر التي يحق لك رؤيتها. "
            f"أقرب الأسماء: {names}.",
        )
    if not count:
        return _t(
            lang,
            f"The catalog has no columns classified as {concept} in the sources you can see.",
            f"لا توجد في الفهرس أعمدة مصنفة على أنها {concept} ضمن المصادر التي يحق لك رؤيتها.",
        )
    tables = len(data.get("tables", []))
    lines = [
        _t(
            lang,
            f"The catalog classifies **{_count(lang, count, 'column', 'columns', '')}** as "
            f"{concept}, in **{_count(lang, tables, 'table', 'tables', '')}**:",
            f"صنّف الفهرس أعمدةً على أنها {concept}، عددها **{count}** موزعة على "
            f"**{tables}** من الجداول:",
        )
    ]
    sep = _sep(lang)
    for row in data.get("columns", [])[:15]:
        category = CATEGORIES[lang].get(row["category"], row["category"])
        lines.append(
            f"- `{row['column']}`: {category}{sep}NDMO {_ndmo(row['ndmo'], lang)}{sep}"
            f"{_status(row.get('status'), lang)}"
        )
    if data.get("truncated"):
        lines.append(_t(lang, "- …and more in the catalog.", "- …والمزيد في الفهرس."))
    return "\n".join(lines)


def _render_path(data: dict[str, Any], lang: Lang) -> str:
    if not data.get("connected"):
        return _t(
            lang,
            f"There is no join path between `{data.get('from')}` and `{data.get('to')}` in the "
            "catalog: no chain of declared or inferred joins connects them.",
            f"لا يوجد مسار ربط بين `{data.get('from')}` و`{data.get('to')}` في الفهرس: لا تصل "
            "بينهما أي سلسلة من العلاقات المعرّفة أو المستنتجة.",
        )
    hops = int(data["hops"])
    lines = [
        _t(
            lang,
            f"`{data['from']}` connects to `{data['to']}` in "
            f"**{_count(lang, hops, 'join', 'joins', '')}**: {data['route']}",
            f"يرتبط `{data['from']}` بـ`{data['to']}` عبر سلسلة ربط من **{hops}** "
            f"{'خطوة' if hops == 1 else 'خطوات'}: {data['route']}",
        )
    ]
    for step in data.get("steps", []):
        lines.append(f"- `{step['join']}` ({step['how']})")
    return "\n".join(lines)


def _render_linkability(data: dict[str, Any], lang: Lang) -> str:
    lines = [
        _t(
            lang,
            f"From `{data['start_column']}`, joins reach "
            f"**{_count(lang, int(data['reachable_count']), 'table', 'tables', '')}** within "
            f"{data['max_hops']} hops, holding **{data['personal_columns_reachable']}** personal "
            f"and **{data['sensitive_columns_reachable']}** sensitive columns.",
            f"انطلاقًا من `{data['start_column']}` يمكن الوصول بالربط خلال {data['max_hops']} "
            f"خطوات إلى جداول عددها **{data['reachable_count']}**، فيها أعمدة شخصية عددها "
            f"**{data['personal_columns_reachable']}** وأعمدة حساسة عددها "
            f"**{data['sensitive_columns_reachable']}**.",
        )
    ]
    for row in data.get("reachable_tables", [])[:8]:
        cols = row.get("personal_or_sensitive_columns", [])
        if not cols:
            continue
        names = _sep(lang).join(c["column"] for c in cols[:5])
        lines.append(f"- `{row['table']}` ({row['hops']}): {names}")
    return "\n".join(lines)


def _render_activities(data: dict[str, Any], lang: Lang, *, transfers: bool) -> str:
    rows = data.get("activities", [])
    if not rows:
        text = _t(
            lang,
            "No processing activity in the register matches.",
            "لا يوجد في السجل نشاط معالجة مطابق.",
        )
    else:
        n = len(rows)
        if transfers:
            intro = _t(
                lang,
                f"**{_count(lang, n, 'activity sends', 'activities send', '')}** data outside "
                "the Kingdom:",
                f"الأنشطة التي تنقل بيانات إلى خارج المملكة (**{n}**):",
            )
        else:
            intro = _t(
                lang,
                f"**{_count(lang, n, 'activity', 'activities', '')}**:",
                f"الأنشطة (**{n}**):",
            )
        lines = [intro]
        for row in rows:
            extra = ""
            if transfers and row.get("transfer_countries"):
                extra = (
                    f" ← {_sep(lang).join(row['transfer_countries'])}"
                    if lang == "ar"
                    else (f" → {', '.join(row['transfer_countries'])}")
                )
            lines.append(
                f"- **{row['activity']}**{extra}: "
                + _t(lang, "residual risk ", "المخاطر المتبقية ")
                + _level(row.get("residual_level"), lang)
            )
        text = "\n".join(lines)
    unknown = data.get("transfer_status_unknown_for") or []
    if transfers and unknown:
        text += "\n\n" + _t(
            lang,
            f"Not yet answered for: {', '.join(unknown)} (unknown counts as possible).",
            f"لم تُحدد الإجابة بعد في: {'، '.join(unknown)} (والمجهول يُعامل كاحتمال قائم).",
        )
    return text


def _render_attention(data: dict[str, Any], lang: Lang) -> str:
    rows = data.get("activities", [])
    if not rows:
        return _t(
            lang,
            "No activity has missing facts, a stale approval or a pending re-review.",
            "لا يوجد نشاط فيه حقائق ناقصة أو اعتماد متقادم أو إعادة مراجعة معلقة.",
        )
    lines = [
        _t(
            lang,
            f"**{_count(lang, len(rows), 'activity needs', 'activities need', '')}** attention:",
            f"الأنشطة التي تحتاج متابعة (**{len(rows)}**):",
        )
    ]
    for row in rows:
        notes = []
        if row.get("missing_facts"):
            notes.append(
                _t(
                    lang,
                    "missing facts: " + ", ".join(row["missing_facts"]),
                    "حقائق ناقصة: " + "، ".join(row["missing_facts"]),
                )
            )
        if row.get("stale_approval"):
            notes.append(_t(lang, "approval is stale", "الاعتماد متقادم"))
        if row.get("needs_re_review"):
            notes.append(_t(lang, "re-review needed", "تلزم إعادة المراجعة"))
        lines.append(f"- **{row['activity']}**: {_sep(lang).join(notes)}")
    return "\n".join(lines)


def _render_why(data: dict[str, Any], lang: Lang) -> str:
    lines = [
        _t(
            lang,
            f"**{data['activity']}**: inherent risk {_level(data.get('inherent_level'), lang)}, "
            f"residual risk {_level(data.get('residual_level'), lang)}.",
            f"**{data['activity']}**: المخاطر الكامنة {_level(data.get('inherent_level'), lang)}، "
            f"والمتبقية {_level(data.get('residual_level'), lang)}.",
        )
    ]
    risks = [r for r in data.get("risks", []) if r.get("factors")]
    if risks:
        lines.append(
            _t(lang, "**Why** (factors the rules found):", "**الأسباب** (عوامل حددتها القواعد):")
        )
        for risk in risks[:4]:
            parts = [str(f).rstrip(". ") for f in risk["factors"][:3]]
            factors = ("؛ " if lang == "ar" else "; ").join(parts)
            lines.append(
                f"- {risk['risk']} ({_level(risk.get('residual_level'), lang)}): {factors}"
            )
    missing = data.get("missing_facts", [])
    if missing:
        lines.append(
            _t(
                lang,
                "Unanswered facts count as present, so they keep the level up: ",
                "الحقائق غير المجاب عنها تُعامل كأنها قائمة فتُبقي المستوى مرتفعًا: ",
            )
            + _sep(lang).join(m["label"] for m in missing)
        )
    open_mitigations = [m for m in data.get("mitigations", []) if not m.get("evidenced")]
    if open_mitigations:
        lines.append(
            _t(
                lang,
                "**What would lower it**: evidence these safeguards: ",
                "**ما قد يخفضها**: توثيق هذه الضوابط بالأدلة: ",
            )
            + _sep(lang).join(m["title"] for m in open_mitigations)
        )
    if missing:
        lines.append(
            _t(
                lang,
                "Answering the missing facts may also lower it, if the answers remove a factor.",
                "وقد تنخفض كذلك عند الإجابة عن الحقائق الناقصة إذا أزالت الإجابات أحد العوامل.",
            )
        )
    return "\n".join(lines)


def _render_missing(data: dict[str, Any], lang: Lang) -> str:
    status = WORKFLOW[lang].get(str(data.get("workflow_status")), str(data.get("workflow_status")))
    lines = [
        _t(
            lang,
            f"**{data['activity']}** is {status} (residual risk "
            f"{_level(data.get('residual_level'), lang)}). Before approval:",
            f"تقييم **{data['activity']}** حالته: {status} (المخاطر المتبقية "
            f"{_level(data.get('residual_level'), lang)}). قبل الاعتماد:",
        )
    ]
    items = 0
    for fact in data.get("missing_facts", []):
        lines.append(
            _t(lang, f"- Answer the fact: {fact['label']}", f"- الإجابة عن: {fact['label']}")
        )
        items += 1
    for fact in data.get("unconfirmed_ai_suggestions", []):
        lines.append(
            _t(
                lang,
                f"- Confirm the AI-suggested answer: {fact['label']}",
                f"- تأكيد الإجابة التي اقترحها الذكاء الاصطناعي: {fact['label']}",
            )
        )
        items += 1
    for mitigation in data.get("mitigations", []):
        if not mitigation.get("evidenced"):
            state = MITIGATION[lang].get(str(mitigation["status"]), str(mitigation["status"]))
            lines.append(
                _t(
                    lang,
                    f"- Safeguard not yet evidenced: {mitigation['title']} ({state})",
                    f"- ضابط لم يُوثق بدليل بعد: {mitigation['title']} ({state})",
                )
            )
            items += 1
    if data.get("workflow_status") == "returned":
        lines.append(
            _t(
                lang,
                "- Address the privacy officer's return comment, then resubmit.",
                "- معالجة ملاحظة مسؤول الخصوصية التي أُعيد بسببها التقييم ثم إعادة إرساله.",
            )
        )
        items += 1
    if data.get("stale_approval") or data.get("needs_re_review"):
        reasons = "; ".join(data.get("re_review_reasons", []))
        lines.append(
            _t(lang, f"- Re-review needed: {reasons}", f"- تلزم إعادة المراجعة: {reasons}")
        )
        items += 1
    if items == 0:
        lines.append(
            _t(
                lang,
                "- Nothing is recorded as missing; the decision is the privacy officer's.",
                "- لا يوجد نقص مسجل، والقرار لمسؤول الخصوصية.",
            )
        )
    return "\n".join(lines)


def _render_compare(data: dict[str, Any], lang: Lang) -> str:
    rows = data.get("comparisons_newest_first", [])
    if not rows:
        return _t(
            lang,
            f"No before/after comparison is stored for **{data['activity']}**.",
            f"لا توجد مقارنة قبل وبعد محفوظة لنشاط **{data['activity']}**.",
        )
    lines = [
        _t(
            lang,
            f"**{data['activity']}**: "
            f"{_count(lang, len(rows), 'stored comparison', 'stored comparisons', '')}, "
            "newest first:",
            f"**{data['activity']}**: المقارنات المحفوظة ({len(rows)})، الأحدث أولًا:",
        )
    ]
    for row in rows[:5]:
        lines.append(
            f"- {row['date']} ({row['versions']}): {_level(row.get('before'), lang)} → "
            f"{_level(row.get('after'), lang)}. {row['explanation']}"
        )
    return "\n".join(lines)


def _render_table(data: dict[str, Any], lang: Lang) -> str:
    category = CATEGORIES[lang].get(str(data.get("max_category")), data.get("max_category"))
    lines = [
        _t(
            lang,
            f"`{data['table']}` ({data.get('system')}): {data.get('personal_columns', 0)} personal "
            f"and {data.get('sensitive_columns', 0)} sensitive columns; highest category "
            f"{category}.",
            f"`{data['table']}` ({data.get('system')}): أعمدته الشخصية "
            f"{data.get('personal_columns', 0)} والحساسة {data.get('sensitive_columns', 0)}، "
            f"وأعلى فئة فيه: {category}.",
        )
    ]
    personal = [c for c in data.get("columns", []) if c["category"] != "non_personal"]
    # Sensitive (special-category) columns first, with their flags.
    personal.sort(key=lambda c: c["category"] != "sensitive")
    for column in personal[:10]:
        flags = f"{_sep(lang)}{'/'.join(column['flags'])}" if column.get("flags") else ""
        lines.append(
            f"- `{column['column']}`: {column['type_name']} "
            f"({CATEGORIES[lang].get(column['category'], column['category'])}{flags})"
        )
    if len(personal) > 10:
        lines.append(
            _t(
                lang,
                f"- …and {len(personal) - 10} more personal columns.",
                f"- …وأعمدة شخصية أخرى عددها {len(personal) - 10}.",
            )
        )
    relations = data.get("relationships", [])
    if relations:
        others = _sep(lang).join(sorted({f"`{r['other_table']}`" for r in relations}))
        lines.append(_t(lang, f"Joined with: {others}", f"يرتبط بـ: {others}"))
    if data.get("value_statement"):
        lines.append(
            _t(lang, f"Value: {data['value_statement']}", f"القيمة: {data['value_statement']}")
        )
    return "\n".join(lines)


def _render_sources(data: dict[str, Any], lang: Lang) -> str:
    rows = data.get("sources", [])
    if not rows:
        return _t(
            lang, "No source is registered that you can see.", "لا يوجد مصدر مسجل يحق لك رؤيته."
        )
    lines = [
        _t(
            lang,
            f"**{_count(lang, len(rows), 'registered source', 'registered sources', '')}**:",
            f"المصادر المسجلة (**{len(rows)}**):",
        )
    ]
    sep = _sep(lang)
    for row in rows:
        ro = row.get("read_only_verified")
        ro_text = (
            _t(lang, "read-only verified", "تم التحقق من أن الوصول للقراءة فقط")
            if ro
            else _t(lang, "read-only not verified", "لم يُتحقق من أن الوصول للقراءة فقط")
        )
        counts = _t(
            lang,
            f"{row['tables']} tables, {row['columns']} columns, {row['personal_columns']} "
            f"personal, {row['sensitive_columns']} sensitive",
            f"الجداول {row['tables']}، والأعمدة {row['columns']}، منها {row['personal_columns']} "
            f"شخصية و{row['sensitive_columns']} حساسة",
        )
        status = CONNECTION[lang].get(str(row["connection_status"]), str(row["connection_status"]))
        lines.append(
            f"- **{row['name']}** ({row['kind']}{sep}{row.get('owner') or '—'}): {counts}; "
            f"{_t(lang, 'connection', 'الاتصال')}: {status}{sep}{ro_text}"
        )
    return "\n".join(lines)


def _render_review(data: dict[str, Any], lang: Lang) -> str:
    pending = _count(
        lang, int(data["pending"]), "classification awaits", "classifications await", ""
    )
    lines = [
        _t(
            lang,
            f"**{pending}** review. Lowest certainty first:",
            f"التصنيفات بانتظار المراجعة (**{data['pending']}**)، والأقل يقينًا أولًا:",
        )
    ]
    for row in data.get("lowest_certainty_first", [])[:8]:
        lines.append(
            f"- `{row['column']}`: {row['type_name']}{_sep(lang)}"
            + _t(lang, "certainty ", "اليقين ")
            + f"{row['certainty']:.2f}"
        )
    return "\n".join(lines)


def _render_value(data: dict[str, Any], lang: Lang) -> str:
    rows = data.get("tables", [])
    if not rows:
        return _t(lang, "No value assessment is available yet.", "لا يتوفر تقييم للقيمة بعد.")
    lines = [_t(lang, "Lowest-value tables:", "الجداول الأقل قيمة:")]
    for row in rows[:6]:
        statement = row.get("value_statement") or ""
        lines.append(f"- `{row['table']}` ({row['value_score']}/100): {statement}")
    return "\n".join(lines)


def _render_domains(data: dict[str, Any], lang: Lang) -> str:
    rows = data.get("domains", [])
    lines = [
        _t(
            lang,
            f"**{_count(lang, len(rows), 'data domain', 'data domains', '')}**:",
            f"نطاقات البيانات (**{len(rows)}**):",
        )
    ]
    for row in rows[:14]:
        lines.append(
            f"- **{row['name']}**: "
            + _t(
                lang,
                f"{row['table_count']} tables, {row['personal_columns']} personal and "
                f"{row['sensitive_columns']} sensitive columns",
                f"الجداول {row['table_count']}، والأعمدة الشخصية {row['personal_columns']} "
                f"والحساسة {row['sensitive_columns']}",
            )
        )
    return "\n".join(lines)


def _render_help(data: dict[str, Any], lang: Lang) -> str:
    topics = data.get("topics", [])
    if not topics:
        return ""
    return "\n\n".join(f"**{t['title']}**\n\n{t['text']}" for t in topics[:2])


LEGAL_DEFERRAL = {
    "en": (
        "I can't give a legal conclusion (such as compliant or lawful): that decision belongs to "
        "the privacy officer. I can lay out the recorded facts, risks and missing information "
        "that the decision rests on."
    ),
    "ar": (
        "لا أستطيع إصدار حكم قانوني (مثل ممتثل أو نظامي)، فهذا القرار يعود إلى مسؤول الخصوصية. "
        "لكن يمكنني عرض الحقائق المسجلة والمخاطر والمعلومات الناقصة التي يُبنى عليها القرار."
    ),
}


def _unknown(lang: Lang) -> str:
    return _t(
        lang,
        "I couldn't match this question without the AI. Try one of these forms:\n"
        "- Where do we keep national IDs?\n"
        "- How is crm.customers connected to sales.orders?\n"
        "- Which activities send data outside the Kingdom?\n"
        "- Why is loyalty analytics high risk?\n"
        "- What's missing before I can approve the SMS campaigns assessment?\n"
        "- How does Athar connect to our database?",
        "لم أتمكن من فهم هذا السؤال دون الذكاء الاصطناعي. جرّب إحدى هذه الصيغ:\n"
        "- أين نحتفظ بأرقام الهوية الوطنية؟\n"
        "- كيف يرتبط جدول العملاء بجدول الطلبات؟\n"
        "- ما الأنشطة التي تنقل بيانات خارج المملكة؟\n"
        "- لماذا مخاطر تحليلات برنامج الولاء مرتفعة؟\n"
        "- ما الناقص قبل اعتماد تقييم حملات الرسائل النصية؟\n"
        "- كيف تتصل منصة أثر بقاعدة بياناتنا؟",
    )


# ---------------------------------------------------------------- the router
def _tables(ctx: ToolContext, question: str) -> list[TableRef]:
    if ctx.catalog is None:
        return []
    try:
        return tables_in_text(ctx, question)
    except Exception:  # noqa: BLE001 - a failing provider means "no entity found"
        return []


def _activity(ctx: ToolContext, question: str) -> ActivityRef | None:
    if ctx.risk is None:
        return None
    try:
        scored = activities_in_text(ctx, question)
    except Exception:  # noqa: BLE001
        return None
    if not scored:
        return None
    if len(scored) > 1 and scored[1][1] >= scored[0][1] - 1e-9:
        return None  # a tie: ambiguous, let the template ask
    return scored[0][0]


def _page_activity(ctx: ToolContext) -> ActivityRef | None:
    page = ctx.page
    if ctx.risk is None or page is None or not page.id:
        return None
    if page.kind not in ("activity", "assessment"):
        return None
    for activity in ctx.activities():
        if page.id in (activity.id, activity.assessment_id):
            return activity
    return None


def _page_table(ctx: ToolContext) -> TableRef | None:
    page = ctx.page
    if ctx.catalog is None or page is None or not page.id or page.kind not in ("table", "map"):
        return None
    return next((t for t in ctx.tables() if t.id == page.id), None)


def _activity_tie(ctx: ToolContext, question: str) -> list[ActivityRef]:
    """Activities that tie for the best match (the question is ambiguous between them)."""
    if ctx.risk is None:
        return []
    try:
        scored = activities_in_text(ctx, question)
    except Exception:  # noqa: BLE001
        return []
    if len(scored) > 1 and scored[1][1] >= scored[0][1] - 1e-9:
        best = scored[0][1]
        return [a for a, s in scored if s >= best - 1e-9][:5]
    return []


def _owner(ctx: ToolContext, question: str) -> str | None:
    """A person or team the question names who owns an activity or a safeguard: a full name
    (two or more of its words), or any owner when the question asks about ownership."""
    if ctx.risk is None:
        return None
    try:
        hits = risk_index(ctx).search(question, kinds=("owner",), limit=3, min_score=1.5)
    except Exception:  # noqa: BLE001
        return None
    asks = contains_any(question, OWNER) or contains_any(question, ACTIONS)
    for hit in hits:
        words = [w for w in hit.matched if w not in ("al", "=name") and len(w) > 2]
        name_words = len([w for w in hit.entry.label.replace("-", " ").split() if len(w) > 2])
        if len(words) >= 2 or ("=name" in hit.matched and (asks or name_words >= 2)):
            return hit.entry.label
    return None


def _named_column(ctx: ToolContext, question: str) -> str | None:
    """A column the question names: schema.table.column, or its own name written once."""
    if ctx.catalog is None:
        return None
    columns = ctx.all_columns()
    for written in _QUALIFIED.findall(question):
        named = next((c for c in columns if column_label(c).lower() == written.lower()), None)
        if named is not None:
            return named.id
    hits = catalog_index(ctx).search(question, kinds=("column",), limit=3, min_score=2.5)
    named_hits = [
        h for h in hits if "=name" in h.matched and "_" in h.entry.label.rsplit(".", 1)[-1]
    ]
    if len(named_hits) == 1:
        return named_hits[0].entry.id
    return None


def _label_of(ctx: ToolContext, column_id: str) -> str:
    """The column's schema.table.column (lookups name it the way a person reads it), or the id
    when the label is not unique."""
    columns = ctx.all_columns()
    match = next((c for c in columns if c.id == column_id), None)
    if match is None:
        return column_id
    label = column_label(match)
    same = [c for c in columns if column_label(c).lower() == label.lower()]
    return label if len(same) == 1 else column_id


def _shared_column_name(
    ctx: ToolContext, question: str, tables: list[TableRef]
) -> tuple[str, list[str]] | None:
    """(name, labels) when the question asks about a column by a name several tables share and
    names none of those tables ("the national_id column"; a table matched only through the
    column's own words, like `customers` in "customer_id", does not count)."""
    del tables  # re-read below without the column name's own words
    if ctx.catalog is None or not contains_any(question, COLUMN_WORDS):
        return None
    if contains_any(question, WHERE) or _QUALIFIED.search(question):
        return None
    if contains_any(question, ("which column", "what column", "أي عمود", "اي عمود", "ما العمود")):
        return None  # asks where something is kept, not about a named column
    text = fold_ar(question).lower()
    by_name: dict[str, list[str]] = {}
    for c in ctx.all_columns():
        by_name.setdefault(c.column.lower(), []).append(column_label(c))
    for name, labels in sorted(by_name.items(), key=lambda kv: -len(kv[0])):
        if len(labels) < 2 or len(name) < 4:
            continue
        found = re.search(rf"(?<![\w.]){re.escape(name)}(?![\w])", text)
        if found is None:
            continue
        rest = text[: found.start()] + " " + text[found.end() :]
        if tables_in_text(ctx, rest):
            return None  # a table is named too: not ambiguous
        return name, sorted(labels)[:8]
    return None


def _prefers_catalog(question: str) -> bool:
    return contains_any(question, CATALOG_WORDS) and not contains_any(question, RISK_WORDS)


def route(ctx: ToolContext, question: str, on_step: StepFn) -> Routed:  # noqa: PLR0911, PLR0912, PLR0915
    """Answer `question` (already masked) without a model."""
    lang = ctx.lang
    run = _Run(ctx, on_step)

    def done(intent: str, content: str) -> Routed:
        return Routed(
            intent=intent,
            content=content,
            citations=dedupe(run.citations),
            lookups=list(run.lookups),
        )

    def needs(module: str) -> Routed | None:
        if ctx.unavailable("discovery" if module == "discovery" else "risk") is not None:
            return done("unavailable", _unavailable_text(ctx, module))
        return None

    def answer_or_error(intent: str, result: ToolResult, render: Callable[[], str]) -> Routed:
        return done(intent, render() if result.ok else _error_text(result, lang))

    tables = _tables(ctx, question)
    activity = _activity(ctx, question) or _page_activity(ctx)
    types = concept_types(question)
    has_actions = ctx.has_extension("actions") and ctx.risk is not None
    has_insight = ctx.has_extension("insight") and ctx.catalog is not None

    # 1. Legal conclusions are always deferred, with the facts when an activity is named.
    if contains_any(question, LEGAL) or asks_legal(question):
        text = LEGAL_DEFERRAL[lang]
        if activity is not None and ctx.risk is not None:
            result = run.tool("get_assessment", activity=activity.key)
            if result.ok:
                text += "\n\n" + _render_missing(result.data, lang)
        return done("legal_deferral", text)

    # 2. Join paths between two named tables ("connected", "linked", "ربط"...).
    if len(tables) >= 2 and contains_any(question, (*JOIN, *LINKABILITY, "link", "ربط")):
        blocked = needs("discovery")
        if blocked:
            return blocked
        result = run.tool(
            "find_join_path", from_table=table_label(tables[0]), to_table=table_label(tables[1])
        )
        return answer_or_error("join_path", result, lambda: _render_path(result.data, lang))

    # 3. Linkability from an identifier column (the data map's three tiers when offered).
    if contains_any(question, LINKABILITY):
        blocked = needs("discovery")
        if blocked:
            return blocked
        start = _identifier_column(ctx, question, tables, types)
        if start is None:
            return done(
                "linkability",
                _t(
                    lang,
                    "Which identifier column should I start from "
                    "(for example crm.customers.national_id)?",
                    "من أي عمود معرّف أبدأ (مثل crm.customers.national_id)؟",
                ),
            )
        result = run.tool("linkability", column=_label_of(ctx, start))
        return answer_or_error(
            "linkability",
            result,
            lambda: (
                render_tiers(result.data, lang)
                if "tiers" in result.data
                else _render_linkability(result.data, lang)
            ),
        )

    # 4. The data map's insights.
    if contains_any(question, INSIGHTS) and has_insight:
        result = run.tool("map_insights")
        return answer_or_error("map_insights", result, lambda: render_insights(result.data, lang))

    # 4b. Review history: specialist corrections, confirmations, reclassifications.
    if ctx.has_extension("history") and ctx.catalog is not None and contains_any(question, HISTORY):
        column_id = _named_column(ctx, question)
        named = next((c for c in ctx.all_columns() if c.id == column_id), None)
        history_args: dict[str, Any] = {"column": column_label(named)} if named else {}
        result = run.tool("review_history", **history_args)
        return answer_or_error("review_history", result, lambda: render_history(result.data, lang))

    # 5-6. The action board: risks without a safeguard, overdue or planned safeguards, owners
    # and due dates.
    if has_actions and contains_any(question, UNCOVERED):
        result = run.tool("action_board", **({"activity": activity.key} if activity else {}))
        return answer_or_error(
            "uncovered_risks", result, lambda: render_actions(result.data, lang, focus="uncovered")
        )
    owner = _owner(ctx, question)
    overdue = contains_any(question, OVERDUE)
    changed = activity is not None and contains_any(question, BEFORE_AFTER)
    if (
        has_actions
        and (overdue or contains_any(question, ACTIONS))
        and not contains_any(question, MISSING)
        and not changed
    ):
        args: dict[str, Any] = {}
        if activity is not None:
            args["activity"] = activity.key
        if owner is not None:
            args["owner"] = owner
        if overdue:
            args["overdue_only"] = True
        result = run.tool("action_board", **args)
        return answer_or_error(
            "action_board",
            result,
            lambda: render_actions(result.data, lang, focus="overdue" if overdue else "all"),
        )

    # 7. What a person or team owns.
    if owner is not None and (activity is None or contains_any(question, OWNER)):
        blocked = needs("risk")
        if blocked:
            return blocked
        owned = run.tool("list_activities", owner=owner)
        board = run.tool("action_board", owner=owner) if has_actions else None
        return done(
            "owner",
            render_owner(
                owner,
                owned.data if owned.ok else None,
                board.data if board is not None and board.ok else None,
                lang,
            ),
        )

    # 8. Transfers outside the Kingdom.
    if contains_any(question, TRANSFERS) and not contains_any(question, PLATFORM[:4]):
        blocked = needs("risk")
        if blocked:
            return blocked
        result = run.tool("list_activities", transfers_outside_ksa=True)
        return done("transfers", _render_activities(result.data, lang, transfers=True))

    # 8b. The registered sources: owner, environment, access limits, connection.
    if contains_any(question, SOURCES) and not contains_any(question, PLATFORM) and not tables:
        blocked = needs("discovery")
        if blocked:
            return blocked
        result = run.tool("list_sources")
        return done("sources", _render_sources(result.data, lang))

    # 8c. The sensitive (or personal) columns of one named table.
    category = _category_asked(question)
    if tables and category and contains_any(question, ("column", "عمود", "أعمدة", "الأعمدة")):
        result = run.tool("search_columns", table=table_label(tables[0]), category=category)
        name = CATEGORIES[lang].get(category, category)
        return answer_or_error(
            "table_columns", result, lambda: _render_columns(result.data, lang, name)
        )

    # 8d. A column name that several tables share, with no table named: ask which one.
    shared = _shared_column_name(ctx, question, tables)
    if shared:
        name, labels = shared
        result = run.tool("search_columns", query=name)
        listed = _sep(lang).join(f"`{label}`" for label in labels)
        return done(
            "clarify_column",
            _t(
                lang,
                f"Several tables have a column named `{name}`: {listed}. Which one do you mean?",
                f"يوجد عمود باسم `{name}` في أكثر من جدول: {listed}. أيها تقصد؟",
            ),
        )

    # 9. Questions about one activity (unless the question is about a table it also names).
    if activity is not None and not (tables and _prefers_catalog(question)):
        blocked = needs("risk")
        if blocked:
            return blocked
        if contains_any(question, BEFORE_AFTER):
            result = run.tool("compare_before_after", activity=activity.key, limit=10)
            return answer_or_error(
                "before_after", result, lambda: _render_compare(result.data, lang)
            )
        if contains_any(question, OWNER) or (
            contains_any(question, FACT_WORDS) and not contains_any(question, MISSING)
        ):
            result = run.tool("get_activity", activity=activity.key)
            return answer_or_error(
                "activity_facts", result, lambda: render_activity(result.data, lang)
            )
        result = run.tool("get_assessment", activity=activity.key)
        if not result.ok:
            return done("activity", _error_text(result, lang))
        if contains_any(question, PROJECTED):
            why = _render_why(result.data, lang)
            return done("projected", f"{why}\n\n{render_projection(result.data, lang)}")
        if contains_any(question, DPIA):
            return done("dpia", render_dpia(result.data, lang))
        if contains_any(question, EVIDENCE):
            return done("evidence_requests", render_evidence(result.data, lang))
        if contains_any(question, ASSUMPTIONS):
            return done("assumptions", render_assumptions(result.data, lang))
        if contains_any(question, RE_REVIEW):
            return done("re_review", render_re_review(result.data, lang))
        if contains_any(question, MISSING):
            return done("missing_before_approval", _render_missing(result.data, lang))
        return done("why_risk", _render_why(result.data, lang))

    # 9b. Several activities match equally: ask which one.
    tie = _activity_tie(ctx, question)
    if tie and contains_any(question, RISK_WORDS) and not tables:
        names = _sep(lang).join(f"**{activity_name(a, lang)}**" for a in tie)
        return done(
            "clarify_activity",
            _t(lang, f"Which activity do you mean: {names}?", f"أي نشاط تقصد: {names}؟"),
        )

    # 9c. Across the register: open evidence requests, unconfirmed AI suggestions.
    across = contains_any(question, UNCONFIRMED) or contains_any(question, OPEN_EVIDENCE)
    if ctx.risk is not None and across:
        wanted = (
            "unconfirmed_ai_suggestions"
            if contains_any(question, UNCONFIRMED)
            else "open_evidence_requests"
        )
        result = run.tool("list_activities")
        return answer_or_error(wanted, result, lambda: render_register(result.data, lang, wanted))

    # 10. Lists of activities: high risk, needing attention, DPIA required.
    if contains_any(question, HIGH_RISK) or (
        contains_any(question, ("activit", "نشاط", "أنشطة", "الأنشطة"))
        and contains_any(question, ("high", "مرتفع"))
    ):
        blocked = needs("risk")
        if blocked:
            return blocked
        result = run.tool("list_activities", min_residual_level="high")
        return done("high_risk", _render_activities(result.data, lang, transfers=False))
    if contains_any(question, ATTENTION):
        blocked = needs("risk")
        if blocked:
            return blocked
        result = run.tool("list_activities", needs_attention=True)
        return done("needs_attention", _render_attention(result.data, lang))
    if contains_any(question, DPIA) and ctx.risk is not None:
        result = run.tool("list_activities", dpia_required=True)
        return done("dpia_list", _render_activities(result.data, lang, transfers=False))

    # 11. One column, named in the question.
    column_id = _named_column(ctx, question)
    if column_id is not None and (contains_any(question, COLUMN_DETAIL) or not types):
        result = run.tool("get_column", column=_label_of(ctx, column_id))
        return answer_or_error("column", result, lambda: render_column(result.data, lang))

    # 12. Where a kind of data is kept.
    flags = concept_flags(question)
    if not types and not flags and not tables and contains_any(question, WHERE):
        types = match_types(question)
    if (types or flags) and (contains_any(question, WHERE) or not tables):
        blocked = needs("discovery")
        if blocked:
            return blocked
        # The tool reads the same types and flags from the question (types or flags match).
        result = run.tool("search_columns", query=question[:120])
        kinds = [type_name(t, lang) for t in types] + [flag_label(f, lang) for f in flags]
        concept = (" أو " if lang == "ar" else " or ").join(dict.fromkeys(kinds))
        return done("where_type", _render_columns(result.data, lang, concept))

    # 13. How Mizan reads the database (the source's connection view).
    if has_insight and contains_any(question, CONNECTION_FACTS) and len(ctx.sources()) == 1:
        result = run.tool("connection_facts")
        if result.ok:
            text = render_connection(result.data, lang)
            if knowledge.search(question):
                help_result = run.tool("platform_help", question=question)
                if help_result.ok and help_result.data.get("topics"):
                    text += "\n\n" + _render_help(help_result.data, lang)
            return done("connection", text)

    # 14. How Mizan works.
    if contains_any(question, PLATFORM) and knowledge.search(question):
        result = run.tool("platform_help", question=question)
        return done("platform_help", _render_help(result.data, lang))

    # 15. Catalog overviews.
    for phrases, intent in (
        (REVIEW, "review"),
        (VALUE, "value"),
        (DOMAINS, "domains"),
        (SOURCES, "sources"),
    ):
        if contains_any(question, phrases):
            blocked = needs("discovery")
            if blocked:
                return blocked
            if intent == "review":
                result = run.tool("review_queue")
                return done(intent, _render_review(result.data, lang))
            if intent == "value":
                args = {"table": table_label(tables[0])} if tables else {}
                result = run.tool("value_issues", **args)
                return done(intent, _render_value(result.data, lang))
            if intent == "domains":
                hits = closest(ctx, question, ("domain",), limit=2)
                clear = (
                    hits
                    and hits[0].score >= 2.0
                    and (len(hits) == 1 or hits[0].score >= 1.5 * hits[1].score)
                )
                args = {"domain": str(hits[0].entry.info["key"])} if clear else {}
                result = run.tool("list_domains", **args)
                return done(intent, _render_domains(result.data, lang))
            result = run.tool("list_sources")
            return done(intent, _render_sources(result.data, lang))

    # 16. One named (or the viewed) table.
    table = tables[0] if tables else _page_table(ctx)
    if table is not None:
        # Columns of that table named by their own names ("ext_id in loyalty.members"): the
        # question is about them, not the whole table.
        text = fold_ar(question).lower()
        named_cols = [
            c
            for c in ctx.table_columns(table.id)
            if len(c.column) >= 3
            and re.search(rf"(?<![\w.]){re.escape(c.column.lower())}(?![\w])", text)
        ]
        if 1 <= len(named_cols) <= 3:
            results = [run.tool("get_column", column=column_label(c)) for c in named_cols]
            texts = [render_column(r.data, lang) for r in results if r.ok]
            if texts:
                return done("column", "\n\n".join(texts))
        result = run.tool("get_table", table=table_label(table))
        if result.ok and contains_any(question, USED_BY):
            return done("table_usage", _render_usage(result.data, lang))
        return answer_or_error("table", result, lambda: _render_table(result.data, lang))

    # 17. Anything that matches the help base, unless the question names something that
    # matches nothing at all (then 18 says so instead of answering a different question).
    searchable = ctx.catalog is not None or ctx.risk is not None
    missing = _unmatched_words(ctx, question) if searchable else []
    if knowledge.search(question) and (not missing or contains_any(question, PLATFORM)):
        result = run.tool("platform_help", question=question)
        return done("platform_help", _render_help(result.data, lang))

    # 18. Nothing recognised: what was not found, the records that match the question's words,
    # and which one is meant.
    if searchable:
        result = run.tool("search", query=question[:160])
        text = render_closest(result.data, lang) if result.ok else ""
        if missing:
            return done("not_found", render_not_found(missing, text, lang))
        if text:
            return done("clarify", text)
    return done("unknown", _unknown(lang))


# Words of a question that say what kind of thing is asked about, not which one.
_QUESTION_WORDS = frozenset(
    {
        "activity",
        "activities",
        "processing",
        "process",
        "record",
        "records",
        "register",
        "table",
        "tables",
        "column",
        "columns",
        "field",
        "fields",
        "kind",
        "type",
        "store",
        "stored",
        "keep",
        "kept",
        "hold",
        "list",
        "show",
        "tell",
        "know",
        "catalog",
        "system",
        "نشاط",
        "انشطه",
        "معالجه",
        "سجل",
        "جدول",
        "جداول",
        "عمود",
        "اعمده",
        "نوع",
        "نحتفظ",
        "نخزن",
        "يوجد",
        "توجد",
        "لدينا",
        "عندنا",
        "هناك",
        "الفهرس",
        "فهرس",
        "نظام",
        "اظهر",
    }
)


def _category_asked(question: str) -> str | None:
    if contains_any(question, ("sensitive", "حساس", "حساسة")):
        return "sensitive"
    if contains_any(question, ("personal", "شخصي", "شخصية")):
        return "personal"
    return None


def _unmatched_words(ctx: ToolContext, question: str) -> list[str]:
    """Content words of the question that match nothing in the catalog, the register or the
    taxonomy (by name, meaning or a close spelling): what the person asked about that is not
    recorded."""
    out: list[str] = []
    indexes = []
    if ctx.catalog is not None:
        indexes.append(catalog_index(ctx))
    if ctx.risk is not None:
        indexes.append(risk_index(ctx))
    for word in dict.fromkeys(re.findall(r"[A-Za-z]{4,}|[ء-ي]{3,}", question)):
        folded = fold_ar(word).lower()
        if folded in _QUESTION_WORDS or not norm_tokens(word):
            continue
        if folded.startswith("ال") and folded[2:] in _QUESTION_WORDS:
            continue
        if concept_types(word) or match_types(word) or concept_flags(word):
            continue
        if any(index.search(word, limit=1, min_score=0.9) for index in indexes):
            continue
        if knowledge.search(word):
            continue
        out.append(word)
    return out[:3]


def _render_usage(data: dict[str, Any], lang: Lang) -> str:
    used = data.get("used_by_activities") or []
    if not used:
        return _t(
            lang,
            f"No processing activity in the register uses a column of `{data['table']}`.",
            f"لا يستخدم أي نشاط معالجة في السجل عمودًا من `{data['table']}`.",
        )
    names = _sep(lang).join(f"**{u['activity']}** ({u['owner']})" for u in used)
    return _t(
        lang,
        f"Processing activities that use `{data['table']}`: {names}",
        f"أنشطة المعالجة التي تستخدم `{data['table']}`: {names}",
    )


def _identifier_column(
    ctx: ToolContext, question: str, tables: list[TableRef], types: list[str]
) -> str | None:
    columns = ctx.all_columns()
    page = ctx.page
    if page is not None and page.kind == "column" and page.id:
        match = next((c for c in columns if c.id == page.id), None)
        if match is not None:
            return match.id
    for written in _QUALIFIED.findall(question):
        named = next((c for c in columns if column_label(c).lower() == written.lower()), None)
        if named is not None:
            return named.id
    labels = {table_label(t) for t in tables}
    pool = [c for c in columns if not labels or c.table in labels]
    if types:
        typed = [c for c in pool if c.type_key in types] or [
            c for c in columns if c.type_key in types
        ]
        if typed:
            typed.sort(key=lambda c: (c.identifier_strength != "direct", column_label(c)))
            return typed[0].id
    identifiers = [c for c in pool if c.identifier_strength == "direct"]
    if identifiers and labels:
        identifiers.sort(key=column_label)
        return identifiers[0].id
    return None
