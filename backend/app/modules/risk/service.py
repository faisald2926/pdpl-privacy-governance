"""Risk services: the activity register, the re-assessment pipeline, the approval workflow and
the reaction to catalog reclassifications. Routes, the event handler and the demo seed all go
through these functions, so every path versions, compares, flags and audits the same way.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit, events
from app.core.ai.types import Basis
from app.core.contracts.catalog import DataElementRef
from app.core.db import utcnow
from app.core.errors import ApiError
from app.core.i18n import LocalizedText
from app.core.jsonutil import canonical_json
from app.core.security.principal import CurrentUser
from app.modules.risk.engine import (
    EngineResult,
    MitigationInput,
    as_priority,
    assess,
    bump_priority,
    max_priority,
)
from app.modules.risk.explain import (
    Difference,
    ElementView,
    describe_difference,
    projected_result,
    themes_for_mitigation,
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
from app.modules.risk.rules import Priority, RiskRules, active_rules, facts_schema
from app.modules.risk.taxonomy import PDPL_RANK, Taxonomy, taxonomy

log = structlog.get_logger(__name__)

MODULE_KEY = "risk"
EVENT_CHANGED = "risk.assessment.changed"
EVENT_APPROVED = "risk.assessment.approved"
CATALOG_EVENT = "discovery.element.classification_changed"
SYSTEM_ACTOR = "system"

Actor = CurrentUser | None
Trigger = Literal[
    "created",
    "facts_changed",
    "elements_changed",
    "mitigation_added",
    "mitigation_changed",
    "mitigation_removed",
    "catalog_reclassified",
    "catalog_synced",
    "facts_confirmed",
    "rules_updated",
]
# A data category entered by hand: (label, {type, pdpl_category, flags}, basis).
ManualItem = tuple[str, Mapping[str, Any], Basis]


def actor_name(actor: Actor) -> str:
    return actor.username if actor is not None else SYSTEM_ACTOR


def actor_id(actor: Actor) -> uuid.UUID | None:
    return actor.id if actor is not None else None


# ---------------------------------------------------------------------- labels
# Facts the schema and the rules leave unlabelled.
EXTRA_FACT_LABELS: dict[str, LocalizedText] = {
    "controller_type": LocalizedText(en="Controller type", ar="نوع جهة التحكم"),
    "profiling": LocalizedText(en="Profiling", ar="التنميط"),
    "transfer_countries": LocalizedText(en="Destination countries", ar="دول الوجهة"),
}


def fact_labels(rules: RiskRules | None = None) -> dict[str, LocalizedText]:
    """Bilingual label of every fact path (required: from the rules; others: the schema)."""
    rules = rules or active_rules()
    labels: dict[str, LocalizedText] = dict(EXTRA_FACT_LABELS)
    for name, prop in facts_schema().raw["properties"].items():
        label = prop.get("x-label") if isinstance(prop, dict) else None
        if isinstance(label, dict):
            labels[name] = LocalizedText(en=label["en"], ar=label["ar"])
    for fact in rules.required_facts:
        labels[fact.path] = fact.label
    return labels


# ---------------------------------------------------------------------- engine inputs
def l10n_text(value: Mapping[str, Any] | None) -> str | None:
    if not value:
        return None
    text = str(value.get("en") or value.get("ar") or "").strip()
    return text or None


def element_category(element: ActivityElement) -> dict[str, Any]:
    return {
        "type": element.type_key,
        "pdpl_category": element.pdpl_category,
        "flags": sorted(element.flags or []),
    }


def engine_facts(activity: Activity, elements: Sequence[ActivityElement]) -> dict[str, Any]:
    """The facts dict the engine reads (risk-facts.schema.json); absent = unknown.

    An answer that is still an unconfirmed AI suggestion is left out: unknown counts as present,
    so a suggestion can never lower the provisional risk before a person confirms it.
    Suggested data categories are added to categories a person declared or the catalog
    observed (adding one can only raise risk); suggested categories alone are left out, because
    a known list asserts that nothing sensitive is missing, which only a person can confirm.
    """
    suggested = {p for p, b in fact_bases(activity).items() if b == Basis.AI_SUGGESTED}
    facts: dict[str, Any] = {
        k: v
        for k, v in (activity.facts or {}).items()
        if k in FORM_FACTS and v is not None and k not in suggested
    }
    facts["activity_id"] = activity.key
    name = l10n_text(activity.name)
    if name:
        facts["activity_name"] = name
    purpose = l10n_text(activity.purpose)
    if purpose:
        facts["purpose"] = purpose
    if any(e.basis != Basis.AI_SUGGESTED for e in elements):
        categories = [element_category(e) for e in elements]
        facts["data_categories"] = sorted(categories, key=canonical_json)
    return facts


def mitigation_inputs(mitigations: Iterable[Mitigation]) -> list[MitigationInput]:
    return [MitigationInput(id=m.rule_id, evidenced=m.evidenced) for m in mitigations if m.rule_id]


def input_hash(
    facts: Mapping[str, Any], mitigations: Iterable[Mitigation], rules: RiskRules
) -> str:
    """What an approval is tied to: the facts, the safeguards and the rules version."""
    payload = {
        "rules": rules.version,
        "facts": {k: v for k, v in facts.items() if k != "activity_name"},
        "mitigations": sorted(
            [m.rule_id or "", (m.title or {}).get("en", ""), m.evidenced] for m in mitigations
        ),
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def fact_bases(activity: Activity) -> dict[str, Basis]:
    out: dict[str, Basis] = {}
    for path, meta in (activity.fact_basis or {}).items():
        try:
            out[path] = Basis(meta.get("basis", "declared"))
        except ValueError:
            out[path] = Basis.DECLARED
    return out


def element_views(elements: Sequence[ActivityElement]) -> list[ElementView]:
    return [
        ElementView(id=str(e.id), label=e.label, category=element_category(e), basis=Basis(e.basis))
        for e in elements
    ]


# ---------------------------------------------------------------------- loading
def get_activity(session: Session, activity_id: uuid.UUID) -> Activity:
    activity = session.get(Activity, activity_id)
    if activity is None:
        raise ApiError(404, "not_found", {"entity": "risk_activity"})
    return activity


def get_assessment(session: Session, assessment_id: uuid.UUID) -> Assessment:
    assessment = session.get(Assessment, assessment_id)
    if assessment is None:
        raise ApiError(404, "not_found", {"entity": "risk_assessment"})
    return assessment


def assessment_of(session: Session, activity: Activity) -> Assessment:
    assessment = session.scalar(select(Assessment).where(Assessment.activity_id == activity.id))
    if assessment is None:  # pragma: no cover - created together with the activity
        raise ApiError(404, "not_found", {"entity": "risk_assessment"})
    return assessment


def elements_of(session: Session, activity_id: uuid.UUID) -> list[ActivityElement]:
    return list(
        session.scalars(
            select(ActivityElement)
            .where(ActivityElement.activity_id == activity_id)
            .order_by(ActivityElement.label)
        )
    )


def mitigations_of(session: Session, assessment_id: uuid.UUID) -> list[Mitigation]:
    return list(
        session.scalars(
            select(Mitigation)
            .where(Mitigation.assessment_id == assessment_id)
            .order_by(Mitigation.created_at, Mitigation.id)
        )
    )


def engine_result(assessment: Assessment) -> EngineResult | None:
    return EngineResult.model_validate(assessment.result) if assessment.result else None


# ---------------------------------------------------------------------- priorities
def review_days(priority: str, rules: RiskRules) -> int:
    for level in rules.review_priority.levels.values():
        if level.priority == priority:
            return level.review_within_days
    return 30


# ---------------------------------------------------------------------- re-assessment
@dataclass(frozen=True)
class Reassessment:
    changed: bool
    version: int
    result: EngineResult
    difference: Difference | None
    comparison: Comparison | None


def _record_workflow(
    session: Session,
    assessment: Assessment,
    action: str,
    actor: Actor,
    *,
    comment: str | None = None,
    params: dict[str, Any] | None = None,
) -> WorkflowEvent:
    event = WorkflowEvent(
        assessment_id=assessment.id,
        created_at=utcnow(),
        action=action,
        version=assessment.version,
        actor=actor_name(actor),
        actor_id=actor_id(actor),
        comment=comment,
        input_hash=assessment.input_hash,
        params=params or {},
    )
    session.add(event)
    return event


def flag_re_review(
    session: Session,
    assessment: Assessment,
    *,
    key: str,
    params: dict[str, Any],
    actor: Actor,
    raise_from: Priority | None = None,
    previous: Priority | None = None,
) -> None:
    """Put the assessment in the re-review queue with a reason.

    `raise_from`: the priority before the change; the new one is at least one step more urgent.
    """
    rules = active_rules()
    engine_priority = as_priority(assessment.priority)
    current = as_priority(assessment.review_priority, engine_priority)
    before = raise_from or previous or current
    if raise_from is not None:
        new_priority = max_priority(engine_priority, bump_priority(raise_from))
    else:
        new_priority = max_priority(engine_priority, current)
    now = utcnow()
    assessment.needs_re_review = True
    assessment.review_priority = new_priority
    assessment.review_due_at = now + timedelta(days=review_days(new_priority, rules))
    reasons = list(assessment.re_review_reasons or [])
    reasons.append(
        {
            "key": key,
            "params": params,
            "at": now.isoformat(),
            "priority": new_priority,
            "from_priority": before,
        }
    )
    assessment.re_review_reasons = reasons
    _record_workflow(
        session,
        assessment,
        "re_review_flagged",
        actor,
        params={"reason": key, "priority": new_priority, "from_priority": before, **params},
    )


def reassess(
    session: Session,
    activity: Activity,
    assessment: Assessment,
    *,
    actor: Actor,
    trigger: Trigger,
    params: dict[str, Any] | None = None,
    mitigation: Mitigation | None = None,
) -> Reassessment:
    """Re-run the rules; version, compare, mark a stale approval, publish `risk.assessment.changed`.

    A no-op when nothing the assessment depends on changed (same input hash).
    """
    rules = active_rules()
    tax = taxonomy()
    elements = elements_of(session, activity.id)
    mitigations = mitigations_of(session, assessment.id)
    facts = engine_facts(activity, elements)
    result = assess(facts, mitigation_inputs(mitigations), rules, tax)
    digest = input_hash(facts, mitigations, rules)
    before = engine_result(assessment)
    if before is not None and digest == assessment.input_hash and trigger != "rules_updated":
        return Reassessment(False, assessment.version, before, None, None)
    previous_priority = as_priority(assessment.review_priority or assessment.priority)

    projected = projected_result(facts, [m.rule_id for m in mitigations if m.rule_id], rules, tax)
    now = utcnow()
    assessment.version += 1
    stored = result.model_dump(mode="json")
    stored["projected"] = {
        "residual_level": projected.residual_level,
        "severity_after": projected.severity_after,
        "likelihood_after": projected.likelihood_after,
        "likelihood_points_after": projected.likelihood_points_after,
    }
    _apply_result(assessment, result, stored, digest, rules)
    session.add(
        AssessmentVersion(
            assessment_id=assessment.id,
            version=assessment.version,
            created_at=now,
            actor=actor_name(actor),
            trigger=trigger,
            trigger_params=params or {},
            input_hash=digest,
            rules_version=rules.version,
            inputs=_snapshot(facts, elements, mitigations),
            result=stored,
            inherent_level=result.inherent_level,
            residual_level=result.residual_level,
            priority=result.priority,
        )
    )
    difference = comparison = None
    if before is not None:
        difference = describe_difference(before, result, rules, fact_labels(rules))
        if trigger.startswith("mitigation_") or difference.significant:
            comparison = _store_comparison(
                session, assessment, before, result, difference, trigger, actor, mitigation
            )
    _mark_stale_if_needed(session, assessment, actor, trigger, previous_priority)
    _close_answered_requests(session, activity, result)
    events.publish(
        session,
        EVENT_CHANGED,
        {"assessment_id": str(assessment.id), "activity_id": str(activity.id), "trigger": trigger},
        source_module=MODULE_KEY,
    )
    session.flush()
    return Reassessment(True, assessment.version, result, difference, comparison)


def _apply_result(
    assessment: Assessment,
    result: EngineResult,
    stored: dict[str, Any],
    digest: str,
    rules: RiskRules,
) -> None:
    assessment.result = stored
    assessment.input_hash = digest
    assessment.rules_version = rules.version
    assessment.inherent_level = result.inherent_level
    assessment.residual_level = result.residual_level
    assessment.severity = result.severity
    assessment.likelihood = result.likelihood
    assessment.severity_after = result.severity_after
    assessment.likelihood_after = result.likelihood_after
    assessment.dpia_required = result.dpia_required
    assessment.missing_count = len(result.missing_fields)
    assessment.priority = result.priority
    if assessment.needs_re_review and assessment.review_priority:
        assessment.review_priority = max_priority(
            result.priority, as_priority(assessment.review_priority)
        )
    else:
        assessment.review_priority = result.priority
        if assessment.review_due_at is None:
            assessment.review_due_at = utcnow() + timedelta(
                days=review_days(result.priority, rules)
            )


def _snapshot(
    facts: Mapping[str, Any],
    elements: Sequence[ActivityElement],
    mitigations: Sequence[Mitigation],
) -> dict[str, Any]:
    return {
        "facts": dict(facts),
        "elements": [
            {
                "label": e.label,
                "type": e.type_key,
                "pdpl_category": e.pdpl_category,
                "flags": list(e.flags or []),
                "basis": e.basis,
                "catalog_element_id": e.catalog_element_id,
            }
            for e in elements
        ],
        "mitigations": [
            {
                "id": str(m.id),
                "rule_id": m.rule_id,
                "title": m.title,
                "owner": m.owner,
                "status": m.status,
                "due_date": m.due_date.isoformat() if m.due_date else None,
                "evidenced": m.evidenced,
            }
            for m in mitigations
        ],
    }


def _store_comparison(
    session: Session,
    assessment: Assessment,
    before: EngineResult,
    after: EngineResult,
    difference: Difference,
    trigger: str,
    actor: Actor,
    mitigation: Mitigation | None,
) -> Comparison:
    from app.modules.risk.explain import LevelSnapshot

    comparison = Comparison(
        assessment_id=assessment.id,
        created_at=utcnow(),
        actor=actor_name(actor),
        trigger=trigger,
        from_version=assessment.version - 1,
        to_version=assessment.version,
        mitigation_id=mitigation.id if mitigation is not None else None,
        mitigation_title=dict(mitigation.title) if mitigation is not None else None,
        before=LevelSnapshot.of(before).model_dump(mode="json"),
        after=LevelSnapshot.of(after).model_dump(mode="json"),
        change=difference.change,
        explanation=difference.explanation.model_dump(),
        details=[d.model_dump() for d in difference.details],
    )
    session.add(comparison)
    return comparison


# Triggers whose caller files its own, more specific re-review reason.
SELF_FLAGGING_TRIGGERS = frozenset({"catalog_reclassified", "catalog_synced"})


def _mark_stale_if_needed(
    session: Session, assessment: Assessment, actor: Actor, trigger: str, previous: Priority
) -> None:
    """An approval is tied to its input hash: any later input change makes it stale."""
    if assessment.approved_input_hash is None or assessment.status != "approved":
        return
    stale = assessment.input_hash != assessment.approved_input_hash
    if stale and not assessment.stale:
        assessment.stale = True
        _record_workflow(session, assessment, "marked_stale", actor, params={"trigger": trigger})
        if trigger not in SELF_FLAGGING_TRIGGERS:
            flag_re_review(
                session,
                assessment,
                key="inputs_changed",
                params={"trigger": trigger},
                actor=actor,
                previous=previous,
            )
    elif not stale and assessment.stale:
        assessment.stale = False


def _close_answered_requests(session: Session, activity: Activity, result: EngineResult) -> None:
    open_requests = session.scalars(
        select(EvidenceRequest).where(
            EvidenceRequest.activity_id == activity.id, EvidenceRequest.status == "open"
        )
    )
    for request in open_requests:
        if request.fact_path not in result.missing_fields:
            request.status = "answered"
            request.closed_at = utcnow()


# ---------------------------------------------------------------------- completeness (R2)
@dataclass(frozen=True)
class FinalCheck:
    missing: list[str]
    unconfirmed: list[str]

    @property
    def ok(self) -> bool:
        return not self.missing and not self.unconfirmed


def unconfirmed_facts(activity: Activity, elements: Sequence[ActivityElement]) -> list[str]:
    """Required facts that rest on an AI suggestion nobody has confirmed yet."""
    rules = active_rules()
    required = {f.path for f in rules.required_facts}
    out = [
        path
        for path, basis in fact_bases(activity).items()
        if basis == Basis.AI_SUGGESTED
        and path in required
        and (activity.facts or {}).get(path) is not None
    ]
    if any(e.basis == Basis.AI_SUGGESTED for e in elements):
        out.append("data_categories")
    return sorted(set(out))


def final_check(session: Session, activity: Activity, assessment: Assessment) -> FinalCheck:
    result = engine_result(assessment)
    unconfirmed = unconfirmed_facts(activity, elements_of(session, activity.id))
    # A suggested answer is unknown to the engine; it is listed once, as unconfirmed.
    missing = [m for m in result.missing_fields if m not in unconfirmed] if result else ["purpose"]
    return FinalCheck(missing=missing, unconfirmed=unconfirmed)


def require_final(session: Session, activity: Activity, assessment: Assessment) -> None:
    """No final assessment (submit or approve) while required facts are missing."""
    check = final_check(session, activity, assessment)
    if not check.ok:
        raise ApiError(
            409,
            "risk_assessment_incomplete",
            {"missing": len(check.missing), "unconfirmed": len(check.unconfirmed)},
            details={"missing_fields": check.missing, "unconfirmed": check.unconfirmed},
        )


# ---------------------------------------------------------------------- workflow
def record_audit(
    session: Session,
    actor: Actor,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | str,
    summary: dict[str, Any],
) -> None:
    audit.record(
        session,
        actor=actor,
        action=f"risk.{action}",
        entity_type=entity_type,
        entity_id=entity_id,
        summary=summary,
        module=MODULE_KEY,
    )


def submit(
    session: Session, assessment: Assessment, actor: Actor, comment: str | None = None
) -> None:
    activity = get_activity(session, assessment.activity_id)
    if assessment.status == "submitted":
        raise ApiError(409, "risk_already_submitted")
    if assessment.status == "approved" and not assessment.stale:
        raise ApiError(409, "risk_already_approved")
    require_final(session, activity, assessment)
    assessment.status = "submitted"
    assessment.submitted_at = utcnow()
    assessment.submitted_by = actor_name(actor)
    assessment.returned_comment = None
    _record_workflow(session, assessment, "submitted", actor, comment=comment)
    events.publish(
        session, EVENT_CHANGED, {"assessment_id": str(assessment.id)}, source_module=MODULE_KEY
    )
    record_audit(
        session,
        actor,
        "assessment.submitted",
        "risk_assessment",
        assessment.id,
        {"version": assessment.version},
    )


def approve(
    session: Session,
    assessment: Assessment,
    actor: Actor,
    *,
    version: int,
    comment: str | None = None,
) -> None:
    """Approval by the privacy officer: ties the approval to the current input hash."""
    activity = get_activity(session, assessment.activity_id)
    if assessment.status != "submitted":
        raise ApiError(409, "risk_not_submitted")
    if version != assessment.version:
        raise ApiError(409, "risk_version_conflict", {"current": assessment.version})
    require_final(session, activity, assessment)
    rules = active_rules()
    now = utcnow()
    cleared = list(assessment.re_review_reasons or [])
    assessment.status = "approved"
    assessment.approved_at = now
    assessment.approved_by = actor_name(actor)
    assessment.approved_by_id = actor_id(actor)
    assessment.approved_version = assessment.version
    assessment.approved_input_hash = assessment.input_hash
    assessment.stale = False
    assessment.needs_re_review = False
    assessment.re_review_reasons = []
    priority = assessment.priority or "P4"
    assessment.review_priority = priority
    assessment.review_due_at = now + timedelta(days=review_days(priority, rules))
    _record_workflow(
        session,
        assessment,
        "approved",
        actor,
        comment=comment,
        params={"cleared_reasons": [r.get("key") for r in cleared]},
    )
    payload = {"assessment_id": str(assessment.id)}
    events.publish(session, EVENT_CHANGED, payload, source_module=MODULE_KEY)
    events.publish(session, EVENT_APPROVED, payload, source_module=MODULE_KEY)
    record_audit(
        session,
        actor,
        "assessment.approved",
        "risk_assessment",
        assessment.id,
        {"version": assessment.version, "input_hash": (assessment.input_hash or "")[:12]},
    )


def return_for_changes(
    session: Session, assessment: Assessment, actor: Actor, comment: str
) -> None:
    if assessment.status != "submitted":
        raise ApiError(409, "risk_not_submitted")
    assessment.status = "returned"
    assessment.returned_comment = comment
    _record_workflow(session, assessment, "returned", actor, comment=comment)
    events.publish(
        session, EVENT_CHANGED, {"assessment_id": str(assessment.id)}, source_module=MODULE_KEY
    )
    record_audit(
        session,
        actor,
        "assessment.returned",
        "risk_assessment",
        assessment.id,
        {"version": assessment.version},
    )


# ---------------------------------------------------------------------- register
def set_fact_basis(
    activity: Activity,
    paths: Iterable[str],
    basis: Basis,
    actor: Actor,
    *,
    model: str | None = None,
    keep_model: bool = False,
) -> None:
    """Stamp who answered and when. `model` names the AI model behind a suggestion;
    `keep_model` keeps it when a person confirms the same answer (provenance)."""
    meta = dict(activity.fact_basis or {})
    at = utcnow().isoformat()
    for path in paths:
        previous = meta.get(path) or {}
        entry: dict[str, Any] = {"basis": basis.value, "by": actor_name(actor), "at": at}
        if basis == Basis.AI_SUGGESTED:
            entry["model"] = model
        elif keep_model and previous.get("model"):
            entry["model"] = previous["model"]
        meta[path] = entry
    activity.fact_basis = meta


def create_activity(
    session: Session,
    *,
    key: str,
    name: LocalizedText,
    owner: str,
    actor: Actor,
    purpose: LocalizedText | None = None,
    description: LocalizedText | None = None,
    department: str | None = None,
    systems: Sequence[str] = (),
    internal_recipients: Sequence[str] = (),
    security_measures: Sequence[str] = (),
    facts: Mapping[str, Any] | None = None,
    fact_sources: Mapping[str, Basis] | None = None,
    catalog_elements: Sequence[DataElementRef] = (),
    manual_elements: Sequence[ManualItem] = (),
    ai_model: str | None = None,
) -> tuple[Activity, Assessment]:
    """Register an activity with its first facts and data elements, then assess it (version 1)."""
    if session.scalar(select(Activity.id).where(Activity.key == key)) is not None:
        raise ApiError(409, "risk_activity_key_taken", {"key": key})
    activity = Activity(
        key=key,
        name=name.model_dump(),
        purpose=purpose.model_dump() if purpose else None,
        description=description.model_dump() if description else None,
        owner=owner,
        department=department,
        systems=list(systems),
        internal_recipients=list(internal_recipients),
        security_measures=list(security_measures),
        facts={},
        fact_basis={},
        created_by=actor_name(actor),
        updated_by=actor_name(actor),
    )
    session.add(activity)
    session.flush()
    _write_facts(
        activity,
        dict(facts or {}),
        fact_sources or {},
        actor,
        purpose_set=purpose,
        ai_model=ai_model,
    )
    _insert_catalog_elements(session, activity, catalog_elements)
    _insert_manual_elements(session, activity, manual_elements)
    assessment = Assessment(activity_id=activity.id, status="draft", version=0)
    session.add(assessment)
    session.flush()
    _record_workflow(session, assessment, "created", actor)
    reassess(session, activity, assessment, actor=actor, trigger="created")
    record_audit(session, actor, "activity.created", "risk_activity", activity.id, {"key": key})
    return activity, assessment


def _write_facts(
    activity: Activity,
    updates: Mapping[str, Any],
    sources: Mapping[str, Basis],
    actor: Actor,
    *,
    purpose_set: LocalizedText | None = None,
    ai_model: str | None = None,
) -> list[str]:
    """Apply answered facts; returns the paths whose value changed."""
    current = dict(activity.facts or {})
    changed: list[str] = []
    for path, value in updates.items():
        if path not in FORM_FACTS:
            continue
        if current.get(path) != value:
            changed.append(path)
        if value is None:
            current.pop(path, None)
        else:
            current[path] = value
    activity.facts = current
    # A basis is (re)written only for answers that changed or whose source is stated, so saving
    # a form unchanged never downgrades a specialist-confirmed answer.
    known = activity.fact_basis or {}
    by_basis: dict[Basis, list[str]] = {}
    for path, value in updates.items():
        if path not in FORM_FACTS:
            continue
        if value is None:
            known = {k: v for k, v in known.items() if k != path}
            continue
        if path in changed or path in sources or path not in known:
            by_basis.setdefault(sources.get(path, Basis.DECLARED), []).append(path)
    activity.fact_basis = known
    if purpose_set is not None:
        by_basis.setdefault(sources.get("purpose", Basis.DECLARED), []).append("purpose")
    for basis, paths in by_basis.items():
        set_fact_basis(activity, paths, basis, actor, model=ai_model)
    return changed


def update_activity(
    session: Session,
    activity: Activity,
    *,
    actor: Actor,
    record: Mapping[str, Any],
    facts: Mapping[str, Any],
    fact_sources: Mapping[str, Basis],
    ai_model: str | None = None,
) -> Reassessment:
    """Edit the register entry; any change to an input re-assesses (and may stale an approval)."""
    for field in ("owner", "department", "systems", "internal_recipients", "security_measures"):
        if field in record:
            setattr(activity, field, record[field])
    purpose_set: LocalizedText | None = None
    for field in ("name", "purpose", "description"):
        if field in record:
            value = record[field]
            stored = value.model_dump() if isinstance(value, LocalizedText) else value
            if (
                field == "purpose"
                and isinstance(value, LocalizedText)
                and stored != activity.purpose
            ):
                purpose_set = value
            setattr(activity, field, stored)
    changed = _write_facts(
        activity, facts, fact_sources, actor, purpose_set=purpose_set, ai_model=ai_model
    )
    activity.updated_by = actor_name(actor)
    assessment = assessment_of(session, activity)
    outcome = reassess(
        session,
        activity,
        assessment,
        actor=actor,
        trigger="facts_changed",
        params={"fields": sorted(set(changed) | {f for f in record if f in ("purpose",)})},
    )
    record_audit(
        session,
        actor,
        "activity.updated",
        "risk_activity",
        activity.id,
        {"fields": sorted(set(record) | set(facts)), "version": assessment.version},
    )
    return outcome


def confirm_facts(
    session: Session,
    activity: Activity,
    paths: Sequence[str],
    actor: CurrentUser,
    *,
    specialist: bool,
) -> None:
    """A person confirms answers: AI suggestions become declared; the officer's become confirmed."""
    bases = fact_bases(activity)
    target = Basis.SPECIALIST_CONFIRMED if specialist else Basis.DECLARED
    allowed = set(FORM_FACTS) | {"purpose"}
    chosen = [p for p in paths if p in allowed and (p in bases or p in (activity.facts or {}))]
    if not specialist:
        chosen = [p for p in chosen if bases.get(p) == Basis.AI_SUGGESTED]
    if not chosen and "data_categories" not in paths:
        raise ApiError(409, "risk_nothing_to_confirm")
    set_fact_basis(activity, chosen, target, actor, keep_model=True)
    if "data_categories" in paths:
        for element in elements_of(session, activity.id):
            if element.basis == Basis.AI_SUGGESTED or (
                specialist and element.basis == Basis.DECLARED
            ):
                element.basis = target.value
    record_audit(
        session,
        actor,
        "facts.confirmed",
        "risk_activity",
        activity.id,
        {"paths": sorted(chosen), "basis": target.value},
    )
    # A confirmed suggestion is now an input of the engine: re-assess.
    session.flush()
    reassess(
        session,
        activity,
        assessment_of(session, activity),
        actor=actor,
        trigger="facts_confirmed",
        params={"fields": sorted(chosen)},
    )


