"""Deterministic risk engine, driven entirely by `risk-rules.yaml`.

Port of the reference implementation `data/legal/tools/risk_engine.py` (same results on every
scenario in `data/scenarios/risk/`):

* RISK-P-001 unknown facts count as present (and are listed as assumptions);
* RISK-P-002 missing required facts block the final assessment;
* RISK-P-003 only evidenced safeguards lower risk;
* RISK-P-004 severity takes the highest floor of the present factors;
* RISK-P-005 safeguards lower severity by at most one level, never below the floor.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.modules.risk.jsonlogic import evaluate, kleene_or, truthy
from app.modules.risk.rules import LEVEL_ORDER, PRIORITY_ORDER, Priority, RiskLevelKey, RiskRules
from app.modules.risk.taxonomy import Taxonomy

AssessmentState = Literal["complete", "blocked_missing_information"]
FactorKind = Literal["severity_floor", "aggravating", "likelihood", "dpia_trigger"]
IgnoredReason = Literal["unknown_mitigation", "no_evidence", "not_relevant"]
Change = Literal["raised", "lowered", "unchanged"]

PROCESSOR_ROLES = frozenset({"processor", "sub_processor"})
DISCLOSURE_ROLES = frozenset({"independent_controller", "public_entity", "other"})
INDIRECT_SOURCES = frozenset({"legal_guardian", "third_party"})
MARKETING_PURPOSES = frozenset({"marketing", "advertising_awareness", "profiling_personalisation"})


@dataclass(frozen=True)
class MitigationInput:
    """A safeguard as the engine sees it: a rule id and whether its evidence is attached."""

    id: str
    evidenced: bool


class IgnoredMitigation(BaseModel):
    id: str
    reason: IgnoredReason


class FactorOutcome(BaseModel):
    """One evaluated condition (present or not). `assumed` = present only because unknown."""

    id: str
    kind: FactorKind
    present: bool
    assumed: bool


class EngineResult(BaseModel):
    status: AssessmentState
    missing_fields: list[str]
    assumptions: list[str]
    dpia_required: bool
    dpia_triggers: list[str]
    severity: int
    severity_factors: list[str]
    likelihood_points: int
    likelihood: int
    likelihood_factors: list[str]
    inherent_level: RiskLevelKey
    applied_mitigations: list[str]
    ignored_mitigations: list[IgnoredMitigation]
    severity_after: int
    likelihood_points_after: int
    likelihood_after: int
    residual_level: RiskLevelKey
    priority: Priority
    derived: dict[str, Any]
    outcomes: list[FactorOutcome] = Field(default_factory=list)

    def outcome(self, rule_id: str) -> FactorOutcome | None:
        return next((o for o in self.outcomes if o.id == rule_id), None)


# ---------------------------------------------------------------------- derived facts
def _cross_border(facts: Mapping[str, Any], recipients: list[dict[str, Any]] | None) -> bool | None:
    declared = facts.get("transfers_outside_ksa")
    countries = facts.get("transfer_countries") or []
    rec_countries = [r.get("country") for r in (recipients or [])]
    if (
        declared is True
        or any(c != "SA" for c in countries)
        or any(c not in (None, "SA") for c in rec_countries)
    ):
        return True
    if declared is None or recipients is None or any(c is None for c in rec_countries):
        return None
    return False


def _minors(subjects: list[str] | None, flags: list[str] | None) -> bool | None:
    if (subjects and "minors" in subjects) or (flags is not None and "children" in flags):
        return True
    if not subjects or flags is None:
        return None
    return False


def _large_volume(facts: Mapping[str, Any], threshold: int) -> bool | None:
    count = facts.get("data_subjects_count")
    if facts.get("large_scale") is True or (count is not None and count >= threshold):
        return True
    # a declared "not large" without the count does not settle it (missing info never lowers risk)
    if count is None:
        return None
    return False


def derive_facts(facts: Mapping[str, Any], threshold: int, taxonomy: Taxonomy) -> dict[str, Any]:
    """The `derived.*` block (null = unknown), exactly as the reference engine computes it."""
    cats_raw = facts.get("data_categories")
    cats = [taxonomy.resolve(c) for c in cats_raw] if cats_raw is not None else None
    derived: dict[str, Any] = {
        "sensitive_data": None
        if not cats
        else any(c["pdpl_category"] == "sensitive" for c in cats),
        "data_flags": None if not cats else sorted({f for c in cats for f in c["flags"]}),
    }
    recipients = facts.get("recipients")
    if recipients is None:
        derived |= {
            "has_recipients": None,
            "has_processors": None,
            "has_disclosure_recipients": None,
        }
    else:
        roles = {r["role"] for r in recipients}
        derived |= {
            "has_recipients": bool(recipients),
            "has_processors": bool(roles & PROCESSOR_ROLES),
            "has_disclosure_recipients": bool(roles & DISCLOSURE_ROLES),
        }
    derived["cross_border"] = _cross_border(facts, recipients)
    derived["minors_involved"] = _minors(
        facts.get("data_subject_categories"), derived["data_flags"]
    )
    derived["large_volume"] = _large_volume(facts, threshold)
    sources = facts.get("collection_sources")
    derived["indirect_collection"] = None if not sources else bool(INDIRECT_SOURCES & set(sources))
    retention = facts.get("retention_period")
    derived["retention_missing_or_indefinite"] = (
        None if retention is None else retention == "indefinite"
    )
    category = facts.get("purpose_category")
    marketing = None if category is None else category in MARKETING_PURPOSES
    derived["marketing_or_profiling"] = kleene_or([marketing, facts.get("profiling")])
    return derived


def missing_fields(facts: Mapping[str, Any], rules: RiskRules) -> list[str]:
    """Required facts that are unanswered (RISK-P-002)."""
    missing: list[str] = []
    for item in rules.required_facts:
        value = facts.get(item.path)
        if (
            value is None
            or value == ""
            or (item.empty_is_missing and isinstance(value, list) and not value)
            or (item.undetermined_is_missing and value == "undetermined")
        ):
            missing.append(item.path)
    return missing


def _present(condition: Any, ctx: Mapping[str, Any]) -> tuple[bool, bool]:
    """(counts as present, assumed because unknown)."""
    value = truthy(evaluate(condition, ctx))
    if value is None:
        return True, True
    return value, False


def _priority(inherent: RiskLevelKey, blocked: bool, rules: RiskRules) -> Priority:
    priority = rules.review_priority.levels[inherent].priority
    if blocked:
        blocked_priority = rules.review_priority.blocked_priority.priority
        priority = max(priority, blocked_priority, key=PRIORITY_ORDER.index)
    return priority


@dataclass
class _Severity:
    level: int
    factors: list[str]


def _severity(
    rules: RiskRules, ctx: Mapping[str, Any], outcomes: list[FactorOutcome], assumptions: list[str]
) -> _Severity:
    result = _Severity(level=rules.severity.base_level, factors=[])
    for floor in rules.severity.floors:
        present, assumed = _present(floor.condition, ctx)
        outcomes.append(
            FactorOutcome(id=floor.id, kind="severity_floor", present=present, assumed=assumed)
        )
        if present:
            result.level = max(result.level, floor.level)
            result.factors.append(floor.id)
            if assumed:
                assumptions.append(floor.id)
    for aggravating in rules.severity.aggravating:
        present, assumed = _present(aggravating.condition, ctx)
        outcomes.append(
            FactorOutcome(id=aggravating.id, kind="aggravating", present=present, assumed=assumed)
        )
        if present:
            result.level += aggravating.add
            result.factors.append(aggravating.id)
            if assumed:
                assumptions.append(aggravating.id)
    result.level = min(4, result.level)
    return result


def _likelihood_points(
    rules: RiskRules, ctx: Mapping[str, Any], outcomes: list[FactorOutcome], assumptions: list[str]
) -> tuple[int, list[str]]:
    points = 0
    factors: list[str] = []
    for factor in rules.likelihood.factors:
        present, assumed = _present(factor.condition, ctx)
        outcomes.append(
            FactorOutcome(id=factor.id, kind="likelihood", present=present, assumed=assumed)
        )
        if present:
            points += factor.points
            factors.append(factor.id)
            if assumed:
                assumptions.append(factor.id)
    return points, factors


@dataclass
class _Mitigated:
    applied: list[str]
    ignored: list[IgnoredMitigation]
    likelihood_reduction: int
    severity_reduction: int


def _mitigations(
    rules: RiskRules, mitigations: Sequence[MitigationInput], ctx: Mapping[str, Any]
) -> _Mitigated:
    out = _Mitigated(applied=[], ignored=[], likelihood_reduction=0, severity_reduction=0)
    for item in mitigations:
        rule = rules.mitigation(item.id)
        if rule is None:
            out.ignored.append(IgnoredMitigation(id=item.id, reason="unknown_mitigation"))
            continue
        if not item.evidenced:
            out.ignored.append(IgnoredMitigation(id=item.id, reason="no_evidence"))
            continue
        if truthy(evaluate(rule.applies_if, ctx)) is False:
            out.ignored.append(IgnoredMitigation(id=item.id, reason="not_relevant"))
            continue
        out.applied.append(item.id)
        if rule.reduces == "likelihood_points":
            out.likelihood_reduction += rule.amount
        else:
            out.severity_reduction += rule.amount
    return out


def severity_after_mitigation(
    severity: int, reduction: int, sensitive: bool | None, rules: RiskRules
) -> int:
    """RISK-P-005: at most `max_total_reduction`, never below the floor (unknown = sensitive)."""
    limits = rules.severity_mitigation_limits
    reduction = min(reduction, limits.max_total_reduction)
    floor = limits.floor_if_sensitive if sensitive in (True, None) else limits.floor_otherwise
    return max(min(severity, floor), severity - reduction)


def assess(
    facts: Mapping[str, Any],
    mitigations: Sequence[MitigationInput],
    rules: RiskRules,
    taxonomy: Taxonomy,
) -> EngineResult:
    """Score one processing activity. `facts` follow `risk-facts.schema.json` (null = unknown)."""
    ctx: dict[str, Any] = dict(facts)
    ctx["derived"] = derive_facts(facts, rules.large_volume_threshold, taxonomy)
    assumptions: list[str] = []
    outcomes: list[FactorOutcome] = []
    missing = missing_fields(facts, rules)

    severity = _severity(rules, ctx, outcomes, assumptions)
    points, likelihood_factors = _likelihood_points(rules, ctx, outcomes, assumptions)
    likelihood = rules.likelihood_level(points)
    inherent = rules.matrix_level(severity.level, likelihood)
    ctx["computed"] = {"inherent_level": inherent}

    # DPIA triggers run after the inherent level so IR Art. 25(1)(d) can use it.
    triggers: list[str] = []
    for trigger in rules.dpia_triggers:
        present, assumed = _present(trigger.condition, ctx)
        outcomes.append(
            FactorOutcome(id=trigger.id, kind="dpia_trigger", present=present, assumed=assumed)
        )
        if present:
            triggers.append(trigger.id)
            if assumed:
                assumptions.append(trigger.id)

    mitigated = _mitigations(rules, mitigations, ctx)
    severity_after = severity_after_mitigation(
        severity.level, mitigated.severity_reduction, ctx["derived"]["sensitive_data"], rules
    )
    points_after = max(0, points - mitigated.likelihood_reduction)
    likelihood_after = rules.likelihood_level(points_after)

    return EngineResult(
        status="blocked_missing_information" if missing else "complete",
        missing_fields=missing,
        assumptions=sorted(set(assumptions)),
        dpia_required=bool(triggers),
        dpia_triggers=triggers,
        severity=severity.level,
        severity_factors=severity.factors,
        likelihood_points=points,
        likelihood=likelihood,
        likelihood_factors=likelihood_factors,
        inherent_level=inherent,
        applied_mitigations=mitigated.applied,
        ignored_mitigations=mitigated.ignored,
        severity_after=severity_after,
        likelihood_points_after=points_after,
        likelihood_after=likelihood_after,
        residual_level=rules.matrix_level(severity_after, likelihood_after),
        priority=_priority(inherent, bool(missing), rules),
        derived=ctx["derived"],
        outcomes=outcomes,
    )


def compare_levels(before: str, after: str) -> Change:
    b, a = LEVEL_ORDER.index(before), LEVEL_ORDER.index(after)
    return "raised" if a > b else "lowered" if a < b else "unchanged"


def compare_priorities(before: Priority, after: Priority) -> Change:
    b, a = PRIORITY_ORDER.index(before), PRIORITY_ORDER.index(after)
    return "raised" if a > b else "lowered" if a < b else "unchanged"


def bump_priority(priority: Priority) -> Priority:
    """One step more urgent (P4 -> P3 ... P1 stays P1)."""
    return PRIORITY_ORDER[min(PRIORITY_ORDER.index(priority) + 1, len(PRIORITY_ORDER) - 1)]


def max_priority(*priorities: Priority) -> Priority:
    return max(priorities, key=PRIORITY_ORDER.index)


def as_priority(value: str | None, default: Priority = "P4") -> Priority:
    """A stored priority string as the Literal type (unknown values fall back to `default`)."""
    return next((p for p in PRIORITY_ORDER if p == value), default)
