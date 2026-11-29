"""The two model-backed tasks Discovery registers with the core task registry.

`discovery.classify_column` answers for a batch of columns of one table (the prompt contract
is `prompt.py`); `discovery.describe_domain` drafts a bilingual domain description. The
active model per task is a platform setting (`core.settings_store`, `ai.models`).

The classifier's default is the fine-tuned Qwen3-4B of Phase 5b (docs/finetuning.md: under
the rule fixed before its test run it ties the fine-tuned ALLaM-7B on held-out PDPL accuracy,
loses no sensitive recall on any set, and is about twice as fast). Fine-tuned weights are
built locally, not pulled, so when the default is not installed and no model was chosen
explicitly, a scan tries `FALLBACK_MODELS` in order (`runtime.py`).

Phase 8 kept this default and gave it a dev-chosen safe-lowering rule (in its calibrator
artifact; `hybrid.LoweringRule`) whose second opinion is `ALLAM_FT_MODEL`: where that model
is installed, the default may lower a rules category under the rule; elsewhere it only raises.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.core.ai.tasks import AiTask, ai_tasks
from app.core.i18n import l10n

DEFAULT_MODEL = "iKhalid/ALLaM:7b"  # the classifier's last fallback
# Domain drafts: Qwen3 8B since Phase 7 (docs/evaluation-ai-tasks.md: on the 13 Rawabi domains it
# kept 103 of 104 drafted fields in the right language, ALLaM 7B 78), and it is the model the
# assistant and the notes already keep loaded on an 8 GB GPU. ALLaM stays selectable.
DESCRIBE_DEFAULT_MODEL = "qwen3:8b"
ALLAM_FT_MODEL = "mizan-allam-ft:7b-q4km"  # Phase 5
CLASSIFY_DEFAULT_MODEL = "mizan-qwen3-ft:4b-q4km"  # Phase 5b (docs/finetuning.md)
FALLBACK_MODELS: dict[str, tuple[str, ...]] = {
    CLASSIFY_DEFAULT_MODEL: (ALLAM_FT_MODEL, DEFAULT_MODEL),
}


class ColumnClassification(BaseModel):
    """One column in the answer of `discovery.classify_column` (see `prompt.response_schema`,
    which also fixes the column names and the taxonomy keys per request)."""

    column: str = Field(description="the column name, exactly as given")
    meaning_en: str = Field(max_length=80)
    type: str = Field(description="taxonomy type key, e.g. national_id")
    flags: list[str] = Field(default_factory=list)
    pdpl: Literal["non_personal", "personal", "sensitive"]
    ndmo: Literal["public", "confidential", "secret", "top_secret"]
    meaning_ar: str = Field(max_length=80)
    rationale: str = Field(max_length=200)


class ColumnBatchClassification(BaseModel):
    """Output contract of `discovery.classify_column`: one item per requested column."""

    columns: list[ColumnClassification]


class DomainDescriptionDraft(BaseModel):
    """Output contract of `discovery.describe_domain`."""

    meaning_en: str = Field(max_length=600)
    meaning_ar: str = Field(max_length=600)
    contents_en: str = Field(max_length=800)
    contents_ar: str = Field(max_length=800)
    boundaries_en: str = Field(max_length=600)
    boundaries_ar: str = Field(max_length=600)
    relations_en: str = Field(max_length=600)
    relations_ar: str = Field(max_length=600)


CLASSIFY_COLUMN = ai_tasks.register(
    AiTask(
        key="discovery.classify_column",
        module="discovery",
        name=l10n("Classify a column", "تصنيف عمود"),
        default_model=CLASSIFY_DEFAULT_MODEL,
        output=ColumnBatchClassification,
    )
)
DESCRIBE_DOMAIN = ai_tasks.register(
    AiTask(
        key="discovery.describe_domain",
        module="discovery",
        name=l10n("Describe a data domain", "وصف مجال بيانات"),
        default_model=DESCRIBE_DEFAULT_MODEL,
        output=DomainDescriptionDraft,
    )
)
