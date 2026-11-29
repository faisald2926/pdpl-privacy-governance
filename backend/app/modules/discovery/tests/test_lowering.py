"""Phase 8: the safe-lowering rule (`hybrid.LoweringRule`) and its invariants.

A model may move a column below the rules' PDPL category only when it is confident (a
coherent answer), an independent second opinion agrees, no hard or value evidence points to
personal data, no correction applies, a sensitive label goes at most to personal (and only
when allowed), and the result always stays in the review band with the reason `ai_lowered`.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.core.ai.calibration import DefaultCalibrator
from app.core.ai.types import Basis
from app.modules.discovery.ai import calibration as cal
from app.modules.discovery.ai.hybrid import (
    AI_LOWERED,
    AiPlan,
    LoweringRule,
    classify_hybrid,
    lowering_blocked,
)
from app.modules.discovery.ai.labeler import ProviderLabeler
from app.modules.discovery.ai.prompt import PROMPT_VERSION
from app.modules.discovery.classification import ClassificationContext, classify_columns
from app.modules.discovery.tests.test_ai import (
    NIDS,
    FakeProvider,
    by_key,
    col,
    echo_answer,
    is_given_name,
    reason_keys,
)

NON_PERSONAL = ("internal_reference", "non_personal", [])
EMAILS = [f"user{i}@example.com" for i in range(20)]


def lowering_plan(
    primary: FakeProvider,
    second: FakeProvider | None = None,
    rule: LoweringRule | None = None,
    **kw: object,
) -> AiPlan:
    rule = rule or LoweringRule(second_model="second:1b")
    return AiPlan(
        labeler=ProviderLabeler(primary, "fake:1b", timeout_s=5, is_name=is_given_name),
        second_labeler=(
            ProviderLabeler(second, "second:1b", timeout_s=5, is_name=is_given_name)
            if second is not None
            else None
        ),
        calibrator=DefaultCalibrator(),
        lowering=rule,
        **kw,  # type: ignore[arg-type]
    )


def test_a_lowering_rule_needs_a_second_opinion() -> None:
    with pytest.raises(ValueError, match="second opinion"):
        LoweringRule()


def test_without_a_rule_the_ai_still_only_raises() -> None:
    profiles = [col("remarks", [], data_type="text")]
    primary = FakeProvider(echo_answer(default=NON_PERSONAL))
    labeler = ProviderLabeler(primary, "fake:1b", timeout_s=5, is_name=is_given_name)
    decided, report = classify_hybrid(
        profiles, ClassificationContext(), AiPlan(labeler=labeler, calibrator=DefaultCalibrator())
    )
    assert decided[0].pdpl_category == "personal"
    assert report.columns_lowered == 0
    assert AI_LOWERED not in reason_keys(decided[0])


def test_a_confident_model_with_an_agreeing_second_opinion_lowers_for_review() -> None:
    profiles = [col("remarks", [], data_type="text")]
    rules = classify_columns(profiles)[0]
    assert rules.pdpl_category == "personal"
    primary = FakeProvider(echo_answer(default=NON_PERSONAL))
    second = FakeProvider(echo_answer(default=NON_PERSONAL))
    decided, report = classify_hybrid(
        profiles, ClassificationContext(), lowering_plan(primary, second)
    )
    got = decided[0]
    assert got.pdpl_category == "non_personal"
    assert got.type_key == "internal_reference"
    assert got.band == "review"
    assert got.needs_review
    assert got.basis == Basis.AI_SUGGESTED
    assert got.certainty < 0.9
    lowered = next(r for r in got.reasons if r.key == AI_LOWERED)
    assert lowered.params["second"] == "second:1b"
    assert lowered.params["from"] == "personal"
    assert "referee.ai_lower_ignored" not in reason_keys(got)
    assert report.lowering_candidates == 1
    assert report.columns_lowered == 1
    assert len(second.requests) == 1  # the second model is asked about candidates only


def test_a_disagreeing_or_missing_second_opinion_keeps_the_rules() -> None:
    profiles = [col("remarks", [], data_type="text")]
    primary = FakeProvider(echo_answer(default=NON_PERSONAL))
    disagree = FakeProvider(echo_answer(default=("free_text_personal", "personal", [])))
    decided, report = classify_hybrid(
        profiles, ClassificationContext(), lowering_plan(primary, disagree)
    )
    assert decided[0].pdpl_category == "personal"
    assert report.columns_lowered == 0
    decided, _ = classify_hybrid(profiles, ClassificationContext(), lowering_plan(primary, None))
    assert decided[0].pdpl_category == "personal"  # second model not available: no lowering


def test_an_incoherent_answer_is_not_confident() -> None:
    profiles = [col("remarks", [], data_type="text")]
    # The model calls a personal type non-personal: stated category and type disagree.
    incoherent = FakeProvider(echo_answer(default=("full_name", "non_personal", [])))
    second = FakeProvider(echo_answer(default=NON_PERSONAL))
    decided, report = classify_hybrid(
        profiles, ClassificationContext(), lowering_plan(incoherent, second)
    )
    assert decided[0].pdpl_category == "personal"
    assert report.lowering_candidates == 0


def test_hard_and_value_evidence_block_any_lowering() -> None:
    profiles = [
        col("hwyh", NIDS, data_type="varchar(10)"),  # checksum-validated national IDs
        col("contact", EMAILS),  # e-mail addresses seen in the values
    ]
    rules = by_key(classify_columns(profiles))
    assert lowering_blocked(rules["hwyh"]) == "hard"
    assert lowering_blocked(rules["contact"]) == "observed"
    primary = FakeProvider(echo_answer(default=NON_PERSONAL))
    second = FakeProvider(echo_answer(default=NON_PERSONAL))
    decided, report = classify_hybrid(
        profiles, ClassificationContext(), lowering_plan(primary, second, mode="all")
    )
    got = by_key(decided)
    assert got["hwyh"].pdpl_category == "personal"
    assert got["contact"].pdpl_category == "personal"
    assert report.columns_lowered == 0
    assert not second.requests


def test_correction_memory_blocks_a_lowering() -> None:
    rules = classify_columns([col("remarks", [], data_type="text")])[0]
    assert lowering_blocked(rules) is None
    assert lowering_blocked(replace(rules, memory_applied=True)) == "memory"


def test_sensitive_goes_at_most_to_personal_and_only_when_allowed() -> None:
    profiles = [col("diagnosis", [], table="visits")]
    assert classify_columns(profiles)[0].pdpl_category == "sensitive"
    primary = FakeProvider(echo_answer(default=NON_PERSONAL))
    second = FakeProvider(echo_answer(default=NON_PERSONAL))
    kept, _ = classify_hybrid(profiles, ClassificationContext(), lowering_plan(primary, second))
    assert kept[0].pdpl_category == "sensitive"
    allowed = LoweringRule(second_model="second:1b", from_sensitive=True)
    lowered, _ = classify_hybrid(
        profiles, ClassificationContext(), lowering_plan(primary, second, allowed)
    )
    assert lowered[0].pdpl_category == "personal"
    assert lowered[0].band == "review"


def test_strong_rule_evidence_is_not_overruled_below_the_threshold() -> None:
    profiles = [col("remarks", [], data_type="text")]  # name lexicon, strength 0.7
    primary = FakeProvider(echo_answer(default=NON_PERSONAL))
    second = FakeProvider(echo_answer(default=NON_PERSONAL))
    strict = LoweringRule(second_model="second:1b", max_rule_strength=0.7)
    decided, _ = classify_hybrid(
        profiles, ClassificationContext(), lowering_plan(primary, second, strict)
    )
    assert decided[0].pdpl_category == "personal"


def test_self_consistency_needs_a_different_prompt() -> None:
    primary = FakeProvider(echo_answer(default=NON_PERSONAL))
    rule = LoweringRule(self_consistency=True)
    # One column asked alone: asking again is the same prompt, so it proves nothing.
    alone = [col("remarks", [], data_type="text")]
    decided, _ = classify_hybrid(alone, ClassificationContext(), lowering_plan(primary, rule=rule))
    assert decided[0].pdpl_category == "personal"
    # Two candidates: the reversed batch is another prompt, and the model answers the same.
    two = [col("remarks", [], data_type="text"), col("notes", [], data_type="text")]
    decided, report = classify_hybrid(
        two, ClassificationContext(), lowering_plan(primary, rule=rule)
    )
    assert {d.pdpl_category for d in decided} == {"non_personal"}
    assert report.columns_lowered == 2
    assert all(d.band == "review" and d.needs_review for d in decided)


def test_the_lowering_rule_is_read_from_the_model_artifact(tmp_path: Path) -> None:
    artifact = {
        "model": "fake:1b",
        "x": [0.0, 1.0],
        "y": [0.3, 0.9],
        "n_samples": 10,
        "ai_strength": 0.5,
        "prompt_version": PROMPT_VERSION,
        "lowering": {
            "second_model": "second:1b",
            "from_sensitive": False,
            "max_rule_strength": 0.9,
        },
    }
    (tmp_path / "fake_1b.json").write_text(json.dumps(artifact), encoding="utf-8")
    cal.load_artifact.cache_clear()
    rule = cal.lowering_for("fake:1b", tmp_path)
    assert rule == LoweringRule(second_model="second:1b", max_rule_strength=0.9)
    (tmp_path / "fake_1b.json").write_text(
        json.dumps({k: v for k, v in artifact.items() if k != "lowering"}), encoding="utf-8"
    )
    cal.load_artifact.cache_clear()
    assert cal.lowering_for("fake:1b", tmp_path) is None
    cal.load_artifact.cache_clear()
