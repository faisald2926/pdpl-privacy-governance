"""The editable Risk rules (`data/risk-rules.yaml`): typed model, loader and validator.

The YAML in this package is a copy of `data/legal/risk-rules.yaml` (a test keeps them equal).
`load_rules()` validates the structure (Pydantic, unknown keys rejected) and the semantics
(unique ids, allowed operators, condition fields that exist in the facts schema, a complete
matrix, priorities for every level ...). Any problem raises `RulesError`: the module refuses to
assess with invalid rules instead of producing wrong results.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    computed_field,
    model_validator,
)

from app.core.i18n import LocalizedText
from app.modules.risk import citations, jsonlogic

RULES_DIR = Path(__file__).resolve().parent / "data"
RULES_PATH = RULES_DIR / "risk-rules.yaml"
FACTS_SCHEMA_PATH = RULES_DIR / "risk-facts.schema.json"
TAXONOMY_PATH = RULES_DIR / "classification-taxonomy.json"

RiskLevelKey = Literal["low", "medium", "high", "very_high"]
Priority = Literal["P1", "P2", "P3", "P4"]

LEVEL_ORDER: tuple[RiskLevelKey, ...] = ("low", "medium", "high", "very_high")
PRIORITY_ORDER: tuple[Priority, ...] = ("P4", "P3", "P2", "P1")  # ascending urgency
PLATFORM_PROPOSED = "platform_proposed"


class RulesError(ValueError):
    """The rules file is unreadable or invalid. The message lists every problem found."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


DERIVED_CITATION_KEYS = frozenset({"label", "url"})


class CitationRef(_Strict):
    """A legal citation of the rules. `label` and `url` are derived, never written in the rules:
    the citation in both UI languages and the link to the authoritative (Arabic) official text
    (see `citations`). They are added to the API output; `source_id` and `article` are unchanged."""

    source_id: str = Field(min_length=1)
    article: str = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _drop_derived(cls, data: Any) -> Any:
        """A serialized citation (with its derived label and url) validates back to itself."""
        if isinstance(data, dict) and DERIVED_CITATION_KEYS & data.keys():
            return {k: v for k, v in data.items() if k not in DERIVED_CITATION_KEYS}
        return data

    @computed_field  # type: ignore[prop-decorator]
    @property
    def label(self) -> LocalizedText:
        return citations.citation_label(self.source_id, self.article)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def url(self) -> str | None:
        return citations.official_url(self.source_id)


Citation = Literal["platform_proposed"] | CitationRef


class Parameter(_Strict):
    value: int
    citation: Citation
    explanation: LocalizedText


class Approval(_Strict):
    status: str
    note: str = ""


class Principle(_Strict):
    id: str
    citation: Citation
    related_articles: list[str] = Field(default_factory=list)
    rule: str
    explanation: LocalizedText


class OrdinalLevel(_Strict):
    level: int = Field(ge=1, le=4)
    key: str
    en: str
    ar: str


class RiskLevelDef(_Strict):
    key: RiskLevelKey
    en: str
    ar: str


class Levels(_Strict):
    likelihood: list[OrdinalLevel]
    severity: list[OrdinalLevel]
    risk: list[RiskLevelDef]


class RequiredFact(_Strict):
    path: str
    citation: Citation
    en: str
    ar: str
    empty_is_missing: bool = False
    undetermined_is_missing: bool = False

    @property
    def label(self) -> LocalizedText:
        return LocalizedText(en=self.en, ar=self.ar)


class DpiaTrigger(_Strict):
    id: str
    citation: Citation
    condition: Any
    explanation: LocalizedText
    phase: Literal["after_inherent"] | None = None


class SeverityFloor(_Strict):
    id: str
    citation: Citation
    condition: Any
    level: int = Field(ge=1, le=4)
    explanation: LocalizedText


class Aggravating(_Strict):
    id: str
    citation: Citation
    condition: Any
    add: int = Field(ge=1)
    explanation: LocalizedText


class SeverityRules(_Strict):
    base_level: int = Field(ge=1, le=4)
    base_explanation: LocalizedText
    floors: list[SeverityFloor]
    aggravating: list[Aggravating]


class LikelihoodFactor(_Strict):
    id: str
    citation: Citation
    related_articles: list[str] = Field(default_factory=list)
    condition: Any
    points: int = Field(ge=1)
    explanation: LocalizedText


class ScaleStep(_Strict):
    min_points: int = Field(ge=0)
    level: int = Field(ge=1, le=4)


class LikelihoodRules(_Strict):
    factors: list[LikelihoodFactor]
    scale: list[ScaleStep]
    scale_citation: Citation


