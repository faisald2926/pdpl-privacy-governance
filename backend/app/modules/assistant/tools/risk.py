"""Risk tools: processing activities, assessments, before/after comparisons and the action board.

Read through `risk.query`'s explore extension (and, for the action board, its action extension).
Facts keep their basis (declared, AI-suggested and not yet confirmed, specialist-confirmed), so
the model can keep assumptions apart from confirmed facts. A name that matches nothing returns
the closest activities instead of a bare "not found".
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from app.core.contracts.risk import (
    RISK_LEVELS,
    ActionBoardRef,
    ActivityRef,
    AssessmentDetail,
    AssessmentRef,
)
from app.core.i18n import LocalizedText
from app.modules.assistant import citations as cite
from app.modules.assistant.tools.base import (
    Tool,
    ToolArgs,
    ToolContext,
    ToolResult,
    error_result,
)
from app.modules.assistant.tools.entities import action_board, closest_labels, risk_index
from app.modules.assistant.tools.resolve import resolve_activity

LevelFilter = Literal["low", "medium", "high", "very_high"]

# Facts the tools show, in this order (paths of data/legal/risk-facts.schema.json).
SHOWN_FACTS = (
    "purpose_category",
    "legal_basis",
    "data_subject_categories",
    "data_subjects_count",
    "large_scale",
    "recipients",
    "transfers_outside_ksa",
    "transfer_countries",
    "retention_period",
    "automated_decisions",
    "profiling",
    "continuous_monitoring",
    "links_datasets_from_different_sources",
    "access_scope",
)

FACT_LABELS: dict[str, LocalizedText] = {
    "purpose_category": LocalizedText(en="Purpose category", ar="فئة الغرض"),
    "legal_basis": LocalizedText(en="Legal basis", ar="الأساس النظامي"),
    "controller_type": LocalizedText(en="Controller type", ar="نوع جهة التحكم"),
    "data_categories": LocalizedText(en="Data categories", ar="فئات البيانات"),
    "data_subject_categories": LocalizedText(en="Data subjects", ar="فئات أصحاب البيانات"),
    "data_subjects_count": LocalizedText(en="Number of data subjects", ar="عدد أصحاب البيانات"),
    "large_scale": LocalizedText(en="Large scale", ar="معالجة واسعة النطاق"),
    "collection_sources": LocalizedText(en="Collection sources", ar="مصادر الجمع"),
    "recipients": LocalizedText(en="Recipients", ar="الجهات المستلمة"),
    "transfers_outside_ksa": LocalizedText(
        en="Transfers outside the Kingdom", ar="النقل خارج المملكة"
    ),
    "transfer_countries": LocalizedText(en="Transfer countries", ar="دول النقل"),
    "retention_period": LocalizedText(en="Retention period", ar="مدة الاحتفاظ"),
    "automated_decisions": LocalizedText(en="Automated decisions", ar="القرارات المؤتمتة"),
    "profiling": LocalizedText(en="Profiling", ar="التنميط"),
    "continuous_monitoring": LocalizedText(en="Continuous monitoring", ar="المراقبة المستمرة"),
    "new_technology": LocalizedText(en="New technology", ar="تقنية جديدة"),
    "links_datasets_from_different_sources": LocalizedText(
        en="Links datasets from different sources", ar="ربط بيانات من مصادر مختلفة"
    ),
    "access_scope": LocalizedText(en="Access scope", ar="نطاق الوصول"),
    "serious_harm_likely": LocalizedText(en="Serious harm likely", ar="احتمال ضرر جسيم"),
}

_LEVEL_RANK = {level: i for i, level in enumerate(RISK_LEVELS)}


# Levels are given to the model in the answer's language, so it copies them instead of
# translating keys itself (feminine Arabic forms: they qualify "المخاطر").
LEVEL_WORDS = {
    "en": {"low": "low", "medium": "medium", "high": "high", "very_high": "very high"},
    "ar": {"low": "منخفضة", "medium": "متوسطة", "high": "مرتفعة", "very_high": "مرتفعة جدًا"},
}


def level_word(level: str | None, lang: str) -> str | None:
    if level is None:
        return None
    return LEVEL_WORDS["ar" if lang == "ar" else "en"].get(level, level)


def fact_label(path: str, lang: str) -> str:
    label = FACT_LABELS.get(path)
    return (label.ar if lang == "ar" else label.en) if label else path


def _l10n(text: LocalizedText | None, lang: str) -> str:
    if text is None:
        return ""
    return text.ar if lang == "ar" and text.ar else text.en


def activity_name(activity: ActivityRef, lang: str) -> str:
    return _l10n(activity.name, lang) or activity.key


def _not_found(ctx: ToolContext, ref: str, candidates: list[ActivityRef], lang: str) -> ToolResult:
    if candidates:
        return error_result(
            "ambiguous",
            kind="activity",
            ref=ref,
            candidates=[activity_name(a, lang) for a in candidates],
        )
    near = closest_labels(ctx, ref, ("activity",))
    return error_result(
        "not_found",
        kind="activity",
        ref=ref,
        closest=near,
        available=[activity_name(a, lang) for a in ctx.activities()][:20],
        note="no activity has this name: offer the closest or the available ones; do not say "
        "the organisation has no such processing without checking them",
    )


def _transfer_countries(activity: ActivityRef) -> list[str]:
    countries = activity.facts.get("transfer_countries") or []
    found = [str(c) for c in countries if isinstance(c, str)]
    for recipient in activity.facts.get("recipients") or []:
        if isinstance(recipient, dict):
            country = recipient.get("country")
            if isinstance(country, str) and country.upper() != "SA" and country not in found:
                found.append(country)
    return found


def transfers_abroad(activity: ActivityRef) -> bool | None:
    """True / False when declared (or implied by a foreign recipient); None when unknown."""
    value = activity.facts.get("transfers_outside_ksa")
    if value is True or _transfer_countries(activity):
        return True
    if value is False:
        return False
    return None


def unconfirmed_facts(activity: ActivityRef) -> list[str]:
    return sorted(p for p, basis in activity.fact_basis.items() if basis == "ai_suggested")


def _activity_row(
    activity: ActivityRef,
    ref: AssessmentRef | None,
    lang: str,
    detail: AssessmentDetail | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "activity": activity_name(activity, lang),
        "key": activity.key,
        "owner": activity.owner,
        "department": activity.department,
    }
    abroad = transfers_abroad(activity)
    row["transfers_outside_ksa"] = abroad if abroad is not None else "unknown"
    if abroad:
        row["transfer_countries"] = _transfer_countries(activity)
    recipients = _recipient_rows(activity)
    if recipients:
        row["recipients"] = recipients
    unconfirmed = unconfirmed_facts(activity)
    if unconfirmed:
        row["unconfirmed_ai_suggestions"] = [fact_label(p, lang) for p in unconfirmed]
    if detail is not None:
        open_requests = [
            _l10n(r.label, lang) or r.fact_path
            for r in detail.evidence_requests
            if r.status == "open"
        ]
        if open_requests:
            row["open_evidence_requests"] = open_requests
    if ref is not None:
        row.update(
            {
                "inherent_level": level_word(ref.inherent_level, lang),
                "residual_level": level_word(ref.residual_level, lang),
                "status": ref.status,
                "workflow_status": ref.workflow_status,
                "dpia_required": ref.dpia_required,
                "missing_facts": [fact_label(f, lang) for f in ref.missing_facts],
            }
        )
        if ref.review_priority:
            row["review_priority"] = ref.review_priority
        if ref.stale:
            row["stale_approval"] = True
        if ref.needs_re_review:
            row["needs_re_review"] = True
    return row


def _activity_citations(
    activity: ActivityRef, lang: str, assessment_tab: str | None = None
) -> list[cite.Citation]:
    out = [cite.activity(activity.id, activity_name(activity, lang))]
    if activity.assessment_id:
        name = activity_name(activity, lang)
        out.append(cite.assessment(activity.assessment_id, name, tab=assessment_tab))
    return out


def _owner_matches(owner: str, wanted: str) -> bool:
    a, b = owner.strip().lower(), wanted.strip().lower()
    return bool(a) and (b in a or a in b)


# ---------------------------------------------------------------- list_activities
class ListActivitiesArgs(ToolArgs):
    query: str | None = Field(
        default=None,
        description="Words in the activity's name, purpose, systems, department or recipients.",
    )
    owner: str | None = Field(default=None, description="The activity owner's name.")
    transfers_outside_ksa: bool | None = Field(
        default=None, description="True: only activities that send data outside Saudi Arabia."
    )
    min_residual_level: LevelFilter | None = Field(
        default=None, description="Only activities whose residual risk is at least this level."
    )
    dpia_required: bool | None = Field(default=None, description="Filter on DPIA required.")
    needs_attention: bool | None = Field(
        default=None,
        description="True: only activities with missing facts, a stale approval or re-review.",
    )
    workflow_status: Literal["draft", "submitted", "approved", "returned"] | None = Field(
        default=None, description="Only activities whose assessment is in this workflow state."
    )


def _filter_activities(
    ctx: ToolContext, args: ListActivitiesArgs, notes: list[str]
) -> list[ActivityRef]:
    activities = list(ctx.activities())
    refs = ctx.assessments()
    if args.query:
        words = [w for w in args.query.lower().split() if w]
        exact = [
            a
            for a in activities
            if all(w in f"{a.name.en} {a.name.ar} {a.key}".lower() for w in words)
        ]
        if exact:
            activities = exact
        else:
            # By meaning: purpose, systems, department, owner or recipients.
            hits = risk_index(ctx).search(args.query, kinds=("activity",), limit=8)
            by_id = {a.id: a for a in activities}
            matched = [by_id[h.entry.id] for h in hits if h.entry.id in by_id]
            if matched:
                activities = matched
                notes.append(
                    f"no activity name contains '{args.query}': activities whose purpose, "
                    "systems, department, owner or recipients match"
                )
            else:
                # Do not give up: the words may describe a property, not a name ("AI
                # suggestions", "evidence requests"); the whole register is listed instead.
                notes.append(
                    f"no activity matches the words '{args.query}' by name or meaning: these are "
                    "ALL the register's activities (not matches); answer from their fields, and "
                    "if none has what was asked, say so"
                )
    if args.owner:
        owned = [a for a in activities if _owner_matches(a.owner, args.owner)]
        if not owned:
            notes.append(
                f"no activity is owned by '{args.owner}'; owners are: "
                + ", ".join(sorted({a.owner for a in ctx.activities() if a.owner}))
                + " (safeguards have their own owners: see the action board)"
            )
        activities = owned
    if args.transfers_outside_ksa is not None:
        activities = [
            a for a in activities if (transfers_abroad(a) is True) == args.transfers_outside_ksa
        ]
    if args.min_residual_level:
        floor = _LEVEL_RANK[args.min_residual_level]
        activities = [
            a
            for a in activities
            if (ref := refs.get(a.id)) is not None
            and ref.residual_level is not None
            and _LEVEL_RANK[ref.residual_level] >= floor
        ]
    if args.dpia_required is not None:
        activities = [
            a
            for a in activities
            if (ref := refs.get(a.id)) is not None and ref.dpia_required == args.dpia_required
        ]
    if args.needs_attention:
        activities = [
            a
            for a in activities
            if (ref := refs.get(a.id)) is not None
            and (ref.missing_facts or ref.stale or ref.needs_re_review)
        ]
    if args.workflow_status:
        activities = [
            a
            for a in activities
            if (ref := refs.get(a.id)) is not None and ref.workflow_status == args.workflow_status
        ]
    return activities


_NAME_ONLY = ("query", "owner")


def _list_activities(ctx: ToolContext, args: ListActivitiesArgs) -> ToolResult:
    refs = ctx.assessments()
    notes: list[str] = []
    activities = _filter_activities(ctx, args, notes)
    filters = {
        k: v
        for k, v in args.model_dump().items()
        if k not in _NAME_ONLY and v is not None and v is not False
    }
    if not activities and (args.query or args.owner) and filters:
        # Broaden: the named activities without the other filters, so the answer can say what
        # they are instead of "not found".
        named = ListActivitiesArgs(query=args.query, owner=args.owner)
        activities = _filter_activities(ctx, named, [])
        if activities:
            notes.append(
                f"none matched with the filters {filters}; shown: the activities matching the "
                "name only (check the filters against their values)"
            )
    unknown_transfers = [
        activity_name(a, ctx.lang) for a in ctx.activities() if transfers_abroad(a) is None
    ]
    data: dict[str, Any] = {
        "activities": [
            _activity_row(a, refs.get(a.id), ctx.lang, _detail(ctx, a)) for a in activities[:30]
        ],
        "count": len(activities),
        "register_total": len(ctx.activities()),
    }
    if args.transfers_outside_ksa is not None and unknown_transfers:
        data["transfer_status_unknown_for"] = unknown_transfers
    if not activities:
        applied = {k: v for k, v in args.model_dump().items() if v is not None and v is not False}
        notes.append(
            f"no activity matches the filters {applied}; the register's activities are: "
            + ", ".join(activity_name(a, ctx.lang) for a in ctx.activities())
            + ". Do not say the activity does not exist if one of these is meant"
        )
    elif len(activities) <= 2:
        notes.append(
            "for details, look up the activity's facts (owner, recipients) or its assessment "
            "(why the risk is at this level, missing facts, safeguards, DPIA triggers) before "
            "answering; never name tools to the user"
        )
    if notes:
        data["note"] = "; ".join(notes)
    citations: list[cite.Citation] = []
    for activity in activities[:10]:
        citations.extend(_activity_citations(activity, ctx.lang))
    return ToolResult(data=data, citations=citations)


# ---------------------------------------------------------------- get_activity
class ActivityArgs(ToolArgs):
    activity: str = Field(description="The activity's name (English or Arabic) or key.")


def _fact_rows(activity: ActivityRef, lang: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in SHOWN_FACTS:
        if path not in activity.facts:
            continue
        value = activity.facts[path]
        if value is None:
            continue
        if path == "recipients" and isinstance(value, list):
            value = [
                {k: r.get(k) for k in ("name", "role", "country") if r.get(k)}
                for r in value
                if isinstance(r, dict)
            ]
        rows.append(
            {
                "fact": path,
                "label": fact_label(path, lang),
                "value": value,
                "basis": activity.fact_basis.get(path, "declared"),
            }
        )
    return rows


def _get_activity(ctx: ToolContext, args: ActivityArgs) -> ToolResult:
    activity, candidates = resolve_activity(ctx, args.activity)
    if activity is None:
        return _not_found(ctx, args.activity, candidates, ctx.lang)
    ref = ctx.assessments().get(activity.id)
    elements = [
        {
            "label": e.label,
            "type": e.type_key,
            "category": e.pdpl_category,
            **({"flags": e.flags} if e.flags else {}),
            "basis": e.basis,
            **(
                {"catalog_column": f"{e.table}.{e.column}"}
                if e.catalog_element_id and e.table and e.column
                else {}
            ),
        }
        for e in activity.elements[:30]
    ]
    facts = _fact_rows(activity, ctx.lang)
    data: dict[str, Any] = {
        "activity": activity_name(activity, ctx.lang),
        "key": activity.key,
        "purpose": _l10n(activity.purpose, ctx.lang),
        "description": _l10n(activity.description, ctx.lang)[:400],
        "owner": activity.owner,
        "department": activity.department,
        "systems": activity.systems,
        "internal_recipients": activity.internal_recipients,
        "security_measures": activity.security_measures,
        "facts": facts,
        "confirmed_by_specialist": [
            f["label"] for f in facts if f["basis"] == "specialist_confirmed"
        ],
        "unconfirmed_ai_suggestions": unconfirmed_facts(activity),
        "data_elements": elements,
    }
    if ref is not None:
        data["assessment"] = {
            "inherent_level": level_word(ref.inherent_level, ctx.lang),
            "residual_level": level_word(ref.residual_level, ctx.lang),
            "status": ref.status,
            "workflow_status": ref.workflow_status,
            "dpia_required": ref.dpia_required,
            "missing_facts": [fact_label(p, ctx.lang) for p in ref.missing_facts],
        }
    return ToolResult(data=data, citations=_activity_citations(activity, ctx.lang))


# ---------------------------------------------------------------- get_assessment
def _detail(ctx: ToolContext, activity: ActivityRef) -> AssessmentDetail | None:
    risk = ctx.risk
    if risk is None or not activity.assessment_id:
        return None
    key = f"detail:{activity.assessment_id}"
    if key not in ctx.cache:
        ctx.cache[key] = risk.assessment_detail(activity.assessment_id)
    detail: AssessmentDetail | None = ctx.cache[key]
    return detail


def _recipient_rows(activity: ActivityRef) -> list[str]:
    out = []
    for r in activity.facts.get("recipients") or []:
        if isinstance(r, dict) and r.get("name"):
            country = r.get("country")
            out.append(f"{r['name']} ({country})" if country and country != "SA" else r["name"])
    return out


def _projection(detail: AssessmentDetail, lang: str) -> dict[str, Any]:
    """The residual level once every planned safeguard is evidenced (the steps tab)."""
    planned = [s for s in detail.steps if s.kind == "planned"]
    if detail.projected_residual_level is None:
        return {}
    return {
        "projected_residual_level_if_planned_safeguards_evidenced": level_word(
            detail.projected_residual_level, lang
        ),
        "planned_safeguards_counted_in_projection": [_l10n(s.title, lang) for s in planned],
    }


def _step_rows(detail: AssessmentDetail, lang: str) -> list[dict[str, Any]]:
    rows = []
    for s in detail.steps:
        row: dict[str, Any] = {"step": s.kind, "level": level_word(s.level, lang)}
        if s.title is not None:
            row["safeguard"] = _l10n(s.title, lang)
        if s.kind in ("evidenced", "planned"):
            row["level_change"] = s.level_change
        if s.explanation is not None and s.kind in ("evidenced", "planned"):
            row["effect"] = _l10n(s.explanation, lang)[:220]
        rows.append(row)
    return rows


def _get_assessment(ctx: ToolContext, args: ActivityArgs) -> ToolResult:
    activity, candidates = resolve_activity(ctx, args.activity)
    if activity is None:
        return _not_found(ctx, args.activity, candidates, ctx.lang)
    detail = _detail(ctx, activity)
    if detail is None:
        return error_result("no_assessment", activity=activity_name(activity, ctx.lang))
    lang = ctx.lang
    open_mitigations = [m for m in detail.mitigations if not m.evidenced]
    present = [t for t in detail.dpia_screening if t.present]
    abroad = transfers_abroad(activity)
    data: dict[str, Any] = {
        "activity": activity_name(activity, lang),
        "owner": activity.owner,
        "recipients": _recipient_rows(activity),
        "transfers_outside_ksa": abroad if abroad is not None else "unknown",
        **({"transfer_countries": _transfer_countries(activity)} if abroad else {}),
        "status": detail.status,
        "workflow_status": detail.workflow_status,
        "version": detail.version,
        "inherent_level": level_word(detail.inherent_level, lang),
        "residual_level": level_word(detail.residual_level, lang),
        "dpia_required": detail.dpia_required,
        "dpia_triggers": [
            {
                "trigger": t.id,
                "why": _l10n(t.explanation, lang)[:240],
                "citation": t.citation,
                **({"assumed_because_unknown": True} if t.assumed else {}),
            }
            for t in present
        ]
        or detail.dpia_triggers,
        "explanation": _l10n(detail.explanation, lang)[:600],
        "risks": [
            {
                "risk": _l10n(r.title, lang),
                "inherent_level": level_word(r.inherent_level, lang),
                "residual_level": level_word(r.residual_level, lang),
                "factors": [_l10n(f, lang) for f in r.factors[:8]],
            }
            for r in detail.risks
        ],
        "missing_facts": [{"fact": p, "label": fact_label(p, lang)} for p in detail.missing_facts],
        "unconfirmed_ai_suggestions": [
            {"fact": p, "label": fact_label(p, lang)} for p in unconfirmed_facts(activity)
        ],
        "assumptions": [_l10n(a, lang) for a in detail.assumptions[:10]],
        "mitigations": [
            {
                "title": _l10n(m.title, lang),
                "status": m.status,
                "evidenced": m.evidenced,
                "owner": m.owner,
                "due_date": m.due_date.isoformat() if m.due_date else None,
                **({"overdue": True} if m.overdue else {}),
            }
            for m in detail.mitigations
        ],
        "mitigations_not_evidenced": len(open_mitigations),
        "evidence_requests": [
            {
                "fact": _l10n(r.label, lang) or r.fact_path,
                "requested_from": r.requested_from,
                "status": r.status,
                "requested_on": r.created_at.date().isoformat() if r.created_at else None,
            }
            for r in detail.evidence_requests[:10]
        ],
        "stale_approval": detail.stale,
        "needs_re_review": detail.needs_re_review,
        "re_review_reasons": [_l10n(r, lang) for r in detail.re_review_reasons],
        "review_priority": detail.review_priority,
        "approved_at": detail.approved_at.date().isoformat() if detail.approved_at else None,
    }
    if detail.returned_comment:
        data["returned_comment"] = detail.returned_comment[:300]
    data["before_approval"] = _blockers(detail, activity, lang)
    data.update(_projection(detail, lang))
    if detail.comparisons:
        latest = detail.comparisons[0]
        data["latest_change"] = {
            "change": latest.change,
            "before": level_word(latest.before_level, lang),
            "after": level_word(latest.after_level, lang),
            "explanation": _l10n(latest.explanation, lang)[:300],
        }
    return ToolResult(data=data, citations=_activity_citations(activity, lang)[::-1])


def _blockers(detail: AssessmentDetail, activity: ActivityRef, lang: str) -> list[str]:
    """What stands between this assessment and an approval, from the recorded data."""
    ar = lang == "ar"
    out: list[str] = []
    for path in detail.missing_facts:
        label = fact_label(path, lang)
        out.append(
            f"الإجابة عن الحقيقة الناقصة: {label}" if ar else f"answer the missing fact: {label}"
        )
    for path in unconfirmed_facts(activity):
        label = fact_label(path, lang)
        out.append(
            f"تأكيد اقتراح الذكاء الاصطناعي: {label}"
            if ar
            else f"confirm the AI suggestion: {label}"
        )
    for m in detail.mitigations:
        if not m.evidenced:
            title = _l10n(m.title, lang)
            out.append(f"توثيق الضابط بدليل: {title}" if ar else f"evidence the safeguard: {title}")
    if detail.workflow_status == "returned":
        comment = (detail.returned_comment or "").strip()[:200]
        text = (
            "أعاد مسؤول الخصوصية التقييم؛ تجب معالجة ملاحظته ثم إعادة الإرسال"
            if ar
            else "the privacy officer returned it: address the comment, then resubmit"
        )
        out.append(f"{text}: {comment}" if comment else text)
    if detail.stale or detail.needs_re_review:
        reasons = "; ".join(_l10n(r, lang) for r in detail.re_review_reasons)[:300]
        text = "تلزم إعادة المراجعة" if ar else "re-review needed"
        out.append(f"{text}: {reasons}" if reasons else text)
    return out


# ---------------------------------------------------------------- compare_before_after
class CompareArgs(ToolArgs):
    activity: str = Field(description="The activity's name (English or Arabic) or key.")
    limit: int = Field(default=5, ge=1, le=20)


def _compare(ctx: ToolContext, args: CompareArgs) -> ToolResult:
    activity, candidates = resolve_activity(ctx, args.activity)
    if activity is None:
        return _not_found(ctx, args.activity, candidates, ctx.lang)
    detail = _detail(ctx, activity)
    if detail is None:
        return error_result("no_assessment", activity=activity_name(activity, ctx.lang))
    rows = [
        {
            "date": c.created_at.date().isoformat(),
            "trigger": c.trigger,
            "versions": f"v{c.from_version} → v{c.to_version}",
            "residual_change": c.change,
            "before": level_word(c.before_level, ctx.lang),
            "after": level_word(c.after_level, ctx.lang),
            "explanation": _l10n(c.explanation, ctx.lang)[:400],
        }
        for c in detail.comparisons[: args.limit]
    ]
    return ToolResult(
        data={
            "activity": activity_name(activity, ctx.lang),
            "current_inherent_level": level_word(detail.inherent_level, ctx.lang),
            "current_residual_level": level_word(detail.residual_level, ctx.lang),
            "comparisons_newest_first": rows,
            "count": len(detail.comparisons),
            "steps_inherent_to_projected": _step_rows(detail, ctx.lang),
            **_projection(detail, ctx.lang),
        },
        citations=_activity_citations(activity, ctx.lang, assessment_tab="steps")[::-1],
    )


# ---------------------------------------------------------------- action_board
class ActionBoardArgs(ToolArgs):
    activity: str | None = Field(default=None, description="Only this activity's safeguards.")
    owner: str | None = Field(
        default=None, description="Only safeguards owned by this person/team."
    )
    status: Literal["planned", "in_progress", "implemented"] | None = Field(
        default=None, description="Only safeguards in this state."
    )
    overdue_only: bool = Field(default=False, description="True: only overdue safeguards.")
    open_only: bool = Field(
        default=False,
        description="True: only safeguards not implemented yet (planned or in progress).",
    )
    limit: int = Field(default=25, ge=1, le=60)


MITIGATION_STATUS = {
    "en": {"planned": "planned", "in_progress": "in progress", "implemented": "implemented"},
    "ar": {"planned": "مخطط له", "in_progress": "قيد التنفيذ", "implemented": "منفذ"},
}


def _action_board(ctx: ToolContext, args: ActionBoardArgs) -> ToolResult:
    board: ActionBoardRef | None = action_board(ctx)
    if board is None:
        return error_result("tool_unavailable", module="risk", reason="explore_missing")
    lang = ctx.lang
    items = list(board.items)
    uncovered = list(board.uncovered)
    notes: list[str] = []
    activity: ActivityRef | None = None
    if args.activity:
        activity, candidates = resolve_activity(ctx, args.activity)
        if activity is None:
            return _not_found(ctx, args.activity, candidates, lang)
        items = [i for i in items if i.activity_id == activity.id]
        uncovered = [u for u in uncovered if u.activity_id == activity.id]
    if args.owner:
        owned = [i for i in items if _owner_matches(i.owner, args.owner)]
        if not owned:
            notes.append(
                f"no safeguard is owned by '{args.owner}'; safeguard owners are: "
                + ", ".join(sorted({i.owner for i in board.items if i.owner}))
            )
        items = owned
        uncovered = [u for u in uncovered if _owner_matches(u.activity_owner, args.owner)]
    if args.status:
        items = [i for i in items if i.status == args.status]
    if args.overdue_only:
        items = [i for i in items if i.overdue]
    if args.open_only:
        items = [i for i in items if i.status != "implemented"]
    words = MITIGATION_STATUS["ar" if lang == "ar" else "en"]
    shown = items[: args.limit]
    data: dict[str, Any] = {
        "as_of": board.as_of.isoformat() if board.as_of else None,
        "counts": {
            "safeguards": len(items),
            "overdue": sum(1 for i in items if i.overdue),
            "due_within_14_days": sum(1 for i in items if i.due_soon),
            "implemented_without_evidence": sum(
                1 for i in items if i.status == "implemented" and not i.evidenced
            ),
            **{s: sum(1 for i in items if i.status == s) for s in words},
            "risks_without_a_safeguard": len(uncovered),
        },
        "safeguards": [
            {
                "safeguard": _l10n(i.title, lang),
                "activity": _l10n(i.activity, lang),
                "owner": i.owner,
                "due_date": i.due_date.isoformat() if i.due_date else None,
                "status": words.get(i.status, i.status),
                "evidenced": i.evidenced,
                **({"overdue": True} if i.overdue else {}),
                **({"due_soon": True} if i.due_soon else {}),
                "risk_level": level_word(i.risk_level, lang),
                "addresses": [_l10n(r, lang) for r in i.risks[:4]],
            }
            for i in shown
        ],
        "risks_without_a_safeguard": [
            {
                "risk": _l10n(u.risk, lang),
                "activity": _l10n(u.activity, lang),
                "activity_owner": u.activity_owner,
                "residual_level": level_word(u.residual_level, lang),
                "suggested_safeguards": [_l10n(s, lang) for s in u.suggested[:3]],
            }
            for u in uncovered[:15]
        ],
        "order": "overdue first, then by due date",
    }
    if len(items) > len(shown):
        data["truncated"] = len(items)
    if notes:
        data["note"] = "; ".join(notes)
    label = "Action board" if lang == "en" else "لوحة الإجراءات"
    citations = [
        cite.actions(
            label,
            activity_id=activity.id if activity else None,
            owner=args.owner if args.owner and not activity else None,
        )
    ]
    seen: set[str] = set()
    for i in shown:
        if i.assessment_id not in seen:
            seen.add(i.assessment_id)
            citations.append(cite.assessment(i.assessment_id, _l10n(i.activity, lang)))
    return ToolResult(data=data, citations=citations)


TOOLS: list[Tool] = [
    Tool(
        "list_activities",
        "risk",
        "List processing activities (the record of processing) with owner, department, "
        "recipients, inherent and residual risk, workflow status, DPIA need, transfers outside "
        "the Kingdom, missing facts, unconfirmed AI suggestions and open evidence requests: use "
        "it for questions across the register. Filters: words (name, purpose, systems, "
        "recipients), owner, transfers_outside_ksa, minimum residual level, DPIA, needs "
        "attention, workflow status.",
        ListActivitiesArgs,
        _list_activities,
        "activities",
    ),
    Tool(
        "get_activity",
        "risk",
        "One processing activity: purpose, owner, department, systems, recipients, transfers, "
        "retention and other facts with their basis (declared, ai_suggested = not yet "
        "confirmed, specialist_confirmed), and its data elements.",
        ActivityArgs,
        _get_activity,
        "activity",
    ),
    Tool(
        "get_assessment",
        "risk",
        "The risk assessment of an activity: inherent and residual levels, named risks with "
        "their factors, missing facts, unconfirmed AI suggestions, assumptions, safeguards "
        "(owner, due date, status, evidenced, overdue), DPIA triggers with their reason and "
        "citation, evidence requests, staleness and re-review reasons, and the residual level "
        "projected once the planned safeguards are evidenced. Use it for 'why is X high risk', "
        "'what would lower it', 'why is a DPIA required' and 'what is missing before approval' "
        "(its before_approval list).",
        ActivityArgs,
        _get_assessment,
        "assessment",
    ),
    Tool(
        "compare_before_after",
        "risk",
        "Before/after of an activity's risk: the stored comparisons (newest first: what "
        "changed, levels before and after, explanation) and the step walk from the inherent "
        "level through each evidenced safeguard to the residual level, then each planned "
        "safeguard to the projected level.",
        CompareArgs,
        _compare,
        "compare",
    ),
    Tool(
        "action_board",
        "risk",
        "The action board: every safeguard with its activity, owner, due date, status, evidence "
        "and whether it is overdue or due soon, plus the medium-or-higher risks that have no "
        "safeguard yet. Filters: activity, owner, status, overdue only. Use it for owners, due "
        "dates, overdue actions and uncovered risks.",
        ActionBoardArgs,
        _action_board,
        "actions",
        extension="actions",
    ),
]
