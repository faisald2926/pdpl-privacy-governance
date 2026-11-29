"""Template answers of the deterministic router for the Phase 7 intents: the action board, map
insights, linkability tiers, the connection view, one column, DPIA triggers, evidence requests,
assumptions, owners, activity facts and "closest matches".

Every sentence is filled only from a tool result (the same tools the model uses), in the
question's language; names come from the bilingual data, never from a translation.
"""

from __future__ import annotations

from typing import Any

from app.modules.assistant.text import Lang

CATEGORY = {
    "en": {"non_personal": "non-personal", "personal": "personal", "sensitive": "sensitive"},
    "ar": {"non_personal": "غير شخصية", "personal": "شخصية", "sensitive": "حساسة"},
}
STATUS = {
    "en": {
        "confirmed": "confirmed by a reviewer",
        "needs_review": "awaiting review",
        "pending": "not yet confirmed",
        "corrected": "corrected by a reviewer",
    },
    "ar": {
        "confirmed": "أكّده مراجع",
        "needs_review": "بانتظار المراجعة",
        "pending": "لم يُؤكد بعد",
        "corrected": "صحّحه مراجع",
    },
}


def _t(lang: Lang, en: str, ar: str) -> str:
    return ar if lang == "ar" else en


def _sep(lang: Lang) -> str:
    return "، " if lang == "ar" else ", "


def _join(items: list[str], lang: Lang) -> str:
    return _sep(lang).join(items)


# ---------------------------------------------------------------- action board
def render_actions(data: dict[str, Any], lang: Lang, *, focus: str) -> str:
    """`focus`: "overdue", "uncovered", "owner" or "all"."""
    counts = data.get("counts", {})
    items = data.get("safeguards", [])
    uncovered = data.get("risks_without_a_safeguard", [])
    lines: list[str] = []
    as_of = data.get("as_of") or ""
    if focus == "uncovered":
        if not uncovered:
            return _t(
                lang,
                "Every medium-or-higher risk on the action board has at least one safeguard.",
                "لكل خطر متوسط أو أعلى في لوحة الإجراءات ضابط واحد على الأقل.",
            )
        lines.append(
            _t(
                lang,
                f"**{len(uncovered)}** medium-or-higher risks have no safeguard yet:",
                f"المخاطر المتوسطة أو الأعلى التي لا ضابط لها بعد (**{len(uncovered)}**):",
            )
        )
        for u in uncovered[:10]:
            suggested = _join(u.get("suggested_safeguards", []), lang)
            extra = (
                _t(lang, f" (suggested: {suggested})", f" (المقترح: {suggested})")
                if suggested
                else ""
            )
            lines.append(f"- **{u['activity']}**: {u['risk']} ({u['residual_level']}){extra}")
        return "\n".join(lines)
    if not items:
        note = data.get("note")
        text = _t(
            lang,
            "No safeguard matches on the action board.",
            "لا يوجد ضابط مطابق في لوحة الإجراءات.",
        )
        return f"{text} {note}" if note else text
    if focus == "overdue":
        lines.append(
            _t(
                lang,
                f"**{counts.get('overdue', 0)}** overdue safeguards (as of {as_of}):",
                f"الضوابط المتأخرة عن موعدها (**{counts.get('overdue', 0)}**) حتى {as_of}:",
            )
        )
    else:
        lines.append(
            _t(
                lang,
                f"**{counts.get('safeguards', len(items))}** safeguards on the action board "
                f"({counts.get('overdue', 0)} overdue), overdue first:",
                f"الضوابط في لوحة الإجراءات (**{counts.get('safeguards', len(items))}**)، "
                f"منها متأخرة: {counts.get('overdue', 0)}، والمتأخرة أولًا:",
            )
        )
    for i in items[:12]:
        due = i.get("due_date") or _t(lang, "no due date", "بلا موعد")
        flag = _t(lang, " (overdue)", " (متأخر)") if i.get("overdue") else ""
        evidence = "" if i.get("evidenced") else _t(lang, ", no evidence yet", "، دون دليل بعد")
        lines.append(
            f"- **{i['safeguard']}** ({i['activity']}): "
            + _t(
                lang,
                f"owner {i['owner']}, due {due}{flag}, {i['status']}{evidence}",
                f"المسؤول {i['owner']}، الموعد {due}{flag}، الحالة: {i['status']}{evidence}",
            )
        )
    if uncovered and focus == "all":
        lines.append(
            _t(
                lang,
                f"Risks without a safeguard: {len(uncovered)}.",
                f"مخاطر بلا ضابط: {len(uncovered)}.",
            )
        )
    return "\n".join(lines)


