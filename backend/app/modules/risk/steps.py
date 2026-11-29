"""Before / after as steps (scenario R3): from the inherent level, through each evidenced
safeguard, to the residual level; planned safeguards follow as projected steps.

Each step re-runs the engine with one more safeguard, so the walk uses exactly the rules that
scored the assessment (RISK-P-003 evidence, RISK-P-005 severity limits). A step that became
evidenced through a recorded change carries that stored comparison and its explanation.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.i18n import LocalizedText
from app.modules.risk.engine import Change, EngineResult, MitigationInput, assess, compare_levels
from app.modules.risk.explain import (
    IGNORED_REASON_TEXT,
    inherent_explanation,
    likelihood_text,
    residual_explanation,
    severity_text,
)
from app.modules.risk.rules import RiskLevelKey, RiskRules
from app.modules.risk.taxonomy import Taxonomy

StepKind = Literal["inherent", "evidenced", "residual", "planned", "projected"]


class StepComparison(BaseModel):
    id: uuid.UUID
    created_at: datetime
    actor: str | None
    from_version: int
    to_version: int
    explanation: LocalizedText


class Step(BaseModel):
    kind: StepKind
    mitigation_id: uuid.UUID | None = None
    rule_id: str | None = None
    title: LocalizedText | None = None
    owner: str | None = None
    status: str | None = None
    due_date: date | None = None
    overdue: bool = False
    reduces: str | None = None
    amount: int | None = None
    severity: int
    likelihood_points: int
    likelihood: int
    level: RiskLevelKey
    delta_points: int = 0
    delta_severity: int = 0
    capped: bool = False  # a severity reduction absorbed by the RISK-P-005 limits
    level_change: Change = "unchanged"
    explanation: LocalizedText
    comparison: StepComparison | None = None


class NotCounted(BaseModel):
    mitigation_id: uuid.UUID
    title: LocalizedText
    status: str
    reason: str  # not_relevant | unknown_mitigation | custom
    reason_text: LocalizedText


class StepsOut(BaseModel):
    steps: list[Step]
    not_counted: list[NotCounted] = Field(default_factory=list)
    inherent_level: RiskLevelKey
    residual_level: RiskLevelKey
    projected_level: RiskLevelKey | None
    # The walk ends where the engine's stored result does (a safety check shown in the UI).
    consistent: bool


class SafeguardInfo(BaseModel):
    """One recorded safeguard as the walk needs it (from views.MitigationOut)."""

    id: uuid.UUID
    rule_id: str | None
    title: LocalizedText
    owner: str
    status: str
    due_date: date | None
    overdue: bool
    evidenced: bool
    applied: bool
    ignored_reason: str | None
    updated_at: datetime
    relevant: bool = True  # the rule's `applies_if` is not false for this activity


class ComparisonInfo(BaseModel):
    id: uuid.UUID
    created_at: datetime
    actor: str | None
    from_version: int
    to_version: int
    mitigation_id: uuid.UUID | None
    before_applied: list[str]
    after_applied: list[str]
    explanation: LocalizedText


CUSTOM_TEXT = LocalizedText(
    en="a custom safeguard outside the rules catalogue: recorded, never scored",
    ar="إجراء خاص من خارج فهرس القواعد: يُسجَّل ولا يدخل في الحساب",
)


def _evidenced_at(
    safeguard: SafeguardInfo, comparisons: Sequence[ComparisonInfo]
) -> tuple[datetime, ComparisonInfo | None]:
    """When the safeguard started lowering risk: the stored change that first applied it."""
    rule = safeguard.rule_id or ""
    newly = [c for c in comparisons if rule in c.after_applied and rule not in c.before_applied]
    own = [c for c in newly if c.mitigation_id == safeguard.id]
    found = (own or newly)[0] if (own or newly) else None
    return (found.created_at if found else safeguard.updated_at), found


def _effect(
    rules: RiskRules,
    rule_id: str,
    before: tuple[int, int, int],
    after: tuple[int, int, int],
    capped: bool,
) -> LocalizedText:
    rule = rules.mitigation(rule_id)
    if rule is None:  # pragma: no cover - only catalogue safeguards are walked
        return LocalizedText(en="", ar="")
    (s0, p0, l0), (s1, p1, l1) = before, after
    if rule.reduces == "likelihood_points":
        lt0, lt1 = likelihood_text(rules, l0), likelihood_text(rules, l1)
        return LocalizedText(
            en=f"-{p0 - p1} likelihood point(s): {p0} -> {p1} points, "
            f"likelihood {lt0['en']} -> {lt1['en']}.",
            ar=f"-{p0 - p1} نقطة احتمال: {p0} ← {p1} نقاط، الاحتمال {lt0['ar']} ← {lt1['ar']}.",
        )
    if capped:
        return LocalizedText(
            en="No further severity reduction: RISK-P-005 allows at most one level in total, "
            "and never below level 2 while sensitive data is processed.",
            ar="لا خفض إضافي للجسامة: يسمح RISK-P-005 بمستوى واحد كحد أقصى إجمالاً، "
            "ولا ينزل عن المستوى 2 ما دامت البيانات الحساسة تُعالج.",
        )
    st0, st1 = severity_text(rules, s0), severity_text(rules, s1)
    return LocalizedText(
        en=f"-1 severity level: {st0['en']} -> {st1['en']}.",
        ar=f"-1 مستوى جسامة: {st0['ar']} ← {st1['ar']}.",
    )


def _level_line(rules: RiskRules, before: str, after: str) -> LocalizedText:
    b, a = rules.risk_label(before), rules.risk_label(after)
    if before == after:
        return LocalizedText(en=f"Level stays {a.en}.", ar=f"يبقى المستوى {a.ar}.")
    return LocalizedText(en=f"Level {b.en} -> {a.en}.", ar=f"المستوى {b.ar} ← {a.ar}.")


def _not_counted_reason(s: SafeguardInfo) -> str:
    if not s.rule_id:
        return "custom"
    if not s.relevant:
        return "not_relevant"
    return s.ignored_reason or "no_evidence"


def walk(
    facts: Mapping[str, Any],
    result: EngineResult,
    safeguards: Sequence[SafeguardInfo],
    comparisons: Sequence[ComparisonInfo],
    rules: RiskRules,
    tax: Taxonomy,
) -> StepsOut:
    """Inherent -> each evidenced safeguard -> residual -> each planned one -> projected."""
    ordered = sorted(
        (s for s in safeguards if s.applied and s.rule_id),
        key=lambda s: _evidenced_at(s, comparisons)[0],
    )
    planned = [
        s
        for s in safeguards
        if s.rule_id and not s.applied and s.relevant and s.ignored_reason in (None, "no_evidence")
    ]
    base = assess(facts, [], rules, tax)
    steps: list[Step] = [
        Step(
            kind="inherent",
            severity=base.severity,
            likelihood_points=base.likelihood_points,
            likelihood=base.likelihood,
            level=base.inherent_level,
            explanation=inherent_explanation(result, rules),
        )
    ]
    inputs: list[MitigationInput] = []
    current = (base.severity, base.likelihood_points, base.likelihood, base.inherent_level)

    def step_for(kind: StepKind, s: SafeguardInfo) -> Step:
        nonlocal current
        rule_id = s.rule_id or ""
        inputs.append(MitigationInput(id=rule_id, evidenced=True))
        r = assess(facts, inputs, rules, tax)
        after = (r.severity_after, r.likelihood_points_after, r.likelihood_after, r.residual_level)
        rule = rules.mitigation(rule_id)
        reduces = rule.reduces if rule else None
        capped = reduces == "severity_levels" and after[0] == current[0]
        effect = _effect(rules, rule_id, current[:3], after[:3], capped)
        line = _level_line(rules, current[3], after[3])
        title = s.title
        if kind == "planned" and s.status == "implemented":
            prefix = LocalizedText(
                en="Reported as implemented, but no evidence is attached. Once evidenced: ",
                ar="أُبلغ عن تنفيذه دون إرفاق دليل. بعد توثيقه: ",
            )
        elif kind == "planned":
            prefix = LocalizedText(
                en="Planned, not yet evidenced. If implemented with evidence: ",
                ar="مخطط ولم يُوثّق بعد. إذا نُفّذ مع دليله: ",
            )
        else:
            prefix = LocalizedText(en="", ar="")
        explanation = LocalizedText(
            en=f"{prefix.en}{effect.en} {line.en}" + (f" {rule.explanation.en}" if rule else ""),
            ar=f"{prefix.ar}{effect.ar} {line.ar}" + (f" {rule.explanation.ar}" if rule else ""),
        )
        comparison = None
        if kind == "evidenced":
            found = _evidenced_at(s, comparisons)[1]
            if found is not None:
                comparison = StepComparison(
                    id=found.id,
                    created_at=found.created_at,
                    actor=found.actor,
                    from_version=found.from_version,
                    to_version=found.to_version,
                    explanation=found.explanation,
                )
        made = Step(
            kind=kind,
            mitigation_id=s.id,
            rule_id=s.rule_id,
            title=title,
            owner=s.owner,
            status=s.status,
            due_date=s.due_date,
            overdue=s.overdue,
            reduces=reduces,
            amount=rule.amount if rule else None,
            severity=after[0],
            likelihood_points=after[1],
            likelihood=after[2],
            level=after[3],
            delta_points=after[1] - current[1],
            delta_severity=after[0] - current[0],
            capped=capped,
            level_change=compare_levels(current[3], after[3]),
            explanation=explanation,
            comparison=comparison,
        )
        current = after
        return made

    for s in ordered:
        steps.append(step_for("evidenced", s))
    consistent = current[3] == result.residual_level and current[1] == (
        result.likelihood_points_after
    )
    steps.append(
        Step(
            kind="residual",
            severity=result.severity_after,
            likelihood_points=result.likelihood_points_after,
            likelihood=result.likelihood_after,
            level=result.residual_level,
            explanation=residual_explanation(result, rules),
        )
    )
    current = (
        result.severity_after,
        result.likelihood_points_after,
        result.likelihood_after,
        result.residual_level,
    )
    projected: RiskLevelKey | None = None
    for s in planned:
        steps.append(step_for("planned", s))
    if planned:
        projected = current[3]
        label = rules.risk_label(projected)
        steps.append(
            Step(
                kind="projected",
                severity=current[0],
                likelihood_points=current[1],
                likelihood=current[2],
                level=projected,
                explanation=LocalizedText(
                    en=f"Projected residual risk {label.en} once every planned safeguard is "
                    "implemented and its evidence attached. Until then it does not count.",
                    ar=f"المخاطر المتبقية المتوقعة {label.ar} بعد تنفيذ جميع الإجراءات المخططة "
                    "وإرفاق أدلتها، ولا تُحتسب قبل ذلك.",
                ),
            )
        )
    not_counted = [
        NotCounted(
            mitigation_id=s.id,
            title=s.title,
            status=s.status,
            reason=reason,
            reason_text=IGNORED_REASON_TEXT.get(reason, CUSTOM_TEXT),
        )
        for s in safeguards
        if not s.applied and s not in planned
        for reason in [_not_counted_reason(s)]
    ]
    return StepsOut(
        steps=steps,
        not_counted=not_counted,
        inherent_level=result.inherent_level,
        residual_level=result.residual_level,
        projected_level=projected,
        consistent=consistent,
    )
