"""Discovery's local-AI layer (Phase 4).

- `prompt.py`: the column-classification prompt contract (pure; also used by the evaluation
  harness and the fine-tuning dataset builder).
- `tasks.py`: the registered AI tasks `discovery.classify_column` and
  `discovery.describe_domain` (the active model per task is a platform setting).
- `producer.py`: the LLM producer (one never-hard AI evidence per answered column).
- `hybrid.py`: the AI pass after the rules (selective invocation, batching, raise-only).
- `labeler.py`: the provider-backed labeler; `runtime.py`: platform wiring for scans.
- `calibration.py` + `calibrators/`: per-model certainty maps fitted on train/dev only.
- `domains.py`: AI-drafted, editable domain descriptions.
"""

from app.modules.discovery.ai.producer import LlmColumnProducer
from app.modules.discovery.ai.tasks import (
    CLASSIFY_COLUMN,
    CLASSIFY_DEFAULT_MODEL,
    DEFAULT_MODEL,
    DESCRIBE_DEFAULT_MODEL,
    DESCRIBE_DOMAIN,
    ColumnBatchClassification,
    ColumnClassification,
    DomainDescriptionDraft,
)

__all__ = [
    "CLASSIFY_COLUMN",
    "CLASSIFY_DEFAULT_MODEL",
    "DEFAULT_MODEL",
    "DESCRIBE_DEFAULT_MODEL",
    "DESCRIBE_DOMAIN",
    "ColumnBatchClassification",
    "ColumnClassification",
    "DomainDescriptionDraft",
    "LlmColumnProducer",
]
