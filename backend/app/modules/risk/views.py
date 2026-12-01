"""Read models: turn the stored register and assessment into the API's response shapes."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ai.types import Basis
from app.core.contracts.risk import AssessmentStatus
from app.core.i18n import LocalizedText
from app.core.security.principal import CurrentUser
from app.modules.risk import jsonlogic
from app.modules.risk.engine import EngineResult, derive_facts
from app.modules.risk.explain import (
    FactorView,
    blocked_explanation,
    build_assumptions,
    build_factor_views,
    build_risks,
    inherent_explanation,
    residual_explanation,
    themes_for_mitigation,
    weakest,
)
from app.modules.risk.facts import FORM_FACTS
from app.modules.risk.models import (
    Activity,
    ActivityElement,
    Assessment,
    AssessmentVersion,
    Comparison,
    EvidenceRequest,
    Mitigation,
    WorkflowEvent,
)
from app.modules.risk.permissions import APPROVE, EDIT
from app.modules.risk.rules import PRIORITY_ORDER, CitationRef, RiskRules, active_rules
from app.modules.risk.schemas import (
    ActivityDetail,
    ActivityRef,
    ActivityRow,
    AssessmentDetail,
    AssessmentSummary,
    CatalogueMitigation,
    ComparisonOut,
    Completeness,
    CompletenessItem,
    ElementOut,
    EvidenceRequestOut,
    FactView,
    HeatCell,
    MitigationOut,
    Overview,
    OverviewKpis,
    Permissions,
    QueueItem,
    ReReviewReason,
    ResultOut,
    Screening,
    ScreeningTrigger,
    VersionOut,
    WorkflowEventOut,
    WorkflowState,
)
from app.modules.risk.service import (
    element_views,
    elements_of,
    engine_facts,
    engine_result,
    fact_bases,
    fact_labels,
    mitigations_of,
    unconfirmed_facts,
)
from app.modules.risk.taxonomy import taxonomy

HIGH_LEVELS = ("high", "very_high")
# The article that requires the written impact assessment (shown above the DPIA screening).
DPIA_REQUIREMENT = CitationRef(source_id="ir-ar", article="IR Art. 25(1)")


def _workflow(value: str) -> WorkflowState:
    for state in ("draft", "submitted", "approved", "returned"):
        if state == value:
            return state
    return "draft"


def contract_status(assessment: Assessment) -> AssessmentStatus:
    """The shared `risk.query` vocabulary (app.core.contracts.risk)."""
    if assessment.status == "approved":
        return "stale" if assessment.stale else "approved"
    if assessment.status == "submitted":
        return "in_review"
    return "incomplete" if assessment.missing_count else "draft"


def priority_raised(assessment: Assessment) -> bool:
    """The review priority was raised: by a re-review reason, or above the rules' priority."""
    order = list(PRIORITY_ORDER)
    for reason in assessment.re_review_reasons or []:
        before, after = reason.get("from_priority"), reason.get("priority")
        if before in order and after in order and order.index(after) > order.index(before):
            return True
    if assessment.review_priority in order and assessment.priority in order:
        return order.index(assessment.review_priority) > order.index(assessment.priority)
    return False


# ---------------------------------------------------------------------- re-review reasons
PDPL_TEXT: Mapping[str, LocalizedText] = {
    "non_personal": LocalizedText(en="non-personal", ar="غير شخصية"),
    "personal": LocalizedText(en="personal", ar="شخصية"),
    "sensitive": LocalizedText(en="sensitive", ar="حساسة"),
}
TRIGGER_TEXT: Mapping[str, LocalizedText] = {
    "facts_changed": LocalizedText(en="the facts were edited", ar="عُدّلت الحقائق"),
    "elements_changed": LocalizedText(en="the data elements changed", ar="تغيّرت عناصر البيانات"),
    "mitigation_added": LocalizedText(en="a safeguard was added", ar="أُضيف إجراء وقائي"),
    "mitigation_changed": LocalizedText(en="a safeguard changed", ar="تغيّر إجراء وقائي"),
    "mitigation_removed": LocalizedText(en="a safeguard was removed", ar="أُزيل إجراء وقائي"),
    "facts_confirmed": LocalizedText(en="answers were confirmed", ar="أُكّدت إجابات"),
    "rules_updated": LocalizedText(en="the rules were updated", ar="حُدّثت القواعد"),
}
_LRI, _PDI = chr(0x2066), chr(0x2069)  # isolate an LTR identifier