# ---------------------------------------------------------------------- data elements
def _insert_catalog_elements(
    session: Session, activity: Activity, refs: Sequence[DataElementRef]
) -> int:
    existing = {e.catalog_element_id for e in elements_of(session, activity.id)}
    now = utcnow()
    added = 0
    for ref in refs:
        if ref.id in existing:
            continue
        existing.add(ref.id)
        category = taxonomy().resolve(
            {
                "type": ref.type_key or "unknown",
                "pdpl_category": ref.pdpl_category,
                "flags": list(ref.special_flags),
            }
        )
        session.add(
            ActivityElement(
                activity_id=activity.id,
                catalog_element_id=ref.id,
                system=ref.system,
                table_name=ref.table,
                column_name=ref.column,
                label=f"{ref.system}.{ref.table}.{ref.column}",
                type_key=ref.type_key or "unknown",
                pdpl_category=category["pdpl_category"],
                flags=category["flags"],
                ndmo_level=ref.ndmo_level,
                basis=Basis.OBSERVED.value,
                catalog_basis=ref.basis.value,
                catalog_confirmed=ref.confirmed,
                synced_at=now,
            )
        )
        added += 1
    session.flush()
    return added


def _insert_manual_elements(
    session: Session, activity: Activity, items: Sequence[ManualItem]
) -> int:
    tax = taxonomy()
    for label, category, basis in items:
        type_key = str(category.get("type", ""))
        if type_key not in tax.types:
            raise ApiError(422, "risk_unknown_data_type", {"type": type_key})
        resolved = tax.resolve(category)
        session.add(
            ActivityElement(
                activity_id=activity.id,
                label=label or tax.types[type_key].label.en,
                type_key=type_key,
                pdpl_category=resolved["pdpl_category"],
                flags=resolved["flags"],
                ndmo_level=tax.types[type_key].ndmo,
                basis=basis.value,
            )
        )
    session.flush()
    return len(items)


