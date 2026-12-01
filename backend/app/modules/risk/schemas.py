"""Request and response models of the Risk API (`/api/m/risk`)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.ai.types import Basis
from app.core.contracts.risk import AssessmentStatus
from app.core.i18n import LocalizedText
from app.modules.risk.explain import AssumptionView, FactorView, LevelSnapshot, RiskView
from app.modules.risk.facts import DataCategoryIn, FactsIn
from app.modules.risk.rules import Citation, CitationRef

WorkflowState = Literal["draft", "submitted", "approved", "returned"]
MitigationState = Literal["planned", "in_progress", "implemented"]
InputBasis = Literal["declared", "ai_suggested"]


class TextIn(BaseModel):
    """Bilingual text from a form: at least one language; the other defaults to it."""

    model_config = ConfigDict(extra="forbid")

    en: str = Field(default="", max_length=2000)
    ar: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _one_language(self) -> TextIn:
        if not self.en.strip() and not self.ar.strip():
            raise ValueError("text is required in at least one language")
        return self

    def to_l10n(self) -> LocalizedText:
        en, ar = self.en.strip(), self.ar.strip()
        return LocalizedText(en=en or ar, ar=ar or en)


class ManualElementIn(DataCategoryIn):
    label: str = Field(default="", max_length=300)
    basis: InputBasis = "declared"


class ActivityCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{2,64}$")
    name: TextIn
    purpose: TextIn | None = None
    description: TextIn | None = None
    owner: str = Field(min_length=1, max_length=120)
    department: str | None = Field(default=None, max_length=120)
    systems: list[str] = Field(default_factory=list, max_length=50)
    internal_recipients: list[str] = Field(default_factory=list, max_length=50)
    security_measures: list[str] = Field(default_factory=list, max_length=50)
    facts: FactsIn = Field(default_factory=FactsIn)
    fact_sources: dict[str, InputBasis] = Field(default_factory=dict)
    ai_model: str | None = Field(
        default=None, max_length=100, description="Model that suggested the ai_suggested answers"
    )
    catalog_element_ids: list[str] = Field(default_factory=list, max_length=500)
    data_categories: list[ManualElementIn] = Field(default_factory=list, max_length=200)


class ActivityUpdate(BaseModel):
    """PATCH: only the keys sent are changed; a fact sent as null becomes unanswered."""

    model_config = ConfigDict(extra="forbid")

    name: TextIn | None = None
    purpose: TextIn | None = None
    description: TextIn | None = None
    owner: str | None = Field(default=None, min_length=1, max_length=120)
    department: str | None = Field(default=None, max_length=120)
    systems: list[str] | None = Field(default=None, max_length=50)
    internal_recipients: list[str] | None = Field(default=None, max_length=50)
    security_measures: list[str] | None = Field(default=None, max_length=50)
    facts: FactsIn | None = None
    fact_sources: dict[str, InputBasis] = Field(default_factory=dict)
    ai_model: str | None = Field(
        default=None, max_length=100, description="Model that suggested the ai_suggested answers"
    )


class ElementsAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    catalog_element_ids: list[str] = Field(default_factory=list, max_length=500)
    manual: list[ManualElementIn] = Field(default_factory=list, max_length=200)


class ConfirmFactsIn(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=50)


class EvidenceRequestIn(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=30)
    message: str | None = Field(default=None, max_length=2000)


class EvidenceRequestUpdate(BaseModel):
    status: Literal["open", "answered", "cancelled"]


class MitigationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str | None = Field(default=None, max_length=48)
    title: TextIn | None = None
    owner: str = Field(min_length=1, max_length=120)
    due_date: date | None = None
    status: MitigationState = "planned"
    evidence_ref: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=4000)
    risk_keys: list[str] | None = None


class MitigationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: TextIn | None = None
    owner: str | None = Field(default=None, min_length=1, max_length=120)
    due_date: date | None = None
    status: MitigationState | None = None
    evidence_ref: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=4000)
    risk_keys: list[str] | None = None


class SubmitIn(BaseModel):
    comment: str | None = Field(default=None, max_length=2000)


class ApproveIn(BaseModel):
    version: int = Field(ge=1)
    comment: str | None = Field(default=None, max_length=2000)


class ReturnIn(BaseModel):
    comment: str = Field(min_length=3, max_length=2000)


class ExtractIn(BaseModel):
    text: str = Field(min_length=3, max_length=5000)


# ---------------------------------------------------------------------- responses
class AssessmentSummary(BaseModel):
    id: uuid.UUID
    status: WorkflowState
    contract_status: AssessmentStatus
    version: int
    stale: bool
    needs_re_review: bool
    review_priority: str | None
    priority: str | None
    priority_raised: bool
    inherent_level: str | None
    residual_level: str | None
    severity: int | None
    likelihood: int | None
    severity_after: int | None
    likelihood_after: int | None
    dpia_required: bool
    missing_count: int
    review_due_at: datetime | None
    approved_at: datetime | None
    submitted_at: datetime | None
    updated_at: datetime


class ActivityRow(BaseModel):
    id: uuid.UUID
    key: str
    name: LocalizedText
    owner: str
    department: str | None
    purpose_category: str | None
    elements: int
    updated_at: datetime
    assessment: AssessmentSummary


class FactView(BaseModel):
    path: str
    label: LocalizedText
    value: Any
    answered: bool
    required: bool
    missing: bool
    basis: Basis | None
    by: str | None = None
    at: str | None = None
    model: str | None = None  # the AI model behind a suggested (or confirmed suggested) answer
    citation: Citation | None = None
    assumed_factors: list[str] = Field(default_factory=list)


class ElementOut(BaseModel):
    id: uuid.UUID
    catalog_element_id: str | None
    system: str | None
    table: str | None
    column: str | None
    label: str
    type_key: str
    type_label: LocalizedText | None
    pdpl_category: str
    flags: list[str]
    ndmo_level: str | None
    basis: Basis
    catalog_basis: str | None
    catalog_confirmed: bool | None
    synced_at: datetime | None


class EvidenceRequestOut(BaseModel):
    id: uuid.UUID
    fact_path: str
    label: LocalizedText
    requested_from: str
    message: str | None
    status: str
    created_at: datetime
    created_by: str | None
    closed_at: datetime | None


class ActivityDetail(ActivityRow):
    purpose: LocalizedText | None
    description: LocalizedText | None
    systems: list[str]
    internal_recipients: list[str]
    security_measures: list[str]
    facts: list[FactView]
    answers: dict[str, Any]
    element_list: list[ElementOut]
    evidence_requests: list[EvidenceRequestOut]
    catalog_available: bool
    created_at: datetime
    created_by: str | None
    updated_by: str | None


class CompletenessItem(BaseModel):
    path: str
    label: LocalizedText
    citation: Citation
    state: Literal["answered", "missing", "unconfirmed"]
    basis: Basis | None
    open_request_id: uuid.UUID | None = None


class Completeness(BaseModel):
    complete: bool
    can_finalise: bool
    missing_count: int
    unconfirmed_count: int
    items: list[CompletenessItem]
    blocked_explanation: LocalizedText | None


class ScreeningTrigger(BaseModel):
    id: str
    present: bool
    assumed: bool
    basis: Basis
    citation: Citation
    explanation: LocalizedText
    phase: str | None


class Screening(BaseModel):
    required: bool
    triggers: list[ScreeningTrigger]
    requirement_citation: str  # the article as written in the rules, e.g. "IR Art. 25(1)"
    requirement_ref: CitationRef  # the same citation with its label in each language and its link


class MitigationOut(BaseModel):
    id: uuid.UUID
    rule_id: str | None
    title: LocalizedText
    citation: Citation | None
    reduces: str | None
    amount: int | None
    owner: str
    due_date: date | None
    status: MitigationState
    evidence_ref: str | None
    notes: str | None
    risk_keys: list[str]
    evidenced: bool
    applied: bool
    ignored_reason: str | None
    overdue: bool
    created_at: datetime
    updated_at: datetime


class CatalogueMitigation(BaseModel):
    id: str
    title: LocalizedText
    citation: Citation
    reduces: str
    amount: int
    explanation: LocalizedText
    relevant: bool
    risk_keys: list[str]


class ComparisonOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    actor: str | None
    trigger: str
    from_version: int
    to_version: int
    mitigation_title: LocalizedText | None
    before: LevelSnapshot
    after: LevelSnapshot
    change: str
    explanation: LocalizedText
    details: list[LocalizedText]


class VersionOut(BaseModel):
    version: int
    created_at: datetime
    actor: str | None
    trigger: str
    trigger_params: dict[str, Any]
    input_hash: str
    rules_version: str
    inherent_level: str
    residual_level: str
    priority: str


class WorkflowEventOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    action: str
    version: int
    actor: str | None
    comment: str | None
    input_hash: str | None
    params: dict[str, Any]


class ReReviewReason(BaseModel):
    key: str
    params: dict[str, Any]
    at: str
    priority: str | None = None
    from_priority: str | None = None
    text: LocalizedText | None = None  # why, in both languages (built from key + params)


class ResultOut(BaseModel):
    status: str
    severity: int
    likelihood: int
    likelihood_points: int
    inherent_level: str
    severity_after: int
    likelihood_after: int
    likelihood_points_after: int
    residual_level: str
    dpia_required: bool
    priority: str
    projected_residual_level: str | None
    projected_severity_after: int | None
    projected_likelihood_after: int | None
    inherent_explanation: LocalizedText
    residual_explanation: LocalizedText


class Permissions(BaseModel):
    can_edit: bool
    can_submit: bool
    can_approve: bool
    can_return: bool
    can_confirm: bool


class ActivityRef(BaseModel):
    id: uuid.UUID
    key: str
    name: LocalizedText
    owner: str
    department: str | None
    purpose: LocalizedText | None


class AssessmentDetail(BaseModel):
    summary: AssessmentSummary
    activity: ActivityRef
    rules_version: str
    rules_approval: str
    input_hash: str | None
    approved_input_hash: str | None
    approved_version: int | None
    approved_by: str | None
    submitted_by: str | None
    returned_comment: str | None
    re_review_reasons: list[ReReviewReason]
    result: ResultOut
    completeness: Completeness
    screening: Screening
    factors: list[FactorView]
    risks: list[RiskView]
    assumptions: list[AssumptionView]
    confirmed_facts: list[FactView]
    mitigations: list[MitigationOut]
    mitigation_catalogue: list[CatalogueMitigation]
    comparisons: list[ComparisonOut]
    versions: list[VersionOut]
    history: list[WorkflowEventOut]
    permissions: Permissions


class HeatCell(BaseModel):
    severity: int
    likelihood: int
    level: str
    count: int
    activities: list[dict[str, Any]]


class QueueItem(BaseModel):
    assessment_id: uuid.UUID
    activity_id: uuid.UUID
    name: LocalizedText
    owner: str
    status: WorkflowState
    contract_status: AssessmentStatus
    stale: bool
    review_priority: str | None
    priority: str | None
    priority_raised: bool
    residual_level: str | None
    reasons: list[ReReviewReason]
    review_due_at: datetime | None
    missing_count: int


class OverviewKpis(BaseModel):
    activities: int
    high_residual: int
    dpia_required: int
    pending_approval: int
    stale: int
    needs_re_review: int
    blocked: int
    approved: int


class Overview(BaseModel):
    kpis: OverviewKpis
    heatmap_inherent: list[HeatCell]
    heatmap_residual: list[HeatCell]
    re_review_queue: list[QueueItem]
    pending_approval: list[QueueItem]
    blocked: list[QueueItem]
    catalog_available: bool
    rules_version: str
    rules_approval: str
    rules_last_verified: str


class CatalogElementsOut(BaseModel):
    available: bool
    items: list[dict[str, Any]]


class MetaOut(BaseModel):
    rules_version: str
    rules_last_verified: str
    rules_approval: str
    catalog_available: bool
    fact_labels: dict[str, LocalizedText]
    required_facts: list[dict[str, Any]]
    mitigations: list[dict[str, Any]]
    data_types: list[dict[str, Any]]
    flags: dict[str, LocalizedText]
    domains: dict[str, LocalizedText]
    risk_levels: list[dict[str, Any]]
    severity_levels: list[dict[str, Any]]
    likelihood_levels: list[dict[str, Any]]
    principles: list[dict[str, Any]]
    priorities: dict[str, dict[str, Any]]
    large_volume_threshold: int


class ExtractOut(BaseModel):
    engine: str
    facts: list[dict[str, Any]]
    data_types: list[dict[str, Any]]
    missing: list[str]
    basis: Literal["ai_suggested"] = "ai_suggested"
    model: str | None = None
    dropped: list[dict[str, Any]] = Field(default_factory=list)
    fallback_reason: str | None = None