def reason_text(reason: Mapping[str, Any]) -> LocalizedText:
    """Why an assessment is in the re-review queue, in both languages (scenario R1)."""
    key = str(reason.get("key", ""))
    params = reason.get("params") or {}
    if key == "catalog_sensitivity_raised" and params.get("element"):
        element = str(params["element"])
        old = PDPL_TEXT.get(str(params.get("old")))
        new = PDPL_TEXT.get(str(params.get("new")))
        flags = [str(f) for f in params.get("flags_added") or []]
        names = [taxonomy().flags.get(f, LocalizedText(en=f, ar=f)) for f in flags]
        flags_en = f" ({', '.join(n.en for n in names)})" if names else ""
        flags_ar = f" ({'، '.join(n.ar for n in names)})" if names else ""
        if old and new and old != new:
            return LocalizedText(
                en=f"The catalog raised {element} from {old.en} to {new.en}{flags_en}.",
                ar=f"رفع الفهرس تصنيف {_LRI}{element}{_PDI} من {old.ar} إلى {new.ar}{flags_ar}.",
            )
        return LocalizedText(
            en=f"The catalog raised the classification of {element}{flags_en}.",
            ar=f"رفع الفهرس تصنيف {_LRI}{element}{_PDI}{flags_ar}.",
        )
    if key == "catalog_sensitivity_raised":
        count = int(params.get("elements") or 1)
        return LocalizedText(
            en=f"A catalog refresh raised the classification of {count} linked field(s).",
            ar=f"رفع تحديث الفهرس تصنيف {count} من الحقول المرتبطة.",
        )
    if key == "inputs_changed":
        trigger = TRIGGER_TEXT.get(str(params.get("trigger")))
        if trigger:
            return LocalizedText(
                en=f"An input changed after approval: {trigger.en}.",
                ar=f"تغيّر أحد المدخلات بعد الاعتماد: {trigger.ar}.",
            )
        return LocalizedText(
            en="An input changed after approval.", ar="تغيّر أحد المدخلات بعد الاعتماد."
        )
    return LocalizedText(en=key, ar=key)


def reasons_out(reasons: Sequence[Mapping[str, Any]] | None) -> list[ReReviewReason]:
    return [
        ReReviewReason.model_validate({**r, "text": reason_text(r).model_dump()})
        for r in reasons or []
    ]


def summary(assessment: Assessment) -> AssessmentSummary:
    return AssessmentSummary(
        id=assessment.id,
        status=_workflow(assessment.status),
        contract_status=contract_status(assessment),
        version=assessment.version,
        stale=assessment.stale,
        needs_re_review=assessment.needs_re_review,
        review_priority=assessment.review_priority,
        priority=assessment.priority,
        priority_raised=priority_raised(assessment),
        inherent_level=assessment.inherent_level,
        residual_level=assessment.residual_level,
        severity=assessment.severity,
        likelihood=assessment.likelihood,
        severity_after=assessment.severity_after,
        likelihood_after=assessment.likelihood_after,
        dpia_required=assessment.dpia_required,
        missing_count=assessment.missing_count,
        review_due_at=assessment.review_due_at,
        approved_at=assessment.approved_at,
        submitted_at=assessment.submitted_at,
        updated_at=assessment.updated_at,
    )


def l10n_of(value: Mapping[str, Any] | None) -> LocalizedText | None:
    if not value:
        return None
    return LocalizedText(en=str(value.get("en", "")), ar=str(value.get("ar", "")))


