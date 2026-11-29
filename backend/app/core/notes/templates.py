"""The deterministic template note: what a draft says when no model answers.

Built only from the structured facts (`DraftFacts.data`), in Arabic and English, with the same
three parts as a model draft. Every name and number it uses comes from the facts, so it always
passes the guards (a test checks this).
"""

from __future__ import annotations

from typing import Any

from app.core.notes.facts import DraftFacts
from app.core.notes.guards import states_legal_conclusion

# Labels of data/taxonomy/classification-taxonomy.json (a test keeps them equal).
PDPL = {
    "non_personal": {"en": "Non-personal", "ar": "غير شخصية"},
    "personal": {"en": "Personal data", "ar": "بيانات شخصية"},
    "sensitive": {"en": "Sensitive personal data", "ar": "بيانات شخصية حساسة"},
}
NDMO = {
    "public": {"en": "Public", "ar": "عام"},
    "confidential": {"en": "Confidential", "ar": "مقيد"},
    "secret": {"en": "Secret", "ar": "سري"},
    "top_secret": {"en": "Top Secret", "ar": "سري للغاية"},
}
RISK = {
    "low": {"en": "low", "ar": "منخفض"},
    "medium": {"en": "medium", "ar": "متوسط"},
    "high": {"en": "high", "ar": "مرتفع"},
    "very_high": {"en": "very high", "ar": "مرتفع جدًا"},
}
STATUS = {
    "draft": {"en": "draft", "ar": "مسودة"},
    "incomplete": {"en": "incomplete", "ar": "غير مكتمل"},
    "in_review": {"en": "in review", "ar": "قيد المراجعة"},
    "approved": {"en": "approved", "ar": "معتمد"},
    "stale": {"en": "approval out of date", "ar": "اعتماد يحتاج إلى تجديد"},
}
SUBJECTS = {
    "customer": {"en": "customers", "ar": "العملاء"},
    "employee": {"en": "employees", "ar": "الموظفين"},
    "supplier": {"en": "suppliers", "ar": "الموردين"},
    "patient": {"en": "patients", "ar": "المرضى"},
    "student": {"en": "students", "ar": "الطلاب"},
}

_HEADINGS: dict[str, dict[str, str]] = {
    "ar": {
        "about_holds": "ما يحتويه",
        "about_does": "ما يقوم به",
        "points": "نقاط خصوصية تستحق الانتباه",
        "questions": "أسئلة مفتوحة للمالك",
    },
    "en": {
        "about_holds": "What it holds",
        "about_does": "What it does",
        "points": "Privacy points worth attention",
        "questions": "Open questions for the owner",
    },
}
MAX_NAMES = 6


def headings(facts_key: str, lang: str) -> dict[str, str]:
    h = _HEADINGS[lang]
    about = h["about_does"] if facts_key.startswith("risk.") else h["about_holds"]
    return {"about": about, "points": h["points"], "questions": h["questions"]}


def _label(table: dict[str, dict[str, str]], key: str | None, lang: str) -> str:
    if not key:
        return "—"
    return table.get(key, {}).get(lang, key)


def _names(values: list[str], lang: str) -> str:
    shown = [v for v in values if v][:MAX_NAMES]
    joined = "، ".join(shown) if lang == "ar" else ", ".join(shown)
    more = len([v for v in values if v]) > MAX_NAMES
    return joined + ("، وغيرها" if lang == "ar" else ", and others") * more


def _l10n(value: Any, lang: str) -> str:
    if isinstance(value, dict):
        return str(value.get(lang) or value.get("en") or "")
    return str(value or "")


def _pick(lang: str, ar: str, en: str) -> str:
    return ar if lang == "ar" else en


# ------------------------------------------------------------------ catalog


def _column_split(personal: int, sensitive: int, lang: str) -> str:
    """ ", 3 personal and 1 sensitive" without saying "0" (reads badly in both languages)."""
    if not personal:
        return _pick(lang, "، وليس بينها عمود شخصي", ", none of them personal")
    if not sensitive:
        return _pick(
            lang,
            f"، منها {personal} شخصية وليس بينها عمود حساس",
            f": {personal} personal and none sensitive",
        )
    return _pick(
        lang,
        f"، منها {personal} شخصية و{sensitive} حساسة",
        f": {personal} personal and {sensitive} sensitive",
    )


