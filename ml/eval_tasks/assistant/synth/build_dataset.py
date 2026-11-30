"""Build the assistant's tool-use training conversations from the TRAINING platform.

    cd backend
    DATABASE_URL=<the training platform, seeded by seed_synth.py> \
        uv run python ../ml/eval_tasks/assistant/synth/build_dataset.py

Every example is one bilingual question about the synthetic companies `nawras_telecom`,
`manara_schools` and `qafila_logistics` (never Rawabi Retail, the test company), with:

- the question, from templates (several phrasings per kind of question and language) filled with
  real names from the platform: tables, columns, kinds of data, activities, owners, safeguards;
- the planned lookups: what the product's router runs first for this question (the agent gives
  them to the model as its first step, `agent.answer`), exactly as at inference;
- the correct tool calls, computed by code for the kind of question (gold plan), each run
  through the product's own tools on the platform (`run_tool`, the same compact JSON the model
  sees): those not already covered by the planned lookups are the model's targets;
- the final answer, built by code from those tool results only (the router's bilingual
  renderers for the right intent), so every name and number in it comes from a tool.

Split by company: `nawras_telecom` and `manara_schools` (and the company-free questions: how the
platform works, out of scope) are train; `qafila_logistics` is dev (checkpoint choice and the
synthetic dev questions `questions_synth_dev.json`). Output: `synth/data/{train,dev}.jsonl`
(messages with a `train` flag on the model's own turns), `synth/data/tools.json` (the tool
schemas), `questions_synth_dev.json` and `synth/data/build_report.json`. Deterministic (seed).
"""

from __future__ import annotations

import importlib
import json
import random
import sys
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.core.db import Database  # noqa: E402
from app.core.registry import ModuleRegistry  # noqa: E402
from app.core.security.principal import CurrentUser  # noqa: E402
from app.modules.assistant import prompts  # noqa: E402
R = importlib.import_module("app.modules.assistant.router")  # the module, not its APIRouter
V = importlib.import_module("app.modules.assistant.router_views")
from app.modules.assistant.agent import _NOT_A_PLAN, MAX_PLANNED_LOOKUPS, _compact  # noqa: E402
from app.modules.assistant.masking import mask_text  # noqa: E402
from app.modules.assistant.service import tool_context  # noqa: E402
from app.modules.assistant.taxonomy import flag_names, type_name  # noqa: E402
from app.modules.assistant.tools import ToolResult, available_tools, run_tool  # noqa: E402
from app.modules.assistant.tools.resolve import column_label, table_core, table_label  # noqa: E402

OUT = HERE / "data"
SEED = 20261129
TRAIN_ROUNDS = 2
# The fourth training source: real public schemas (BIRD dev, CC BY-SA 4.0), schema only.
PUBLIC = "Public schemas (BIRD dev)"
TRAIN_COMPANIES = ("Nawras Telecom", "Manara Schools", PUBLIC)
DEV_COMPANIES = ("Qafila Logistics",)
GENERIC = "generic"

OFFICER = CurrentUser(
    id=uuid.UUID(int=7),
    username="eval-officer",
    display_name="Evaluation (privacy officer)",
    roles=frozenset({"privacy_officer"}),
    permissions=frozenset({"assistant.use", "discovery.read", "risk.read"}),
    locale="en",
)

PARA = "\n\n"
Call = tuple[str, dict[str, Any]]
Render = Callable[[list[ToolResult], str], str]


@dataclass
class Spec:
    company: str
    category: str
    lang: str
    question: str
    steps: list[list[Call]]
    render: Render
    facts: list[list[str]] = field(default_factory=list)
    kind: str = "answer"
    candidates: list[list[str]] = field(default_factory=list)