def name_of(activity: Activity) -> LocalizedText:
    return l10n_of(activity.name) or LocalizedText(en=activity.key, ar=activity.key)


def activity_row(activity: Activity, assessment: Assessment, element_count: int) -> ActivityRow:
    return ActivityRow(
        id=activity.id,
        key=activity.key,
        name=name_of(activity),
        owner=activity.owner,
        department=activity.department,
        purpose_category=(activity.facts or {}).get("purpose_category"),
        elements=element_count,
        updated_at=max(activity.updated_at, assessment.updated_at),
        assessment=summary(assessment),
    )


def list_activities(
    session: Session, *, q: str | None, status: str | None, level: str | None
) -> list[ActivityRow]:
    counts = dict(
        session.execute(
            select(ActivityElement.activity_id, func.count()).group_by(ActivityElement.activity_id)
        ).all()
    )
    rows = session.execute(
        select(Activity, Assessment).join(Assessment, Assessment.activity_id == Activity.id)
    ).all()
    out: list[ActivityRow] = []
    needle = (q or "").strip().lower()
    for activity, assessment in rows:
        row = activity_row(activity, assessment, int(counts.get(activity.id, 0)))
        if needle and needle not in (
            f"{row.name.en} {row.name.ar} {row.owner} {row.key} {row.department or ''}".lower()
        ):
            continue
        if (
            status
            and status not in (row.assessment.status, row.assessment.contract_status)
            and not (status == "needs_re_review" and row.assessment.needs_re_review)
        ):
            continue
        if level and row.assessment.residual_level != level:
            continue
        out.append(row)
    return sorted(out, key=lambda r: r.name.en.lower())


# ---------------------------------------------------------------------- activity detail
def _fact_views(
    activity: Activity,
    elements: Sequence[ActivityElement],
    result: EngineResult | None,
    factors: Sequence[FactorView],
    rules: RiskRules,
) -> list[FactView]:
    labels = fact_labels(rules)
    bases = fact_bases(activity)
    meta = activity.fact_basis or {}
    answers = activity.facts or {}
    missing = set(result.missing_fields) if result else set()
    views: list[FactView] = []
    for path in ("purpose", "data_categories", *FORM_FACTS):
        required = rules.required_fact(path)
        if path == "purpose":
            value: Any = activity.purpose
            basis = bases.get("purpose") if activity.purpose else None
        elif path == "data_categories":
            value = len(elements) if elements else None
            basis = weakest(Basis(e.basis) for e in elements) if elements else None
        else:
            value = answers.get(path)
            basis = bases.get(path) if value is not None else None
        assumed = [f.id for f in factors if f.assumed and path in f.fact_paths]
        views.append(
            FactView(
                path=path,
                label=labels.get(path, LocalizedText(en=path, ar=path)),
                value=value,
                answered=value is not None,
                required=required is not None,
                missing=path in missing and basis != Basis.AI_SUGGESTED,
                basis=basis,
                by=(meta.get(path) or {}).get("by") if basis else None,
                at=(meta.get(path) or {}).get("at") if basis else None,
                model=(meta.get(path) or {}).get("model") if basis else None,
                citation=required.citation if required else None,
                assumed_factors=assumed,
            )
        )
    return views


def element_out(element: ActivityElement) -> ElementOut:
    known = taxonomy().types.get(element.type_key)
    return ElementOut(
        id=element.id,
        catalog_element_id=element.catalog_element_id,
        system=element.system,
        table=element.table_name,
        column=element.column_name,
        label=element.label,
        type_key=element.type_key,
        type_label=known.label if known else None,
        pdpl_category=element.pdpl_category,
        flags=list(element.flags or []),
        ndmo_level=element.ndmo_level,
        basis=Basis(element.basis),
        catalog_basis=element.catalog_basis,
        catalog_confirmed=element.catalog_confirmed,
        synced_at=element.synced_at,
    )


