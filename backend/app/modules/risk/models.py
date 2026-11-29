"""Risk tables (prefix `risk_`): the processing-activity register and its versioned assessment."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPrimaryKey

WORKFLOW_STATES = ("draft", "submitted", "approved", "returned")
MITIGATION_STATES = ("planned", "in_progress", "implemented")
ELEMENT_BASES = ("observed", "declared", "ai_suggested", "specialist_confirmed")
REQUEST_STATES = ("open", "answered", "cancelled")


def _in(column: str, values: tuple[str, ...]) -> str:
    return "{} IN ({})".format(column, ", ".join(f"'{v}'" for v in values))


class Activity(UUIDPrimaryKey, Timestamps, Base):
    """One processing activity in the record of processing (PDPL Art. 31)."""

    __tablename__ = "risk_activities"

    key: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[dict[str, Any]]  # {"en", "ar"}
    purpose: Mapped[dict[str, Any] | None]  # {"en", "ar"}
    description: Mapped[dict[str, Any] | None]
    owner: Mapped[str] = mapped_column(String(120))
    department: Mapped[str | None] = mapped_column(String(120))
    systems: Mapped[list[str]] = mapped_column(default=list)
    internal_recipients: Mapped[list[str]] = mapped_column(default=list)
    security_measures: Mapped[list[str]] = mapped_column(default=list)
    # Answers to risk-facts.schema.json (FORM_FACTS); a missing key or null = unknown.
    facts: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # path -> {basis, by, at}: where each answer comes from.
    fact_basis: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_by: Mapped[str | None] = mapped_column(String(100))
    updated_by: Mapped[str | None] = mapped_column(String(100))


class ActivityElement(UUIDPrimaryKey, Timestamps, Base):
    """A data element the activity uses: picked from the catalog (observed) or declared by hand."""

    __tablename__ = "risk_activity_elements"
    __table_args__ = (
        CheckConstraint(_in("basis", ELEMENT_BASES), name="basis"),
        UniqueConstraint("activity_id", "catalog_element_id", name="uq_risk_element_catalog"),
    )

    activity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("risk_activities.id", ondelete="CASCADE"), index=True
    )
    catalog_element_id: Mapped[str | None] = mapped_column(String(200), index=True)
    system: Mapped[str | None] = mapped_column(String(200))
    table_name: Mapped[str | None] = mapped_column(String(200))
    column_name: Mapped[str | None] = mapped_column(String(200))
    label: Mapped[str] = mapped_column(String(300))
    type_key: Mapped[str] = mapped_column(String(64))
    pdpl_category: Mapped[str] = mapped_column(String(16))
    flags: Mapped[list[str]] = mapped_column(default=list)
    ndmo_level: Mapped[str | None] = mapped_column(String(16))
    basis: Mapped[str] = mapped_column(String(24))
    catalog_basis: Mapped[str | None] = mapped_column(String(24))
    catalog_confirmed: Mapped[bool | None]
    synced_at: Mapped[datetime | None]


class Assessment(UUIDPrimaryKey, Timestamps, Base):
    """The (single, versioned) risk assessment of one activity and its approval state."""

    __tablename__ = "risk_assessments"
    __table_args__ = (
        CheckConstraint(_in("status", WORKFLOW_STATES), name="status"),
        Index("ix_risk_assessments_queue", "needs_re_review", "review_priority"),
    )

    activity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("risk_activities.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[str] = mapped_column(String(16), default="draft")
    version: Mapped[int] = mapped_column(default=0)
    input_hash: Mapped[str | None] = mapped_column(String(64))
    rules_version: Mapped[str | None] = mapped_column(String(32))
    result: Mapped[dict[str, Any]] = mapped_column(default=dict)  # EngineResult (+ projected)
    # Denormalised for lists, the heat map and the queue.
    inherent_level: Mapped[str | None] = mapped_column(String(16))
    residual_level: Mapped[str | None] = mapped_column(String(16))
    severity: Mapped[int | None]
    likelihood: Mapped[int | None]
    severity_after: Mapped[int | None]
    likelihood_after: Mapped[int | None]
    dpia_required: Mapped[bool] = mapped_column(default=False)
    missing_count: Mapped[int] = mapped_column(default=0)
    priority: Mapped[str | None] = mapped_column(String(4))  # from the rules
    review_priority: Mapped[str | None] = mapped_column(String(4))  # queue priority (may be raised)
    review_due_at: Mapped[datetime | None]
    needs_re_review: Mapped[bool] = mapped_column(default=False)
    re_review_reasons: Mapped[list[Any]] = mapped_column(
        JSONB, default=list
    )  # [{key, params, at, ...}]
    stale: Mapped[bool] = mapped_column(default=False)
    submitted_at: Mapped[datetime | None]
    submitted_by: Mapped[str | None] = mapped_column(String(100))
    approved_at: Mapped[datetime | None]
    approved_by: Mapped[str | None] = mapped_column(String(100))
    approved_by_id: Mapped[uuid.UUID | None]
    approved_version: Mapped[int | None]
    approved_input_hash: Mapped[str | None] = mapped_column(String(64))
    returned_comment: Mapped[str | None] = mapped_column(Text)


class AssessmentVersion(UUIDPrimaryKey, Base):
    """A snapshot of the inputs and the result each time the assessment is re-run."""

    __tablename__ = "risk_assessment_versions"
    __table_args__ = (UniqueConstraint("assessment_id", "version", name="uq_risk_version"),)

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("risk_assessments.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int]
    created_at: Mapped[datetime]
    actor: Mapped[str | None] = mapped_column(String(100))
    trigger: Mapped[str] = mapped_column(String(48))
    trigger_params: Mapped[dict[str, Any]] = mapped_column(default=dict)
    input_hash: Mapped[str] = mapped_column(String(64))
    rules_version: Mapped[str] = mapped_column(String(32))
    inputs: Mapped[dict[str, Any]]
    result: Mapped[dict[str, Any]]
    inherent_level: Mapped[str] = mapped_column(String(16))
    residual_level: Mapped[str] = mapped_column(String(16))
    priority: Mapped[str] = mapped_column(String(4))


class Mitigation(UUIDPrimaryKey, Timestamps, Base):
    """A safeguard with an owner, a due date and a status; it lowers risk only when evidenced."""

    __tablename__ = "risk_mitigations"
    __table_args__ = (CheckConstraint(_in("status", MITIGATION_STATES), name="status"),)

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("risk_assessments.id", ondelete="CASCADE"), index=True
    )
    rule_id: Mapped[str | None] = mapped_column(String(48))  # MIT-... in risk-rules.yaml
    title: Mapped[dict[str, Any]]  # {"en", "ar"}
    owner: Mapped[str] = mapped_column(String(120))
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="planned")
    evidence_ref: Mapped[str | None] = mapped_column(String(300))
    notes: Mapped[str | None] = mapped_column(Text)
    risk_keys: Mapped[list[str]] = mapped_column(default=list)
    created_by: Mapped[str | None] = mapped_column(String(100))

    @property
    def evidenced(self) -> bool:
        """RISK-P-003: implemented and its evidence is attached."""
        return self.status == "implemented" and bool((self.evidence_ref or "").strip())


class Comparison(UUIDPrimaryKey, Base):
    """A stored before/after of a re-assessment, with its explanation (scenario R3)."""

    __tablename__ = "risk_comparisons"

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("risk_assessments.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime]
    actor: Mapped[str | None] = mapped_column(String(100))
    trigger: Mapped[str] = mapped_column(String(48))
    from_version: Mapped[int]
    to_version: Mapped[int]
    mitigation_id: Mapped[uuid.UUID | None]
    mitigation_title: Mapped[dict[str, Any] | None]
    before: Mapped[dict[str, Any]]
    after: Mapped[dict[str, Any]]
    change: Mapped[str] = mapped_column(String(16))  # residual: raised | lowered | unchanged
    explanation: Mapped[dict[str, Any]]  # {"en", "ar"}
    details: Mapped[list[Any]] = mapped_column(JSONB, default=list)  # [{"en", "ar"}]


class WorkflowEvent(UUIDPrimaryKey, Base):
    """Approval trail: created, submitted, approved, returned, marked stale, flagged ..."""

    __tablename__ = "risk_workflow_events"

    assessment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("risk_assessments.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime]
    action: Mapped[str] = mapped_column(String(32))
    version: Mapped[int]
    actor: Mapped[str | None] = mapped_column(String(100))
    actor_id: Mapped[uuid.UUID | None]
    comment: Mapped[str | None] = mapped_column(Text)
    input_hash: Mapped[str | None] = mapped_column(String(64))
    params: Mapped[dict[str, Any]] = mapped_column(default=dict)


class EvidenceRequest(UUIDPrimaryKey, Base):
    """A request to the activity owner to answer a missing fact or provide evidence."""

    __tablename__ = "risk_evidence_requests"
    __table_args__ = (CheckConstraint(_in("status", REQUEST_STATES), name="status"),)

    activity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("risk_activities.id", ondelete="CASCADE"), index=True
    )
    fact_path: Mapped[str] = mapped_column(String(64))
    requested_from: Mapped[str] = mapped_column(String(120))
    message: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="open")
    created_at: Mapped[datetime]
    created_by: Mapped[str | None] = mapped_column(String(100))
    closed_at: Mapped[datetime | None]