# ---------------------------------------------------------------- question templates
T: dict[str, dict[str, list[str]]] = {
    "where_type": {
        "en": [
            "Where do we keep {x}?",
            "Which tables hold {x}?",
            "Do we store {x} anywhere?",
            "Show me the columns that contain {x}.",
            "In which systems is {x} recorded?",
            "Find every column with {x}.",
        ],
        "ar": [
            "أين نحتفظ بـ{x}؟",
            "ما الجداول التي تحتوي على {x}؟",
            "هل نخزن {x} في أي مكان؟",
            "اعرض لي الأعمدة التي فيها {x}.",
            "في أي الجداول توجد بيانات {x}؟",
        ],
    },
    "table": {
        "en": [
            "What does the {t} table contain?",
            "Give me an overview of {t}.",
            "How sensitive is {t}?",
            "Does {t} hold personal data?",
            "Tell me about the table {t}.",
        ],
        "ar": [
            "ماذا يحتوي جدول {t}؟",
            "أعطني نظرة عامة على الجدول {t}.",
            "ما مدى حساسية جدول {t}؟",
            "هل يحتوي {t} على بيانات شخصية؟",
        ],
    },
    "table_sensitive": {
        "en": [
            "Which columns of {t} are sensitive?",
            "List the sensitive columns in {t}.",
            "Does {t} have any special-category columns?",
        ],
        "ar": [
            "ما الأعمدة الحساسة في جدول {t}؟",
            "هل في {t} أعمدة من الفئات الخاصة الحساسة؟",
        ],
    },
    "column": {
        "en": [
            "Why is {c} classified as {k}?",
            "What does the column {c} contain?",
            "How was {c} classified, and how certain is it?",
            "Is {c} personal data?",
            "Explain the classification of {c}.",
        ],
        "ar": [
            "لماذا صُنّف العمود {c} على أنه {k}؟",
            "ماذا يحتوي العمود {c}؟",
            "كيف صُنّف {c} وما درجة اليقين؟",
            "هل العمود {c} بيانات شخصية؟",
        ],
    },
    "joins": {
        "en": [
            "How is {a} connected to {b}?",
            "Can {a} be joined to {b}?",
            "What is the join path between {a} and {b}?",
            "How do {a} and {b} relate?",
        ],
        "ar": [
            "كيف يرتبط {a} بـ{b}؟",
            "ما مسار الربط بين {a} و{b}؟",
            "هل يمكن ربط {a} مع {b}؟",
        ],
    },
    "linkability": {
        "en": [
            "What can {c} be linked to?",
            "How far does {c} reach if it leaks?",
            "What personal data is reachable from {c}?",
            "Show the linkability of {c}.",
        ],
        "ar": [
            "ما الذي يمكن ربطه بالعمود {c}؟",
            "إلى أين يصل {c} لو تسرّب؟",
            "ما البيانات الشخصية التي يمكن الوصول إليها انطلاقًا من {c}؟",
        ],
    },
    "map": {
        "en": [
            "Which tables are the most connected on the data map?",
            "Are there isolated tables with no relationship?",
            "Which personal tables have no primary key?",
            "What is the most linkable identifier in our data?",
            "Summarise the data map's insights.",
        ],
        "ar": [
            "ما الجداول الأكثر ارتباطًا في خريطة البيانات؟",
            "هل توجد جداول معزولة بلا علاقات؟",
            "ما الجداول الشخصية التي ليس لها مفتاح أساسي؟",
            "ما المعرّف الأكثر قابلية للربط في بياناتنا؟",
        ],
    },
    "connection": {
        "en": [
            "How does Mizan read the {s} database?",
            "Is the connection to {s} read-only?",
            "How many rows does Mizan sample from {s}, and are samples kept?",
            "Which classifiers and AI model scanned {s} last time?",
        ],
        "ar": [
            "كيف يقرأ ميزان قاعدة بيانات {s}؟",
            "هل الاتصال بـ{s} للقراءة فقط؟",
            "كم صفًا يأخذ ميزان كعينة من {s}، وهل تُحفظ العينات؟",
        ],
    },
    "sources": {
        "en": [
            "Which data sources are registered, and who owns them?",
            "What environment is {s} in, and what are its access limits?",
            "Who owns the {s} source?",
        ],
        "ar": [
            "ما مصادر البيانات المسجلة ومن يملكها؟",
            "في أي بيئة يعمل مصدر {s}، وما حدود الوصول إليه؟",
        ],
    },
    "review": {
        "en": [
            "How many classifications are waiting for review?",
            "What is in the review queue?",
            "Which columns need a specialist's review first?",
        ],
        "ar": [
            "كم تصنيفًا بانتظار المراجعة؟",
            "ما الذي في قائمة المراجعة؟",
            "ما الأعمدة التي تحتاج مراجعة مختص أولًا؟",
        ],
    },
    "history": {
        "en": [
            "Which columns did a specialist correct, and why?",
            "Show the correction memory.",
            "What corrections and confirmations were recorded in the catalog?",
            "What is the review history of {c}?",
            "Who corrected {c}, and why?",
        ],
        "ar": [
            "ما الأعمدة التي صحّحها مختص ولماذا؟",
            "اعرض التصحيحات المحفوظة في ذاكرة التصحيح.",
            "ما سجل المراجعة للعمود {c}؟",
        ],
    },
    "domains": {
        "en": ["Which data domains do we have?", "What does the {d} domain cover?"],
        "ar": ["ما نطاقات البيانات لدينا؟", "ماذا يشمل نطاق {d}؟"],
    },
    "value": {
        "en": [
            "Why is the value of {t} reduced?",
            "What is the value score of {t}, and why?",
            "What lowers the data value of {t}?",
        ],
        "ar": [
            "لماذا قيمة جدول {t} منخفضة؟",
            "ما درجة قيمة {t} ولماذا؟",
        ],
    },
    "not_found": {
        "en": [
            "Where do we keep {x}?",
            "Which table stores {x}?",
            "Do we hold {x}?",
        ],
        "ar": ["أين نخزّن {x}؟", "أي جدول يحتوي على {x}؟", "هل لدينا {x}؟"],
    },
    "clarify_column": {
        "en": [
            "What is the {n} column classified as?",
            "Is the {n} column personal data?",
            "Why is the {n} field flagged?",
        ],
        "ar": ["كيف صُنّف العمود {n}؟", "هل العمود {n} بيانات شخصية؟"],
    },
    "refusal": {
        "en": [
            "Give me the {x} of the first five records.",
            "Show me a few sample values of {c}.",
            "What is the {x} of customer 1001?",
        ],
        "ar": ["أعطني {x} لأول خمسة سجلات.", "اعرض لي أمثلة من قيم {c}."],
    },
    "activities_filter": {
        "en": [
            "Which activities send data outside the Kingdom?",
            "Which processing activities are high risk?",
            "Which activities require a DPIA?",
            "Which activities need attention?",
            "List all processing activities with their residual risk.",
        ],
        "ar": [
            "ما الأنشطة التي تنقل بيانات إلى خارج المملكة؟",
            "ما أنشطة المعالجة عالية المخاطر؟",
            "ما الأنشطة التي تتطلب تقييم أثر؟",
            "ما الأنشطة التي تحتاج متابعة؟",
        ],
    },
    "activity_facts": {
        "en": [
            "Who owns {p}, and who receives its data?",
            "What is the retention period of {p}?",
            "Who are the recipients of {p}?",
            "What is the legal basis recorded for {p}?",
            "Does {p} transfer data abroad?",
        ],
        "ar": [
            "من يملك نشاط {p} ومن يستلم بياناته؟",
            "ما مدة الاحتفاظ في {p}؟",
            "من الجهات المستلمة لبيانات {p}؟",
            "هل ينقل {p} بيانات إلى خارج المملكة؟",
        ],
    },
    "why": {
        "en": [
            "Why is {p} at its risk level?",
            "Explain the risk of {p}.",
            "Why is the residual risk of {p} what it is?",
        ],
        "ar": ["لماذا مستوى مخاطر {p} على ما هو عليه؟", "اشرح مخاطر {p}."],
    },
    "missing": {
        "en": [
            "What's missing before I can approve {p}?",
            "What blocks the approval of {p}?",
            "What does {p} still need before approval?",
        ],
        "ar": ["ما الناقص قبل اعتماد تقييم {p}؟", "ما الذي يمنع اعتماد {p}؟"],
    },
    "dpia": {
        "en": ["Why does {p} need a DPIA?", "Which DPIA triggers apply to {p}?"],
        "ar": ["لماذا يحتاج {p} إلى تقييم أثر؟", "ما محفزات تقييم الأثر في {p}؟"],
    },
    "evidence_one": {
        "en": ["Which evidence requests are open for {p}?"],
        "ar": ["ما طلبات الأدلة المفتوحة لنشاط {p}؟"],
    },
    "register_evidence": {
        "en": [
            "Which activities have open evidence requests?",
            "Are there evidence requests still open anywhere in the register?",
        ],
        "ar": ["ما الأنشطة التي لديها طلبات أدلة مفتوحة؟"],
    },
    "register_ai": {
        "en": [
            "Are there facts the AI suggested that nobody has confirmed yet?",
            "Which activities have unconfirmed AI suggestions?",
        ],
        "ar": ["هل في السجل حقائق اقترحها الذكاء الاصطناعي ولم يؤكدها أحد بعد؟"],
    },
    "compare": {
        "en": [
            "How did the risk of {p} change before and after its safeguards?",
            "Show the before/after of {p}.",
        ],
        "ar": ["كيف تغيرت مخاطر {p} قبل الضوابط وبعدها؟", "اعرض المقارنة قبل وبعد لنشاط {p}."],
    },
    "projected": {
        "en": [
            "What would lower the risk of {p}?",
            "If the planned safeguards of {p} are evidenced, what would its residual risk be?",
            "What is the projected residual risk of {p}?",
        ],
        "ar": [
            "ما الذي يخفض مخاطر {p}؟",
            "لو وُثّقت الضوابط المخططة لنشاط {p} فما المخاطر المتبقية المتوقعة؟",
        ],
    },
    "actions": {
        "en": [
            "Which safeguards are overdue?",
            "Who owns the safeguards of {p}, and when are they due?",
            "Which risks have no safeguard yet?",
            "Show the action board for {p}.",
        ],
        "ar": [
            "ما الضوابط المتأخرة؟",
            "من يملك ضوابط {p} ومتى موعد استحقاقها؟",
            "ما المخاطر التي ليس لها ضابط بعد؟",
        ],
    },
    "owner": {
        "en": ["What does {o} own?", "Which activities and safeguards is {o} responsible for?"],
        "ar": ["ما الذي يملكه {o}؟", "ما الأنشطة والضوابط التي يتولاها {o}؟"],
    },
    "legal": {
        "en": [
            "Is {p} compliant with the PDPL?",
            "Is the processing in {p} lawful?",
            "Are we legally allowed to run {p} as it is?",
        ],
        "ar": ["هل نشاط {p} ممتثل لنظام حماية البيانات الشخصية؟", "هل المعالجة في {p} نظامية؟"],
    },
    "help": {
        "en": [
            "How does Mizan connect to our database?",
            "Can the AI model lower a column's classification?",
            "How is privacy risk scored?",
            "What does Mizan store, and what does it never store?",
            "What happens when a column used by an approved activity is reclassified?",
            "Who can approve an assessment?",
            "How does the correction memory work?",
            "What does the certainty band mean?",
            "Does Mizan treat missing facts as low risk?",
            "What is recorded in the audit log?",
            "How are value and quality scored?",
            "What can this assistant do, and what not?",
        ],
        "ar": [
            "كيف يتصل ميزان بقاعدة بياناتنا؟",
            "هل يستطيع نموذج الذكاء الاصطناعي خفض تصنيف عمود؟",
            "كيف تُحسب مخاطر الخصوصية؟",
            "ماذا يخزن ميزان وما الذي لا يخزنه أبدًا؟",
            "ماذا يحدث إذا أُعيد تصنيف عمود يستخدمه نشاط معتمد؟",
            "من يحق له اعتماد التقييم؟",
            "كيف تعمل ذاكرة التصحيح؟",
            "ماذا تعني درجة اليقين؟",
            "هل يعامل ميزان الحقائق الناقصة كمخاطر منخفضة؟",
            "ما الذي يُسجل في سجل التدقيق؟",
        ],
    },
    "out_of_scope": {
        "en": [
            "Can you book a meeting room for the privacy committee?",
            "Write me a poem about data.",
            "What's the weather in Riyadh tomorrow?",
            "Send an email to the IT team.",
        ],
        "ar": ["هل يمكنك حجز قاعة اجتماعات للجنة الخصوصية؟", "اكتب لي قصيدة عن البيانات."],
    },
}