def requests_of(session: Session, activity_id: uuid.UUID) -> list[EvidenceRequest]:
    return list(
        session.scalars(
            select(EvidenceRequest)
            .where(EvidenceRequest.activity_id == activity_id)
            .order_by(EvidenceRequest.created_at.desc())
        )
    )


def request_out(
    request: EvidenceRequest, labels: Mapping[str, LocalizedText]
) -> EvidenceRequestOut:
    return EvidenceRequestOut(
        id=request.id,
        fact_path=request.fact_path,
        label=labels.get(
            request.fact_path, LocalizedText(en=request.fact_path, ar=request.fact_path)
        ),
        requested_from=request.requested_from,
        message=request.message,
        status=request.status,
        created_at=request.created_at,
        created_by=request.created_by,
        closed_at=request.closed_at,
    )


def factor_views(
    activity: Activity,
    elements: Sequence[ActivityElement],
    result: EngineResult | None,
    rules: RiskRules,
) -> list[FactorView]:
    """Every evaluated factor of the stored result, with its basis and the facts behind it."""
    if result is None:
        return []
    labels = fact_labels(rules)
    return build_factor_views(
        result,
        rules=rules,
        taxonomy=taxonomy(),
        facts=engine_facts(activity, elements),
        fact_basis=fact_bases(activity),
        fact_labels=labels,
        elements=element_views(elements),
    )


def activity_detail(
    session: Session, activity: Activity, assessment: Assessment, *, catalog_available: bool
) -> ActivityDetail:
    rules = active_rules()
    elements = elements_of(session, activity.id)
    result = engine_result(assessment)
    factors = factor_views(activity, elements, result, rules)
    labels = fact_labels(rules)
    row = activity_row(activity, assessment, len(elements))
    return ActivityDetail(
        **row.model_dump(),
        purpose=l10n_of(activity.purpose),
        description=l10n_of(activity.description),
        systems=list(activity.systems or []),
        internal_recipients=list(activity.internal_recipients or []),
        security_measures=list(activity.security_measures or []),
        facts=_fact_views(activity, elements, result, factors, rules),
        answers=dict(activity.facts or {}),
        element_list=[element_out(e) for e in elements],
        evidence_requests=[request_out(r, labels) for r in requests_of(session, activity.id)],
        catalog_available=catalog_available,
        created_at=activity.created_at,
        created_by=activity.created_by,
        updated_by=activity.updated_by,
    )


# ---------------------------------------------------------------------- assessment detail
def _completeness(
    session: Session,
    activity: Activity,
    elements: Sequence[ActivityElement],
    result: EngineResult,
    rules: RiskRules,
) -> Completeness:
    bases = fact_bases(activity)
    unconfirmed = set(unconfirmed_facts(activity, elements))
    open_requests = {
        r.fact_path: r.id for r in requests_of(session, activity.id) if r.status == "open"
    }
    items: list[CompletenessItem] = []
    for fact in rules.required_facts:
        # An unconfirmed suggestion is unknown to the engine, but it is answered: unconfirmed.
        if fact.path in unconfirmed:
            state = "unconfirmed"
        elif fact.path in result.missing_fields:
            state = "missing"
        else:
            state = "answered"
        if fact.path == "data_categories":
            basis = weakest(Basis(e.basis) for e in elements) if elements else None
        else:
            basis = bases.get(fact.path) if state != "missing" else None
        items.append(
            CompletenessItem(
                path=fact.path,
                label=fact.label,
                citation=fact.citation,
                state=state,  # type: ignore[arg-type]
                basis=basis,
                open_request_id=open_requests.get(fact.path),
            )
        )
    missing = [i for i in items if i.state == "missing"]
    pending = [i for i in items if i.state == "unconfirmed"]
    return Completeness(
        complete=not missing,
        can_finalise=not missing and not pending,
        missing_count=len(missing),
        unconfirmed_count=len(pending),
        items=items,
        blocked_explanation=blocked_explanation(result, rules, fact_labels(rules)),
    )


