"""The referee's six rules (docs/architecture.md section 8), one group of tests per rule."""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

from app.core.ai.calibration import AgreementFeatures, DefaultCalibrator, IsotonicCalibrator
from app.core.ai.referee import Reason, Referee, Thresholds, invalid_ai_signal
from app.core.ai.types import Basis, Decision, Signal

ORDER = ["non_personal", "personal", "sensitive"]
SAFE = "personal"


def decide(*signals: Signal, **kwargs: object) -> Decision:
    options: dict[str, object] = {"severity_order": ORDER, "safe_default": SAFE}
    options.update(kwargs)
    return Referee().decide(list(signals), **options)  # type: ignore[arg-type]


def rule(label: str, strength: float = 0.8, *, hard: bool = False, name: str = "lexicon") -> Signal:
    return Signal(source=f"rule:{name}", label=label, strength=strength, hard=hard)


def ai(label: str, strength: float = 0.8, *, hard: bool = False) -> Signal:
    return Signal(source="llm:iKhalid/ALLaM:7b", label=label, strength=strength, hard=hard)


class FixedCalibrator:
    """Returns a fixed probability, marked calibrated (isolates band logic from the table)."""

    name = "fixed"
    calibrated = True

    def __init__(self, probability: float) -> None:
        self.value = probability

    def probability(self, features: AgreementFeatures) -> float:
        return self.value


# ------------------------------------------------------------------ rule 1: hard floor
class TestHardFloor:
    def test_hard_signal_sets_the_label(self) -> None:
        d = decide(rule("sensitive", 1.0, hard=True, name="saudi_nid_checksum"))
        assert d.label == "sensitive"
        assert Reason.HARD_EVIDENCE in d.reasons

    def test_strong_ai_cannot_go_below_hard_label(self) -> None:
        d = decide(rule("sensitive", 1.0, hard=True), ai("non_personal", 1.0))
        assert d.label == "sensitive"
        assert Reason.AI_LOWER_IGNORED in d.reasons

    def test_strong_rule_cannot_go_below_hard_label(self) -> None:
        d = decide(rule("personal", 1.0, hard=True), rule("non_personal", 1.0, name="pattern"))
        assert d.label == "personal"

    def test_weak_hard_signal_still_counts(self) -> None:
        d = decide(rule("sensitive", 0.05, hard=True))
        assert d.label == "sensitive"

    def test_hard_floor_survives_invalid_ai_output(self) -> None:
        d = decide(rule("sensitive", 1.0, hard=True), invalid_ai_signal("m"))
        assert d.label == "sensitive"
        assert d.band == "safe_default"

    def test_hard_floor_survives_low_certainty(self) -> None:
        d = decide(rule("sensitive", 1.0, hard=True), calibrator=FixedCalibrator(0.1))
        assert d.label == "sensitive"
        assert d.band == "safe_default"

    def test_ai_signal_cannot_claim_hard_evidence(self) -> None:
        d = decide(rule("non_personal", 0.9), ai("personal", 0.9, hard=True))
        assert Reason.AI_HARD_IGNORED in d.reasons
        assert Reason.HARD_EVIDENCE not in d.reasons
        assert d.band != "high"  # without real hard evidence the default table stays below high

    @pytest.mark.parametrize(("hard_label", "other"), list(itertools.product(ORDER, ORDER)))
    def test_never_below_hard_label_for_any_combination(self, hard_label: str, other: str) -> None:
        for extra in (rule(other, 1.0, name="x"), ai(other, 1.0), invalid_ai_signal("m")):
            d = decide(rule(hard_label, 1.0, hard=True), extra)
            assert ORDER.index(d.label) >= ORDER.index(hard_label)


# ------------------------------------------------------------------ rule 2: AI only raises
class TestAiOnlyRaises:
    def test_ai_raises_above_rules(self) -> None:
        d = decide(rule("personal", 0.8), ai("sensitive", 0.6))
        assert d.label == "sensitive"
        assert d.basis is Basis.AI_SUGGESTED
        assert Reason.AI_RAISED in d.reasons

    def test_ai_never_lowers_rules(self) -> None:
        d = decide(rule("sensitive", 0.6), ai("non_personal", 0.99))
        assert d.label == "sensitive"
        assert d.basis is Basis.RULE
        assert Reason.AI_LOWER_IGNORED in d.reasons

    def test_ai_agreeing_keeps_rule_basis(self) -> None:
        d = decide(rule("personal", 0.8), ai("personal", 0.8))
        assert d.label == "personal"
        assert d.basis is Basis.RULE
        assert Reason.AI_AGREES in d.reasons

    def test_ai_alone_sets_the_label_as_a_suggestion(self) -> None:
        d = decide(ai("sensitive", 0.8))
        assert d.label == "sensitive"
        assert d.basis is Basis.AI_SUGGESTED

    @pytest.mark.parametrize(("rule_label", "ai_label"), list(itertools.product(ORDER, ORDER)))
    def test_result_is_never_below_rules_label(self, rule_label: str, ai_label: str) -> None:
        d = decide(rule(rule_label, 0.8), ai(ai_label, 0.9))
        assert ORDER.index(d.label) >= ORDER.index(rule_label)
        assert ORDER.index(d.label) == max(ORDER.index(rule_label), ORDER.index(ai_label))