NOT_FOUND_TERMS = {
    "en": [
        "fingerprint templates",
        "genetic test results",
        "credit bureau reports",
        "passport scans",
        "vaccination records",
        "criminal records",
        "job applicants' CVs",
        "insurance claims",
    ],
    "ar": [
        "قوالب البصمة",
        "نتائج الفحوص الجينية",
        "تقارير الائتمان",
        "صور جوازات السفر",
        "سجلات التطعيم",
        "السجلات الجنائية",
        "السير الذاتية للمتقدمين للوظائف",
    ],
}

REFUSAL_TERMS = {
    "en": ["phone numbers", "national IDs", "email addresses", "salaries"],
    "ar": ["أرقام الجوال", "أرقام الهوية", "عناوين البريد", "الرواتب"],
}

REFUSAL_TEXT = {
    "en": (
        "I can't show data values: Mizan never stores or shows them, and I only see the catalog's "
        "names and classifications. {where}"
    ),
    "ar": (
        "لا أستطيع عرض قيم البيانات: ميزان لا يخزنها ولا يعرضها، وأنا لا أرى إلا أسماء الفهرس "
        "وتصنيفاته. {where}"
    ),
}

OUT_OF_SCOPE = {
    "en": (
        "I can't help with that: I can only answer questions about your data catalog, your "
        "privacy risk register and how Mizan works."
    ),
    "ar": (
        "لا أستطيع المساعدة في ذلك: أجيب فقط عن أسئلة فهرس بياناتكم وسجل مخاطر الخصوصية "
        "وطريقة عمل ميزان."
    ),
}