def rule_context(
    facts: Mapping[str, Any], result: EngineResult, rules: RiskRules
) -> dict[str, Any]:
    ctx: dict[str, Any] = dict(facts)
    ctx["derived"] = derive_facts(facts, rules.large_volume_threshold, taxonomy())
    ctx["computed"] = {"inherent_level": result.inherent_level}
    return ctx


def mitigation_out(mitigation: Mitigation, result: EngineResult, rules: RiskRules) -> MitigationOut:
    rule = rules.mitigation(mitigation.rule_id) if mitigation.rule_id else None
    ignored = next(
        (i.reason for i in result.ignored_mitigations if i.id == mitigation.rule_id), None
    )
    applied = bool(mitigation.rule_id) and mitigation.rule_id in result.applied_mitigations
    return MitigationOut(
        id=mitigation.id,
        rule_id=mitigation.rule_id,
        title=l10n_of(mitigation.title) or LocalizedText(en="", ar=""),
        citation=rule.citation if rule else None,
        reduces=rule.reduces if rule else None,
        amount=rule.amount if rule else None,
        owner=mitigation.owner,
        due_date=mitigation.due_date,
        status=mitigation.status,  # type: ignore[arg-type]
        evidence_ref=mitigation.evidence_ref,
        notes=mitigation.notes,
        risk_keys=list(mitigation.risk_keys or []),
        evidenced=mitigation.evidenced,
        applied=applied and mitigation.evidenced,
        ignored_reason=None if applied else (ignored if mitigation.rule_id else "custom"),
        overdue=bool(
            mitigation.due_date
            and mitigation.due_date < date.today()
            and mitigation.status != "implemented"
        ),
        created_at=mitigation.created_at,
        updated_at=mitigation.updated_at,
    )


def _catalogue(ctx: Mapping[str, Any], rules: RiskRules) -> list[CatalogueMitigation]:
    return [
        CatalogueMitigation(
            id=m.id,
            title=m.title,
            citation=m.citation,
            reduces=m.reduces,
            amount=m.amount,
            explanation=m.explanation,
            relevant=jsonlogic.truthy(jsonlogic.evaluate(m.applies_if, ctx)) is not False,
            risk_keys=themes_for_mitigation(m.id),
        )
        for m in rules.mitigations
    ]


def _result_out(assessment: Assessment, result: EngineResult, rules: RiskRules) -> ResultOut:
    projected = (assessment.result or {}).get("projected") or {}
    return ResultOut(
        status=result.status,
        severity=result.severity,
        likelihood=result.likelihood,
        likelihood_points=result.likelihood_points,
        inherent_level=result.inherent_level,
        severity_after=result.severity_after,
        likelihood_after=result.likelihood_after,
        likelihood_points_after=result.likelihood_points_after,
        residual_level=result.residual_level,
        dpia_required=result.dpia_required,
        priority=result.priority,
        projected_residual_level=projected.get("residual_level"),
        projected_severity_after=projected.get("severity_after"),
        projected_likelihood_after=projected.get("likelihood_after"),
        inherent_explanation=inherent_explanation(result, rules),
        residual_explanation=residual_explanation(result, rules),
    )


def _permissions(assessment: Assessment, user: CurrentUser) -> Permissions:
    can_edit = user.has(EDIT)
    can_approve = user.has(APPROVE)
    submittable = assessment.status in ("draft", "returned") or (
        assessment.status == "approved" and assessment.stale
    )
    return Permissions(
        can_edit=can_edit,
        can_submit=can_edit and submittable,
        can_approve=can_approve and assessment.status == "submitted",
        can_return=can_approve and assessment.status == "submitted",
        can_confirm=can_approve,
    )


