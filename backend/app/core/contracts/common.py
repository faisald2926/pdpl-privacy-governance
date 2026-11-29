"""DTOs every module shares with the platform: module status and dashboard KPIs."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.i18n import LocalizedText, MessageParams, ParamValue

ModuleState = Literal["ready", "needs_setup", "degraded", "disabled"]
KpiTone = Literal["neutral", "good", "warning", "danger"]


class ModuleStatus(BaseModel):
    """What a module reports about itself; drives the greyed-out cards in the UI."""

    model_config = ConfigDict(frozen=True)

    state: ModuleState
    reason_key: str | None = None
    reason_params: MessageParams = Field(default_factory=dict)
    setup_route: str | None = None

    @classmethod
    def ready(cls) -> ModuleStatus:
        return cls(state="ready")

    @classmethod
    def needs_setup(
        cls, reason_key: str, *, setup_route: str | None = None, **params: ParamValue
    ) -> ModuleStatus:
        return cls(
            state="needs_setup",
            reason_key=reason_key,
            reason_params=params,
            setup_route=setup_route,
        )

    @classmethod
    def degraded(cls, reason_key: str, **params: ParamValue) -> ModuleStatus:
        return cls(state="degraded", reason_key=reason_key, reason_params=params)

    @classmethod
    def disabled(cls, reason_key: str) -> ModuleStatus:
        return cls(state="disabled", reason_key=reason_key)


class Kpi(BaseModel):
    key: str
    label: LocalizedText
    value: int | float | str
    unit: str | None = None
    tone: KpiTone | None = None


class DashboardSummary(BaseModel):
    """A module's contribution to the home page."""

    kpis: list[Kpi] = Field(default_factory=list)
    pending_reviews: int = 0
