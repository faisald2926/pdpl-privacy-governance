"""Facts of one processing activity (`risk-facts.schema.json`) as typed API models.

`FactsIn` holds the facts a person answers on the activity form. `name`, `purpose` and
`data_categories` are not here: they come from the activity record and its data elements.
A test keeps these models aligned with the schema's properties and enums.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

PurposeCategory = Literal[
    "service_delivery",
    "account_management",
    "marketing",
    "advertising_awareness",
    "analytics",
    "profiling_personalisation",
    "research_statistics",
    "security_fraud_prevention",
    "legal_compliance",
    "employment_hr",
    "health_care",
    "other",
]
LegalBasis = Literal[
    "consent",
    "previous_agreement",
    "another_law",
    "actual_interest",
    "vital_interest",
    "public_entity_security_judicial",
    "public_interest",
    "legitimate_interest",
    "undetermined",
]
ControllerType = Literal["private_entity", "public_entity", "natural_person"]
SubjectCategory = Literal[
    "customers",
    "employees",
    "job_applicants",
    "patients",
    "students",
    "minors",
    "website_visitors",
    "business_contacts",
    "public",
    "other",
]
CollectionSource = Literal[
    "data_subject", "legal_guardian", "third_party", "publicly_available", "other_internal_system"
]
RecipientRole = Literal[
    "processor", "sub_processor", "independent_controller", "public_entity", "other"
]
AutomatedDecisions = Literal["none", "assistive", "solely_automated"]
AccessScope = Literal["need_to_know", "team", "organisation_wide"]
PdplCategory = Literal["non_personal", "personal", "sensitive"]
SpecialFlag = Literal[
    "health",
    "genetic",
    "biometric",
    "credit",
    "criminal",
    "belief",
    "ethnic",
    "parent_unknown",
    "children",
    "location",
    "financial",
    "official_id",
]

RETENTION_PATTERN = re.compile(
    r"^(P(?=\d)(\d+Y)?(\d+M)?(\d+W)?(\d+D)?|indefinite|until_purpose_ends)$"
)
COUNTRY_PATTERN = r"^[A-Z]{2}$"

# Facts answered on the form (in schema order). Values: None = not answered = unknown.
FORM_FACTS: tuple[str, ...] = (
    "purpose_category",
    "legal_basis",
    "controller_type",
    "data_subject_categories",
    "data_subjects_count",
    "large_scale",
    "collection_sources",
    "recipients",
    "transfers_outside_ksa",
    "transfer_countries",
    "retention_period",
    "automated_decisions",
    "profiling",
    "continuous_monitoring",
    "new_technology",
    "links_datasets_from_different_sources",
    "access_scope",
    "serious_harm_likely",
)
# Facts that live on the activity record or are computed from its data elements.
RECORD_FACTS: tuple[str, ...] = ("activity_id", "activity_name", "purpose", "data_categories")


class Recipient(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    role: RecipientRole
    country: str | None = Field(default=None, pattern=COUNTRY_PATTERN)


class FactsIn(BaseModel):
    """Answers on the activity form; an omitted key leaves the answer as it is (PATCH)."""

    model_config = ConfigDict(extra="forbid")

    purpose_category: PurposeCategory | None = None
    legal_basis: LegalBasis | None = None
    controller_type: ControllerType | None = None
    data_subject_categories: list[SubjectCategory] | None = None
    data_subjects_count: int | None = Field(default=None, ge=0)
    large_scale: bool | None = None
    collection_sources: list[CollectionSource] | None = None
    recipients: list[Recipient] | None = None
    transfers_outside_ksa: bool | None = None
    transfer_countries: list[str] | None = None
    retention_period: str | None = None
    automated_decisions: AutomatedDecisions | None = None
    profiling: bool | None = None
    continuous_monitoring: bool | None = None
    new_technology: bool | None = None
    links_datasets_from_different_sources: bool | None = None
    access_scope: AccessScope | None = None
    serious_harm_likely: bool | None = None

    @field_validator("retention_period")
    @classmethod
    def _retention(cls, value: str | None) -> str | None:
        if value is not None and not RETENTION_PATTERN.match(value):
            raise ValueError(
                "retention_period must be an ISO-8601 duration, indefinite or until_purpose_ends"
            )
        return value

    @field_validator("transfer_countries")
    @classmethod
    def _countries(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if any(not re.match(COUNTRY_PATTERN, c) for c in value):
            raise ValueError("countries are ISO 3166-1 alpha-2 codes")
        return sorted(set(value))

    @field_validator("data_subject_categories", "collection_sources")
    @classmethod
    def _unique(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else list(dict.fromkeys(value))


class DataCategoryIn(BaseModel):
    """A data category declared by hand (degraded mode or no catalog match)."""

    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1, max_length=64)
    pdpl_category: PdplCategory | None = None
    flags: list[SpecialFlag] = Field(default_factory=list)