# ------------------------------------------------------------------ rule 3: strong disagreement
class TestStrongDisagreement:
    def test_two_strong_rules_disagree(self) -> None:
        d = decide(rule("non_personal", 0.9, name="a"), rule("sensitive", 0.9, name="b"))
        assert d.label == "sensitive"
        assert d.needs_review
        assert Reason.STRONG_DISAGREEMENT in d.reasons

    def test_strong_rule_and_strong_ai_disagree(self) -> None:
        d = decide(rule("personal", 0.9), ai("non_personal", 0.9))
        assert d.label == "personal"
        assert d.needs_review
        assert Reason.STRONG_DISAGREEMENT in d.reasons

    def test_disagreement_needs_review_even_with_perfect_certainty(self) -> None:
        d = decide(rule("personal", 0.9), ai("sensitive", 0.9), calibrator=FixedCalibrator(1.0))
        assert d.band == "review"
        assert d.needs_review

    def test_weak_disagreement_is_not_strong(self) -> None:
        d = decide(rule("personal", 0.9), rule("sensitive", 0.3, name="b"))
        assert Reason.STRONG_DISAGREEMENT not in d.reasons
        assert d.label == "sensitive"  # still the safe side

    def test_hard_signal_counts_as_strong(self) -> None:
        d = decide(rule("personal", 0.1, hard=True), ai("sensitive", 0.95))
        assert Reason.STRONG_DISAGREEMENT in d.reasons
        assert d.label == "sensitive"


# ------------------------------------------------------------------ rule 4: safe default
class TestSafeDefault:
    def test_no_signals(self) -> None:
        d = decide()
        assert (d.label, d.band, d.needs_review) == (SAFE, "safe_default", True)
        assert Reason.NO_USABLE_SIGNAL in d.reasons
        assert d.basis is Basis.RULE

    def test_only_too_weak_signals(self) -> None:
        d = decide(rule("non_personal", 0.1), ai("non_personal", 0.05))
        assert (d.label, d.band) == (SAFE, "safe_default")
        assert Reason.NO_USABLE_SIGNAL in d.reasons

    @pytest.mark.parametrize(
        "bad",
        [
            invalid_ai_signal("m"),
            ai("not-a-label"),
            ai("personal", 1.5),
            ai("personal", float("nan")),
            ai("personal", -0.1),
        ],
    )
    def test_invalid_ai_output_falls_back(self, bad: Signal) -> None:
        d = decide(rule("non_personal", 0.9), bad)
        assert d.label == SAFE  # never below the safe default
        assert d.band == "safe_default"
        assert d.needs_review
        assert Reason.INVALID_AI_OUTPUT in d.reasons

    def test_invalid_ai_output_keeps_more_severe_rule_label(self) -> None:
        d = decide(rule("sensitive", 0.9), invalid_ai_signal("m"))
        assert d.label == "sensitive"
        assert d.band == "safe_default"

    def test_invalid_ai_wins_over_valid_ai(self) -> None:
        d = decide(ai("non_personal", 0.9), invalid_ai_signal("m"))
        assert d.band == "safe_default"
        assert d.label == SAFE

    def test_invalid_rule_signal_is_ignored_and_reported(self) -> None:
        d = decide(rule("unknown-label", 0.9), rule("personal", 0.9, name="ok"))
        assert d.label == "personal"
        assert Reason.INVALID_RULE_SIGNAL in d.reasons
        assert Reason.INVALID_AI_OUTPUT not in d.reasons

    def test_configuration_errors(self) -> None:
        with pytest.raises(ValueError, match="safe_default"):
            decide(severity_order=ORDER, safe_default="missing")
        with pytest.raises(ValueError, match="unique"):
            decide(severity_order=["a", "a"], safe_default="a")
        with pytest.raises(ValueError, match="unique"):
            decide(severity_order=[], safe_default="a")


