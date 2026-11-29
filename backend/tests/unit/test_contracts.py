"""Shared DTOs between modules (app.core.contracts)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.contracts import AssessmentRef


def _ref(**levels: str | None) -> AssessmentRef:
    return AssessmentRef(id="a1", title="Payroll", status="approved", dpia_required=False, **levels)


def test_risk_levels_use_the_rules_keys() -> None:
    ref = _ref(inherent_level="very_high", residual_level="low")
    assert (ref.inherent_level, ref.residual_level) == ("very_high", "low")


def test_legacy_critical_level_is_read_as_very_high() -> None:
    ref = _ref(inherent_level="critical", residual_level="critical")
    assert (ref.inherent_level, ref.residual_level) == ("very_high", "very_high")


def test_unknown_risk_level_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _ref(inherent_level="extreme")
