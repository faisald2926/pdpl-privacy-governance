"""Three-valued logic, explanations, risk grouping and the AI seam (no DB, no model calls)."""

from __future__ import annotations

from typing import Any

import pytest

from app.core.ai.tasks import ai_tasks
from app.core.ai.types import Basis
from app.modules.risk import jsonlogic
from app.modules.risk.ai import (
    EXPLAIN,
    EXTRACT_FACTS,
    ExtractFactsOutput,
    HeuristicFactExtractor,
    TemplateExplainer,
)
from app.modules.risk.engine import MitigationInput, assess
from app.modules.risk.explain import (
    RISK_THEMES,
    ElementView,
    build_assumptions,
    build_factor_views,
    build_risks,
    describe_difference,
)
from app.modules.risk.rules import active_rules
from app.modules.risk.service import fact_labels
from app.modules.risk.taxonomy import taxonomy
from app.modules.risk.tests.conftest import load_scenario


@pytest.mark.parametrize(
    ("logic", "data", "expected"),
    [
        ({"var": "a"}, {}, None),
        ({"and": [{"var": "a"}, False]}, {}, False),
        ({"and": [{"var": "a"}, True]}, {}, None),
        ({"or": [{"var": "a"}, True]}, {}, True),
        ({"or": [{"var": "a"}, False]}, {}, None),
        ({"!": {"var": "a"}}, {}, None),
        ({"==": [{"var": "a"}, 1]}, {"a": 1}, True),
        ({"==": [{"var": "a"}, "1"]}, {"a": 1}, False),
        ({"in": ["x", {"var": "l"}]}, {"l": ["x", "y"]}, True),
        ({"in": ["x", {"var": "l"}]}, {}, None),
        ({"var": "d.e"}, {"d": {"e": 5}}, 5),
    ],
)
def test_three_valued_logic(logic: Any, data: Any, expected: Any) -> None:
    assert jsonlogic.evaluate(logic, data) == expected


def test_disallowed_operator_raises() -> None:
    with pytest.raises(jsonlogic.JsonLogicError):
        jsonlogic.evaluate({"+": [1, 2]}, {})


def test_every_likelihood_factor_and_mitigation_belongs_to_a_risk() -> None:
    rules = active_rules()
    grouped = [f for theme in RISK_THEMES for f in theme.likelihood_factors]
    assert sorted(grouped) == sorted(f.id for f in rules.likelihood.factors)
    referenced = {m for theme in RISK_THEMES for m in theme.mitigations}
    assert referenced == {m.id for m in rules.mitigations}


def _views(facts: dict[str, Any], mitigations: list[MitigationInput]) -> Any:
    rules = active_rules()
    result = assess(facts, mitigations, rules, taxonomy())
    elements = [
        ElementView(id=f"e{i}", label=c["type"], category=c, basis=Basis.OBSERVED)
        for i, c in enumerate(facts.get("data_categories") or [])
    ]
    factors = build_factor_views(
        result,
        rules=rules,
        taxonomy=taxonomy(),
        facts=facts,
        fact_basis={"data_subjects_count": Basis.DECLARED},
        fact_labels={},
        elements=elements,
    )
    return result, factors


def test_factor_basis_and_citation() -> None:
    sc = load_scenario("RK-006")
    result, factors = _views(sc["facts"], [])
    by_id = {f.id: f for f in factors}
    # Location comes from a catalogued element: observed via the catalog.
    assert by_id["SEV-09"].present
    assert by_id["SEV-09"].basis == Basis.OBSERVED
    assert [s.ref for s in by_id["SEV-09"].sources] == ["e2"]
    # Large volume rests on a declared count.
    assert by_id["SEV-A1"].basis == Basis.DECLARED
    assert all(f.citation for f in factors)
    assert result.inherent_level == "high"


def test_assumptions_are_listed_apart() -> None:
    sc = load_scenario("RK-005")
    result, factors = _views(sc["facts"], [])
    assumptions = build_assumptions(factors, active_rules(), sc["facts"])
    ids = {a.factor_id for a in assumptions}
    assert ids == set(result.assumptions)
    assert all(f.basis == Basis.RULE for f in factors if f.assumed)
    assert all(a.text.en.startswith("Assumed present") for a in assumptions)


