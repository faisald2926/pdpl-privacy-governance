"""API contracts of the Risk module's AI tasks (what the endpoints return).

The model-facing JSON contracts (what Ollama's `format` enforces) live in `prompts/`.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.i18n import LocalizedText

Engine = Literal["heuristic", "model"]
DropReason = Literal["invalid", "unknown_type", "ungrounded", "ungrounded_lowering", "empty"]


class SuggestedFact(BaseModel):
    path: str = Field(description="Fact path in risk-facts.schema.json")
    value: Any = Field(description="Suggested value, in the schema's type")
    confidence: float = Field(ge=0, le=1)
    evidence: str = Field(default="", description="Words in the description that support it")


class SuggestedDataType(BaseModel):
    type: str = Field(description="Type key from the classification taxonomy")
    confidence: float = Field(ge=0, le=1)
    evidence: str = ""


class DroppedSuggestion(BaseModel):
    """A model answer that was not passed on, and why (shown to the user, never applied)."""

    path: str
    reason: DropReason


class ExtractFactsOutput(BaseModel):
    facts: list[SuggestedFact] = Field(default_factory=list)
    data_types: list[SuggestedDataType] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list, description="Required facts not found")
    engine: Engine = "heuristic"
    model: str | None = Field(default=None, description="The model that made the suggestion")
    dropped: list[DroppedSuggestion] = Field(default_factory=list)
    fallback_reason: str | None = Field(
        default=None, description="Why the heuristic answered although AI is configured"
    )


class ExplainOutput(BaseModel):
    summary: LocalizedText
    points: list[LocalizedText] = Field(default_factory=list)
    engine: Engine = "heuristic"
    model: str | None = None
    cited: list[str] = Field(
        default_factory=list, description="Rule ids the explanation refers to (all in the result)"
    )
    dropped: int = Field(default=0, description="Model points dropped as not grounded")
    fallback_reason: str | None = None