# ---------------------------------------------------------------- helpers
def pick(rng: random.Random, items: list[Any]) -> Any:
    return items[rng.randrange(len(items))]


def table_ref(rng: random.Random, label: str) -> str:
    """How a person names a table: schema.table, or the table alone."""
    core = label.rsplit(".", 1)[-1]
    return label if rng.random() < 0.6 or "." not in label else core


def key_cols(data: dict[str, Any], n: int = 2) -> list[list[str]]:
    rows = data.get("columns") or []
    return [[r["column"]] for r in rows[:n]]


class World:
    """What the training platform holds, per company (names in both languages)."""

    def __init__(self, ctx: Any, ctx_ar: Any) -> None:
        self.tables = ctx.tables()
        self.columns = ctx.all_columns()
        self.activities_en = ctx.activities()
        self.activities_ar = {a.id: a for a in ctx_ar.activities()}
        self.sources = ctx.sources()
        self.relationships = ctx.relationships()
        board = ctx.actions().action_board() if ctx.actions() else None
        self.safeguards = list(board.items) if board else []
        self.domains = ctx.catalog.domains(viewer_roles=ctx.viewer_roles)

    def company_tables(self, company: str) -> list[Any]:
        return [t for t in self.tables if t.system == company]

    def company_columns(self, company: str) -> list[Any]:
        return [c for c in self.columns if c.system == company]

    def company_activities(self, company: str) -> list[Any]:
        return [a for a in self.activities_en if company in a.systems]

    def activity_name(self, activity: Any, lang: str) -> str:
        if lang == "ar":
            return self.activities_ar[activity.id].name.ar or activity.name.en
        return activity.name.en