# ---------------------------------------------------------------- map insights
def render_insights(data: dict[str, Any], lang: Lang) -> str:
    rel = data.get("relationships", {})
    lines = [
        _t(
            lang,
            f"The data map holds **{data.get('tables', 0)}** tables and "
            f"**{rel.get('total', 0)}** relationships ({rel.get('declared', 0)} declared, "
            f"{rel.get('inferred', 0)} inferred).",
            f"تضم خريطة البيانات جداول عددها **{data.get('tables', 0)}** وعلاقات عددها "
            f"**{rel.get('total', 0)}** (معرّفة: {rel.get('declared', 0)}، مستنتجة: "
            f"{rel.get('inferred', 0)}).",
        )
    ]
    hubs = data.get("most_connected_tables", [])
    if hubs:
        names = _join([f"`{h['table']}` ({h['joined_tables']})" for h in hubs], lang)
        lines.append(_t(lang, f"- Most connected: {names}", f"- الأكثر ارتباطًا: {names}"))
    isolated = data.get("isolated_tables", [])
    lines.append(
        _t(lang, "- Isolated (no relationship): ", "- جداول معزولة (بلا أي علاقة): ")
        + (_join([f"`{t}`" for t in isolated], lang) or _t(lang, "none", "لا يوجد"))
    )
    no_pk = data.get("personal_tables_without_primary_key", [])
    lines.append(
        _t(lang, "- Personal tables without a primary key: ", "- جداول شخصية بلا مفتاح أساسي: ")
        + (_join([f"`{t}`" for t in no_pk], lang) or _t(lang, "none", "لا يوجد"))
    )
    most = data.get("most_linkable_identifier")
    if most:
        direct = most.get("direct", {})
        value = most.get("value_match", {})
        lines.append(
            _t(
                lang,
                f"- Most linkable identifier: `{most['column']}` ({most.get('type_name', '')}): "
                f"{direct.get('tables', 0)} tables directly ({direct.get('personal', 0)} personal "
                f"columns) and {value.get('tables', 0)} more by the same identifier type.",
                f"- المعرّف الأكثر قابلية للربط: `{most['column']}` ({most.get('type_name', '')}): "
                f"يصل مباشرة إلى جداول عددها {direct.get('tables', 0)} (أعمدة شخصية: "
                f"{direct.get('personal', 0)})، وإلى {value.get('tables', 0)} أخرى "
                "بنوع المعرّف نفسه.",
            )
        )
    return "\n".join(lines)


# ---------------------------------------------------------------- linkability (tiers)
def render_tiers(data: dict[str, Any], lang: Lang) -> str:
    tiers = data.get("tiers", {})
    lines = [
        _t(
            lang,
            f"`{data['start_column']}` ({data.get('type_name', '')}) can be linked in three tiers "
            f"(the data map's linkability trace):",
            f"يمكن ربط `{data['start_column']}` ({data.get('type_name', '')}) على ثلاث طبقات "
            "(تتبع قابلية الربط في خريطة البيانات):",
        )
    ]
    names = {
        "direct": _t(lang, "Direct", "مباشر"),
        "value_match": _t(lang, "Same identifier type", "النوع نفسه من المعرّف"),
        "indirect": _t(lang, "Other joins", "روابط أخرى"),
    }
    for tier in ("direct", "value_match", "indirect"):
        t = tiers.get(tier)
        if not t:
            continue
        reached = _join([f"`{r['table']}`" for r in t.get("reached", [])[:12]], lang)
        lines.append(
            f"- **{names[tier]}** ({t['meaning']}): "
            + _t(
                lang,
                f"{t['tables']} tables, {t['personal_columns']} personal and "
                f"{t['sensitive_columns']} sensitive columns",
                f"جداول: {t['tables']}، أعمدة شخصية: {t['personal_columns']}، حساسة: "
                f"{t['sensitive_columns']}",
            )
            + (f": {reached}" if reached else "")
        )
    return "\n".join(lines)