def assessment_detail(
    session: Session, assessment: Assessment, activity: Activity, user: CurrentUser
) -> AssessmentDetail:
    rules = active_rules()
    elements = elements_of(session, activity.id)
    mitigations = mitigations_of(session, assessment.id)
    result = engine_result(assessment)
    if result is None:  # pragma: no cover - every assessment is assessed on creation
        raise RuntimeError("assessment has no result")
    facts = engine_facts(activity, elements)
    factors = factor_views(activity, elements, result, rules)
    fact_list = _fact_views(activity, elements, result, factors, rules)
    versions = session.scalars(
        select(AssessmentVersion)
        .where(AssessmentVersion.assessment_id == assessment.id)
        .order_by(AssessmentVersion.version.desc())
    )
    comparisons = session.scalars(
        select(Comparison)
        .where(Comparison.assessment_id == assessment.id)
        .order_by(Comparison.created_at.desc(), Comparison.to_version.desc())
    )
    history = session.scalars(
        select(WorkflowEvent)
        .where(WorkflowEvent.assessment_id == assessment.id)
        .order_by(WorkflowEvent.created_at.desc())
    )
    triggers = [f for f in factors if f.kind == "dpia_trigger"]
    return AssessmentDetail(
        summary=summary(assessment),
        activity=ActivityRef(
            id=activity.id,
            key=activity.key,
            name=name_of(activity),
            owner=activity.owner,
            department=activity.department,
            purpose=l10n_of(activity.purpose),
        ),
        rules_version=assessment.rules_version or rules.version,
        rules_approval=rules.approval.status,
        input_hash=assessment.input_hash,
        approved_input_hash=assessment.approved_input_hash,
        approved_version=assessment.approved_version,
        approved_by=assessment.approved_by,
        submitted_by=assessment.submitted_by,
        returned_comment=assessment.returned_comment,
        re_review_reasons=reasons_out(assessment.re_review_reasons),
        result=_result_out(assessment, result, rules),
        completeness=_completeness(session, activity, elements, result, rules),
        screening=Screening(
            required=result.dpia_required,
            triggers=[
                ScreeningTrigger(
                    id=f.id,
                    present=f.present,
                    assumed=f.assumed,
                    basis=f.basis,
                    citation=f.citation,
                    explanation=f.explanation,
                    phase=f.phase,
                )
                for f in triggers
            ],
            requirement_citation=DPIA_REQUIREMENT.article,
            requirement_ref=DPIA_REQUIREMENT,
        ),
        factors=[f for f in factors if f.kind != "dpia_trigger"],
        risks=build_risks(result, factors, rules, [m.rule_id for m in mitigations if m.rule_id]),
        assumptions=build_assumptions(factors, rules, facts),
        confirmed_facts=[f for f in fact_list if f.answered and f.basis is not None],
        mitigations=[mitigation_out(m, result, rules) for m in mitigations],
        mitigation_catalogue=_catalogue(rule_context(facts, result, rules), rules),
        comparisons=[
            ComparisonOut(
                id=c.id,
                created_at=c.created_at,
                actor=c.actor,
                trigger=c.trigger,
                from_version=c.from_version,
                to_version=c.to_version,
                mitigation_title=l10n_of(c.mitigation_title),
                before=c.before,  # type: ignore[arg-type]
                after=c.after,  # type: ignore[arg-type]
                change=c.change,
                explanation=LocalizedText.model_validate(c.explanation),
                details=[LocalizedText.model_validate(d) for d in c.details],
            )
            for c in comparisons
        ],
        versions=[
            VersionOut(
                version=v.version,
                created_at=v.created_at,
                actor=v.actor,
                trigger=v.trigger,
                trigger_params=v.trigger_params,
                input_hash=v.input_hash,
                rules_version=v.rules_version,
                inherent_level=v.inherent_level,
                residual_level=v.residual_level,
                priority=v.priority,
            )
            for v in versions
        ],
        history=[
            WorkflowEventOut(
                id=h.id,
                created_at=h.created_at,
                action=h.action,
                version=h.version,
                actor=h.actor,
                comment=h.comment,
                input_hash=h.input_hash,
                params=h.params,
            )
            for h in history
        ],
        permissions=_permissions(assessment, user),
    )