def add_catalog_elements(
    session: Session, activity: Activity, refs: Sequence[DataElementRef], actor: Actor
) -> Reassessment:
    """Elements picked from the catalog: classification carried in, basis `observed`."""
    added = _insert_catalog_elements(session, activity, refs)
    return _elements_changed(session, activity, actor, {"added": added, "source": "catalog"})


def add_manual_elements(
    session: Session, activity: Activity, items: Sequence[ManualItem], actor: Actor
) -> Reassessment:
    """Degraded mode (or no catalog match): data categories entered by hand, marked declared
    (or ai_suggested when they come from the fact-extraction seam, until confirmed)."""
    added = _insert_manual_elements(session, activity, items)
    return _elements_changed(session, activity, actor, {"added": added, "source": "manual"})


def remove_element(
    session: Session, activity: Activity, element_id: uuid.UUID, actor: Actor
) -> Reassessment:
    element = session.get(ActivityElement, element_id)
    if element is None or element.activity_id != activity.id:
        raise ApiError(404, "not_found", {"entity": "risk_element"})
    session.delete(element)
    session.flush()
    return _elements_changed(session, activity, actor, {"removed": 1})


def _elements_changed(
    session: Session, activity: Activity, actor: Actor, summary: dict[str, Any]
) -> Reassessment:
    assessment = assessment_of(session, activity)
    outcome = reassess(
        session, activity, assessment, actor=actor, trigger="elements_changed", params=summary
    )
    record_audit(session, actor, "elements.changed", "risk_activity", activity.id, summary)
    return outcome


