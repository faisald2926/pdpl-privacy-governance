"""The LLM producer: a model's answer for one column becomes one AI evidence.

The evidence is never `hard`; its strength is a per-model constant (refined on train/dev by
the calibration fit); its signal source is `llm:<model>`, so the core referee treats it as
AI and lets it only *raise* the rules' PDPL category. The model is recorded on the evidence
and shown next to the signal in the column drawer.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Literal

from app.core.ai.types import Basis
from app.modules.discovery.ai.prompt import ColumnAiLabel
from app.modules.discovery.classification.datatypes import (
    ClassificationContext,
    ColumnProfile,
    Phase,
    TableView,
    TypeEvidence,
)
from app.modules.discovery.taxonomy import (
    SAFE_DEFAULT_TYPE,
    SENSITIVE_FLAGS,
    derive_labels,
    max_pdpl,
    taxonomy,
)

AI_SUGGESTED = "ai_suggested"
AI_UNAVAILABLE = "ai_unavailable"
AI_ABSTAINED = "ai_abstained"
AI_LEVELS_KEPT = "ai_rules_levels_kept"


CategoryPolicy = Literal["stated", "type", "max"]
# Chosen on the train/dev sets (docs/evaluation.md): small models often pick a personal-sounding
# type for a column they themselves call non-personal, so the stated category decides between
# personal and non-personal, while a special-category type or flag always means sensitive.
CATEGORY_POLICY: CategoryPolicy = "stated"


def answer_category(label: ColumnAiLabel, policy: CategoryPolicy = CATEGORY_POLICY) -> str:
    """The PDPL category an answer supports."""
    by_type = derive_labels(label.type_key, label.flags)[0]
    if policy == "type":
        return by_type
    if policy == "max" or by_type == "sensitive":
        return max_pdpl(label.pdpl, by_type)
    return label.pdpl


def ai_evidence(
    label: ColumnAiLabel,
    model: str,
    strength: float,
    policy: CategoryPolicy = CATEGORY_POLICY,
) -> TypeEvidence | None:
    """One AI evidence, or None when the model said it cannot tell (`unknown`).

    Only flags that matter for the PDPL category (the Art. 1(11) set) or that belong to the
    suggested type are kept, so a stray flag cannot inflate the NDMO level on its own. When
    the stated category and the type disagree, the evidence supports the category but does
    not vote for the type.
    """
    if label.type_key == SAFE_DEFAULT_TYPE or label.type_key not in taxonomy().types:
        return None
    own = set(taxonomy().type(label.type_key).flags)
    flags = tuple(f for f in label.flags if f in SENSITIVE_FLAGS or f in own)
    clean = replace(label, flags=flags)
    category = answer_category(clean, policy)
    by_type = derive_labels(label.type_key, flags)[0]
    return TypeEvidence(
        producer="llm",
        rule=model,
        type_key=label.type_key,
        strength=round(min(max(strength, 0.0), 0.95), 3),
        basis=Basis.AI_SUGGESTED,
        reason_key=AI_SUGGESTED,
        params={
            "model": model,
            "pdpl": label.pdpl,
            "ndmo": label.ndmo,
            "meaning_en": label.meaning_en,
            "meaning_ar": label.meaning_ar,
            "rationale": label.rationale,
        },
        hard=False,
        flags=flags,
        ai=True,
        category=None if category == by_type else category,
    )


class LlmColumnProducer:
    """Serves answers fetched in batches by the hybrid pass (`hybrid.classify_hybrid`).

    It holds the validated answers per column key, so it fits the producer protocol; with no
    answers (AI off, timeout, invalid output) it produces nothing and the rules decide.
    """

    name = "llm"
    phase: Phase = "column"

    def __init__(
        self,
        answers: Mapping[str, ColumnAiLabel] | None = None,
        *,
        model: str = "",
        strength: float = 0.5,
        policy: CategoryPolicy = CATEGORY_POLICY,
    ) -> None:
        self._answers = dict(answers or {})
        self.model = model
        self.strength = strength
        self.policy = policy

    def produce(
        self, column: ColumnProfile, table: TableView, context: ClassificationContext
    ) -> Sequence[TypeEvidence]:
        label = self._answers.get(column.key)
        if label is None:
            return []
        evidence = ai_evidence(label, self.model, self.strength, self.policy)
        return [evidence] if evidence is not None else []