def _table(data: dict[str, Any], lang: str) -> dict[str, Any]:
    table, columns = data["table"], data["columns"]
    q, system = data["qualified"], table["system"]
    total, personal, sensitive = (
        table["column_count"],
        table["personal_columns"],
        table["sensitive_columns"],
    )
    subject = SUBJECTS.get(table.get("subject") or "")
    domain = data.get("domain")
    split = _column_split(personal, sensitive, lang)
    about = _pick(
        lang,
        f"يضم الجدول {q} في النظام {system} أعمدةً عددها {total}{split}.",
        f"The table {q} in the {system} system has {total} columns{split}.",
    )
    if subject:
        about += _pick(
            lang,
            f" تصف صفوفه بيانات {subject['ar']}.",
            f" Its rows describe {subject['en']}.",
        )
    if domain:
        about += _pick(
            lang,
            f" ينتمي إلى نطاق {_l10n(domain['name'], 'ar')}.",
            f" It belongs to the {_l10n(domain['name'], 'en')} domain.",
        )
    points: list[str] = []
    sensitive_cols = [c["column"] for c in columns if c["pdpl_category"] == "sensitive"]
    direct = [c["column"] for c in columns if c.get("identifier_strength") == "direct"]
    if sensitive_cols:
        points.append(
            _pick(
                lang,
                f"أعمدة حساسة: {_names(sensitive_cols, lang)}.",
                f"Sensitive columns: {_names(sensitive_cols, lang)}.",
            )
        )
    if direct:
        points.append(
            _pick(
                lang,
                f"معرّفات مباشرة للأشخاص: {_names(direct, lang)}.",
                f"Direct identifiers of people: {_names(direct, lang)}.",
            )
        )
    linked = sorted(
        {r["to_table"] for r in data["relationships"] if r["to_table"] != table["table"]}
        | {r["from_table"] for r in data["relationships"] if r["from_table"] != table["table"]}
    )
    if linked and personal:
        points.append(
            _pick(
                lang,
                f"يرتبط بالجداول {_names(linked, lang)}، فيمكن جمع بياناته الشخصية مع بياناتها.",
                f"It joins to {_names(linked, lang)}, so its personal data can be combined "
                "with theirs.",
            )
        )
    if table["pending_review"]:
        points.append(
            _pick(
                lang,
                f"عدد التصنيفات التي ما زالت بانتظار المراجعة: {table['pending_review']}.",
                f"{table['pending_review']} classifications still await review.",
            )
        )
    points.append(
        _pick(
            lang,
            f"أعلى تصنيف: {_label(PDPL, table['pdpl_max'], 'ar')}، "
            f"ومستوى {_label(NDMO, table['ndmo_max'], 'ar')} حسب تصنيف NDMO.",
            f"Highest classification: {_label(PDPL, table['pdpl_max'], 'en')}, NDMO "
            f"{_label(NDMO, table['ndmo_max'], 'en')}.",
        )
    )
    questions: list[str] = []
    if sensitive_cols or direct:
        questions.append(
            _pick(
                lang,
                "من يحتاج إلى الوصول إلى الأعمدة الحساسة والمعرّفات، وهل الوصول مقصور عليه؟",
                "Who needs access to the sensitive and identifying columns, and is access "
                "limited to them?",
            )
        )
    if personal:
        questions.append(
            _pick(
                lang,
                "كم تُحفظ هذه الصفوف، ومتى تُحذف؟",
                "How long are these rows kept, and when are they deleted?",
            )
        )
    if not table.get("value_statement"):
        questions.append(
            _pick(
                lang,
                "ما القيمة التي يقدمها هذا الجدول للعمل؟",
                "What business value does this table serve?",
            )
        )
    elif table["pending_review"]:
        questions.append(
            _pick(
                lang,
                "هل التصنيفات المقترحة للأعمدة المعلّقة صحيحة؟",
                "Are the suggested classifications of the pending columns correct?",
            )
        )
    return {"about": about, "points": points[:4], "questions": questions[:3]}


def _domain(data: dict[str, Any], lang: str) -> dict[str, Any]:
    domain, tables = data["domain"], data["tables"]
    name = _l10n(domain["name"], lang)
    count = len(domain["table_ids"])
    about = _pick(
        lang,
        f"يجمع نطاق «{name}» جداول عددها {count}، وفيها {domain['personal']} من الأعمدة "
        f"الشخصية و{domain['sensitive']} من الأعمدة الحساسة.",
        f'The "{name}" domain groups {count} tables with {domain["personal"]} personal and '
        f"{domain['sensitive']} sensitive columns.",
    )
    points: list[str] = []
    sensitive_tables = [t["table"] for t in tables if t["sensitive_columns"]]
    if sensitive_tables:
        points.append(
            _pick(
                lang,
                f"جداول فيها بيانات حساسة: {_names(sensitive_tables, lang)}.",
                f"Tables with sensitive data: {_names(sensitive_tables, lang)}.",
            )
        )
    if domain.get("related_keys"):
        points.append(
            _pick(
                lang,
                f"نطاقات مرتبطة: {_names(domain['related_keys'], lang)}.",
                f"Related domains: {_names(domain['related_keys'], lang)}.",
            )
        )
    if domain.get("basis") == "ai_suggested":
        points.append(
            _pick(
                lang,
                "هذا التجميع اقتراح آلي لم يُعتمد بعد.",
                "This grouping is an AI suggestion that is not confirmed yet.",
            )
        )
    questions = [
        _pick(
            lang,
            "من يملك هذا النطاق ويقرر من يصل إليه؟",
            "Who owns this domain and decides who may access it?",
        )
    ]
    if sensitive_tables:
        questions.append(
            _pick(
                lang,
                "هل ينبغي فصل الجداول الحساسة عن بقية النطاق في الصلاحيات؟",
                "Should access to the sensitive tables be separated from the rest of the domain?",
            )
        )
    return {"about": about, "points": points[:4], "questions": questions[:3]}