class MitigationRule(_Strict):
    id: str
    citation: Citation
    related_articles: list[str] = Field(default_factory=list)
    applies_if: Any
    reduces: Literal["likelihood_points", "severity_levels"]
    amount: int = Field(ge=1)
    en: str
    ar: str
    explanation: LocalizedText

    @property
    def title(self) -> LocalizedText:
        return LocalizedText(en=self.en, ar=self.ar)


class SeverityMitigationLimits(_Strict):
    id: str
    max_total_reduction: int = Field(ge=0)
    floor_if_sensitive: int = Field(ge=1, le=4)
    floor_otherwise: int = Field(ge=1, le=4)


class Matrix(_Strict):
    citation: Citation
    related_articles: list[str] = Field(default_factory=list)
    rows: dict[str, dict[str, RiskLevelKey]]


class PriorityLevel(_Strict):
    priority: Priority
    review_within_days: int = Field(ge=1)
    en: str
    ar: str


class BlockedPriority(_Strict):
    priority: Priority
    en: str
    ar: str


class ReviewPriority(_Strict):
    citation: Citation
    levels: dict[RiskLevelKey, PriorityLevel]
    blocked_priority: BlockedPriority


class ReassessmentTrigger(_Strict):
    id: str
    event: str
    when: Any = None
    period_days: int | None = None
    citation: Citation
    action: str
    explanation: LocalizedText


class ExplanationTemplates(_Strict):
    inherent: LocalizedText
    residual: LocalizedText
    difference: LocalizedText
    assumption: LocalizedText
    blocked: LocalizedText


class RiskRules(_Strict):
    version: str
    last_verified: str
    approval: Approval
    facts_schema: str
    parameters: dict[str, Parameter]
    principles: list[Principle]
    levels: Levels
    required_facts: list[RequiredFact]
    dpia_triggers: list[DpiaTrigger]
    severity: SeverityRules
    likelihood: LikelihoodRules
    mitigations: list[MitigationRule]
    severity_mitigation_limits: SeverityMitigationLimits
    matrix: Matrix
    review_priority: ReviewPriority
    reassessment_triggers: list[ReassessmentTrigger]
    explanation_templates: ExplanationTemplates

    # ------------------------------------------------------------------ helpers
    @property
    def large_volume_threshold(self) -> int:
        return self.parameters["large_volume_threshold"].value

    def risk_label(self, key: str) -> LocalizedText:
        for level in self.levels.risk:
            if level.key == key:
                return LocalizedText(en=level.en, ar=level.ar)
        return LocalizedText(en=key, ar=key)

    def severity_label(self, level: int) -> LocalizedText:
        return _ordinal_label(self.levels.severity, level)

    def likelihood_label(self, level: int) -> LocalizedText:
        return _ordinal_label(self.levels.likelihood, level)

    def mitigation(self, rule_id: str) -> MitigationRule | None:
        return next((m for m in self.mitigations if m.id == rule_id), None)

    def required_fact(self, path: str) -> RequiredFact | None:
        return next((f for f in self.required_facts if f.path == path), None)

    def matrix_level(self, severity: int, likelihood: int) -> RiskLevelKey:
        return self.matrix.rows[str(severity)][str(likelihood)]

    def likelihood_level(self, points: int) -> int:
        level = 1
        for step in sorted(self.likelihood.scale, key=lambda s: s.min_points):
            if points >= step.min_points:
                level = step.level
        return level

    def iter_conditions(self) -> Iterator[tuple[str, Any, bool]]:
        """(rule id, condition, may use `computed.*`) for every condition in the file."""
        for trigger in self.dpia_triggers:
            yield trigger.id, trigger.condition, trigger.phase == "after_inherent"
        for floor in self.severity.floors:
            yield floor.id, floor.condition, False
        for aggravating in self.severity.aggravating:
            yield aggravating.id, aggravating.condition, False
        for factor in self.likelihood.factors:
            yield factor.id, factor.condition, False
        for mitigation in self.mitigations:
            yield mitigation.id, mitigation.applies_if, True


def _ordinal_label(levels: list[OrdinalLevel], level: int) -> LocalizedText:
    for item in levels:
        if item.level == level:
            return LocalizedText(en=item.en, ar=item.ar)
    return LocalizedText(en=str(level), ar=str(level))


# ---------------------------------------------------------------------- facts schema
@dataclass(frozen=True)
class FactsSchema:
    """Field paths a rule condition may reference (top-level facts, `derived.*`, `computed.*`)."""

    properties: frozenset[str]
    derived: frozenset[str]
    computed: frozenset[str]
    raw: dict[str, Any]

    def allows(self, path: str, *, computed_allowed: bool) -> bool:
        head, _, tail = path.partition(".")
        if head == "derived":
            return tail in self.derived
        if head == "computed":
            return computed_allowed and tail in self.computed
        return not tail and path in self.properties


