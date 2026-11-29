"""Read models of the Risk visuals: the activity's data-flow map, the before/after steps, the
mitigation action board and the catalog -> activities lineage. Read only; the routes in api.py
check the permission.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ai.types import Basis
from app.core.i18n import LocalizedText
from app.modules.risk import jsonlogic
from app.modules.risk.explain import THEMES_BY_KEY, RiskView, build_risks
from app.modules.risk.flow import (
    ElementInfo,
    FlowEdge,
    FlowFactor,
    FlowInput,
    FlowMissing,
    FlowMitigation,
    FlowNode,
    MitigationInfo,
    build_flow,
)
from app.modules.risk.models import Activity, ActivityElement, Assessment, Comparison, Mitigation
from app.modules.risk.rules import LEVEL_ORDER, RiskRules, active_rules
from app.modules.risk.schemas import MitigationOut
from app.modules.risk.service import (
    elements_of,
    engine_facts,
    engine_result,
    fact_bases,
    fact_labels,
    mitigations_of,
    unconfirmed_facts,
)
from app.modules.risk.steps import ComparisonInfo, SafeguardInfo, StepsOut, walk
from app.modules.risk.taxonomy import taxonomy
from app.modules.risk.views import (
    factor_views,
    l10n_of,
    mitigation_out,
    name_of,
    requests_of,
    rule_context,
)

DUE_SOON_DAYS = 14


def _result(assessment: Assessment) -> Any:
    result = engine_result(assessment)
    if result is None:  # pragma: no cover - every assessment is assessed on creation
        raise RuntimeError("assessment has no result")
    return result


def _relevant(rule_id: str | None, ctx: dict[str, Any], rules: RiskRules) -> bool:
    rule = rules.mitigation(rule_id) if rule_id else None
    if rule is None:
        return True
    return jsonlogic.truthy(jsonlogic.evaluate(rule.applies_if, ctx)) is not False


# ---------------------------------------------------------------------- data-flow map
class FlowOut(BaseModel):
    activity_id: uuid.UUID
    assessment_id: uuid.UUID
    name: LocalizedText
    version: int
    workflow_status: str
    stale: bool
    assessment_state: str  # complete | blocked_missing_information
    inherent_level: str
    residual_level: str
    projected_residual_level: str | None
    dpia_required: bool
    dpia_triggers: list[str]
    catalog_available: bool
    rules_version: str
    nodes: list[FlowNode]
    edges: list[FlowEdge]
    factors: list[FlowFactor]
    mitigations: list[FlowMitigation]
    missing: list[FlowMissing]


def activity_flow(
    session: Session, activity: Activity, assessment: Assessment, *, catalog_available: bool
) -> FlowOut:
    rules = active_rules()
    tax = taxonomy()
    elements = elements_of(session, activity.id)
    result = _result(assessment)
    factors = factor_views(activity, elements, result, rules)
    outs = [mitigation_out(m, result, rules) for m in mitigations_of(session, assessment.id)]
    meta = activity.fact_basis or {}
    data = FlowInput(
        answers=dict(activity.facts or {}),
        engine_facts=engine_facts(activity, elements),
        fact_basis=fact_bases(activity),
        fact_models={p: str(v["model"]) for p, v in meta.items() if (v or {}).get("model")},
        purpose=l10n_of(activity.purpose),
        systems=list(activity.systems or []),
        internal_recipients=list(activity.internal_recipients or []),
        elements=[
            ElementInfo(
                id=e.id,
                label=e.label,
                type_key=e.type_key,
                pdpl_category=e.pdpl_category,
                flags=list(e.flags or []),
                basis=Basis(e.basis),
                catalog_element_id=e.catalog_element_id,
                system=e.system,
                table=e.table_name,
                column=e.column_name,
            )
            for e in elements
        ],
        mitigations=[
            MitigationInfo.model_validate(m.model_dump(include=set(MitigationInfo.model_fields)))
            for m in outs
        ],
        open_requests={
            r.fact_path: r.id for r in requests_of(session, activity.id) if r.status == "open"
        },
        unconfirmed=unconfirmed_facts(activity, elements),
        labels=fact_labels(rules),
    )
    graph = build_flow(data, result, factors, rules, tax)
    projected = (assessment.result or {}).get("projected") or {}
    return FlowOut(
        activity_id=activity.id,
        assessment_id=assessment.id,
        name=name_of(activity),
        version=assessment.version,
        workflow_status=assessment.status,
        stale=assessment.stale,
        assessment_state=result.status,
        inherent_level=result.inherent_level,
        residual_level=result.residual_level,
        projected_residual_level=projected.get("residual_level"),
        dpia_required=result.dpia_required,
        dpia_triggers=list(result.dpia_triggers),
        catalog_available=catalog_available,
        rules_version=assessment.rules_version or rules.version,
        **graph.model_dump(),
    )


# ---------------------------------------------------------------------- before / after
def assessment_steps(session: Session, assessment: Assessment) -> StepsOut:
    rules = active_rules()
    activity = session.get(Activity, assessment.activity_id)
    if activity is None:  # pragma: no cover - cascade
        raise RuntimeError("assessment without activity")
    elements = elements_of(session, activity.id)
    facts = engine_facts(activity, elements)
    result = _result(assessment)
    ctx = rule_context(facts, result, rules)
    mitigations = mitigations_of(session, assessment.id)
    safeguards = []
    for m in mitigations:
        out = mitigation_out(m, result, rules)
        safeguards.append(
            SafeguardInfo(
                id=m.id,
                rule_id=m.rule_id,
                title=out.title,
                owner=m.owner,
                status=m.status,
                due_date=m.due_date,
                overdue=out.overdue,
                evidenced=m.evidenced,
                applied=out.applied,
                ignored_reason=out.ignored_reason,
                updated_at=m.updated_at,
                relevant=_relevant(m.rule_id, ctx, rules),
            )
        )
    comparisons = [
        ComparisonInfo(
            id=c.id,
            created_at=c.created_at,
            actor=c.actor,
            from_version=c.from_version,
            to_version=c.to_version,
            mitigation_id=c.mitigation_id,
            before_applied=list((c.before or {}).get("applied_mitigations", [])),
            after_applied=list((c.after or {}).get("applied_mitigations", [])),
            explanation=LocalizedText.model_validate(c.explanation),
        )
        for c in session.scalars(
            select(Comparison)
            .where(Comparison.assessment_id == assessment.id)
            .order_by(Comparison.created_at, Comparison.to_version)
        )
    ]
    return walk(facts, result, safeguards, comparisons, rules, taxonomy())


# ---------------------------------------------------------------------- action board
class RiskLink(BaseModel):
    key: str
    title: LocalizedText
    residual_level: str


class ActionItem(BaseModel):
    id: uuid.UUID
    assessment_id: uuid.UUID
    activity_id: uuid.UUID
    activity_name: LocalizedText
    activity_owner: str
    workflow_status: str
    activity_residual_level: str | None
    rule_id: str | None
    title: LocalizedText
    owner: str
    due_date: date | None
    status: str
    evidence_ref: str | None
    evidenced: bool
    applied: bool
    ignored_reason: str | None
    overdue: bool
    due_soon: bool
    reduces: str | None
    amount: int | None
    risks: list[RiskLink]
    risk_level: str | None  # the highest residual level among the risks it addresses
    updated_at: datetime


class SuggestedSafeguard(BaseModel):
    id: str
    title: LocalizedText


class UncoveredRisk(BaseModel):
    assessment_id: uuid.UUID
    activity_id: uuid.UUID
    activity_name: LocalizedText
    activity_owner: str
    risk_key: str
    risk_title: LocalizedText
    inherent_level: str
    residual_level: str
    suggested: list[SuggestedSafeguard]


class NamedRef(BaseModel):
    id: uuid.UUID
    name: LocalizedText


class BoardCounts(BaseModel):
    planned: int = 0
    in_progress: int = 0
    implemented: int = 0
    overdue: int = 0
    unevidenced: int = 0  # implemented, but no evidence: does not lower risk yet
    uncovered: int = 0


class ActionBoard(BaseModel):
    items: list[ActionItem]
    uncovered: list[UncoveredRisk]
    owners: list[str]
    activities: list[NamedRef]
    counts: BoardCounts = Field(default_factory=BoardCounts)


def _level_rank(level: str | None) -> int:
    return LEVEL_ORDER.index(level) if level in LEVEL_ORDER else -1


def _links(m: Mitigation | MitigationOut, risks: Sequence[RiskView]) -> list[RiskLink]:
    keys = set(m.risk_keys or [])
    return [
        RiskLink(key=r.key, title=r.title, residual_level=r.residual_level)
        for r in risks
        if r.key in keys
        or (m.rule_id and m.rule_id in THEMES_BY_KEY[r.key].mitigations)
        or (m.rule_id and m.rule_id in r.applied_mitigations)
    ]


def action_board(
    session: Session,
    *,
    activity_id: uuid.UUID | None = None,
    owner: str | None = None,
    level: str | None = None,
    status: str | None = None,
) -> ActionBoard:
    """Every safeguard with its owner, due date and status, plus the risks that have none."""
    rules = active_rules()
    today = date.today()
    pairs = session.execute(
        select(Activity, Assessment).join(Assessment, Assessment.activity_id == Activity.id)
    ).all()
    items: list[ActionItem] = []
    uncovered: list[UncoveredRisk] = []
    owners: set[str] = set()
    activities: list[NamedRef] = []
    counts = BoardCounts()
    catalogue = {m.id: m.title for m in rules.mitigations}
    for activity, assessment in pairs:
        activities.append(NamedRef(id=activity.id, name=name_of(activity)))
        result = engine_result(assessment)
        if result is None:  # pragma: no cover
            continue
        elements = elements_of(session, activity.id)
        mitigations = mitigations_of(session, assessment.id)
        factors = factor_views(activity, elements, result, rules)
        risks = build_risks(result, factors, rules, [m.rule_id for m in mitigations if m.rule_id])
        covered: set[str] = set()
        for m in mitigations:
            owners.add(m.owner)
            out = mitigation_out(m, result, rules)
            links = _links(out, risks)
            covered |= {link.key for link in links}
            top = max((link.residual_level for link in links), key=_level_rank, default=None)
            items.append(
                ActionItem(
                    id=m.id,
                    assessment_id=assessment.id,
                    activity_id=activity.id,
                    activity_name=name_of(activity),
                    activity_owner=activity.owner,
                    workflow_status=assessment.status,
                    activity_residual_level=assessment.residual_level,
                    rule_id=m.rule_id,
                    title=out.title,
                    owner=m.owner,
                    due_date=m.due_date,
                    status=m.status,
                    evidence_ref=m.evidence_ref,
                    evidenced=m.evidenced,
                    applied=out.applied,
                    ignored_reason=out.ignored_reason,
                    overdue=out.overdue,
                    due_soon=bool(
                        m.due_date
                        and m.status != "implemented"
                        and today <= m.due_date <= today + timedelta(days=DUE_SOON_DAYS)
                    ),
                    reduces=out.reduces,
                    amount=out.amount,
                    risks=links,
                    risk_level=top or assessment.residual_level,
                    updated_at=m.updated_at,
                )
            )
        ctx = rule_context(engine_facts(activity, elements), result, rules)
        for risk in risks:
            if risk.key in covered or risk.residual_level == "low":
                continue
            uncovered.append(
                UncoveredRisk(
                    assessment_id=assessment.id,
                    activity_id=activity.id,
                    activity_name=name_of(activity),
                    activity_owner=activity.owner,
                    risk_key=risk.key,
                    risk_title=risk.title,
                    inherent_level=risk.inherent_level,
                    residual_level=risk.residual_level,
                    suggested=[
                        SuggestedSafeguard(id=s, title=catalogue[s])
                        for s in risk.suggested_mitigations
                        if s in catalogue and _relevant(s, ctx, rules)
                    ],
                )
            )

    def keep(activity: uuid.UUID, item_owner: str | None, item_level: str | None) -> bool:
        return (
            (activity_id is None or activity == activity_id)
            and (not owner or item_owner == owner)
            and (not level or item_level == level)
        )

    items = [
        i
        for i in items
        if keep(i.activity_id, i.owner, i.risk_level) and (not status or i.status == status)
    ]
    uncovered = [
        u
        for u in uncovered
        if keep(u.activity_id, u.activity_owner if owner else None, u.residual_level) and not status
    ]
    for i in items:
        setattr(counts, i.status, getattr(counts, i.status) + 1)
        counts.overdue += int(i.overdue)
        counts.unevidenced += int(i.status == "implemented" and not i.evidenced)
    counts.uncovered = len(uncovered)
    items.sort(key=lambda i: (not i.overdue, i.due_date or date.max, i.activity_name.en))
    uncovered.sort(key=lambda u: (-_level_rank(u.residual_level), u.activity_name.en))
    return ActionBoard(
        items=items,
        uncovered=uncovered,
        owners=sorted(owners, key=str.lower),
        activities=sorted(activities, key=lambda a: a.name.en.lower()),
        counts=counts,
    )


# ---------------------------------------------------------------------- lineage
class LineageActivity(BaseModel):
    activity_id: uuid.UUID
    assessment_id: uuid.UUID
    name: LocalizedText
    owner: str
    residual_level: str | None
    workflow_status: str
    stale: bool
    needs_re_review: bool


class LineageElement(BaseModel):
    catalog_element_id: str
    linked: bool  # a real catalog id (False: a synthetic `demo:` id, not yet linked)
    system: str | None
    table: str | None
    column: str | None
    label: str
    type_key: str
    type_label: LocalizedText | None
    pdpl_category: str
    flags: list[str]
    activities: list[LineageActivity]


class LineageOut(BaseModel):
    elements: list[LineageElement]
    shared: int  # elements used by more than one activity
    catalog_available: bool


def lineage(session: Session, *, q: str | None, catalog_available: bool) -> LineageOut:
    """Catalog elements -> the activities that use them (the register's side of the lineage)."""
    rows = session.execute(
        select(ActivityElement, Activity, Assessment)
        .join(Activity, Activity.id == ActivityElement.activity_id)
        .join(Assessment, Assessment.activity_id == Activity.id)
        .where(ActivityElement.catalog_element_id.is_not(None))
    ).all()
    tax = taxonomy()
    by_id: dict[str, LineageElement] = {}
    for element, activity, assessment in rows:
        cid = str(element.catalog_element_id)
        entry = by_id.get(cid)
        if entry is None:
            known = tax.types.get(element.type_key)
            entry = by_id[cid] = LineageElement(
                catalog_element_id=cid,
                linked=not cid.startswith("demo:"),
                system=element.system,
                table=element.table_name,
                column=element.column_name,
                label=element.label,
                type_key=element.type_key,
                type_label=known.label if known else None,
                pdpl_category=element.pdpl_category,
                flags=list(element.flags or []),
                activities=[],
            )
        # The most sensitive reading across the activities wins (highest wins).
        if element.pdpl_category == "sensitive":
            entry.pdpl_category = "sensitive"
        entry.flags = sorted(set(entry.flags) | set(element.flags or []))
        entry.activities.append(
            LineageActivity(
                activity_id=activity.id,
                assessment_id=assessment.id,
                name=name_of(activity),
                owner=activity.owner,
                residual_level=assessment.residual_level,
                workflow_status=assessment.status,
                stale=assessment.stale,
                needs_re_review=assessment.needs_re_review,
            )
        )
    needle = (q or "").strip().lower()
    elements = [
        e
        for e in by_id.values()
        if not needle
        or needle in f"{e.label} {e.type_key} {' '.join(a.name.en for a in e.activities)}".lower()
        or any(needle in a.name.ar for a in e.activities)
    ]
    for e in elements:
        e.activities.sort(key=lambda a: a.name.en.lower())
    elements.sort(key=lambda e: (-len(e.activities), e.pdpl_category != "sensitive", e.label))
    return LineageOut(
        elements=elements,
        shared=sum(1 for e in elements if len(e.activities) > 1),
        catalog_available=catalog_available,
    )