# ---------------------------------------------------------------- connection facts
def render_connection(data: dict[str, Any], lang: Lang) -> str:
    c = data.get("connector", {})
    r = data.get("reading", {})
    k = data.get("classification", {})
    ai = k.get("ai_last_scan", {})
    ro = c.get("read_only_verified")
    lines = [
        _t(
            lang,
            f"How Athar reads **{data['source']}** ({data.get('kind')}):",
            f"كيف تقرأ منصة أثر **{data['source']}** ({data.get('kind')}):",
        ),
        _t(
            lang,
            f"- Connects as the role `{c.get('role')}` to `{c.get('database')}` with a read-only "
            f"session; read-only access {'verified' if ro else 'not verified'}"
            + ("; the role can write" if c.get("role_can_write") else "")
            + f" (last check {c.get('last_checked')}).",
            f"- يتصل بالدور `{c.get('role')}` بقاعدة `{c.get('database')}` في جلسة للقراءة فقط؛ "
            + ("تم التحقق من أن الوصول للقراءة فقط" if ro else "لم يُتحقق من أن الوصول للقراءة فقط")
            + ("؛ والدور يملك صلاحية كتابة" if c.get("role_can_write") else "")
            + f" (آخر فحص {c.get('last_checked')}).",
        ),
        _t(
            lang,
            f"- Reads up to {r.get('rows_sampled_per_table')} sampled rows per table and keeps "
            f"{r.get('masked_samples_kept_per_column')} masked samples per column; the last scan "
            f"({r.get('last_scan')}) catalogued {r.get('tables')} tables and {r.get('columns')} "
            "columns.",
            f"- يقرأ حتى {r.get('rows_sampled_per_table')} صفًا من كل جدول كعينة، ويحتفظ بـ"
            f"{r.get('masked_samples_kept_per_column')} عينات مقنّعة لكل عمود؛ وفهرس آخر فحص "
            f"({r.get('last_scan')}) جداول عددها {r.get('tables')} "
            f"وأعمدة عددها {r.get('columns')}.",
        ),
    ]
    if ai.get("model"):
        lines.append(
            _t(
                lang,
                f"- Classification: rules first, then the local model `{ai['model']}`, asked "
                f"about {ai.get('columns_asked')} columns ({ai.get('columns_raised')} raised).",
                f"- التصنيف: القواعد أولًا ثم النموذج المحلي `{ai['model']}`، وسُئل عن أعمدة عددها "
                f"{ai.get('columns_asked')} (رُفع تصنيف {ai.get('columns_raised')} منها).",
            )
        )
    return "\n".join(lines)


# ---------------------------------------------------------------- one column
def render_column(data: dict[str, Any], lang: Lang) -> str:
    category = CATEGORY[lang].get(str(data.get("category")), data.get("category"))
    status = STATUS[lang].get(str(data.get("status")), str(data.get("status")))
    lines = [
        _t(
            lang,
            f"`{data['column']}` is classified as **{data.get('type_name')}** ({category}, NDMO "
            f"{data.get('ndmo')}), certainty {data.get('certainty')} ({data.get('band_meaning')}); "
            f"{status}.",
            f"صُنّف `{data['column']}` على أنه **{data.get('type_name')}** ({category}، NDMO "
            f"{data.get('ndmo')})، بيقين {data.get('certainty')} ({data.get('band_meaning')})؛ "
            f"{status}.",
        )
    ]
    if data.get("meaning"):
        lines.append(_t(lang, f"- Meaning: {data['meaning']}", f"- المعنى: {data['meaning']}"))
    for reason in data.get("reasons", [])[:4]:
        lines.append(f"- {reason}")
    used = data.get("used_by_activities") or []
    if used:
        names = _join([u["activity"] for u in used], lang)
        lines.append(_t(lang, f"- Used by: {names}", f"- تستخدمه الأنشطة: {names}"))
    return "\n".join(lines)


