"""Certainty calibration: agreement features -> probability that the label is right.

`DefaultCalibrator` is a conservative table used until a model has been calibrated on
held-out data; it reports `calibrated = False` and the UI labels its numbers "uncalibrated".
`IsotonicCalibrator` loads a fitted, per-model JSON artifact.
"""

from __future__ import annotations

import json
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, Field, model_validator

from app.core.ai.types import Signal


@dataclass(frozen=True)
class AgreementFeatures:
    """How the usable signals relate to the chosen label."""

    n_signals: int
    support: float  # total strength of signals for the chosen label
    opposition: float  # total strength of signals for other labels
    max_support: float  # strongest single signal for the chosen label
    hard_support: bool  # a checksum-validated signal backs the label
    rules_agree: bool  # some rule signal backs the label
    ai_agrees: bool  # some AI signal backs the label
    strong_disagreement: bool

    @property
    def agreement(self) -> float:
        total = self.support + self.opposition
        return self.support / total if total else 0.0

    @property
    def score(self) -> float:
        """Scalar summary in [0, 1] that the isotonic calibrator maps to a probability."""
        return 0.5 * self.agreement + 0.5 * self.max_support

    @classmethod
    def from_signals(
        cls, signals: Sequence[Signal], label: str, *, strong_disagreement: bool
    ) -> AgreementFeatures:
        backing = [s for s in signals if s.label == label]
        return cls(
            n_signals=len(signals),
            support=sum(s.strength for s in backing),
            opposition=sum(s.strength for s in signals if s.label != label),
            max_support=max((s.strength for s in backing), default=0.0),
            hard_support=any(s.hard for s in backing),
            rules_agree=any(not s.is_ai for s in backing),
            ai_agrees=any(s.is_ai for s in backing),
            strong_disagreement=strong_disagreement,
        )


class Calibrator(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def calibrated(self) -> bool: ...

    def probability(self, features: AgreementFeatures) -> float: ...


class DefaultCalibrator:
    """Conservative table: only checksum-validated evidence reaches the `high` band (0.9)."""

    name = "default"
    calibrated = False

    def probability(self, features: AgreementFeatures) -> float:
        if features.n_signals == 0 or features.support == 0:
            return 0.3
        if features.strong_disagreement:
            return 0.35
        if features.hard_support:
            base = 0.9
        elif features.rules_agree and features.ai_agrees and features.max_support >= 0.7:
            base = 0.85
        elif features.max_support >= 0.7:
            base = 0.7
        elif features.max_support >= 0.4:
            base = 0.55
        else:
            base = 0.4
        return min(base, 0.6) if features.opposition > 0 else base


class IsotonicArtifact(BaseModel):
    """JSON produced by the evaluation harness for one model and task."""

    kind: Literal["isotonic"] = "isotonic"
    model: str
    task: str
    x: list[float] = Field(min_length=2)  # score thresholds, non-decreasing
    y: list[float] = Field(min_length=2)  # probabilities, non-decreasing, in [0, 1]
    n_samples: int = Field(ge=1)

    @model_validator(mode="after")
    def _monotone(self) -> IsotonicArtifact:
        if len(self.x) != len(self.y):
            raise ValueError("x and y must have the same length")
        if any(b < a for a, b in zip(self.x, self.x[1:], strict=False)):
            raise ValueError("x must be non-decreasing")
        if any(b < a for a, b in zip(self.y, self.y[1:], strict=False)):
            raise ValueError("y must be non-decreasing")
        if any(not 0.0 <= p <= 1.0 for p in self.y):
            raise ValueError("y must be probabilities")
        return self


class IsotonicCalibrator:
    """Piecewise-linear interpolation of a fitted isotonic regression (score -> probability)."""

    calibrated = True

    def __init__(self, artifact: IsotonicArtifact) -> None:
        self._artifact = artifact

    @classmethod
    def from_file(cls, path: Path) -> IsotonicCalibrator:
        return cls(IsotonicArtifact.model_validate(json.loads(path.read_text(encoding="utf-8"))))

    @property
    def name(self) -> str:
        return f"isotonic:{self._artifact.model}:{self._artifact.task}"

    def probability(self, features: AgreementFeatures) -> float:
        xs, ys = self._artifact.x, self._artifact.y
        score = features.score
        if score <= xs[0]:
            return ys[0]
        if score >= xs[-1]:
            return ys[-1]
        upper = bisect_right(xs, score)  # xs[upper - 1] <= score < xs[upper]
        x0, x1, y0, y1 = xs[upper - 1], xs[upper], ys[upper - 1], ys[upper]
        return y0 + (y1 - y0) * (score - x0) / (x1 - x0)