# ---------------------------------------------------------------------- reclassification (R1)
@dataclass(frozen=True)
class Reclassification:
    type_key: str | None
    pdpl_category: str | None
    flags: list[str] | None
    ndmo_level: str | None


def parse_reclassification(payload: Mapping[str, Any]) -> Reclassification:
    """Read the new classification from `discovery.element.classification_changed`.

    The payload carries `pdpl_category` and `new` (a label dict, or a type key); missing parts
    leave the element's current values in place.
    """
    new = payload.get("new")
    type_key = flags = ndmo = pdpl = None
    if isinstance(new, Mapping):
        type_key = new.get("type_key") or new.get("type")
        raw_flags = new.get("special_flags", new.get("flags"))
        flags = [str(f) for f in raw_flags] if isinstance(raw_flags, list) else None
        ndmo = new.get("ndmo_level") or new.get("ndmo")
        pdpl = new.get("pdpl_category") or new.get("pdpl")
    elif isinstance(new, str) and new in taxonomy().types:
        type_key = new
    pdpl = payload.get("pdpl_category") or pdpl
    return Reclassification(
        type_key=str(type_key) if type_key else None,
        pdpl_category=str(pdpl) if pdpl in PDPL_RANK else None,
        flags=flags,
        ndmo_level=str(ndmo) if ndmo else None,
    )


