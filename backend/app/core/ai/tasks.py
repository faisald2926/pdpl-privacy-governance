"""AI task registry: each module registers the model-backed tasks it runs.

A task fixes its output contract (a Pydantic model, whose JSON schema constrains the model's
output) and a default model; the active model per task is a platform setting.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from app.core.i18n import LocalizedText

TASK_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_.]*$")


@dataclass(frozen=True)
class AiTask[T: BaseModel]:
    key: str  # "<module>.<task>", e.g. "discovery.classify_column"
    module: str
    name: LocalizedText
    default_model: str
    output: type[T]
    # A task of a core service (e.g. "notes.draft"): listed whatever modules are enabled.
    core: bool = False

    def __post_init__(self) -> None:
        if not TASK_KEY_PATTERN.match(self.key) or not self.key.startswith(f"{self.module}."):
            raise ValueError(f"task key {self.key!r} must look like '{self.module}.<name>'")

    @property
    def json_schema(self) -> dict[str, Any]:
        return self.output.model_json_schema()


class AiTaskRegistry:
    def __init__(self) -> None:
        self._tasks: dict[str, AiTask[Any]] = {}

    def register[T: BaseModel](self, task: AiTask[T]) -> AiTask[T]:
        """Register a task (idempotent for an identical definition)."""
        existing = self._tasks.get(task.key)
        if existing is not None and existing != task:
            raise ValueError(f"AI task {task.key!r} is already registered differently")
        self._tasks[task.key] = task
        return task

    def get(self, key: str) -> AiTask[Any] | None:
        return self._tasks.get(key)

    def all(self) -> list[AiTask[Any]]:
        return sorted(self._tasks.values(), key=lambda t: t.key)


# Process-wide registry; modules call `ai_tasks.register(...)` in their package.
ai_tasks = AiTaskRegistry()