# ---------------------------------------------------------------- assessment parts
def render_dpia(data: dict[str, Any], lang: Lang) -> str:
    required = data.get("dpia_required")
    lines = [
        _t(
            lang,
            f"**{data['activity']}**: a full DPIA is "
            f"{'required' if required else 'not required'} by the screening rules.",
            f"**{data['activity']}**: تقييم الأثر الكامل "
            f"{'مطلوب' if required else 'غير مطلوب'} وفق قواعد الفرز.",
        )
    ]
    for trigger in data.get("dpia_triggers", []):
        if isinstance(trigger, dict):
            assumed = (
                _t(lang, " (assumed: a fact is unknown)", " (مفترض لأن إحدى الحقائق مجهولة)")
                if trigger.get("assumed_because_unknown")
                else ""
            )
            cited = trigger.get("citation", "")
            lines.append(f"- {trigger['trigger']} ({cited}): {trigger.get('why', '')}{assumed}")
    return "\n".join(lines)


def render_evidence(data: dict[str, Any], lang: Lang) -> str:
    requests = data.get("evidence_requests", [])
    if not requests:
        return _t(
            lang,
            f"No evidence request is recorded for **{data['activity']}**.",
            f"لا يوجد طلب دليل مسجل لنشاط **{data['activity']}**.",
        )
    lines = [
        _t(
            lang,
            f"Evidence requests for **{data['activity']}**:",
            f"طلبات الأدلة لنشاط **{data['activity']}**:",
        )
    ]
    for r in requests:
        lines.append(
            f"- {r['fact']}: "
            + _t(
                lang,
                f"asked of {r['requested_from']} on {r['requested_on']}, {r['status']}",
                f"طُلب من {r['requested_from']} في {r['requested_on']}، الحالة: {r['status']}",
            )
        )
    return "\n".join(lines)


def render_assumptions(data: dict[str, Any], lang: Lang) -> str:
    lines = [
        _t(
            lang,
            f"**{data['activity']}**: what the assessment assumes, apart from confirmed facts.",
            f"**{data['activity']}**: ما يفترضه التقييم، بمعزل عن الحقائق المؤكدة.",
        )
    ]
    for a in data.get("assumptions", [])[:8]:
        lines.append(f"- {a}")
    missing = [m["label"] for m in data.get("missing_facts", [])]
    if missing:
        lines.append(
            _t(lang, "Unknown (counted as present): ", "مجهولة (تُعامل كأنها قائمة): ")
            + _join(missing, lang)
        )
    unconfirmed = [m["label"] for m in data.get("unconfirmed_ai_suggestions", [])]
    if unconfirmed:
        lines.append(
            _t(lang, "AI suggestions not yet confirmed: ", "اقتراحات ذكاء اصطناعي لم تُؤكد بعد: ")
            + _join(unconfirmed, lang)
        )
    return "\n".join(lines)


# ---------------------------------------------------------------- activity facts and owners
def render_activity(data: dict[str, Any], lang: Lang) -> str:
    lines = [
        _t(
            lang,
            f"**{data['activity']}**: owner {data.get('owner') or '—'}"
            + (f" ({data['department']})" if data.get("department") else "")
            + ".",
            f"**{data['activity']}**: المالك {data.get('owner') or '—'}"
            + (f" ({data['department']})" if data.get("department") else "")
            + ".",
        )
    ]
    if data.get("purpose"):
        lines.append(_t(lang, f"- Purpose: {data['purpose']}", f"- الغرض: {data['purpose']}"))
    for fact in data.get("facts", []):
        value = fact["value"]
        if isinstance(value, list):
            value = _join(
                [
                    " ".join(str(v) for v in item.values()) if isinstance(item, dict) else str(item)
                    for item in value
                ],
                lang,
            )
        basis = fact.get("basis")
        note = (
            _t(lang, " (AI suggestion, not confirmed)", " (اقتراح ذكاء اصطناعي غير مؤكد)")
            if basis == "ai_suggested"
            else ""
        )
        lines.append(f"- {fact['label']}: {value}{note}")
    if data.get("systems"):
        lines.append(_t(lang, "- Systems: ", "- الأنظمة: ") + _join(data["systems"], lang))
    return "\n".join(lines)