def test_risks_cover_present_factors_and_mitigations_reduce_their_risk() -> None:
    sc = load_scenario("RK-006")
    mitigations = [MitigationInput(m["id"], m["evidenced"]) for m in sc["mitigations"]]
    result, factors = _views(sc["facts"], mitigations)
    risks = {r.key: r for r in build_risks(result, factors, active_rules(), [])}
    assert {"unauthorised_access", "disclosure_transfer", "unexpected_use"} <= set(risks)
    transfer = risks["disclosure_transfer"]
    assert transfer.likelihood_factors == ["LIK-03"]
    assert "MIT-TRANSFER-SAFEGUARDS" in transfer.applied_mitigations
    assert transfer.residual_level in ("low", "medium")
    assert all(r.basis == Basis.RULE and r.explanation.en for r in risks.values())


def test_r3_difference_explains_the_new_safeguards() -> None:
    sc = load_scenario("RK-006")
    rules = active_rules()
    before = assess(sc["facts"], [MitigationInput("MIT-ENCRYPTION", True)], rules, taxonomy())
    after = assess(
        sc["facts"],
        [MitigationInput(m["id"], m["evidenced"]) for m in sc["mitigations"]],
        rules,
        taxonomy(),
    )
    diff = describe_difference(before, after, rules, fact_labels(rules))
    assert diff.change == "lowered"
    assert "Medium" in diff.explanation.en
    assert "Low" in diff.explanation.en
    text = " ".join(d.en for d in diff.details)
    assert "Applied: Documented transfer safeguards" in text
    assert "Pseudonymisation" in text
    assert all(d.ar for d in diff.details)


def test_unevidenced_safeguard_is_explained_as_not_applied() -> None:
    sc = load_scenario("RK-006")
    rules = active_rules()
    before = assess(sc["facts"], [], rules, taxonomy())
    after = assess(sc["facts"], [MitigationInput("MIT-ENCRYPTION", False)], rules, taxonomy())
    diff = describe_difference(before, after, rules, fact_labels(rules))
    assert diff.change == "unchanged"
    assert any("no evidence attached" in d.en for d in diff.details)


def test_ai_tasks_are_registered_with_json_schemas() -> None:
    assert ai_tasks.get("risk.extract_facts") is EXTRACT_FACTS
    assert ai_tasks.get("risk.explain") is EXPLAIN
    # The registered schemas are the model-facing contracts (what Ollama's `format` enforces).
    assert {"evidence", "profiling", "data_types"} <= set(EXTRACT_FACTS.json_schema["properties"])
    assert {"summary_en", "summary_ar", "points"} <= set(EXPLAIN.json_schema["properties"])


def test_heuristic_extractor_suggests_facts_and_lists_missing() -> None:
    text = (
        "We track the GPS location of 350,000 customers in real-time and keep it 2 years; "
        "data is hosted in Ireland."
    )
    required = [f.path for f in active_rules().required_facts]
    out = HeuristicFactExtractor().extract(text, required=required)
    assert isinstance(out, ExtractFactsOutput)
    assert out.engine == "heuristic"
    by_path = {f.path: f.value for f in out.facts}
    assert by_path["continuous_monitoring"] is True
    assert by_path["transfers_outside_ksa"] is True
    assert by_path["data_subjects_count"] == 350000
    assert by_path["retention_period"] == "P2Y"
    assert "geolocation" in {d.type for d in out.data_types}
    assert "legal_basis" in out.missing
    assert all(0 < f.confidence <= 0.5 for f in out.facts)


def test_heuristic_extractor_reads_arabic() -> None:
    out = HeuristicFactExtractor().extract("حملة تسويق بالرسائل النصية للعملاء", required=[])
    by_path = {f.path: f.value for f in out.facts}
    assert by_path["purpose_category"] == "marketing"
    assert by_path["data_subject_categories"] == ["customers"]


def test_template_explainer_is_bilingual() -> None:
    sc = load_scenario("RK-005")
    result = assess(sc["facts"], [], active_rules(), taxonomy())
    out = TemplateExplainer().explain(result, active_rules())
    assert out.engine == "heuristic"
    assert out.summary.en
    assert out.summary.ar
    assert any("blocked" in p.en for p in out.points)
