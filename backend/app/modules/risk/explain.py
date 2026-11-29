"""Explanations built from the rules: factor bases, risks, assumptions, before/after differences.

Everything here is deterministic and bilingual. The rules give the citations and the wording; the
grouping of factors into named risks (`RISK_THEMES`) is a platform proposal, labelled as such.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel

from app.core.ai.types import Basis
from app.core.i18n import LocalizedText
from app.modules.risk import jsonlogic
from app.modules.risk.engine import (
    Change,
    EngineResult,
    FactorKind,
    MitigationInput,
    assess,
    compare_levels,
    severity_after_mitigation,
)
from app.modules.risk.rules import Citation, RiskLevelKey, RiskRules
from app.modules.risk.taxonomy import Taxonomy

# Which raw facts each derived fact is computed from (mirrors engine.derive_facts).
DERIVED_SOURCES: Mapping[str, tuple[str, ...]] = {
    "sensitive_data": ("data_categories",),
    "data_flags": ("data_categories",),
    "has_recipients": ("recipients",),
    "has_processors": ("recipients",),
    "has_disclosure_recipients": ("recipients",),
    "cross_border": ("transfers_outside_ksa", "transfer_countries", "recipients"),
    "minors_involved": ("data_subject_categories", "data_categories"),
    "large_volume": ("data_subjects_count", "large_scale"),
    "indirect_collection": ("collection_sources",),
    "retention_missing_or_indefinite": ("retention_period",),
    "marketing_or_profiling": ("purpose_category", "profiling"),
}
# Weakest first: a factor shows the weakest basis among the facts it rests on.
BASIS_STRENGTH: tuple[Basis, ...] = (
    Basis.AI_SUGGESTED,
    Basis.DECLARED,
    Basis.OBSERVED,
    Basis.SPECIALIST_CONFIRMED,
)
IGNORED_REASON_TEXT: Mapping[str, LocalizedText] = {
    "no_evidence": LocalizedText(
        en="no evidence attached yet (RISK-P-003)", ar="لم يُرفق دليل بعد (RISK-P-003)"
    ),
    "not_relevant": LocalizedText(
        en="does not apply to this activity", ar="لا ينطبق على هذا النشاط"
    ),
    "unknown_mitigation": LocalizedText(
        en="not in the rules catalogue", ar="غير موجود في فهرس القواعد"
    ),
}


def fmt(template: LocalizedText, **params: Mapping[str, str] | str | int) -> LocalizedText:
    """Fill a bilingual template; a LocalizedText-like mapping parameter is picked per language."""

    def fill(lang: Literal["en", "ar"]) -> str:
        values = {k: (v[lang] if isinstance(v, Mapping) else str(v)) for k, v in params.items()}
        text = template.en if lang == "en" else template.ar
        return text.format(**values)

    return LocalizedText(en=fill("en"), ar=fill("ar"))


def join(parts: Iterable[LocalizedText], sep: str = " ") -> LocalizedText:
    items = list(parts)
    return LocalizedText(en=sep.join(p.en for p in items), ar=sep.join(p.ar for p in items))


def _l10n(text: LocalizedText) -> dict[str, str]:
    return {"en": text.en, "ar": text.ar}


# ---------------------------------------------------------------------- facts basis
class FactSource(BaseModel):
    kind: Literal["fact", "element"]
    ref: str  # fact path or element id
    label: LocalizedText
    basis: Basis


@dataclass(frozen=True)
class ElementView:
    """What the explainer needs to know about one data element of the activity."""

    id: str
    label: str
    category: dict[str, Any]  # {type, pdpl_category, flags}
    basis: Basis


def fact_paths(condition: Any) -> tuple[list[str], bool]:
    """Raw fact paths a condition depends on, and whether it reads a computed engine output."""
    paths: list[str] = []
    computed = False
    for path in sorted(jsonlogic.var_paths(condition)):
        head, _, tail = path.partition(".")
        if head == "derived":
            paths += [p for p in DERIVED_SOURCES.get(tail, ()) if p not in paths]
        elif head == "computed":
            computed = True
        elif path not in paths:
            paths.append(path)
    return paths, computed


def weakest(bases: Iterable[Basis]) -> Basis | None:
    present = set(bases)
    return next((b for b in BASIS_STRENGTH if b in present), None)


# ---------------------------------------------------------------------- factor views
class FactorView(BaseModel):
    id: str
    kind: FactorKind
    present: bool
    assumed: bool
    basis: Basis
    citation: Citation
    related_articles: list[str]
    explanation: LocalizedText
    level: int | None = None  # severity floor
    add: int | None = None  # aggravating factor
    points: int | None = None  # likelihood factor
    phase: str | None = None
    fact_paths: list[str]
    sources: list[FactSource]


def _rule_table(rules: RiskRules) -> dict[str, dict[str, Any]]:
    table: dict[str, dict[str, Any]] = {}
    for floor in rules.severity.floors:
        table[floor.id] = {"rule": floor, "level": floor.level}
    for agg in rules.severity.aggravating:
        table[agg.id] = {"rule": agg, "add": agg.add}
    for factor in rules.likelihood.factors:
        table[factor.id] = {"rule": factor, "points": factor.points}
    for trigger in rules.dpia_triggers:
        table[trigger.id] = {"rule": trigger, "phase": trigger.phase}
    return table


def build_factor_views(
    result: EngineResult,
    *,
    rules: RiskRules,
    taxonomy: Taxonomy,
    facts: Mapping[str, Any],
    fact_basis: Mapping[str, Basis],
    fact_labels: Mapping[str, LocalizedText],
    elements: Sequence[ElementView],
) -> list[FactorView]:
    """Every evaluated factor with its basis, citation and the facts or elements behind it."""
    table = _rule_table(rules)
    views: list[FactorView] = []
    for outcome in result.outcomes:
        entry = table[outcome.id]
        rule = entry["rule"]
        paths, computed = fact_paths(rule.condition)
        sources: list[FactSource] = []
        if outcome.present and not outcome.assumed:
            sources = _sources(
                rule.condition, paths, rules, taxonomy, facts, fact_basis, fact_labels, elements
            )
        if outcome.assumed or not sources:
            basis = Basis.RULE
        else:
            basis = weakest(s.basis for s in sources) or Basis.RULE
        if computed and not sources:
            basis = Basis.RULE
        views.append(
            FactorView(
                id=outcome.id,
                kind=outcome.kind,
                present=outcome.present,
                assumed=outcome.assumed,
                basis=basis,
                citation=rule.citation,
                related_articles=list(getattr(rule, "related_articles", [])),
                explanation=rule.explanation,
                level=entry.get("level"),
                add=entry.get("add"),
                points=entry.get("points"),
                phase=entry.get("phase"),
                fact_paths=paths,
                sources=sources,
            )
        )
    return views


def _sources(
    condition: Any,
    paths: list[str],
    rules: RiskRules,
    taxonomy: Taxonomy,
    facts: Mapping[str, Any],
    fact_basis: Mapping[str, Basis],
    fact_labels: Mapping[str, LocalizedText],
    elements: Sequence[ElementView],
) -> list[FactSource]:
    sources: list[FactSource] = []
    for path in paths:
        if path == "data_categories":
            sources += _element_sources(condition, rules, taxonomy, facts, elements)
            continue
        if facts.get(path) is None:
            continue
        sources.append(
            FactSource(
                kind="fact",
                ref=path,
                label=fact_labels.get(path, LocalizedText(en=path, ar=path)),
                basis=fact_basis.get(path, Basis.DECLARED),
            )
        )
    return sources


def _element_sources(
    condition: Any,
    rules: RiskRules,
    taxonomy: Taxonomy,
    facts: Mapping[str, Any],
    elements: Sequence[ElementView],
) -> list[FactSource]:
    """The elements that make a data-dependent condition true on their own."""
    from app.modules.risk.engine import derive_facts

    out: list[FactSource] = []
    for element in elements:
        single = dict(facts)
        single["data_categories"] = [element.category]
        ctx: dict[str, Any] = dict(single)
        ctx["derived"] = derive_facts(single, rules.large_volume_threshold, taxonomy)
        if jsonlogic.truthy(jsonlogic.evaluate(condition, ctx)) is True:
            out.append(
                FactSource(
                    kind="element",
                    ref=element.id,
                    label=LocalizedText(en=element.label, ar=element.label),
                    basis=element.basis,
                )
            )
    return out


# ---------------------------------------------------------------------- assumptions
class AssumptionView(BaseModel):
    factor_id: str
    kind: FactorKind
    text: LocalizedText
    explanation: LocalizedText
    unknown_facts: list[str]


def build_assumptions(
    factors: Sequence[FactorView], rules: RiskRules, facts: Mapping[str, Any]
) -> list[AssumptionView]:
    out: list[AssumptionView] = []
    for factor in factors:
        if not factor.assumed:
            continue
        unknown = [p for p in factor.fact_paths if facts.get(p) is None]
        out.append(
            AssumptionView(
                factor_id=factor.id,
                kind=factor.kind,
                text=fmt(rules.explanation_templates.assumption, factor=_l10n(factor.explanation)),
                explanation=factor.explanation,
                unknown_facts=unknown,
            )
        )
    return out


# ---------------------------------------------------------------------- level explanations
def severity_text(rules: RiskRules, level: int) -> dict[str, str]:
    label = rules.severity_label(level)
    return {"en": f"{level} ({label.en})", "ar": f"{level} ({label.ar})"}


def likelihood_text(rules: RiskRules, level: int) -> dict[str, str]:
    label = rules.likelihood_label(level)
    return {"en": f"{level} ({label.en})", "ar": f"{level} ({label.ar})"}


def inherent_explanation(result: EngineResult, rules: RiskRules) -> LocalizedText:
    return fmt(
        rules.explanation_templates.inherent,
        level=_l10n(rules.risk_label(result.inherent_level)),
        severity=severity_text(rules, result.severity),
        likelihood=likelihood_text(rules, result.likelihood),
        points=result.likelihood_points,
    )


def residual_explanation(result: EngineResult, rules: RiskRules) -> LocalizedText:
    return fmt(
        rules.explanation_templates.residual,
        level=_l10n(rules.risk_label(result.residual_level)),
        count=len(result.applied_mitigations),
        severity=severity_text(rules, result.severity_after),
        likelihood=likelihood_text(rules, result.likelihood_after),
        points=result.likelihood_points_after,
    )


def blocked_explanation(
    result: EngineResult, rules: RiskRules, labels: Mapping[str, LocalizedText]
) -> LocalizedText | None:
    if not result.missing_fields:
        return None
    names = [labels.get(p, LocalizedText(en=p, ar=p)) for p in result.missing_fields]
    return fmt(
        rules.explanation_templates.blocked,
        fields={"en": ", ".join(n.en for n in names), "ar": "، ".join(n.ar for n in names)},
    )


# ---------------------------------------------------------------------- risks (themes)
@dataclass(frozen=True)
class RiskTheme:
    key: str
    title: LocalizedText
    description: LocalizedText
    likelihood_factors: tuple[str, ...]
    mitigations: tuple[str, ...]
    also_when: tuple[str, ...] = ()  # other factors that make the risk relevant
    always: bool = False


RISK_THEMES: tuple[RiskTheme, ...] = (
    RiskTheme(
        key="unauthorised_access",
        title=LocalizedText(
            en="Unauthorised access or data breach", ar="وصول غير مصرح به أو تسرب البيانات"
        ),
        description=LocalizedText(
            en=(
                "People inside or outside the organisation see or "
                "leak the data without a need to know."
            ),
            ar="اطلاع أشخاص من داخل الجهة أو خارجها على البيانات أو تسريبها دون حاجة إلى ذلك.",
        ),
        likelihood_factors=("LIK-02", "LIK-07", "LIK-10"),
        mitigations=(
            "MIT-ENCRYPTION",
            "MIT-ACCESS-CONTROL",
            "MIT-PSEUDONYMISATION",
            "MIT-BREACH-READINESS",
            "MIT-PROCESSOR-CONTRACT",
        ),
        always=True,
    ),
    RiskTheme(
        key="disclosure_transfer",
        title=LocalizedText(
            en="Disclosure to other parties or transfer outside the Kingdom",
            ar="الإفصاح لجهات أخرى أو النقل خارج المملكة",
        ),
        description=LocalizedText(
            en=(
                "Data reaches other controllers or foreign jurisdictions "
                "with weaker control by the organisation."
            ),
            ar="وصول البيانات إلى جهات تحكم أخرى أو إلى دول أخرى بسيطرة أضعف من الجهة.",
        ),
        likelihood_factors=("LIK-01", "LIK-03"),
        mitigations=(
            "MIT-TRANSFER-SAFEGUARDS",
            "MIT-PROCESSOR-CONTRACT",
            "MIT-ENCRYPTION",
            "MIT-PSEUDONYMISATION",
        ),
    ),
    RiskTheme(
        key="unexpected_use",
        title=LocalizedText(
            en="Use beyond people's expectations", ar="استخدام يتجاوز توقعات أصحاب البيانات"
        ),
        description=LocalizedText(
            en=(
                "Profiling, marketing, linking datasets or indirect "
                "collection that people may not expect or control."
            ),
            ar=(
                "تنميط أو تسويق أو ربط مجموعات بيانات أو جمع غير مباشر "
                "قد لا يتوقعه الأفراد أو يتحكمون فيه."
            ),
        ),
        likelihood_factors=("LIK-06", "LIK-08", "LIK-09"),
        mitigations=("MIT-CONSENT-OPTOUT", "MIT-PSEUDONYMISATION"),
    ),
    RiskTheme(
        key="monitoring_automated",
        title=LocalizedText(
            en="Intrusive monitoring or unfair automated decisions",
            ar="مراقبة متطفلة أو قرارات آلية غير منصفة",
        ),
        description=LocalizedText(
            en=(
                "Continuous observation of people, or decisions made by a "
                "system, harm their autonomy or treat them unfairly."
            ),
            ar=(
                "المراقبة المستمرة للأفراد أو القرارات التي يتخذها نظام "
                "تمس استقلاليتهم أو تعاملهم بغير إنصاف."
            ),
        ),
        likelihood_factors=("LIK-05",),
        mitigations=("MIT-HUMAN-REVIEW", "MIT-ACCESS-CONTROL", "MIT-RETENTION-AUTOMATION"),
        also_when=("DPIA-T06", "SEV-A2"),
    ),
    RiskTheme(
        key="excessive_retention",
        title=LocalizedText(
            en="Data kept longer than needed", ar="الاحتفاظ بالبيانات أطول من اللازم"
        ),
        description=LocalizedText(
            en="Without a defined, enforced retention period, more data is exposed for longer.",
            ar="دون مدة احتفاظ محددة ومطبقة تبقى بيانات أكثر عرضة للخطر لمدة أطول.",
        ),
        likelihood_factors=("LIK-04",),
        mitigations=("MIT-RETENTION-AUTOMATION",),
    ),
)
THEMES_BY_KEY: Mapping[str, RiskTheme] = {t.key: t for t in RISK_THEMES}


def themes_for_mitigation(rule_id: str | None) -> list[str]:
    if rule_id is None:
        return []
    return [t.key for t in RISK_THEMES if rule_id in t.mitigations]


class RiskView(BaseModel):
    key: str
    title: LocalizedText
    description: LocalizedText
    basis: Basis
    citation: Literal["platform_proposed"]
    related_articles: list[str]
    severity: int
    severity_factors: list[str]
    likelihood_points: int
    likelihood: int
    likelihood_factors: list[str]
    inherent_level: RiskLevelKey
    applied_mitigations: list[str]
    severity_after: int
    likelihood_points_after: int
    likelihood_after: int
    residual_level: RiskLevelKey
    assumed: bool
    suggested_mitigations: list[str]
    explanation: LocalizedText


def build_risks(
    result: EngineResult,
    factors: Sequence[FactorView],
    rules: RiskRules,
    present_mitigation_rules: Iterable[str],
) -> list[RiskView]:
    """Named risks: each groups the likelihood factors of one harm scenario (platform proposal).

    Severity is the activity's (the same data is at stake); likelihood counts only the risk's
    own factors; only evidenced safeguards that address the risk lower it.
    """
    by_id = {f.id: f for f in factors}
    present = {f.id for f in factors if f.present}
    already = set(present_mitigation_rules)
    risks: list[RiskView] = []
    for theme in RISK_THEMES:
        own = [fid for fid in theme.likelihood_factors if fid in present]
        if not (theme.always or own or any(t in present for t in theme.also_when)):
            continue
        points = sum(by_id[fid].points or 0 for fid in own)
        likelihood = rules.likelihood_level(points)
        applied = [m for m in result.applied_mitigations if m in theme.mitigations]
        lik_cut = sev_cut = 0
        for mid in applied:
            rule = rules.mitigation(mid)
            if rule is None:
                continue
            if rule.reduces == "likelihood_points":
                lik_cut += rule.amount
            else:
                sev_cut += rule.amount
        sev_after = severity_after_mitigation(
            result.severity, sev_cut, result.derived.get("sensitive_data"), rules
        )
        points_after = max(0, points - lik_cut)
        lik_after = rules.likelihood_level(points_after)
        inherent = rules.matrix_level(result.severity, likelihood)
        residual = rules.matrix_level(sev_after, lik_after)
        related = sorted(
            {
                f"{c.article}"
                for fid in own + result.severity_factors
                if not isinstance(c := by_id[fid].citation, str)
            }
        )
        suggested = [
            m for m in theme.mitigations if m not in already and _mitigation_relevant(m, result)
        ]
        explanation = _risk_explanation(
            rules,
            theme,
            result.severity,
            likelihood,
            points,
            inherent,
            sev_after,
            lik_after,
            points_after,
            residual,
            applied,
            own,
            by_id,
        )
        risks.append(
            RiskView(
                key=theme.key,
                title=theme.title,
                description=theme.description,
                basis=Basis.RULE,
                citation="platform_proposed",
                related_articles=related,
                severity=result.severity,
                severity_factors=list(result.severity_factors),
                likelihood_points=points,
                likelihood=likelihood,
                likelihood_factors=own,
                inherent_level=inherent,
                applied_mitigations=applied,
                severity_after=sev_after,
                likelihood_points_after=points_after,
                likelihood_after=lik_after,
                residual_level=residual,
                assumed=any(by_id[fid].assumed for fid in own),
                suggested_mitigations=suggested,
                explanation=explanation,
            )
        )
    return risks


def _mitigation_relevant(rule_id: str, result: EngineResult) -> bool:
    """A suggested safeguard must not be one the rules already know is irrelevant."""
    return not any(
        i.id == rule_id and i.reason == "not_relevant" for i in result.ignored_mitigations
    )


def _risk_explanation(
    rules: RiskRules,
    theme: RiskTheme,
    severity: int,
    likelihood: int,
    points: int,
    inherent: str,
    sev_after: int,
    lik_after: int,
    points_after: int,
    residual: str,
    applied: list[str],
    own: list[str],
    by_id: Mapping[str, FactorView],
) -> LocalizedText:
    drivers_en = "; ".join(by_id[f].explanation.en.rstrip(".") for f in own) or "no specific factor"
    drivers_ar = "؛ ".join(by_id[f].explanation.ar.rstrip(".") for f in own) or "لا يوجد عامل محدد"
    sev = severity_text(rules, severity)
    lik = likelihood_text(rules, likelihood)
    inh = rules.risk_label(inherent)
    res = rules.risk_label(residual)
    en = (
        f"Severity {sev['en']} x likelihood {lik['en']} ({points} points: {drivers_en}) = {inh.en}."
    )
    ar = f"الجسامة {sev['ar']} × الاحتمال {lik['ar']} ({points} نقاط: {drivers_ar}) = {inh.ar}."
    if applied:
        sev_a = severity_text(rules, sev_after)
        lik_a = likelihood_text(rules, lik_after)
        en += (
            f" After {len(applied)} evidenced safeguard(s): severity {sev_a['en']} x likelihood "
            f"{lik_a['en']} ({points_after} points) = {res.en}."
        )
        ar += (
            f" بعد {len(applied)} إجراء وقائي موثق: الجسامة {sev_a['ar']} × الاحتمال "
            f"{lik_a['ar']} ({points_after} نقاط) = {res.ar}."
        )
    return LocalizedText(en=en, ar=ar)


# ---------------------------------------------------------------------- projections
def projected_result(
    facts: Mapping[str, Any],
    mitigation_rule_ids: Iterable[str],
    rules: RiskRules,
    taxonomy: Taxonomy,
) -> EngineResult:
    """The result if every recorded safeguard were implemented with evidence."""
    inputs = [MitigationInput(id=m, evidenced=True) for m in dict.fromkeys(mitigation_rule_ids)]
    return assess(facts, inputs, rules, taxonomy)


# ---------------------------------------------------------------------- comparisons
class LevelSnapshot(BaseModel):
    severity: int
    likelihood: int
    likelihood_points: int
    inherent_level: RiskLevelKey
    severity_after: int
    likelihood_after: int
    likelihood_points_after: int
    residual_level: RiskLevelKey
    priority: str
    dpia_required: bool
    applied_mitigations: list[str]
    missing_fields: list[str]

    @classmethod
    def of(cls, result: EngineResult) -> LevelSnapshot:
        return cls(
            severity=result.severity,
            likelihood=result.likelihood,
            likelihood_points=result.likelihood_points,
            inherent_level=result.inherent_level,
            severity_after=result.severity_after,
            likelihood_after=result.likelihood_after,
            likelihood_points_after=result.likelihood_points_after,
            residual_level=result.residual_level,
            priority=result.priority,
            dpia_required=result.dpia_required,
            applied_mitigations=list(result.applied_mitigations),
            missing_fields=list(result.missing_fields),
        )


@dataclass(frozen=True)
class Difference:
    change: Change  # residual level
    inherent_change: Change
    explanation: LocalizedText
    details: list[LocalizedText]

    @property
    def significant(self) -> bool:
        return bool(self.details)


def _present_ids(result: EngineResult, kind: str) -> set[str]:
    return {o.id for o in result.outcomes if o.present and o.kind == kind}


def _rule_texts(rules: RiskRules) -> dict[str, LocalizedText]:
    return {rid: entry["rule"].explanation for rid, entry in _rule_table(rules).items()}


def _mitigation_lines(
    before: EngineResult, after: EngineResult, rules: RiskRules
) -> list[LocalizedText]:
    lines: list[LocalizedText] = []
    for mid in after.applied_mitigations:
        if mid in before.applied_mitigations:
            continue
        rule = rules.mitigation(mid)
        if rule is None:
            continue
        if rule.reduces == "likelihood_points":
            effect = LocalizedText(
                en=f"-{rule.amount} likelihood point(s)", ar=f"-{rule.amount} نقطة احتمال"
            )
        else:
            effect = LocalizedText(
                en=f"-{rule.amount} severity level (RISK-P-005 limits apply)",
                ar=f"-{rule.amount} مستوى جسامة (مع حدود RISK-P-005)",
            )
        lines.append(
            LocalizedText(
                en=f"Applied: {rule.en} ({effect.en}).", ar=f"طُبق: {rule.ar} ({effect.ar})."
            )
        )
    for mid in before.applied_mitigations:
        if mid not in after.applied_mitigations:
            rule = rules.mitigation(mid)
            name = rule.title if rule else LocalizedText(en=mid, ar=mid)
            lines.append(
                LocalizedText(en=f"No longer applied: {name.en}.", ar=f"لم يعد مطبقاً: {name.ar}.")
            )
    before_ignored = {(i.id, i.reason) for i in before.ignored_mitigations}
    for item in after.ignored_mitigations:
        if (item.id, item.reason) in before_ignored:
            continue
        rule = rules.mitigation(item.id)
        name = rule.title if rule else LocalizedText(en=item.id, ar=item.id)
        reason = IGNORED_REASON_TEXT[item.reason]
        lines.append(
            LocalizedText(
                en=f"Not applied: {name.en} - {reason.en}.",
                ar=f"لم يُطبق: {name.ar} - {reason.ar}.",
            )
        )
    return lines


def _factor_lines(
    before: EngineResult, after: EngineResult, rules: RiskRules
) -> list[LocalizedText]:
    texts = _rule_texts(rules)
    lines: list[LocalizedText] = []
    for kind in ("severity_floor", "aggravating", "likelihood"):
        b, a = _present_ids(before, kind), _present_ids(after, kind)
        for rid in sorted(a - b):
            lines.append(
                LocalizedText(
                    en=f"New factor {rid}: {texts[rid].en}", ar=f"عامل جديد {rid}: {texts[rid].ar}"
                )
            )
        for rid in sorted(b - a):
            lines.append(
                LocalizedText(
                    en=f"Factor no longer present {rid}: {texts[rid].en}",
                    ar=f"عامل لم يعد قائماً {rid}: {texts[rid].ar}",
                )
            )
    b_trig, a_trig = set(before.dpia_triggers), set(after.dpia_triggers)
    for rid in sorted(a_trig - b_trig):
        lines.append(
            LocalizedText(
                en=f"DPIA trigger {rid} now applies: {texts[rid].en}",
                ar=f"أصبحت حالة تقييم الأثر {rid} قائمة: {texts[rid].ar}",
            )
        )
    for rid in sorted(b_trig - a_trig):
        lines.append(
            LocalizedText(
                en=f"DPIA trigger {rid} no longer applies.",
                ar=f"لم تعد حالة تقييم الأثر {rid} قائمة.",
            )
        )
    return lines


def _missing_lines(
    before: EngineResult, after: EngineResult, labels: Mapping[str, LocalizedText]
) -> list[LocalizedText]:
    lines: list[LocalizedText] = []
    for path in after.missing_fields:
        if path not in before.missing_fields:
            name = labels.get(path, LocalizedText(en=path, ar=path))
            lines.append(LocalizedText(en=f"Now missing: {name.en}.", ar=f"أصبح ناقصاً: {name.ar}."))
    for path in before.missing_fields:
        if path not in after.missing_fields:
            name = labels.get(path, LocalizedText(en=path, ar=path))
            lines.append(LocalizedText(en=f"Answered: {name.en}.", ar=f"أُجيب: {name.ar}."))
    return lines


def _level_lines(
    before: EngineResult, after: EngineResult, rules: RiskRules
) -> list[LocalizedText]:
    lines: list[LocalizedText] = []
    pairs = (
        ("severity", before.severity, after.severity, "Inherent severity", "الجسامة الأصلية"),
        (
            "severity",
            before.severity_after,
            after.severity_after,
            "Residual severity",
            "الجسامة المتبقية",
        ),
    )
    for _, b, a, en_name, ar_name in pairs:
        if a != b:
            bt, at = severity_text(rules, b), severity_text(rules, a)
            lines.append(
                LocalizedText(
                    en=f"{en_name}: {bt['en']} -> {at['en']}.",
                    ar=f"{ar_name}: {bt['ar']} ← {at['ar']}.",
                )
            )
    for en_name, ar_name, bp, ap, bl, al in (
        (
            "Inherent likelihood",
            "الاحتمال الأصلي",
            before.likelihood_points,
            after.likelihood_points,
            before.likelihood,
            after.likelihood,
        ),
        (
            "Residual likelihood",
            "الاحتمال المتبقي",
            before.likelihood_points_after,
            after.likelihood_points_after,
            before.likelihood_after,
            after.likelihood_after,
        ),
    ):
        if bp != ap or bl != al:
            bt, at = likelihood_text(rules, bl), likelihood_text(rules, al)
            lines.append(
                LocalizedText(
                    en=f"{en_name}: {bt['en']}, {bp} points -> {at['en']}, {ap} points.",
                    ar=f"{ar_name}: {bt['ar']}، {bp} نقاط ← {at['ar']}، {ap} نقاط.",
                )
            )
    return lines


def describe_difference(
    before: EngineResult,
    after: EngineResult,
    rules: RiskRules,
    labels: Mapping[str, LocalizedText],
) -> Difference:
    """Why the residual level moved (or did not), line by line, in both languages."""
    details = (
        _mitigation_lines(before, after, rules)
        + _factor_lines(before, after, rules)
        + _missing_lines(before, after, labels)
        + _level_lines(before, after, rules)
    )
    change = compare_levels(before.residual_level, after.residual_level)
    inherent_change = compare_levels(before.inherent_level, after.inherent_level)
    summary = _summary(before, after, change, rules)
    explanation = fmt(
        rules.explanation_templates.difference,
        before=_l10n(rules.risk_label(before.residual_level)),
        after=_l10n(rules.risk_label(after.residual_level)),
        details=_l10n(summary),
    )
    return Difference(
        change=change, inherent_change=inherent_change, explanation=explanation, details=details
    )


def _summary(
    before: EngineResult, after: EngineResult, change: Change, rules: RiskRules
) -> LocalizedText:
    applied_b, applied_a = len(before.applied_mitigations), len(after.applied_mitigations)
    sev = (
        f"severity {before.severity_after}->{after.severity_after}, "
        f"likelihood {before.likelihood_after}->{after.likelihood_after} "
        f"({before.likelihood_points_after}->{after.likelihood_points_after} points)"
    )
    sev_ar = (
        f"الجسامة {before.severity_after}←{after.severity_after}، "
        f"الاحتمال {before.likelihood_after}←{after.likelihood_after} "
        f"({before.likelihood_points_after}←{after.likelihood_points_after} نقاط)"
    )
    if change == "lowered":
        return LocalizedText(
            en=(
                f"Residual risk lowered: {sev}; evidenced safeguards "
                f"applied {applied_b}->{applied_a}."
            ),
            ar=(
                f"انخفضت المخاطر المتبقية: {sev_ar}؛ الإجراءات "
                f"الموثقة المطبقة {applied_b}←{applied_a}."
            ),
        )
    if change == "raised":
        return LocalizedText(
            en=f"Residual risk raised: {sev}.", ar=f"ارتفعت المخاطر المتبقية: {sev_ar}."
        )
    return LocalizedText(
        en=(
            f"Residual risk unchanged: {sev}; evidenced safeguards "
            f"applied {applied_b}->{applied_a}."
        ),
        ar=(
            f"لم تتغير المخاطر المتبقية: {sev_ar}؛ الإجراءات "
            f"الموثقة المطبقة {applied_b}←{applied_a}."
        ),
    )