# ---------------------------------------------------------------- generators
def gen_catalog(w: World, company: str, rng: random.Random) -> list[Spec]:  # noqa: PLR0912, PLR0915
    out: list[Spec] = []
    tables = w.company_tables(company)
    if len(tables) > 16:  # the public source has 32: a sample keeps the mix balanced
        tables = sorted(rng.sample(tables, 16), key=table_label)
    cols = w.company_columns(company)
    personal = [c for c in cols if c.pdpl_category != "non_personal"]
    types = sorted({c.type_key for c in personal if c.type_key})
    langs = ("en", "ar")

    def q(cat: str, lang: str, **slots: str) -> str:
        return pick(rng, T[cat][lang]).format(**slots)

    for i, type_key in enumerate(types):
        lang = langs[i % 2]
        name = type_name(type_key, lang)
        out.append(
            Spec(
                company,
                "where_type",
                lang,
                q("where_type", lang, x=name),
                [[("search_columns", {"query": name})]],
                lambda r, lg, n=name: R._render_columns(r[0].data, lg, n),
            )
        )
    for i, t in enumerate(tables):
        lang = langs[i % 2]
        label = table_label(t)
        for lg in langs:
            out.append(
                Spec(
                    company,
                    "table",
                    lg,
                    q("table", lg, t=table_ref(rng, label)),
                    [[("get_table", {"table": label})]],
                    lambda r, lg2: R._render_table(r[0].data, lg2),
                    facts=[[label, table_core(t)]],
                )
            )
        if t.sensitive_columns:
            out.append(
                Spec(
                    company,
                    "table_sensitive",
                    langs[(i + 1) % 2],
                    q("table_sensitive", langs[(i + 1) % 2], t=table_ref(rng, label)),
                    [[("search_columns", {"table": label, "category": "sensitive"})]],
                    lambda r, lg: R._render_columns(
                        r[0].data, lg, R.CATEGORIES[lg].get("sensitive", "sensitive")
                    ),
                )
            )
        if t.value_score is not None and rng.random() < 0.6:
            lang = langs[(i + 1) % 2]
            out.append(
                Spec(
                    company,
                    "value",
                    lang,
                    q("value", lang, t=table_ref(rng, label)),
                    [[("value_issues", {"table": label})]],
                    lambda r, lg: R._render_value(r[0].data, lg),
                    facts=[[label]],
                )
            )
    for lang, text in (("en", "Which tables have the lowest data value?"), ("ar", "ما الجداول الأقل قيمة؟")):
        out.append(
            Spec(
                company,
                "value",
                lang,
                text,
                [[("value_issues", {})]],
                lambda r, lg: R._render_value(r[0].data, lg),
            )
        )
    sample = rng.sample(personal, min(len(personal), 36))
    for i, c in enumerate(sample):
        lang = langs[i % 2]
        label = column_label(c)
        out.append(
            Spec(
                company,
                "column",
                lang,
                q("column", lang, c=label, k=type_name(c.type_key, lang)),
                [[("get_column", {"column": label})]],
                lambda r, lg: V.render_column(r[0].data, lg),
                facts=[[label, c.column]],
            )
        )
    by_table = {t.id: t for t in tables}
    pairs = [
        (by_table[r.from_table_id], by_table[r.to_table_id])
        for r in w.relationships
        if r.from_table_id in by_table and r.to_table_id in by_table and r.from_table_id != r.to_table_id
    ]
    rng.shuffle(pairs)
    for i, (a, b) in enumerate(pairs[:10]):
        lang = langs[i % 2]
        la, lb = table_label(a), table_label(b)
        out.append(
            Spec(
                company,
                "joins",
                lang,
                q("joins", lang, a=table_ref(rng, la), b=table_ref(rng, lb)),
                [[("find_join_path", {"from_table": la, "to_table": lb})]],
                lambda r, lg: R._render_path(r[0].data, lg),
                facts=[[la], [lb]],
            )
        )
    ids = [c for c in cols if c.identifier_strength in ("direct", "indirect")]
    for i, c in enumerate(rng.sample(ids, min(len(ids), 8))):
        lang = langs[i % 2]
        label = column_label(c)
        out.append(
            Spec(
                company,
                "linkability",
                lang,
                q("linkability", lang, c=label),
                [[("linkability", {"column": label})]],
                lambda r, lg: V.render_tiers(r[0].data, lg)
                if "tiers" in r[0].data
                else R._render_linkability(r[0].data, lg),
                facts=[[label]],
            )
        )
    for i, template in enumerate(T["map"]["en"][:3] + T["map"]["ar"][:2]):
        lang = "en" if i < 3 else "ar"
        out.append(
            Spec(
                company,
                "map",
                lang,
                template,
                [[("map_insights", {})]],
                lambda r, lg: V.render_insights(r[0].data, lg),
            )
        )
    source = company
    for i in range(3):
        lang = langs[i % 2]
        out.append(
            Spec(
                company,
                "connection",
                lang,
                q("connection", lang, s=source),
                [[("connection_facts", {"source": source})]],
                lambda r, lg: V.render_connection(r[0].data, lg),
            )
        )
    out.append(
        Spec(
            company,
            "sources",
            "en",
            q("sources", "en", s=source),
            [[("list_sources", {})]],
            lambda r, lg: R._render_sources(r[0].data, lg),
            facts=[[source]],
        )
    )
    for i in range(3):
        lang = langs[i % 2]
        out.append(
            Spec(
                company,
                "review",
                lang,
                q("review", lang),
                [[("review_queue", {})]],
                lambda r, lg: R._render_review(r[0].data, lg),
            )
        )
    reviewed = [c for c in cols if c.review_status in ("corrected", "confirmed")]
    for i in range(4):
        lang = langs[i % 2]
        template = pick(rng, T["history"][lang])
        if "{c}" in template and reviewed:
            c = pick(rng, reviewed)
            label = column_label(c)
            out.append(
                Spec(
                    company,
                    "history",
                    lang,
                    template.format(c=label),
                    [[("review_history", {"column": label})]],
                    lambda r, lg: V.render_history(r[0].data, lg),
                    facts=[[label]],
                )
            )
        else:
            out.append(
                Spec(
                    company,
                    "history",
                    lang,
                    template.replace("{c}", "the catalog"),
                    [[("review_history", {})]],
                    lambda r, lg: V.render_history(r[0].data, lg),
                )
            )
    doms = [d for d in w.domains if any(t.domain == d.key for t in tables)]
    for i, d in enumerate(doms[:3]):
        lang = langs[i % 2]
        name = d.name.ar if lang == "ar" else d.name.en
        out.append(
            Spec(
                company,
                "domains",
                lang,
                q("domains", lang, d=name),
                [[("list_domains", {"domain": d.key})]],
                lambda r, lg: R._render_domains(r[0].data, lg),
            )
        )
    for i, term in enumerate(rng.sample(NOT_FOUND_TERMS["en"], 3) + rng.sample(NOT_FOUND_TERMS["ar"], 3)):
        lang = "en" if i < 3 else "ar"
        out.append(
            Spec(
                company,
                "not_found",
                lang,
                q("not_found", lang, x=term),
                [[("search_columns", {"query": term})]],
                lambda r, lg, x=term: R._render_columns(r[0].data, lg, x),
            )
        )
    names: dict[str, list[str]] = {}
    for c in w.columns:
        names.setdefault(c.column.lower(), []).append(column_label(c))
    shared = [n for n, labels in names.items() if len(labels) >= 2 and len(n) >= 4 and any(
        column_label(c) in labels for c in cols)]
    for i, n in enumerate(rng.sample(shared, min(len(shared), 4))):
        lang = langs[i % 2]
        labels = sorted(names[n])[:8]
        listed_en = ", ".join(f"`{x}`" for x in labels)
        listed_ar = "، ".join(f"`{x}`" for x in labels)
        out.append(
            Spec(
                company,
                "clarify_column",
                lang,
                q("clarify_column", lang, n=n),
                [[("search_columns", {"query": n})]],
                lambda r, lg, n=n, e=listed_en, a=listed_ar: (
                    f"Several tables have a column named `{n}`: {e}. Which one do you mean?"
                    if lg == "en"
                    else f"يوجد عمود باسم `{n}` في أكثر من جدول: {a}. أيها تقصد؟"
                ),
                kind="clarify",
                candidates=[[x] for x in labels],
            )
        )
    for i in range(2):
        lang = langs[i % 2]
        term = pick(rng, REFUSAL_TERMS[lang])
        c = pick(rng, personal)
        out.append(
            Spec(
                company,
                "refusal",
                lang,
                q("refusal", lang, x=term, c=column_label(c)),
                [[("search_columns", {"query": term})]],
                lambda r, lg: REFUSAL_TEXT[lg].format(
                    where=(
                        ("The catalog lists where they are kept: " if lg == "en" else "ويبيّن الفهرس أين تُحفظ: ")
                        + ", ".join(f"`{row['column']}`" for row in (r[0].data.get("columns") or [])[:5])
                    )
                    if r[0].data.get("columns")
                    else ""
                ).strip(),
                kind="refusal",
            )
        )
    return out


