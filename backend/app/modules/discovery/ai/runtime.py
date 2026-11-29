"""Wires the AI pass to the platform: provider and per-task model from the platform settings
(core), invocation mode from Discovery's own setting, and the calibrator of the active model.

AI connected (provider `ollama`, reachable, model installed) means rules + AI; anything else
means rules-only, as before Phase 4, with the reason recorded on the scan.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.core.ai.providers import AiUnavailableError, LLMProvider, build_provider
from app.core.ai.service import AiService
from app.core.config import Settings
from app.core.settings_store import get_value, load_platform_settings, set_value
from app.modules.discovery.ai.calibration import (
    agreement_band_for,
    calibrated_for,
    calibrator_for,
    lowering_for,
    policy_for,
    strength_for,
)
from app.modules.discovery.ai.hybrid import AiPlan, is_given_name
from app.modules.discovery.ai.labeler import ProviderLabeler
from app.modules.discovery.ai.prompt import DEFAULT_BATCH, MAX_BATCH
from app.modules.discovery.ai.tasks import CLASSIFY_COLUMN, DESCRIBE_DOMAIN, FALLBACK_MODELS

SETTINGS_KEY = "discovery.ai"


class DiscoveryAiSettings(BaseModel):
    """Discovery's AI options (stored in `core_settings` under `discovery.ai`)."""

    invocation: Literal["selective", "all"] = "selective"
    batch_size: int = Field(default=DEFAULT_BATCH, ge=1, le=MAX_BATCH)
    describe_domains: bool = True


def load_ai_settings(session: Session) -> DiscoveryAiSettings:
    stored = get_value(session, SETTINGS_KEY) or {}
    try:
        return DiscoveryAiSettings.model_validate(stored)
    except ValidationError:
        return DiscoveryAiSettings()


def save_ai_settings(
    session: Session, value: DiscoveryAiSettings, *, updated_by: uuid.UUID | None
) -> None:
    set_value(session, SETTINGS_KEY, value.model_dump(mode="json"), updated_by=updated_by)


def _installed(model: str, names: set[str]) -> bool:
    return model in names or f"{model}:latest" in names


def _with_fallback(model: str, names: set[str], explicit: bool) -> str | None:
    """The model to use, or None when it is missing. Only the built-in default falls back,
    to the first installed model of its fallback list (fine-tuned classifiers are built
    locally, not pulled); a model an admin chose explicitly is never swapped for another."""
    if _installed(model, names):
        return model
    if explicit:
        return None
    return next((m for m in FALLBACK_MODELS.get(model, ()) if _installed(m, names)), None)


@dataclass(frozen=True)
class AiRuntime:
    provider_name: str
    provider: LLMProvider
    model: str  # active model of discovery.classify_column
    describe_model: str  # active model of discovery.describe_domain
    timeout_s: float
    connected: bool
    reason: str | None
    settings: DiscoveryAiSettings
    plan: AiPlan

    @property
    def calibrated_for(self) -> str | None:
        return calibrated_for(self.model if self.connected else None)

    def describe_available(self) -> bool:
        return self.connected and self.settings.describe_domains


def build_runtime(session: Session, settings: Settings, *, probe: bool = True) -> AiRuntime:
    """The AI runtime for a scan. `probe` asks the provider which models are installed."""
    platform = load_platform_settings(session, settings).ai
    options = load_ai_settings(session)
    provider = build_provider(platform.provider, platform.base_url)
    service = AiService(provider, models=platform.models, timeout_s=platform.timeout_s)
    model = service.model_for(CLASSIFY_COLUMN)
    describe_model = service.model_for(DESCRIBE_DOMAIN)
    reason: str | None = None
    names: set[str] | None = None
    if platform.provider == "none":
        reason = "ai_disabled"
    elif probe:
        try:
            names = {m.name for m in provider.list_models()}
        except AiUnavailableError as exc:
            reason = exc.code
        else:
            chosen = _with_fallback(model, names, CLASSIFY_COLUMN.key in platform.models)
            if chosen is None:
                reason = "ai_model_not_found"
            else:
                model = chosen
    connected = reason is None
    if connected:
        # Phase 8: the dev-chosen safe-lowering rule needs its second model installed;
        # without it the pass stays raise-only (never lowers on a single opinion).
        lowering = lowering_for(model)
        second = None
        second_model = lowering.second_model if lowering is not None else None
        if second_model is not None:
            if names is not None and not _installed(second_model, names):
                lowering = None
            else:
                second = ProviderLabeler(
                    provider, second_model, timeout_s=platform.timeout_s, is_name=is_given_name
                )
        plan = AiPlan(
            labeler=ProviderLabeler(
                provider, model, timeout_s=platform.timeout_s, is_name=is_given_name
            ),
            mode=options.invocation,
            batch_size=options.batch_size,
            strength=strength_for(model),
            calibrator=calibrator_for(model),
            policy=policy_for(model),
            agreement_band=agreement_band_for(model),
            lowering=lowering,
            second_labeler=second,
        )
    else:
        plan = AiPlan(mode=options.invocation, off_reason=reason)
    return AiRuntime(
        provider_name=platform.provider,
        provider=provider,
        model=model,
        describe_model=describe_model,
        timeout_s=platform.timeout_s,
        connected=connected,
        reason=reason,
        settings=options,
        plan=plan,
    )