def render_owner(
    name: str, activities: dict[str, Any] | None, board: dict[str, Any] | None, lang: Lang
) -> str:
    lines = [_t(lang, f"What **{name}** owns:", f"ما يملكه **{name}**:")]
    rows = (activities or {}).get("activities", [])
    if rows:
        names = _join([r["activity"] for r in rows], lang)
        lines.append(_t(lang, f"- Processing activities: {names}", f"- أنشطة المعالجة: {names}"))
    else:
        lines.append(_t(lang, "- No processing activity.", "- لا يملك نشاط معالجة."))
    items = (board or {}).get("safeguards", [])
    if items:
        for i in items[:8]:
            lines.append(
                _t(
                    lang,
                    f"- Safeguard: {i['safeguard']} ({i['activity']}), due {i.get('due_date')}",
                    f"- ضابط: {i['safeguard']} ({i['activity']})، الموعد {i.get('due_date')}",
                )
            )
    return "\n".join(lines)


# ---------------------------------------------------------------- closest matches
KIND = {
    "en": {
        "table": "table",
        "column": "column",
        "domain": "domain",
        "source": "source",
        "activity": "activity",
        "owner": "owner",
        "safeguard": "safeguard",
    },
    "ar": {
        "table": "جدول",
        "column": "عمود",
        "domain": "نطاق",
        "source": "مصدر",
        "activity": "نشاط",
        "owner": "مالك",
        "safeguard": "ضابط",
    },
}


def render_closest(data: dict[str, Any], lang: Lang) -> str:
    results = data.get("results", [])
    kinds = data.get("data_kinds", [])
    if not results and not kinds:
        return ""
    lines = [
        _t(
            lang,
            "I couldn't tell exactly what you are asking without the AI. These records match "
            "your words:",
            "لم أتمكن دون الذكاء الاصطناعي من تحديد المقصود بدقة. هذه السجلات تطابق كلماتك:",
        )
    ]
    for k in kinds[:3]:
        lines.append(
            _t(
                lang,
                f"- Kind of data: {k['name']} ({k['columns']} columns)",
                f"- نوع بيانات: {k['name']} (أعمدة: {k['columns']})",
            )
        )
    for r in results[:8]:
        kind = KIND[lang].get(r["kind"], r["kind"])
        name = f"`{r['name']}`" if r["kind"] in ("table", "column") else f"**{r['name']}**"
        lines.append(f"- {kind}: {name}")
    lines.append(
        _t(
            lang,
            "Which one do you mean, and what would you like to know about it?",
            "أيها تقصد، وماذا تريد أن تعرف عنه؟",
        )
    )
    return "\n".join(lines)


def render_re_review(data: dict[str, Any], lang: Lang) -> str:
    reasons = data.get("re_review_reasons", [])
    if not (data.get("needs_re_review") or data.get("stale_approval")) and not reasons:
        return _t(
            lang,
            f"**{data['activity']}** does not need a re-review: its approval is current.",
            f"لا يحتاج **{data['activity']}** إلى إعادة مراجعة: اعتماده ما زال قائمًا.",
        )
    lines = [
        _t(
            lang,
            f"**{data['activity']}** needs a re-review"
            + (" (its approval is stale)" if data.get("stale_approval") else "")
            + f", priority {data.get('review_priority') or '—'}, because:",
            f"يحتاج **{data['activity']}** إلى إعادة مراجعة"
            + (" (اعتماده متقادم)" if data.get("stale_approval") else "")
            + f"، والأولوية {data.get('review_priority') or '—'}، للأسباب التالية:",
        )
    ]
    lines.extend(f"- {r}" for r in reasons[:6])
    return "\n".join(lines)


def render_not_found(words: list[str], closest: str, lang: Lang) -> str:
    asked = _join([f"«{w}»" if lang == "ar" else f"“{w}”" for w in words], lang)
    text = _t(
        lang,
        f"I found nothing in the catalog or the risk register about {asked}: no table, column, "
        "domain, data type, processing activity, owner or safeguard matches it by name or "
        "meaning.",
        f"لم أجد في الفهرس ولا في سجل المخاطر شيئًا يخص {asked}: لا يطابقه جدول ولا عمود ولا "
        "نطاق ولا نوع بيانات ولا نشاط معالجة ولا مالك ولا ضابط، لا بالاسم ولا بالمعنى.",
    )
    if closest:
        text += "\n\n" + closest
    else:
        text += " " + _t(
            lang,
            "I can only answer questions about your data catalog, your risk register and how "
            "Athar works.",
            "لا أستطيع الإجابة إلا عن فهرس بياناتكم وسجل المخاطر وطريقة عمل منصة أثر.",
        )
    return text
