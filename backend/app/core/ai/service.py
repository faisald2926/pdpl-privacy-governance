"""Runs registered AI tasks with the platform's active provider and per-task model choice."""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.core.ai.providers import AiInvalidOutputError, LLMProvider, build_provider
from app.core.ai.tasks import AiTask
from app.core.config import Settings
from app.core.settings_store import load_platform_settings


class AiService:
    def __init__(
        self, provider: LLMProvider, *, models: Mapping[str, str], timeout_s: float
    ) -> None:
        self.provider = provider
        self._models = dict(models)
        self._timeout = timeout_s

    def model_for(self, task: AiTask[BaseModel]) -> str:
        """The model an admin selected for this task, else the task's default."""
        return self._models.get(task.key, task.default_model)

    def run[T: BaseModel](self, task: AiTask[T], prompt: str, *, system: str | None = None) -> T:
        """Call the model and validate its answer against the task's output model.

        Raises AiUnavailableError (no answer) or AiInvalidOutputError (bad answer); callers
        turn either into the referee's safe default via `invalid_ai_signal` or rules-only.
        """
        model = self.model_for(task)
        raw = self.provider.generate_json(
            task.key, prompt, task.json_schema, model, self._timeout, system=system
        )
        try:
            return task.output.model_validate(raw)
        except ValidationError as exc:
            raise AiInvalidOutputError("ai_invalid_output") from exc


def ai_service(session: Session, settings: Settings) -> AiService:
    """An AiService configured from the current platform settings."""
    ai = load_platform_settings(session, settings).ai
    return AiService(
        build_provider(ai.provider, ai.base_url), models=ai.models, timeout_s=ai.timeout_s
    )