def load_facts_schema(path: Path = FACTS_SCHEMA_PATH) -> FactsSchema:
    raw = json.loads(path.read_text(encoding="utf-8"))
    props: dict[str, Any] = raw["properties"]
    return FactsSchema(
        properties=frozenset(k for k in props if k not in ("derived", "computed")),
        derived=frozenset(props["derived"]["properties"]),
        computed=frozenset(props["computed"]["properties"]),
        raw=raw,
    )


# ---------------------------------------------------------------------- validation
def _unique_ids(rules: RiskRules) -> list[str]:
    seen: set[str] = set()
    problems: list[str] = []
    groups: list[list[str]] = [
        [p.id for p in rules.principles],
        [t.id for t in rules.dpia_triggers],
        [f.id for f in rules.severity.floors],
        [a.id for a in rules.severity.aggravating],
        [f.id for f in rules.likelihood.factors],
        [m.id for m in rules.mitigations],
        [r.id for r in rules.reassessment_triggers],
    ]
    for ids in groups:
        for rule_id in ids:
            if rule_id in seen:
                problems.append(f"duplicate rule id {rule_id}")
            seen.add(rule_id)
    return problems


def _condition_problems(rules: RiskRules, schema: FactsSchema) -> list[str]:
    problems: list[str] = []
    for rule_id, condition, computed_allowed in rules.iter_conditions():
        problems += [f"{rule_id}: {p}" for p in jsonlogic.validate(condition)]
        for path in sorted(jsonlogic.var_paths(condition)):
            if not schema.allows(path, computed_allowed=computed_allowed):
                problems.append(f"{rule_id}: unknown or disallowed field {path!r}")
    return problems


def _scoring_problems(rules: RiskRules) -> list[str]:
    problems: list[str] = []
    severities = {lvl.level for lvl in rules.levels.severity}
    likelihoods = {lvl.level for lvl in rules.levels.likelihood}
    risk_keys = {lvl.key for lvl in rules.levels.risk}
    if severities != {1, 2, 3, 4} or likelihoods != {1, 2, 3, 4}:
        problems.append("levels: severity and likelihood must define levels 1-4")
    if risk_keys != set(LEVEL_ORDER):
        problems.append(f"levels.risk must be exactly {list(LEVEL_ORDER)}")
    for severity in sorted(severities):
        row = rules.matrix.rows.get(str(severity))
        if row is None or set(row) != {str(lik) for lik in likelihoods}:
            problems.append(f"matrix: row {severity} must have one cell per likelihood level")
    steps = sorted(rules.likelihood.scale, key=lambda s: s.min_points)
    if not steps or steps[0].min_points != 0:
        problems.append("likelihood.scale must start at min_points 0")
    if [s.level for s in steps] != sorted(s.level for s in steps):
        problems.append("likelihood.scale levels must not decrease as points increase")
    if set(rules.review_priority.levels) != set(LEVEL_ORDER):
        problems.append("review_priority.levels must cover every risk level")
    limits = rules.severity_mitigation_limits
    if limits.floor_otherwise > limits.floor_if_sensitive:
        problems.append("severity_mitigation_limits: floor_otherwise exceeds floor_if_sensitive")
    if "large_volume_threshold" not in rules.parameters:
        problems.append("parameters.large_volume_threshold is required")
    return problems


def validate_rules(rules: RiskRules, schema: FactsSchema) -> list[str]:
    """Semantic problems (empty when the rules are usable)."""
    problems = _unique_ids(rules) + _condition_problems(rules, schema) + _scoring_problems(rules)
    for fact in rules.required_facts:
        if fact.path not in schema.properties:
            problems.append(f"required_facts: unknown fact {fact.path!r}")
    return problems


def parse_rules(document: Any, schema: FactsSchema) -> RiskRules:
    """Validate a parsed YAML document; raises RulesError listing every problem."""
    if not isinstance(document, dict):
        raise RulesError(["rules file must be a mapping"])
    try:
        rules = RiskRules.model_validate(document)
    except ValidationError as exc:
        raise RulesError(
            [f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()]
        ) from exc
    problems = validate_rules(rules, schema)
    if problems:
        raise RulesError(problems)
    return rules


def load_rules(path: Path = RULES_PATH, schema_path: Path = FACTS_SCHEMA_PATH) -> RiskRules:
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise RulesError([f"cannot read {path.name}: {type(exc).__name__}"]) from exc
    return parse_rules(document, load_facts_schema(schema_path))


@cache
def active_rules() -> RiskRules:
    """The packaged rules, loaded and validated once per process (raises RulesError)."""
    return load_rules()


@cache
def facts_schema() -> FactsSchema:
    return load_facts_schema()
