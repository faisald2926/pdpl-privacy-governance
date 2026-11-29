"""A column labeler backed by a core `LLMProvider` (Ollama in production, fakes in tests).

It builds the prompt from the contract (`prompt.py`), fixes the answer's JSON schema to the
batch (column names, count, taxonomy keys) and validates the answer. Only the masked prompt
leaves the process; providers log task, model and timing, never prompts or outputs.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from app.core.ai.providers import AiInvalidOutputError, LLMProvider
from app.modules.discovery.ai.prompt import (
    ColumnAiLabel,
    ColumnInput,
    NameDetector,
    TableContext,
    build_messages,
    parse_response,
    response_schema,
)
from app.modules.discovery.ai.tasks import CLASSIFY_COLUMN


class ProviderLabeler:
    def __init__(
        self,
        provider: LLMProvider,
        model: str,
        *,
        timeout_s: float,
        is_name: NameDetector | None = None,
    ) -> None:
        self.provider = provider
        self._model = model
        self.timeout_s = timeout_s
        self.is_name = is_name

    @property
    def model(self) -> str:
        return self._model

    def label(self, table: TableContext, columns: Sequence[ColumnInput]) -> list[ColumnAiLabel]:
        system, user = build_messages(table, columns, is_name=self.is_name)
        raw = self.provider.generate_json(
            CLASSIFY_COLUMN.key,
            user["content"],
            response_schema(columns),
            self._model,
            self.timeout_s,
            system=system["content"],
        )
        labels = parse_response(json.dumps(raw, ensure_ascii=False), columns)
        if not labels:
            raise AiInvalidOutputError("ai_invalid_output")
        return labels