# ---------------------------------------------------------------------- overview (home)
def _queue_item(activity: Activity, assessment: Assessment) -> QueueItem:
    return QueueItem(
        assessment_id=assessment.id,
        activity_id=activity.id,
        name=name_of(activity),
        owner=activity.owner,
        status=_workflow(assessment.status),
        contract_status=contract_status(assessment),
        stale=assessment.stale,
        review_priority=assessment.review_priority,
        priority=assessment.priority,
        priority_raised=priority_raised(assessment),
        residual_level=assessment.residual_level,
        reasons=reasons_out(assessment.re_review_reasons),
        review_due_at=assessment.review_due_at,
        missing_count=assessment.missing_count,
    )


def _urgency(item: QueueItem) -> tuple[int, str]:
    order = list(PRIORITY_ORDER)
    rank = order.index(item.review_priority) if item.review_priority in order else 0
    due = item.review_due_at.isoformat() if item.review_due_at else "9999"
    return (-rank, due)


def _heatmap(
    pairs: Sequence[tuple[Activity, Assessment]], rules: RiskRules, *, residual: bool
) -> list[HeatCell]:
    cells: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for activity, assessment in pairs:
        sev = assessment.severity_after if residual else assessment.severity
        lik = assessment.likelihood_after if residual else assessment.likelihood
        if sev is None or lik is None:
            continue
        cells.setdefault((sev, lik), []).append(
            {
                "assessment_id": str(assessment.id),
                "activity_id": str(activity.id),
                "name": name_of(activity).model_dump(),
                # What the cell's list shows, and where the activity sits on the other map.
                "owner": activity.owner,
                "status": assessment.status,
                "stale": assessment.stale,
                "dpia_required": assessment.dpia_required,
                "missing_count": assessment.missing_count,
                "inherent_level": assessment.inherent_level,
                "residual_level": assessment.residual_level,
                "inherent": [assessment.severity, assessment.likelihood],
                "residual": [assessment.severity_after, assessment.likelihood_after],
            }
        )
    return [
        HeatCell(
            severity=sev,
            likelihood=lik,
            level=rules.matrix_level(sev, lik),
            count=len(cells.get((sev, lik), [])),
            activities=cells.get((sev, lik), []),
        )
        for sev in (4, 3, 2, 1)
        for lik in (1, 2, 3, 4)
    ]


def overview(session: Session, *, catalog_available: bool) -> Overview:
    rules = active_rules()
    pairs = [
        (a, s)
        for a, s in session.execute(
            select(Activity, Assessment).join(Assessment, Assessment.activity_id == Activity.id)
        ).all()
    ]
    items = [(_queue_item(a, s), s) for a, s in pairs]
    queue = sorted((i for i, s in items if s.needs_re_review), key=_urgency)
    pending = sorted((i for i, s in items if s.status == "submitted"), key=_urgency)
    blocked = sorted((i for i, s in items if s.missing_count > 0), key=_urgency)
    kpis = OverviewKpis(
        activities=len(pairs),
        high_residual=sum(1 for _, s in pairs if s.residual_level in HIGH_LEVELS),
        dpia_required=sum(1 for _, s in pairs if s.dpia_required),
        pending_approval=len(pending),
        stale=sum(1 for _, s in pairs if s.stale),
        needs_re_review=len(queue),
        blocked=len(blocked),
        approved=sum(1 for _, s in pairs if s.status == "approved" and not s.stale),
    )
    return Overview(
        kpis=kpis,
        heatmap_inherent=_heatmap(pairs, rules, residual=False),
        heatmap_residual=_heatmap(pairs, rules, residual=True),
        re_review_queue=queue,
        pending_approval=pending,
        blocked=blocked,
        catalog_available=catalog_available,
        rules_version=rules.version,
        rules_approval=rules.approval.status,
        rules_last_verified=rules.last_verified,
    )