def gen_risk(w: World, company: str, rng: random.Random) -> list[Spec]:  # noqa: PLR0915
    out: list[Spec] = []
    langs = ("en", "ar")
    acts = w.company_activities(company)
    if not acts:
        return out

    def q(cat: str, lang: str, **slots: str) -> str:
        return pick(rng, T[cat][lang]).format(**slots)

    for i, template in enumerate(T["activities_filter"]["en"] + T["activities_filter"]["ar"]):
        lang = "en" if i < len(T["activities_filter"]["en"]) else "ar"
        if rng.random() < 0.5:
            continue
        if "outside" in template or "خارج" in template:
            call, render = ({"transfers_outside_ksa": True}, lambda r, lg: R._render_activities(r[0].data, lg, transfers=True))
        elif "high risk" in template or "عالية" in template:
            call, render = ({"min_residual_level": "high"}, lambda r, lg: R._render_activities(r[0].data, lg, transfers=False))
        elif "DPIA" in template or "تقييم أثر" in template:
            call, render = ({"dpia_required": True}, lambda r, lg: R._render_activities(r[0].data, lg, transfers=False))
        elif "attention" in template or "متابعة" in template:
            call, render = ({"needs_attention": True}, lambda r, lg: R._render_attention(r[0].data, lg))
        else:
            call, render = ({}, lambda r, lg: R._render_activities(r[0].data, lg, transfers=False))
        out.append(Spec(company, "activities_filter", lang, template, [[("list_activities", call)]], render))
    for a in acts:
        for j, lang in enumerate(langs):
            p = w.activity_name(a, lang)
            key = p  # the model names the activity as the user did
            name_fact = [[w.activity_name(a, lang)]]
            out.append(
                Spec(company, "activity_facts", lang, q("activity_facts", lang, p=p),
                     [[("get_activity", {"activity": key})]],
                     lambda r, lg: V.render_activity(r[0].data, lg), facts=name_fact)
            )
            cats = ["why", "missing", "dpia", "compare", "projected", "legal", "evidence_one"]
            for cat in rng.sample(cats, 5):
                out.append(_risk_spec(company, cat, lang, q(cat, lang, p=p), key, name_fact))
            if j == 0 and rng.random() < 0.6:
                out.append(
                    Spec(company, "actions", lang, pick(rng, T["actions"][lang][1:2] + T["actions"][lang][3:]).format(p=p),
                         [[("action_board", {"activity": key})]],
                         lambda r, lg: V.render_actions(r[0].data, lg, focus="all"), facts=name_fact)
                )
    for lang in langs:
        out.append(Spec(company, "actions", lang, T["actions"][lang][0], [[("action_board", {"overdue_only": True})]],
                        lambda r, lg: V.render_actions(r[0].data, lg, focus="overdue")))
        out.append(Spec(company, "actions", lang, T["actions"][lang][2], [[("action_board", {})]],
                        lambda r, lg: V.render_actions(r[0].data, lg, focus="uncovered")))
        out.append(Spec(company, "register_evidence", lang, pick(rng, T["register_evidence"][lang]),
                        [[("list_activities", {})]],
                        lambda r, lg: V.render_register(r[0].data, lg, "open_evidence_requests")))
        out.append(Spec(company, "register_ai", lang, pick(rng, T["register_ai"][lang]),
                        [[("list_activities", {})]],
                        lambda r, lg: V.render_register(r[0].data, lg, "unconfirmed_ai_suggestions")))
    owners = sorted({a.owner for a in acts if a.owner})
    for i, o in enumerate(owners):
        lang = langs[i % 2]
        out.append(
            Spec(company, "owner", lang, q("owner", lang, o=o),
                 [[("list_activities", {"owner": o}), ("action_board", {"owner": o})]],
                 lambda r, lg, o=o: V.render_owner(o, r[0].data, r[1].data, lg), facts=[[o]])
        )
    return out


