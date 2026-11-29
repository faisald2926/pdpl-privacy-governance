"""Value types of the hybrid engine: evidence basis, signals and referee decisions."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

Band = Literal["high", "review", "safe_default"]

# A signal whose source starts with one of these prefixes comes from a model, not a rule.
AI_SOURCE_PREFIXES = ("llm:", "ai:")


class Basis(StrEnum):
    """Where a claim comes from. Shown next to every label in the UI."""

    OBSERVED = "observed"
    DECLARED = "declared"
    RULE = "rule"
    AI_SUGGESTED = "ai_suggested"
    SPECIALIST_CONFIRMED = "specialist_confirmed"


@dataclass(frozen=True)
class Signal:
    """One opinion about one item."""

    source: str  # "rule:saudi_nid_checksum", "lexicon:name", "llm:iKhalid/ALLaM:7b"
    label: str  # a value in the task's label space
    strength: float  # 0..1: how strongly this source supports the label
    hard: bool = False  # checksum-validated evidence: can never be overruled downward
    evidence: str = ""  # masked, human-readable reason (i18n key or short text)

    @property
    def is_ai(self) -> bool:
        return self.source.startswith(AI_SOURCE_PREFIXES)


@dataclass(frozen=True)
class Decision:
    """The referee's verdict. A human still confirms it, whatever the band."""

    label: str
    certainty: float
    band: Band
    needs_review: bool
    reasons: list[str]
    signals: list[Signal]
    basis: Basis
    calibrated: bool = field(default=False)

    @property
    def eligible_for_bulk_confirmation(self) -> bool:
        """`high` only lets a reviewer confirm the item in bulk; it never auto-approves."""
        return self.band == "high"