def apply_reclassification(
    element: ActivityElement, change: Reclassification, *, raised: bool, tax: Taxonomy
) -> tuple[str, str]:
    """Update one linked element; on a 'raised' event the category can only go up (safe side)."""
    old = element.pdpl_category
    type_key = change.type_key if change.type_key in tax.types else element.type_key
    flags = list(change.flags) if change.flags is not None else list(element.flags or [])
    if raised:
        flags = sorted(set(flags) | set(element.flags or []))
    declared = change.pdpl_category or element.pdpl_category
    if raised:
        declared = max(declared, element.pdpl_category, key=lambda k: PDPL_RANK.get(k, 1))
    resolved = tax.resolve({"type": type_key, "pdpl_category": declared, "flags": flags})
    element.type_key = type_key or element.type_key
    element.pdpl_category = resolved["pdpl_category"]
    element.flags = resolved["flags"]
    if change.ndmo_level:
        element.ndmo_level = change.ndmo_level
    element.synced_at = utcnow()
    return old, element.pdpl_category


def handle_reclassification(
    session: Session,
    *,
    element_id: str,
    change: Reclassification,
    sensitivity_raised: bool,
    event_id: str | None,
    actor: Actor = None,
) -> list[uuid.UUID]:
    """Re-assess every activity using the element; flag it for re-review with higher priority.

    Idempotent per event id (the outbox may deliver an event more than once).
    """
    rows = list(
        session.scalars(
            select(ActivityElement).where(ActivityElement.catalog_element_id == element_id)
        )
    )
    tax = taxonomy()
    touched: list[uuid.UUID] = []
    by_activity: dict[uuid.UUID, list[ActivityElement]] = {}
    for row in rows:
        by_activity.setdefault(row.activity_id, []).append(row)
    for activity_id, elements in by_activity.items():
        activity = get_activity(session, activity_id)
        assessment = assessment_of(session, activity)
        if event_id and any(
            r.get("params", {}).get("event_id") == event_id for r in assessment.re_review_reasons
        ):
            continue
        previous = as_priority(assessment.review_priority or assessment.priority)
        olds: list[str] = []
        news: list[str] = []
        flags_before = set(elements[0].flags or [])
        for element in elements:
            old, new = apply_reclassification(element, change, raised=sensitivity_raised, tax=tax)
            olds.append(old)
            news.append(new)
        params = {
            "element": elements[0].label,
            "catalog_element_id": element_id,
            "old": olds[0],
            "new": news[0],
            "flags_added": sorted(set(elements[0].flags or []) - flags_before),
            "event_id": event_id,
            "sensitivity_raised": sensitivity_raised,
        }
        session.flush()
        outcome = reassess(
            session,
            activity,
            assessment,
            actor=actor,
            trigger="catalog_reclassified",
            params=params,
        )
        if sensitivity_raised:
            flag_re_review(
                session,
                assessment,
                key="catalog_sensitivity_raised",
                params=params,
                actor=actor,
                raise_from=previous,
            )
        record_audit(
            session,
            actor,
            "assessment.reassessed",
            "risk_assessment",
            assessment.id,
            {
                "trigger": "catalog_reclassified",
                "sensitivity_raised": sensitivity_raised,
                "version": outcome.version,
                "review_priority": assessment.review_priority,
            },
        )
        touched.append(assessment.id)
    return touched