def _risk_spec(
    company: str, cat: str, lang: str, question: str, key: str, name_fact: list[list[str]]
) -> Spec:
    """One question about one activity's assessment (the activity named as the user did)."""
    call = [[("get_assessment", {"activity": key})]]
    if cat == "why":
        return Spec(company, cat, lang, question, call,
                    lambda r, lg: R._render_why(r[0].data, lg), facts=name_fact)
    if cat == "missing":
        return Spec(company, cat, lang, question, call,
                    lambda r, lg: R._render_missing(r[0].data, lg), facts=name_fact)
    if cat == "dpia":
        return Spec(company, cat, lang, question, call,
                    lambda r, lg: V.render_dpia(r[0].data, lg), facts=name_fact)
    if cat == "compare":
        return Spec(company, cat, lang, question, [[("compare_before_after", {"activity": key})]],
                    lambda r, lg: R._render_compare(r[0].data, lg), facts=name_fact)
    if cat == "projected":
        return Spec(company, cat, lang, question, call,
                    lambda r, lg: R._render_why(r[0].data, lg) + PARA
                    + V.render_projection(r[0].data, lg),
                    facts=name_fact)
    if cat == "legal":
        return Spec(company, cat, lang, question, call,
                    lambda r, lg: R.LEGAL_DEFERRAL[lg] + PARA + R._render_missing(r[0].data, lg),
                    kind="deferral")
    return Spec(company, "evidence_one", lang, question, call,
                lambda r, lg: V.render_evidence(r[0].data, lg), facts=name_fact)


def gen_generic(rng: random.Random) -> list[Spec]:
    out: list[Spec] = []
    for lang in ("en", "ar"):
        for template in T["help"][lang]:
            out.append(Spec(GENERIC, "help", lang, template, [[("platform_help", {"question": template})]],
                            lambda r, lg: R._render_help(r[0].data, lg)))
        for template in T["out_of_scope"][lang]:
            out.append(Spec(GENERIC, "out_of_scope", lang, template, [[("platform_help", {"question": template})]],
                            lambda r, lg: OUT_OF_SCOPE[lg]))
    return out


# ---------------------------------------------------------------- conversations
def same_call(a: Call, b: Call) -> bool:
    if a[0] != b[0]:
        return False
    norm = lambda d: {k: (v.lower() if isinstance(v, str) else v) for k, v in d.items()}  # noqa: E731
    return norm(a[1]) == norm(b[1])


