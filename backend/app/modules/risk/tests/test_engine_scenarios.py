"""All 30 scenarios in data/scenarios/risk run against the module's own engine (no DB).

Each scenario was written from the cited rules and checked against the reference engine
`data/legal/tools/risk_engine.py`; the module port must reproduce every expectation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.modules.risk.engine import (
    MitigationInput,
    assess,
    bump_priority,
    compare_levels,
    max_priority,
)
from app.modules.risk.rules import LEVEL_ORDER, active_rules
from app.modules.risk.taxonomy import taxonomy
from app.modules.risk.tests.conftest import load_scenario, scenario_files

FILES = scenario_files()


def _mitigations(items: list[dict[str, Any]]) -> list[MitigationInput]:
    return [MitigationInput(id=m["id"], evidenced=bool(m["evidenced"])) for m in items]


def _run(facts: dict[str, Any], mitigations: list[dict[str, Any]]) -> Any:
    return assess(facts, _mitigations(mitigations), active_rules(), taxonomy())


def test_all_thirty_scenarios_are_present() -> None:
    assert len(FILES) == 30


@pytest.mark.parametrize("path", FILES, ids=[p.stem[:6] for p in FILES])
def test_scenario(path: Path) -> None:
    sc = load_scenario(path.name[:6])
    out = _run(sc["facts"], sc["mitigations"])
    assert out.status == sc["expected_status"]
    assert sorted(out.missing_fields) == sorted(sc["expected_missing_fields"])
    assert out.dpia_required == sc["expected_dpia_required"]
    assert out.dpia_triggers == sc["expected_dpia_triggers"]
    assert out.inherent_level == sc["expected_inherent_level"]
    assert out.residual_level == sc["expected_residual_level"]
    if "expected_severity" in sc:
        assert out.severity == sc["expected_severity"]
    if "expected_likelihood" in sc:
        assert out.likelihood == sc["expected_likelihood"]
    if "expected_applied_mitigations" in sc:
        assert out.applied_mitigations == sc["expected_applied_mitigations"]
    if "expected_priority" in sc:
        assert out.priority == sc["expected_priority"]
    if "previous_facts" in sc or "previous_mitigations" in sc:
        prev = _run(
            sc.get("previous_facts", sc["facts"]),
            sc.get("previous_mitigations", sc["mitigations"]),
        )
        if "expected_previous_inherent_level" in sc:
            assert prev.inherent_level == sc["expected_previous_inherent_level"]
        if "expected_previous_residual_level" in sc:
            assert prev.residual_level == sc["expected_previous_residual_level"]
        if "expected_previous_priority" in sc:
            assert prev.priority == sc["expected_previous_priority"]
        if "expected_change" in sc:
            assert compare_levels(prev.residual_level, out.residual_level) == sc["expected_change"]


def test_missing_information_never_lowers_risk() -> None:
    """Removing any required fact never lowers the inherent level, and blocks the final result."""
    rules = active_rules()
    for path in FILES:
        sc = load_scenario(path.name[:6])
        full = _run(sc["facts"], [])
        for item in rules.required_facts:
            facts = {k: v for k, v in sc["facts"].items() if k != item.path}
            partial = _run(facts, [])
            assert LEVEL_ORDER.index(partial.inherent_level) >= LEVEL_ORDER.index(
                full.inherent_level
            ), (sc["id"], item.path)
            assert partial.status == "blocked_missing_information"
            assert item.path in partial.missing_fields


def test_unknown_factors_are_listed_as_assumptions() -> None:
    sc = load_scenario("RK-005")
    out = _run(sc["facts"], [])
    assert out.assumptions  # unknown recipients, transfer, retention, volume ...
    assert {"LIK-01", "LIK-02", "LIK-03", "LIK-04", "SEV-A1"} <= set(out.assumptions)


def test_unevidenced_mitigation_changes_nothing() -> None:
    sc = load_scenario("RK-012")
    out = _run(sc["facts"], sc["mitigations"])
    assert out.applied_mitigations == []
    assert out.residual_level == out.inherent_level
    assert all(i.reason == "no_evidence" for i in out.ignored_mitigations)


def test_more_sensitive_data_never_lowers_risk() -> None:
    for path in FILES:
        sc = load_scenario(path.name[:6])
        if not sc["facts"].get("data_categories"):
            continue
        before = _run(sc["facts"], [])
        facts = dict(sc["facts"])
        facts["data_categories"] = [
            *sc["facts"]["data_categories"],
            {"type": "health_condition", "pdpl_category": "sensitive", "flags": ["health"]},
        ]
        after = _run(facts, [])
        assert LEVEL_ORDER.index(after.inherent_level) >= LEVEL_ORDER.index(before.inherent_level)
        assert "DPIA-T01" in after.dpia_triggers


def test_declared_category_is_raised_to_taxonomy_default() -> None:
    """A sensitive type declared as merely personal still counts as sensitive (highest wins)."""
    facts = load_scenario("RK-001")["facts"]
    facts = {
        **facts,
        "data_categories": [{"type": "biometric", "pdpl_category": "personal", "flags": []}],
    }
    out = _run(facts, [])
    assert out.derived["sensitive_data"] is True
    assert out.severity == 4


def test_priority_helpers() -> None:
    assert bump_priority("P4") == "P3"
    assert bump_priority("P1") == "P1"
    assert max_priority("P4", "P2", "P3") == "P2"