def _source(data: dict[str, Any], lang: str) -> dict[str, Any]:
    source, tables = data["source"], data["tables"]
    about = _pick(
        lang,
        f"يضم المصدر {source['name']} ({source['kind']}) جداول عددها {source['tables']} "
        f"وأعمدة عددها {source['columns']}، منها {source['personal']} شخصية "
        f"و{source['sensitive']} حساسة.",
        f"The source {source['name']} ({source['kind']}) holds {source['tables']} tables and "
        f"{source['columns']} columns: {source['personal']} personal and {source['sensitive']} "
        "sensitive.",
    )
    points: list[str] = []
    top = [t["table"] for t in tables if t["sensitive_columns"]]
    if top:
        points.append(
            _pick(
                lang,
                f"أكثر الجداول بيانات حساسة: {_names(top, lang)}.",
                f"Tables with the most sensitive data: {_names(top, lang)}.",
            )
        )
    if source.get("read_only") is False:
        points.append(
            _pick(
                lang,
                "الاتصال ليس للقراءة فقط، ويجب تقييد صلاحياته.",
                "The connection is not read-only; its rights should be reduced.",
            )
        )
    elif source.get("read_only") is None:
        points.append(
            _pick(
                lang,
                "لم يُتحقق بعد من أن الاتصال للقراءة فقط.",
                "Read-only access has not been verified yet.",
            )
        )
    if source["pending_review"]:
        points.append(
            _pick(
                lang,
                f"عدد التصنيفات التي ما زالت بانتظار المراجعة: {source['pending_review']}.",
                f"{source['pending_review']} classifications still await review.",
            )
        )
    questions: list[str] = []
    if not source.get("access_limits"):
        questions.append(
            _pick(
                lang,
                "من يحق له الاطلاع على نتائج هذا المصدر؟",
                "Who may see the results for this source?",
            )
        )
    if not source.get("owner"):
        questions.append(
            _pick(lang, "من مالك هذا المصدر؟", "Who owns this source?"),
        )
    questions.append(
        _pick(
            lang,
            "كم تُحفظ البيانات في هذا النظام، وكيف تُحذف؟",
            "How long is data kept in this system, and how is it deleted?",
        )
    )
    return {"about": about, "points": points[:4], "questions": questions[:3]}


# ------------------------------------------------------------------ risk


def _assessment_points(assessment: dict[str, Any], lang: str) -> list[str]:
    points: list[str] = []
    inherent, residual = assessment.get("inherent_level"), assessment.get("residual_level")
    if inherent or residual:
        points.append(
            _pick(
                lang,
                f"المخاطر المقدّرة: {_label(RISK, inherent, 'ar')} قبل الضوابط و"
                f"{_label(RISK, residual, 'ar')} بعدها.",
                f"Assessed risk: {_label(RISK, inherent, 'en')} before safeguards, "
                f"{_label(RISK, residual, 'en')} after them.",
            )
        )
    if assessment.get("dpia_required"):
        points.append(
            _pick(
                lang,
                "يلزم إعداد تقييم أثر مكتوب على حماية البيانات.",
                "A written data protection impact assessment is required.",
            )
        )
    if assessment.get("stale") or assessment.get("needs_re_review"):
        points.append(
            _pick(
                lang,
                "الاعتماد لم يعد حديثًا لأن المدخلات تغيّرت بعده.",
                "The approval is out of date because inputs changed after it.",
            )
        )
    unevidenced = [
        _l10n(m["title"], lang) for m in assessment.get("mitigations", []) if not m["evidenced"]
    ]
    if unevidenced:
        points.append(
            _pick(
                lang,
                f"ضوابط بلا دليل مرفق: {_names(unevidenced, lang)}.",
                f"Safeguards without evidence: {_names(unevidenced, lang)}.",
            )
        )
    return points