# ------------------------------------------------------------------ rule 5: calibration
class TestCalibration:
    def test_default_calibrator_is_flagged_uncalibrated(self) -> None:
        d = decide(rule("personal", 0.9))
        assert not d.calibrated
        assert Reason.UNCALIBRATED in d.reasons

    def test_calibrated_calibrator_is_not_flagged(self) -> None:
        d = decide(rule("personal", 0.9), calibrator=FixedCalibrator(0.7))
        assert d.calibrated
        assert Reason.UNCALIBRATED not in d.reasons
        assert d.certainty == 0.7

    def test_low_certainty_falls_to_safe_side(self) -> None:
        d = decide(rule("non_personal", 0.9), calibrator=FixedCalibrator(0.2))
        assert d.label == SAFE
        assert d.band == "safe_default"
        assert d.basis is Basis.RULE
        assert Reason.LOW_CERTAINTY in d.reasons

    def test_low_certainty_never_lowers_a_severe_label(self) -> None:
        d = decide(ai("sensitive", 0.9), calibrator=FixedCalibrator(0.2))
        assert d.label == "sensitive"
        assert d.basis is Basis.AI_SUGGESTED

    def test_mid_certainty_is_review(self) -> None:
        d = decide(rule("personal", 0.9), calibrator=FixedCalibrator(0.6))
        assert (d.band, d.needs_review) == ("review", True)

    def test_certainty_is_clamped(self) -> None:
        assert decide(rule("personal"), calibrator=FixedCalibrator(7.0)).certainty == 1.0

    def test_custom_thresholds(self) -> None:
        relaxed = Thresholds(min_strength=0.0, strong=0.5, review=0.2, high=0.6)
        d = decide(rule("personal", 0.9), calibrator=FixedCalibrator(0.65), thresholds=relaxed)
        assert d.band == "high"

    def test_invalid_thresholds(self) -> None:
        with pytest.raises(ValueError, match="min_strength"):
            Thresholds(min_strength=0.8, strong=0.5)
        with pytest.raises(ValueError, match="review"):
            Thresholds(review=0.95, high=0.9)

    def test_uncalibrated_default_only_lets_hard_evidence_reach_high(self) -> None:
        assert decide(rule("sensitive", 1.0, hard=True)).band == "high"
        assert decide(rule("personal", 0.95), ai("personal", 0.95)).band == "review"
        assert decide(ai("personal", 0.99)).band == "review"

    def test_isotonic_calibrator_drives_certainty(self, tmp_path: Path) -> None:
        artifact = {
            "model": "iKhalid/ALLaM:7b",
            "task": "discovery.classify_column",
            "x": [0.0, 0.5, 1.0],
            "y": [0.1, 0.5, 0.95],
            "n_samples": 400,
        }
        path = tmp_path / "calibration.json"
        path.write_text(json.dumps(artifact), encoding="utf-8")
        d = decide(rule("personal", 1.0), calibrator=IsotonicCalibrator.from_file(path))
        assert d.calibrated
        assert d.certainty == 0.95
        assert d.band == "high"


# ------------------------------------------------------------------ rule 6: high = bulk only
class TestHighBandIsNotApproval:
    def test_high_band_is_only_bulk_eligible(self) -> None:
        d = decide(rule("sensitive", 1.0, hard=True))
        assert d.band == "high"
        assert d.eligible_for_bulk_confirmation
        assert not d.needs_review
        assert Reason.BULK_CONFIRMATION_ONLY in d.reasons
        assert d.basis is not Basis.SPECIALIST_CONFIRMED

    @pytest.mark.parametrize("certainty", [0.0, 0.3, 0.5, 0.89, 0.9, 1.0])
    @pytest.mark.parametrize(
        "signals",
        [
            [],
            [rule("personal", 0.9)],
            [ai("sensitive", 0.9)],
            [rule("personal", 0.9), ai("sensitive", 0.9)],
            [rule("sensitive", 1.0, hard=True), ai("sensitive", 1.0)],
        ],
    )
    def test_referee_never_confirms(self, signals: list[Signal], certainty: float) -> None:
        d = decide(*signals, calibrator=FixedCalibrator(certainty))
        assert d.basis in (Basis.RULE, Basis.AI_SUGGESTED)
        assert d.eligible_for_bulk_confirmation == (d.band == "high")
        assert d.needs_review == (d.band != "high")


def test_decisions_are_deterministic_and_keep_all_signals() -> None:
    signals = (rule("personal", 0.8), ai("sensitive", 0.7), invalid_ai_signal("m"))
    first, second = decide(*signals), decide(*signals)
    assert first == second
    assert first.signals == list(signals)


def test_default_calibrator_table() -> None:
    calibrator = DefaultCalibrator()
    empty = AgreementFeatures.from_signals([], "personal", strong_disagreement=False)
    assert calibrator.probability(empty) == 0.3
    contested = AgreementFeatures.from_signals(
        [rule("personal", 0.6), rule("sensitive", 0.3, name="b")],
        "personal",
        strong_disagreement=False,
    )
    assert calibrator.probability(contested) == 0.55
    weak = AgreementFeatures.from_signals(
        [rule("personal", 0.3)], "personal", strong_disagreement=False
    )
    assert calibrator.probability(weak) == 0.4