def sync_from_catalog(
    session: Session,
    activity: Activity,
    lookup: Mapping[str, DataElementRef | None],
    actor: Actor,
) -> int:
    """Pull the current classification of every observed element (manual refresh)."""
    tax = taxonomy()
    raised = 0
    for element in elements_of(session, activity.id):
        if not element.catalog_element_id:
            continue
        ref = lookup.get(element.catalog_element_id)
        if ref is None:
            continue
        before_rank = PDPL_RANK.get(element.pdpl_category, 1)
        before_flags = set(element.flags or [])
        change = Reclassification(
            type_key=ref.type_key,
            pdpl_category=ref.pdpl_category,
            flags=list(ref.special_flags),
            ndmo_level=ref.ndmo_level,
        )
        apply_reclassification(element, change, raised=False, tax=tax)
        element.catalog_basis = ref.basis.value
        element.catalog_confirmed = ref.confirmed
        if (
            PDPL_RANK.get(element.pdpl_category, 1) > before_rank
            or not set(element.flags) <= before_flags
        ):
            raised += 1
    session.flush()
    assessment = assessment_of(session, activity)
    previous = as_priority(assessment.review_priority or assessment.priority)
    outcome = reassess(
        session,
        activity,
        assessment,
        actor=actor,
        trigger="catalog_synced",
        params={"raised": raised},
    )
    if raised and outcome.changed:
        flag_re_review(
            session,
            assessment,
            key="catalog_sensitivity_raised",
            params={"elements": raised},
            actor=actor,
            raise_from=previous,
        )
    record_audit(
        session,
        actor,
        "elements.synced",
        "risk_activity",
        activity.id,
        {"raised": raised, "version": assessment.version},
    )
    return raised


