"""The referee: a pure, deterministic arbiter that turns signals into a safe-side decision.

Rules (docs/architecture.md section 8):
1. Hard signals set a floor: nothing goes below the most severe hard label.
2. AI signals may only raise the label above the rules' label, never lower it.
3. Disagreement between strong sources takes the more severe label and needs review.
4. No usable signal, or invalid AI output, gives `safe_default` + needs review.
5. Certainty comes from a calibrator (uncalibrated until fitted, and flagged as such).
6. The `high` band only makes an item eligible for bulk confirmation; a human confirms it.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

from app.core.ai.calibration import AgreementFeatures, Calibrator, DefaultCalibrator
from app.core.ai.types import Band, Basis, Decision, Signal


class Reason:
    """Reason keys attached to decisions (translated by the UI under `referee.*`)."""

    NO_USABLE_SIGNAL = "referee.no_usable_signal"
    INVALID_AI_OUTPUT = "referee.invalid_ai_output"
    INVALID_RULE_SIGNAL = "referee.invalid_rule_signal"
    AI_HARD_IGNORED = "referee.ai_hard_ignored"
    HARD_EVIDENCE = "referee.hard_evidence"
    AI_RAISED = "referee.ai_raised"
    AI_LOWER_IGNORED = "referee.ai_lower_ignored"
    AI_AGREES = "referee.ai_agrees"
    STRONG_DISAGREEMENT = "referee.strong_disagreement"
    LOW_CERTAINTY = "referee.low_certainty"
    UNCALIBRATED = "referee.uncalibrated"
    BULK_CONFIRMATION_ONLY = "referee.bulk_confirmation_only"


@dataclass(frozen=True)
class Thresholds:
    min_strength: float = 0.2  # below this a (non-hard) signal is ignored
    strong: float = 0.7  # at or above this a signal is a "strong source"
    review: float = 0.5  # certainty below this falls back to the safe default
    high: float = 0.9  # certainty at or above this reaches the `high` band

    def __post_init__(self) -> None:
        if not 0.0 <= self.min_strength <= self.strong <= 1.0:
            raise ValueError("need 0 <= min_strength <= strong <= 1")
        if not 0.0 <= self.review <= self.high <= 1.0:
            raise ValueError("need 0 <= review <= high <= 1")


DEFAULT_THRESHOLDS = Thresholds()


def invalid_ai_signal(model: str) -> Signal:
    """Represents a model answer that failed validation (triggers rule 4)."""
    return Signal(source=f"llm:{model}", label="", strength=0.0, evidence=Reason.INVALID_AI_OUTPUT)


class _Ruling:
    """The working state of one decision."""

    def __init__(
        self,
        signals: Sequence[Signal],
        severity_order: Sequence[str],
        safe_default: str,
        thresholds: Thresholds,
        calibrator: Calibrator,
    ) -> None:
        self.rank = {label: index for index, label in enumerate(severity_order)}
        if not self.rank or len(self.rank) != len(severity_order):
            raise ValueError("severity_order must be non-empty and unique")
        if safe_default not in self.rank:
            raise ValueError("safe_default must be in severity_order")
        self.signals = list(signals)
        self.safe_default = safe_default
        self.thresholds = thresholds
        self.calibrator = calibrator
        self.reasons: list[str] = []
        self.usable: list[Signal] = []
        self.invalid_ai = False
        self._screen()

    def note(self, reason: str) -> None:
        if reason not in self.reasons:
            self.reasons.append(reason)

    def most_severe(self, labels: Iterable[str]) -> str:
        return max(labels, key=self.rank.__getitem__)

    def _screen(self) -> None:
        """Drop invalid and too-weak signals; remember whether the AI answered invalidly."""
        for raw in self.signals:
            valid = raw.label in self.rank and math.isfinite(raw.strength)
            if not (valid and 0.0 <= raw.strength <= 1.0):
                if raw.is_ai:
                    self.invalid_ai = True
                else:
                    self.note(Reason.INVALID_RULE_SIGNAL)
                continue
            signal = raw
            if signal.is_ai and signal.hard:
                self.note(Reason.AI_HARD_IGNORED)  # only validated rule evidence can be hard
                signal = replace(signal, hard=False)
            if signal.hard or signal.strength >= self.thresholds.min_strength:
                self.usable.append(signal)
        if any(s.hard for s in self.usable):
            self.note(Reason.HARD_EVIDENCE)

    def _proposed(self) -> tuple[str, Basis]:
        """Rules 1 + 2: the most severe rule label (hence at or above every hard label),
        raised, never lowered, by the most severe AI label."""
        rule_labels = [s.label for s in self.usable if not s.is_ai]
        ai_labels = [s.label for s in self.usable if s.is_ai]
        if not rule_labels:
            return self.most_severe(ai_labels), Basis.AI_SUGGESTED
        rules_label = self.most_severe(rule_labels)
        if not ai_labels:
            return rules_label, Basis.RULE
        ai_label = self.most_severe(ai_labels)
        if self.rank[ai_label] > self.rank[rules_label]:
            self.note(Reason.AI_RAISED)
            return ai_label, Basis.AI_SUGGESTED
        self.note(Reason.AI_LOWER_IGNORED if ai_label != rules_label else Reason.AI_AGREES)
        return rules_label, Basis.RULE

    def _certainty(self, label: str, strong_disagreement: bool) -> float:
        features = AgreementFeatures.from_signals(
            self.usable, label, strong_disagreement=strong_disagreement
        )
        return min(max(self.calibrator.probability(features), 0.0), 1.0)

    def _finish(
        self, label: str, band: Band, basis: Basis, *, strong_disagreement: bool = False
    ) -> Decision:
        if not self.calibrator.calibrated:
            self.note(Reason.UNCALIBRATED)
        return Decision(
            label=label,
            certainty=round(self._certainty(label, strong_disagreement), 4),
            band=band,
            needs_review=band != "high",
            reasons=self.reasons,
            signals=self.signals,
            basis=basis,
            calibrated=self.calibrator.calibrated,
        )

    def decide(self) -> Decision:
        # Rule 4: nothing usable, or an invalid model answer -> safe default, never below
        # what the rules (including hard evidence) already established.
        if self.invalid_ai or not self.usable:
            self.note(Reason.INVALID_AI_OUTPUT if self.invalid_ai else Reason.NO_USABLE_SIGNAL)
            rule_labels = [s.label for s in self.usable if not s.is_ai]
            return self._finish(
                self.most_severe([self.safe_default, *rule_labels]), "safe_default", Basis.RULE
            )
        label, basis = self._proposed()

        # Rule 3: strong sources that disagree -> the more severe label (already chosen, as
        # `label` is the most severe usable label) and a mandatory review.
        strong = {s.label for s in self.usable if s.hard or s.strength >= self.thresholds.strong}
        disagreement = len(strong) > 1
        if disagreement:
            self.note(Reason.STRONG_DISAGREEMENT)

        # Rule 5: calibrated certainty picks the band; low certainty falls to the safe side.
        certainty = self._certainty(label, disagreement)
        if certainty < self.thresholds.review:
            self.note(Reason.LOW_CERTAINTY)
            safe_label = self.most_severe([label, self.safe_default])
            if safe_label != label:
                label, basis = safe_label, Basis.RULE
            return self._finish(label, "safe_default", basis, strong_disagreement=disagreement)
        if disagreement or certainty < self.thresholds.high:
            return self._finish(label, "review", basis, strong_disagreement=disagreement)
        # Rule 6: `high` only makes the item eligible for bulk confirmation by a human.
        self.note(Reason.BULK_CONFIRMATION_ONLY)
        return self._finish(label, "high", basis)


class Referee:
    """Pure and deterministic: the same signals always give the same decision."""

    def decide(
        self,
        signals: Sequence[Signal],
        *,
        severity_order: Sequence[str],
        safe_default: str,
        thresholds: Thresholds = DEFAULT_THRESHOLDS,
        calibrator: Calibrator | None = None,
    ) -> Decision:
        """Decide one item. `severity_order` lists labels from least to most severe."""
        return _Ruling(
            signals, severity_order, safe_default, thresholds, calibrator or DefaultCalibrator()
        ).decide()
