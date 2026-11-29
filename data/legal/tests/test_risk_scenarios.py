"""Risk scenarios: risk_engine.py driven by risk-rules.yaml must reproduce the expectations."""

import pytest

import risk_engine
from conftest import load, scenario_files

FILES = scenario_files("risk")


@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_scenario(path, rules):
    sc = load(path)
    out = risk_engine.assess(sc["facts"], sc["mitigations"], rules)
    assert out["status"] == sc["expected_status"]
    assert sorted(out["missing_fields"]) == sorted(sc["expected_missing_fields"])
    assert out["dpia_required"] == sc["expected_dpia_required"]
    assert out["dpia_triggers"] == sc["expected_dpia_triggers"]
    assert out["inherent_level"] == sc["expected_inherent_level"]
    assert out["residual_level"] == sc["expected_residual_level"]
    if "expected_severity" in sc:
        assert out["severity"] == sc["expected_severity"]
    if "expected_likelihood" in sc:
        assert out["likelihood"] == sc["expected_likelihood"]
    if "expected_applied_mitigations" in sc:
        assert out["applied_mitigations"] == sc["expected_applied_mitigations"]
    if "expected_priority" in sc:
        assert out["priority"] == sc["expected_priority"]
    if "previous_facts" in sc or "previous_mitigations" in sc:
        prev = risk_engine.assess(sc.get("previous_facts", sc["facts"]),
                                  sc.get("previous_mitigations", sc["mitigations"]), rules)
        if "expected_previous_inherent_level" in sc:
            assert prev["inherent_level"] == sc["expected_previous_inherent_level"]
        if "expected_previous_residual_level" in sc:
            assert prev["residual_level"] == sc["expected_previous_residual_level"]
        if "expected_previous_priority" in sc:
            assert prev["priority"] == sc["expected_previous_priority"]
        if "expected_change" in sc:
            assert risk_engine.compare_levels(prev["residual_level"], out["residual_level"]) == sc["expected_change"]


def test_missing_information_never_lowers_risk(rules):
    """Removing any single required fact must never lower the inherent level, and blocks the final assessment."""
    order = risk_engine.LEVEL_ORDER
    for path in FILES:
        sc = load(path)
        full = risk_engine.assess(sc["facts"], [], rules)
        for item in rules["required_facts"]:
            facts = {k: v for k, v in sc["facts"].items() if k != item["path"]}
            partial = risk_engine.assess(facts, [], rules)
            assert order.index(partial["inherent_level"]) >= order.index(full["inherent_level"]), (sc["id"], item["path"])
            assert partial["status"] == "blocked_missing_information"


def test_unevidenced_mitigation_changes_nothing(rules):
    sc = load(next(p for p in FILES if p.name.startswith("RK-012")))
    out = risk_engine.assess(sc["facts"], sc["mitigations"], rules)
    assert out["applied_mitigations"] == [] and out["residual_level"] == out["inherent_level"]


def test_more_sensitive_data_never_lowers_risk(rules):
    """Adding a sensitive flag to any activity must not lower its inherent level (scenario R1)."""
    order = risk_engine.LEVEL_ORDER
    for path in FILES:
        sc = load(path)
        if not sc["facts"].get("data_categories"):
            continue
        before = risk_engine.assess(sc["facts"], [], rules)
        facts = dict(sc["facts"])
        facts["data_categories"] = sc["facts"]["data_categories"] + [{"type": "health_condition", "pdpl_category": "sensitive", "flags": ["health"]}]
        after = risk_engine.assess(facts, [], rules)
        assert order.index(after["inherent_level"]) >= order.index(before["inherent_level"]), sc["id"]
        assert "DPIA-T01" in after["dpia_triggers"]