# ---------------------------------------------------------------------- mitigations (R3)
def add_mitigation(
    session: Session,
    assessment: Assessment,
    *,
    actor: Actor,
    rule_id: str | None,
    title: LocalizedText | None,
    owner: str,
    due_date: Any,
    status: str,
    evidence_ref: str | None,
    notes: str | None,
    risk_keys: Sequence[str] | None = None,
) -> tuple[Mitigation, Reassessment]:
    rules = active_rules()
    if rule_id is not None:
        rule = rules.mitigation(rule_id)
        if rule is None:
            raise ApiError(422, "risk_unknown_mitigation", {"rule_id": rule_id})
        title = title or rule.title
    if title is None:
        raise ApiError(422, "risk_mitigation_title_required")
    mitigation = Mitigation(
        assessment_id=assessment.id,
        rule_id=rule_id,
        title=title.model_dump(),
        owner=owner,
        due_date=due_date,
        status=status,
        evidence_ref=evidence_ref,
        notes=notes,
        risk_keys=list(risk_keys) if risk_keys else themes_for_mitigation(rule_id),
        created_by=actor_name(actor),
    )
    session.add(mitigation)
    session.flush()
    activity = get_activity(session, assessment.activity_id)
    outcome = reassess(
        session,
        activity,
        assessment,
        actor=actor,
        trigger="mitigation_added",
        params={"mitigation": rule_id or title.en},
        mitigation=mitigation,
    )
    record_audit(
        session,
        actor,
        "mitigation.added",
        "risk_assessment",
        assessment.id,
        {"rule_id": rule_id, "status": status, "evidenced": mitigation.evidenced},
    )
    return mitigation, outcome