def _assessment_questions(assessment: dict[str, Any] | None, lang: str) -> list[str]:
    if assessment is None:
        return [_pick(lang, "متى سيُقيَّم هذا النشاط؟", "When will this activity be assessed?")]
    questions: list[str] = []
    if assessment.get("missing_facts"):
        missing = _names(assessment["missing_facts"], lang)
        questions.append(
            _pick(
                lang,
                f"هل يستطيع المالك الإجابة عن الحقائق الناقصة: {missing}؟",
                f"Can the owner answer the missing facts: {missing}?",
            )
        )
    planned = [m for m in assessment.get("mitigations", []) if m["status"] != "implemented"]
    if planned:
        questions.append(
            _pick(
                lang,
                "متى ستُطبَّق الضوابط المخطط لها؟",
                "When will the planned safeguards be in place?",
            )
        )
    return questions


def _activity(data: dict[str, Any], lang: str) -> dict[str, Any]:
    activity, assessment = data["activity"], data["assessment"]
    elements = activity["elements"]
    sensitive = [e["label"] for e in elements if e["pdpl_category"] == "sensitive"]
    name = _l10n(activity["name"], lang)
    about = _pick(
        lang,
        f"يعالج نشاط «{name}» عناصر بيانات شخصية عددها {len(elements)}، "
        + (f"منها {len(sensitive)} حساسة." if sensitive else "وليس بينها عنصر حساس."),
        f'The activity "{name}" processes {len(elements)} personal data elements, '
        + (f"{len(sensitive)} of them sensitive." if sensitive else "none of them sensitive."),
    )
    purpose = _l10n(activity.get("purpose"), lang)
    # Declared text is quoted only when it draws no legal conclusion (the note never does).
    if purpose and not states_legal_conclusion(purpose):
        about += _pick(lang, f" الغرض: {purpose}", f" Purpose: {purpose}")
        about += "" if about.endswith((".", "؟", "?")) else "."
    if activity.get("systems"):
        about += _pick(
            lang,
            f" الأنظمة: {_names(activity['systems'], lang)}.",
            f" Systems: {_names(activity['systems'], lang)}.",
        )
    points: list[str] = []
    if sensitive:
        points.append(
            _pick(
                lang,
                f"بيانات حساسة: {_names(sensitive, lang)}.",
                f"Sensitive data: {_names(sensitive, lang)}.",
            )
        )
    if assessment is None:
        points.append(
            _pick(lang, "لا يوجد تقييم مخاطر بعد.", "There is no risk assessment yet."),
        )
    else:
        points += _assessment_points(assessment, lang)
    if activity.get("internal_recipients"):
        points.append(
            _pick(
                lang,
                f"تُشارك داخليًا مع: {_names(activity['internal_recipients'], lang)}.",
                f"Shared internally with: {_names(activity['internal_recipients'], lang)}.",
            )
        )
    questions = _assessment_questions(assessment, lang)
    questions.append(
        _pick(
            lang,
            "كم تُحفظ هذه البيانات، وكيف تُحذف في نهاية المدة؟",
            "How long is this data kept, and how is it deleted at the end?",
        )
    )
    return {"about": about, "points": points[:4], "questions": questions[:3]}


def _assessment(data: dict[str, Any], lang: str) -> dict[str, Any]:
    assessment, activity = data["assessment"], data["activity"]
    subject = _l10n(assessment.get("name"), lang) or assessment["title"]
    status = _label(STATUS, assessment.get("status"), lang)
    about = _pick(
        lang,
        f"حالة تقييم مخاطر «{subject}»: {status}.",
        f'The risk assessment of "{subject}" is {status}.',
    )
    if activity:
        about += _pick(
            lang,
            f" يغطي عناصر بيانات شخصية عددها {len(activity['elements'])}.",
            f" It covers {len(activity['elements'])} personal data elements.",
        )
    points = _assessment_points(assessment, lang)
    risks = [_l10n(r["title"], lang) for r in assessment.get("risks", [])]
    if risks:
        points.insert(
            0,
            _pick(
                lang,
                f"المخاطر المسماة: {_names(risks, lang)}.",
                f"Named risks: {_names(risks, lang)}.",
            ),
        )
    questions = _assessment_questions(assessment, lang)
    if not questions:
        questions.append(
            _pick(
                lang,
                "هل تغيّر شيء في النشاط منذ آخر مراجعة؟",
                "Has anything in the activity changed since the last review?",
            )
        )
    return {"about": about, "points": points[:4], "questions": questions[:3]}


_BUILDERS = {
    "catalog.table": _table,
    "catalog.domain": _domain,
    "catalog.source": _source,
    "risk.activity": _activity,
    "risk.assessment": _assessment,
}


def sections(facts: DraftFacts, lang: str) -> dict[str, Any]:
    """`{"about": str, "points": [str], "questions": [str]}` for one language."""
    return _BUILDERS[facts.facts_key](facts.data, lang)
