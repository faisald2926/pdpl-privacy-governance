"""`risk.query`: read access to privacy risk assessments (provided by Risk)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.i18n import LocalizedText

RISK_QUERY = "risk.query"

# draft: being prepared; incomplete: required facts missing (final assessment blocked);
# in_review: submitted to the privacy officer; approved: approved and its inputs unchanged;
# stale: approved, but an input changed since (needs re-approval).
AssessmentStatus = Literal["draft", "incomplete", "in_review", "approved", "stale"]
# The levels of data/legal/risk-rules.yaml (matrix and residual levels), top level `very_high`.
RiskLevel = Literal["low", "medium", "high", "very_high"]
RISK_LEVELS: tuple[RiskLevel, ...] = ("low", "medium", "high", "very_high")
# Earlier contract name of the top level, still accepted on input and read as `very_high`.
_LEGACY_LEVELS = {"critical": "very_high"}


class AssessmentRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    title: str
    status: AssessmentStatus
    inherent_level: RiskLevel | None = None
    residual_level: RiskLevel | None = None
    dpia_required: bool
    approved_at: datetime | None = None
    # Added by the Risk module (all optional, additive):
    activity_id: str | None = None
    activity_key: str | None = None
    name: LocalizedText | None = None
    version: int | None = None
    workflow_status: str | None = None  # draft | submitted | approved | returned
    stale: bool = False
    needs_re_review: bool = False
    review_priority: str | None = None  # P1 (most urgent) .. P4
    missing_facts: list[str] = Field(default_factory=list)
    dpia_triggers: list[str] = Field(default_factory=list)  # DPIA-T## ids in risk-rules.yaml
    # Same values as inherent_level / residual_level (kept for consumers that read them).
    inherent_level_key: str | None = None
    residual_level_key: str | None = None

    @field_validator("inherent_level", "residual_level", mode="before")
    @classmethod
    def _legacy_level(cls, value: Any) -> Any:
        return _LEGACY_LEVELS.get(value, value) if isinstance(value, str) else value


@runtime_checkable
class RiskQuery(Protocol):
    def assessment(self, assessment_id: str) -> AssessmentRef | None: ...

    def assessments(self, *, status: AssessmentStatus | None = None) -> list[AssessmentRef]: ...


# --- Explore extension (additive). Provided by the same object as `risk.query`; consumers check
# `isinstance(provider, RiskExploreQuery)` and treat a provider without it as degraded.
# `facts` follow data/legal/risk-facts.schema.json; `fact_basis` maps a fact path to its basis
# (declared | ai_suggested | specialist_confirmed | observed).


class ActivityElementRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    label: str
    type_key: str
    pdpl_category: str
    flags: list[str] = Field(default_factory=list)
    basis: str = "declared"
    catalog_element_id: str | None = None  # set when the element comes from the catalog
    system: str | None = None
    table: str | None = None
    column: str | None = None


class ActivityRef(BaseModel):
    """A processing activity (record of processing)."""

    model_config = ConfigDict(frozen=True)

    id: str
    key: str
    name: LocalizedText
    purpose: LocalizedText | None = None
    description: LocalizedText | None = None
    owner: str = ""
    department: str | None = None
    systems: list[str] = Field(default_factory=list)
    internal_recipients: list[str] = Field(default_factory=list)
    security_measures: list[str] = Field(default_factory=list)
    facts: dict[str, Any] = Field(default_factory=dict)
    fact_basis: dict[str, str] = Field(default_factory=dict)
    elements: list[ActivityElementRef] = Field(default_factory=list)
    assessment_id: str | None = None


class MitigationRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    title: LocalizedText
    rule_id: str | None = None
    owner: str = ""
    due_date: date | None = None
    status: str = "planned"  # planned | in_progress | implemented | ... (the module's statuses)
    evidenced: bool = False
    risk_keys: list[str] = Field(default_factory=list)
    # Added in Phase 7 (optional): past its due date and not implemented.
    overdue: bool = False


class RiskItemRef(BaseModel):
    """One named harm of an assessment with its factors and levels."""

    model_config = ConfigDict(frozen=True)

    key: str
    title: LocalizedText
    inherent_level: RiskLevel | None = None
    residual_level: RiskLevel | None = None
    factors: list[LocalizedText] = Field(default_factory=list)
    explanation: LocalizedText | None = None


class ComparisonRef(BaseModel):
    """A stored before/after comparison, written when a safeguard change re-assesses."""

    model_config = ConfigDict(frozen=True)

    created_at: datetime
    trigger: str
    from_version: int
    to_version: int
    change: str  # raised | lowered | unchanged
    before_level: RiskLevel | None = None
    after_level: RiskLevel | None = None
    explanation: LocalizedText


class DpiaTriggerRef(BaseModel):
    """One DPIA screening trigger of an assessment (data/legal/risk-rules.yaml)."""

    model_config = ConfigDict(frozen=True)

    id: str  # DPIA-T##
    present: bool
    assumed: bool = False  # present only because a fact is unknown (unknown counts as present)
    basis: str = "rule"
    citation: str = ""  # e.g. "IR Art. 25(1)"; "platform_proposed" when not a legal article
    explanation: LocalizedText | None = None


class EvidenceRequestRef(BaseModel):
    """A request to the activity owner to answer a missing fact (completeness gate)."""

    model_config = ConfigDict(frozen=True)

    id: str
    fact_path: str
    label: LocalizedText | None = None
    requested_from: str = ""
    status: str = "open"  # open | answered | cancelled (the module's statuses)
    created_at: datetime | None = None
    closed_at: datetime | None = None


class AssessmentStepRef(BaseModel):
    """One step of the before/after walk (Phase 8): inherent, each evidenced safeguard,
    residual, each planned safeguard, projected (the assessment page's "steps" tab)."""

    model_config = ConfigDict(frozen=True)

    kind: str  # inherent | evidenced | residual | planned | projected
    level: RiskLevel
    title: LocalizedText | None = None  # the safeguard, for evidenced and planned steps
    owner: str | None = None
    status: str | None = None
    level_change: str = "unchanged"  # raised | lowered | unchanged, against the previous step
    explanation: LocalizedText | None = None


class AssessmentDetail(AssessmentRef):
    explanation: LocalizedText | None = None
    risks: list[RiskItemRef] = Field(default_factory=list)
    assumptions: list[LocalizedText] = Field(default_factory=list)
    mitigations: list[MitigationRef] = Field(default_factory=list)
    comparisons: list[ComparisonRef] = Field(default_factory=list)  # newest first
    re_review_reasons: list[LocalizedText] = Field(default_factory=list)
    # Added in Phase 7 (optional): the DPIA screening with each trigger's state and citation,
    # the open and closed evidence requests, and the privacy officer's return comment.
    dpia_screening: list[DpiaTriggerRef] = Field(default_factory=list)
    evidence_requests: list[EvidenceRequestRef] = Field(default_factory=list)
    returned_comment: str | None = None
    # Added in Phase 8 (optional): the before/after walk and the residual level projected once
    # every planned safeguard is implemented with evidence (None when nothing is planned).
    steps: list[AssessmentStepRef] = Field(default_factory=list)
    projected_residual_level: RiskLevel | None = None


@runtime_checkable
class RiskExploreQuery(Protocol):
    def activities(self, *, q: str | None = None) -> list[ActivityRef]: ...

    def activity(self, activity_id: str) -> ActivityRef | None: ...

    def assessment_detail(self, assessment_id: str) -> AssessmentDetail | None: ...

    def activities_using(self, catalog_element_ids: list[str]) -> list[ActivityRef]:
        """Activities that use any of these catalog elements (lineage from the catalog)."""
        ...


# --- Action extension (additive, Phase 7). Provided by the same object as `risk.query`;
# consumers check `isinstance(provider, RiskActionQuery)`. The action board as the Risk page
# shows it: every safeguard with its owner, due date and status, and the medium-or-higher risks
# that have no safeguard yet.


class ActionItemRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    activity_id: str
    activity: LocalizedText
    activity_owner: str = ""
    assessment_id: str
    title: LocalizedText
    owner: str = ""
    due_date: date | None = None
    status: str = "planned"  # planned | in_progress | implemented
    evidenced: bool = False
    applied: bool = False  # counted in the residual level
    overdue: bool = False
    due_soon: bool = False
    risk_level: RiskLevel | None = None  # highest residual level among the risks it addresses
    risks: list[LocalizedText] = Field(default_factory=list)  # titles of the risks it addresses

    @field_validator("risk_level", mode="before")
    @classmethod
    def _legacy_level(cls, value: Any) -> Any:
        return _LEGACY_LEVELS.get(value, value) if isinstance(value, str) else value


class UncoveredRiskRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    activity_id: str
    activity: LocalizedText
    activity_owner: str = ""
    assessment_id: str
    risk_key: str
    risk: LocalizedText
    inherent_level: RiskLevel | None = None
    residual_level: RiskLevel | None = None
    suggested: list[LocalizedText] = Field(default_factory=list)  # catalogue safeguards

    @field_validator("inherent_level", "residual_level", mode="before")
    @classmethod
    def _legacy_level(cls, value: Any) -> Any:
        return _LEGACY_LEVELS.get(value, value) if isinstance(value, str) else value


class ActionBoardRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[ActionItemRef] = Field(default_factory=list)  # overdue first, then by due date
    uncovered: list[UncoveredRiskRef] = Field(default_factory=list)  # highest residual first
    counts: dict[str, int] = Field(default_factory=dict)  # by status, overdue, unevidenced...
    as_of: date | None = None  # the day "overdue" was computed for


@runtime_checkable
class RiskActionQuery(Protocol):
    def action_board(self) -> ActionBoardRef: ...