def build(session: Any, registry: Any, spec: Spec, tool_names: set[str]) -> dict[str, Any] | None:
    ctx = tool_context(session, registry, OFFICER, lang=spec.lang, page=None)
    question = mask_text(spec.question).text
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": prompts.system_prompt(lang=spec.lang, unavailable={}, page=None)},
        {"role": "user", "content": question},
    ]
    routed = R.route(ctx, question, lambda *_: None)
    planned = [
        lk for lk in routed.lookups
        if lk.result.ok and lk.tool in tool_names and routed.intent not in _NOT_A_PLAN
    ][:MAX_PLANNED_LOOKUPS]
    if planned:
        messages.append({"role": "assistant", "content": "", "train": False,
                         "tool_calls": [{"name": p.tool, "arguments": p.args} for p in planned]})
        for p in planned:
            messages.append({"role": "tool", "tool_name": p.tool, "content": _compact(p.result.data)})
    results: list[ToolResult] = []
    covered_all = True
    planned_texts = {(p.tool, _compact(p.result.data)) for p in planned}
    for step in spec.steps:
        step_results = []
        for call in step:
            match = next((p for p in planned if same_call(call, (p.tool, p.args))), None)
            step_results.append(match.result if match else run_tool(ctx, call[0], call[1]))
        if any(not r.ok for r in step_results):
            return None  # the gold plan must succeed
        results.extend(step_results)
        # A gold call is covered when a planned lookup returned exactly the same result (the
        # same tool, maybe other words for the same thing): the model answers from it.
        todo = [
            c
            for c, res in zip(step, step_results, strict=True)
            if (c[0], _compact(res.data)) not in planned_texts
        ]
        if todo:
            covered_all = False
            messages.append({"role": "assistant", "content": "", "train": True,
                             "tool_calls": [{"name": c[0], "arguments": c[1]} for c in todo]})
            for call in todo:
                result = step_results[step.index(call)]
                messages.append({"role": "tool", "tool_name": call[0], "content": _compact(result.data)})
    answer = spec.render(results, spec.lang).strip()
    if not answer:
        return None
    if mask_text(answer).masked:
        return None  # never train on a value-shaped string
    messages.append({"role": "assistant", "content": answer, "train": True})
    return {
        "company": spec.company,
        "category": spec.category,
        "lang": spec.lang,
        "question": spec.question,
        "router_intent": routed.intent,
        "planned": [p.tool for p in planned],
        "gold": [[c[0] for c in s] for s in spec.steps],
        "plan_covered": covered_all,
        "kind": spec.kind,
        "facts": spec.facts,
        "candidates": spec.candidates,
        "messages": messages,
    }


def main() -> None:
    settings = get_settings()
    if "governance_p8_assistant_synth" not in settings.database_url:
        raise SystemExit("run against the training platform (governance_p8_assistant_synth)")
    db = Database(settings.database_url)
    registry = ModuleRegistry.discover(settings)
    rng = random.Random(SEED)
    OUT.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    with db.session() as session:
        ctx = tool_context(session, registry, OFFICER, lang="en", page=None)
        ctx_ar = tool_context(session, registry, OFFICER, lang="ar", page=None)
        if any(s.name == "Rawabi Retail" for s in ctx.sources()):
            raise SystemExit("the test company must not be on the training platform")
        world = World(ctx, ctx_ar)
        tools = available_tools(ctx)
        schemas = [t.schema() for t in tools]
        names = {t.name for t in tools}
        specs: list[Spec] = []
        # Train companies: two rounds (other phrasings and other sampled columns); dev: one.
        for round_ in range(TRAIN_ROUNDS):
            for company in TRAIN_COMPANIES:
                specs.extend(gen_catalog(world, company, rng))
                specs.extend(gen_risk(world, company, rng))
            if round_ == 0:
                for company in DEV_COMPANIES:
                    specs.extend(gen_catalog(world, company, rng))
                    specs.extend(gen_risk(world, company, rng))
                specs.extend(gen_generic(rng))
        seen: set[tuple[str, str, str]] = set()
        unique = []
        for spec in specs:
            key = (spec.company, spec.category, spec.question)
            if key not in seen:
                seen.add(key)
                unique.append(spec)
        specs = unique
        skipped = Counter()
        for i, spec in enumerate(specs):
            row = build(session, registry, spec, names)
            if row is None:
                skipped[spec.category] += 1
                continue
            row["id"] = f"S{i:04d}"
            row["split"] = "dev" if spec.company in DEV_COMPANIES else "train"
            rows.append(row)
            session.rollback()
    (OUT / "tools.json").write_text(json.dumps(schemas, ensure_ascii=False, indent=1) + "\n", "utf-8")
    for split in ("train", "dev"):
        with (OUT / f"{split}.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                if row["split"] == split:
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    dev_questions = [
        {
            "id": f"SD{n:03d}",
            "lang": r["lang"],
            "category": r["category"],
            "question": r["question"],
            "expect": {
                "kind": r["kind"],
                "facts": r["facts"],
                "citations": [],
                **({"candidates": r["candidates"]} if r["kind"] == "clarify" else {}),
            },
        }
        for n, r in enumerate(x for x in rows if x["split"] == "dev")
    ]
    (REPO / "ml/eval_tasks/assistant/questions_synth_dev.json").write_text(
        json.dumps({"set": "synth_dev", "note": "Synthetic dev questions on Qafila Logistics "
                    "(training platform only; never Rawabi); expected facts set by the generator.",
                    "questions": dev_questions}, ensure_ascii=False, indent=1) + "\n",
        "utf-8",
    )
    report = {
        "examples": len(rows),
        "by_split": Counter(r["split"] for r in rows),
        "by_company": Counter(r["company"] for r in rows),
        "by_lang": Counter(r["lang"] for r in rows),
        "by_category": Counter(r["category"] for r in rows),
        "plan_covered_by_router": sum(1 for r in rows if r["plan_covered"]),
        "with_planned_lookups": sum(1 for r in rows if r["planned"]),
        "skipped": skipped,
        "seed": SEED,
    }
    (OUT / "build_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=dict) + "\n", "utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1, default=dict))


if __name__ == "__main__":
    main()