def update_mitigation(
    session: Session, mitigation: Mitigation, changes: Mapping[str, Any], actor: Actor
) -> Reassessment:
    for field in ("owner", "due_date", "status", "evidence_ref", "notes", "risk_keys"):
        if field in changes:
            setattr(mitigation, field, changes[field])
    if "title" in changes and changes["title"] is not None:
        value = changes["title"]
        mitigation.title = value.model_dump() if isinstance(value, LocalizedText) else value
    session.flush()
    assessment = get_assessment(session, mitigation.assessment_id)
    activity = get_activity(session, assessment.activity_id)
    outcome = reassess(
        session,
        activity,
        assessment,
        actor=actor,
        trigger="mitigation_changed",
        params={
            "mitigation": mitigation.rule_id or mitigation.title.get("en"),
            "fields": sorted(changes),
        },
        mitigation=mitigation,
    )
    if not outcome.changed:
        # Owner / due date / notes changes do not move the risk; still record what changed.
        _record_workflow(
            session, assessment, "mitigation_updated", actor, params={"fields": sorted(changes)}
        )
    record_audit(
        session,
        actor,
        "mitigation.updated",
        "risk_assessment",
        assessment.id,
        {
            "rule_id": mitigation.rule_id,
            "fields": sorted(changes),
            "evidenced": mitigation.evidenced,
        },
    )
    return outcome


def delete_mitigation(session: Session, mitigation: Mitigation, actor: Actor) -> Reassessment:
    assessment = get_assessment(session, mitigation.assessment_id)
    activity = get_activity(session, assessment.activity_id)
    title = dict(mitigation.title)
    rule_id = mitigation.rule_id
    session.delete(mitigation)
    session.flush()
    outcome = reassess(
        session,
        activity,
        assessment,
        actor=actor,
        trigger="mitigation_removed",
        params={"mitigation": rule_id or title.get("en")},
    )
    if outcome.comparison is not None:
        outcome.comparison.mitigation_title = title
    record_audit(
        session,
        actor,
        "mitigation.removed",
        "risk_assessment",
        assessment.id,
        {"rule_id": rule_id},
    )
    return outcome


# ---------------------------------------------------------------------- evidence requests
def request_evidence(
    session: Session,
    activity: Activity,
    paths: Sequence[str],
    message: str | None,
    actor: Actor,
) -> list[EvidenceRequest]:
    rules = active_rules()
    allowed = {f.path for f in rules.required_facts} | set(FORM_FACTS)
    open_paths = set(
        session.scalars(
            select(EvidenceRequest.fact_path).where(
                EvidenceRequest.activity_id == activity.id, EvidenceRequest.status == "open"
            )
        )
    )
    created: list[EvidenceRequest] = []
    for path in dict.fromkeys(paths):
        if path not in allowed:
            raise ApiError(422, "risk_unknown_fact", {"path": path})
        if path in open_paths:
            continue
        request = EvidenceRequest(
            activity_id=activity.id,
            fact_path=path,
            requested_from=activity.owner,
            message=message,
            status="open",
            created_at=utcnow(),
            created_by=actor_name(actor),
        )
        session.add(request)
        created.append(request)
    session.flush()
    if created:
        record_audit(
            session,
            actor,
            "evidence.requested",
            "risk_activity",
            activity.id,
            {"paths": [r.fact_path for r in created]},
        )
    return created


def lookup_elements(catalog: object, ids: Sequence[str]) -> dict[str, DataElementRef | None]:
    """Fetch catalog elements by id through the `catalog.query` capability."""
    from app.core.contracts.catalog import CatalogQuery

    if not isinstance(catalog, CatalogQuery):
        return {}
    return {element_id: catalog.element(element_id) for element_id in ids}


def log_rules_problem(exc: Exception) -> None:
    log.error("risk_rules_invalid", error=str(exc)[:500])
