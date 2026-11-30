"""`risk.query` capability (app.core.contracts.risk) and the module's dashboard summary.

The same object also implements the explore extension `RiskExploreQuery`: the register, the
assessment detail and the lineage from catalog elements to the activities that use them. Read
only; access control is the caller's (the contract carries no user).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.contracts.common import DashboardSummary, Kpi
from app.core.contracts.risk import (
    RISK_LEVELS,
    ActionBoardRef,
    ActionItemRef,
    ActivityElementRef,
    ActivityRef,
    AssessmentRef,
    AssessmentStatus,
    AssessmentStepRef,
    ComparisonRef,
    DpiaTriggerRef,
    EvidenceRequestRef,
    MitigationRef,
    RiskItemRef,
    RiskLevel,
    UncoveredRiskRef,
)
from app.core.contracts.risk import AssessmentDetail as ContractAssessmentDetail
from app.core.i18n import LocalizedText, l10n
from app.core.security.principal import CurrentUser
from app.modules.risk.explain import (
    build_assumptions,
    build_risks,
    inherent_explanation,
    join,
    residual_explanation,
)
from app.modules.risk.models import Activity, ActivityElement, Assessment, Comparison
from app.modules.risk.permissions import APPROVE
from app.modules.risk.rules import active_rules
from app.modules.risk.service import (
    elements_of,
    engine_facts,
    engine_result,
    fact_bases,
    fact_labels,
    mitigations_of,
)
from app.modules.risk.views import (
    contract_status,
    factor_views,
    mitigation_out,
    reason_text,
    requests_of,
)
from app.modules.risk.visuals import action_board, assessment_steps

# The contract uses the rules' level keys (low | medium | high | very_high).
_CONTRACT_LEVELS: dict[str, RiskLevel] = {level: level for level in RISK_LEVELS}


def _level(value: str | None) -> RiskLevel | None:
    return _CONTRACT_LEVELS.get(value or "")


def _text(value: object) -> LocalizedText | None:
    if not isinstance(value, dict) or not value:
        return None
    return LocalizedText(en=str(value.get("en", "")), ar=str(value.get("ar", "")))


def to_ref(activity: Activity, assessment: Assessment) -> AssessmentRef:
    name = activity.name or {}
    result = assessment.result or {}
    return AssessmentRef(
        id=str(assessment.id),
        title=str(name.get("en") or name.get("ar") or activity.key),
        status=contract_status(assessment),
        inherent_level=_level(assessment.inherent_level),
        residual_level=_level(assessment.residual_level),
        dpia_required=assessment.dpia_required,
        approved_at=assessment.approved_at if assessment.status == "approved" else None,
        activity_id=str(activity.id),
        activity_key=activity.key,
        name=LocalizedText(en=str(name.get("en", "")), ar=str(name.get("ar", ""))),
        version=assessment.version,
        workflow_status=assessment.status,
        stale=assessment.stale,
        needs_re_review=assessment.needs_re_review,
        review_priority=assessment.review_priority,
        missing_facts=list(result.get("missing_fields", [])),
        dpia_triggers=list(result.get("dpia_triggers", [])),
        inherent_level_key=assessment.inherent_level,
        residual_level_key=assessment.residual_level,
    )


def element_ref(element: ActivityElement) -> ActivityElementRef:
    return ActivityElementRef(
        label=element.label,
        type_key=element.type_key,
        pdpl_category=element.pdpl_category,
        flags=list(element.flags or []),
        basis=element.basis,
        catalog_element_id=element.catalog_element_id,
        system=element.system,
        table=element.table_name,
        column=element.column_name,
    )


def activity_ref(
    activity: Activity, elements: Sequence[ActivityElement], assessment_id: uuid.UUID | None
) -> ActivityRef:
    name = _text(activity.name) or LocalizedText(en=activity.key, ar=activity.key)
    return ActivityRef(
        id=str(activity.id),
        key=activity.key,
        name=name,
        purpose=_text(activity.purpose),
        description=_text(activity.description),
        owner=activity.owner,
        department=activity.department,
        systems=list(activity.systems or []),
        internal_recipients=list(activity.internal_recipients or []),
        security_measures=list(activity.security_measures or []),
        facts=dict(activity.facts or {}),
        fact_basis={path: basis.value for path, basis in fact_bases(activity).items()},
        elements=[element_ref(e) for e in elements],
        assessment_id=str(assessment_id) if assessment_id else None,
    )


class RiskQueryService:
    """Read access to the register, its assessments and the action board for other modules
    (and the assistant): `RiskQuery`, `RiskExploreQuery` and `RiskActionQuery`."""

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------ RiskQuery
    def assessment(self, assessment_id: str) -> AssessmentRef | None:
        key = _uuid(assessment_id)
        if key is None:
            return None
        row = self.session.execute(
            select(Activity, Assessment)
            .join(Assessment, Assessment.activity_id == Activity.id)
            .where(Assessment.id == key)
        ).first()
        return to_ref(row[0], row[1]) if row else None

    def assessments(self, *, status: AssessmentStatus | None = None) -> list[AssessmentRef]:
        rows = self.session.execute(
            select(Activity, Assessment).join(Assessment, Assessment.activity_id == Activity.id)
        ).all()
        refs = [to_ref(a, s) for a, s in rows]
        if status is not None:
            refs = [r for r in refs if r.status == status]
        return sorted(refs, key=lambda r: r.title.lower())

    # ------------------------------------------------------------------ RiskExploreQuery
    def activities(self, *, q: str | None = None) -> list[ActivityRef]:
        rows = self.session.execute(
            select(Activity, Assessment.id).outerjoin(
                Assessment, Assessment.activity_id == Activity.id
            )
        ).all()
        needle = (q or "").strip().lower()
        out: list[ActivityRef] = []
        for activity, assessment_id in rows:
            ref = activity_ref(activity, elements_of(self.session, activity.id), assessment_id)
            if needle and needle not in _haystack(ref):
                continue
            out.append(ref)
        return sorted(out, key=lambda r: r.name.en.lower())

    def activity(self, activity_id: str) -> ActivityRef | None:
        key = _uuid(activity_id)
        activity = self.session.get(Activity, key) if key else None
        if activity is None:
            return None
        assessment_id = self.session.scalar(
            select(Assessment.id).where(Assessment.activity_id == activity.id)
        )
        return activity_ref(activity, elements_of(self.session, activity.id), assessment_id)

    def assessment_detail(self, assessment_id: str) -> ContractAssessmentDetail | None:
        key = _uuid(assessment_id)
        assessment = self.session.get(Assessment, key) if key else None
        if assessment is None:
            return None
        activity = self.session.get(Activity, assessment.activity_id)
        result = engine_result(assessment)
        if activity is None or result is None:
            return None
        rules = active_rules()
        elements = elements_of(self.session, activity.id)
        mitigations = mitigations_of(self.session, assessment.id)
        factors = factor_views(activity, elements, result, rules)
        by_id = {f.id: f for f in factors}
        risks = build_risks(result, factors, rules, [m.rule_id for m in mitigations if m.rule_id])
        comparisons = self.session.scalars(
            select(Comparison)
            .where(Comparison.assessment_id == assessment.id)
            .order_by(Comparison.created_at.desc(), Comparison.to_version.desc())
        )
        ref = to_ref(activity, assessment)
        overdue = {m.id: mitigation_out(m, result, rules).overdue for m in mitigations}
        labels = fact_labels(rules)
        return ContractAssessmentDetail(
            **ref.model_dump(),
            explanation=join(
                [inherent_explanation(result, rules), residual_explanation(result, rules)]
            ),
            risks=[
                RiskItemRef(
                    key=r.key,
                    title=r.title,
                    inherent_level=_level(r.inherent_level),
                    residual_level=_level(r.residual_level),
                    factors=[
                        by_id[f].explanation
                        for f in (*r.likelihood_factors, *r.severity_factors)
                        if f in by_id
                    ],
                    explanation=r.explanation,
                )
                for r in risks
            ],
            assumptions=[
                a.text for a in build_assumptions(factors, rules, engine_facts(activity, elements))
            ],
            mitigations=[
                MitigationRef(
                    id=str(m.id),
                    title=_text(m.title) or LocalizedText(en="", ar=""),
                    rule_id=m.rule_id,
                    owner=m.owner,
                    due_date=m.due_date,
                    status=m.status,
                    evidenced=m.evidenced,
                    risk_keys=list(m.risk_keys or []),
                    overdue=overdue.get(m.id, False),
                )
                for m in mitigations
            ],
            comparisons=[
                ComparisonRef(
                    created_at=c.created_at,
                    trigger=c.trigger,
                    from_version=c.from_version,
                    to_version=c.to_version,
                    change=c.change,
                    before_level=_level((c.before or {}).get("residual_level")),
                    after_level=_level((c.after or {}).get("residual_level")),
                    explanation=LocalizedText.model_validate(c.explanation),
                )
                for c in comparisons
            ],
            re_review_reasons=[reason_text(r) for r in assessment.re_review_reasons or []],
            dpia_screening=[
                DpiaTriggerRef(
                    id=f.id,
                    present=f.present,
                    assumed=f.assumed,
                    basis=str(f.basis.value if hasattr(f.basis, "value") else f.basis),
                    citation=_citation(f.citation),
                    explanation=f.explanation,
                )
                for f in factors
                if f.kind == "dpia_trigger"
            ],
            evidence_requests=[
                EvidenceRequestRef(
                    id=str(r.id),
                    fact_path=r.fact_path,
                    label=labels.get(r.fact_path),
                    requested_from=r.requested_from,
                    status=r.status,
                    created_at=r.created_at,
                    closed_at=r.closed_at,
                )
                for r in requests_of(self.session, activity.id)
            ],
            returned_comment=assessment.returned_comment,
            **self._steps(assessment),
        )

    def _steps(self, assessment: Assessment) -> dict[str, Any]:
        """The before/after walk of the assessment page, when it can be built."""
        try:
            walk = assessment_steps(self.session, assessment)
        except Exception:  # noqa: BLE001 - optional context; the detail stands without it
            return {}
        steps = []
        for step in walk.steps:
            level = _level(step.level)
            if level is None:
                continue
            steps.append(
                AssessmentStepRef(
                    kind=step.kind,
                    level=level,
                    title=step.title,
                    owner=step.owner,
                    status=step.status,
                    level_change=step.level_change,
                    explanation=step.explanation,
                )
            )
        return {"steps": steps, "projected_residual_level": _level(walk.projected_level)}

    # ------------------------------------------------------------------ RiskActionQuery
    def action_board(self) -> ActionBoardRef:
        """The action board as the Risk page shows it (no filters)."""
        board = action_board(self.session)
        return ActionBoardRef(
            items=[
                ActionItemRef(
                    id=str(i.id),
                    activity_id=str(i.activity_id),
                    activity=i.activity_name,
                    activity_owner=i.activity_owner,
                    assessment_id=str(i.assessment_id),
                    title=i.title,
                    owner=i.owner,
                    due_date=i.due_date,
                    status=i.status,
                    evidenced=i.evidenced,
                    applied=i.applied,
                    overdue=i.overdue,
                    due_soon=i.due_soon,
                    risk_level=_level(i.risk_level),
                    risks=[link.title for link in i.risks],
                )
                for i in board.items
            ],
            uncovered=[
                UncoveredRiskRef(
                    activity_id=str(u.activity_id),
                    activity=u.activity_name,
                    activity_owner=u.activity_owner,
                    assessment_id=str(u.assessment_id),
                    risk_key=u.risk_key,
                    risk=u.risk_title,
                    inherent_level=_level(u.inherent_level),
                    residual_level=_level(u.residual_level),
                    suggested=[s.title for s in u.suggested],
                )
                for u in board.uncovered
            ],
            counts=board.counts.model_dump(),
            as_of=date.today(),
        )

    def activities_using(self, catalog_element_ids: list[str]) -> list[ActivityRef]:
        """Activities that use any of these catalog elements (lineage from the catalog)."""
        ids = [i for i in dict.fromkeys(catalog_element_ids) if i]
        if not ids:
            return []
        activity_ids = set(
            self.session.scalars(
                select(ActivityElement.activity_id).where(
                    ActivityElement.catalog_element_id.in_(ids)
                )
            )
        )
        out = [r for r in (self.activity(str(a)) for a in activity_ids) if r is not None]
        return sorted(out, key=lambda r: r.name.en.lower())


def _citation(value: object) -> str:
    """A rule citation as text: its article ("IR Art. 25(1)(a)") or "platform_proposed"."""
    article = getattr(value, "article", None)
    return str(article) if article else str(value)


def _uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _haystack(ref: ActivityRef) -> str:
    parts = [
        ref.key,
        ref.name.en,
        ref.name.ar,
        ref.owner,
        ref.department or "",
        ref.purpose.en if ref.purpose else "",
        ref.purpose.ar if ref.purpose else "",
        *ref.systems,
    ]
    return " ".join(parts).lower()


def dashboard(session: Session, user: CurrentUser) -> DashboardSummary:
    assessments = list(session.scalars(select(Assessment)))
    high = sum(1 for a in assessments if a.residual_level in ("high", "very_high"))
    dpia = sum(1 for a in assessments if a.dpia_required)
    pending = sum(1 for a in assessments if a.status == "submitted")
    stale = sum(1 for a in assessments if a.stale)
    re_review = sum(1 for a in assessments if a.needs_re_review)
    reviews = pending + sum(1 for a in assessments if a.needs_re_review and a.status != "submitted")
    return DashboardSummary(
        kpis=[
            Kpi(
                key="activities",
                label=l10n("Processing activities", "أنشطة المعالجة"),
                value=len(assessments),
            ),
            Kpi(
                key="high_residual",
                label=l10n("High / very high residual", "مخاطر متبقية مرتفعة أو مرتفعة جداً"),
                value=high,
                tone="danger" if high else "good",
            ),
            Kpi(
                key="dpia_required", label=l10n("DPIAs required", "تقييمات أثر مطلوبة"), value=dpia
            ),
            Kpi(
                key="pending_approval",
                label=l10n("Pending approval", "بانتظار الاعتماد"),
                value=pending,
                tone="warning" if pending else "neutral",
            ),
            Kpi(
                key="stale",
                label=l10n("Stale approvals", "اعتمادات متقادمة"),
                value=stale,
                tone="warning" if stale else "good",
            ),
            Kpi(
                key="needs_re_review",
                label=l10n("Needs re-review", "تحتاج إعادة مراجعة"),
                value=re_review,
                tone="warning" if re_review else "neutral",
            ),
        ],
        pending_reviews=reviews if user.has(APPROVE) else re_review,
    )
