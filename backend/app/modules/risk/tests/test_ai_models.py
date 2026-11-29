"""Model-backed AI tasks of the Risk module, with a mocked provider (no model, no database).

Covers prompt building, schema enforcement and the heuristic fallback, masking of personal data
in requests, grounding of explanations, and that the engine ignores unconfirmed suggestions.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.ai.providers import AiUnavailableError, ModelInfo, ProviderHealth
from app.core.ai.service import AiService
from app.modules.risk.ai import (
    EXPLAIN,
    EXTRACT_FACTS,
    HeuristicFactExtractor,
    ModelExplainer,
    ModelFactExtractor,
    TemplateExplainer,
    explainer,
    fact_extractor,
)
from app.modules.risk.engine import MitigationInput, assess
from app.modules.risk.llm import redact_text
from app.modules.risk.prompts import explain as explain_prompt
from app.modules.risk.prompts import extract_facts as extract_prompt
from app.modules.risk.rules import active_rules
from app.modules.risk.service import engine_facts
from app.modules.risk.taxonomy import taxonomy
from app.modules.risk.tests.conftest import load_scenario

MODEL = "test-model:1b"
REQUIRED = [f.path for f in active_rules().required_facts]


class FakeProvider:
    """Records every request; answers with `reply(task, prompt)` or raises it if an error."""

    name = "fake"
    base_url = "http://fake"

    def __init__(self, reply: Callable[[str, str], Any]) -> None:
        self.reply = reply
        self.calls: list[dict[str, Any]] = []

    def generate_json(
        self,
        task: str,
        prompt: str,
        schema: Mapping[str, Any],
        model: str,
        timeout: float,
        *,
        system: str | None = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {"task": task, "prompt": prompt, "system": system, "schema": schema, "model": model}
        )
        answer = self.reply(task, prompt)
        if isinstance(answer, Exception):
            raise answer
        return dict(answer)

    def list_models(self) -> list[ModelInfo]:
        return []

    def health(self) -> ProviderHealth:
        return ProviderHealth(connected=True)


def service(reply: Callable[[str, str], Any]) -> tuple[AiService, FakeProvider]:
    provider = FakeProvider(reply)
    models = {EXTRACT_FACTS.key: MODEL, EXPLAIN.key: MODEL}
    return AiService(provider, models=models, timeout_s=5), provider


TEXT = (
    "Continuous GPS tracking of 3,000 drivers by a telematics vendor in the UAE. Questions go "
    "to fleet.ops@rawabi.example or +966 55 123 4567; driver 1012345678 is the pilot."
)


# ---------------------------------------------------------------------- prompt + schema
def test_extract_prompt_is_masked_and_lists_codes() -> None:
    labels = {k: t.label.en for k, t in taxonomy().types.items()}
    messages = extract_prompt.build_messages(TEXT, type_labels=labels)
    assert [m["role"] for m in messages] == ["system", "user"]
    system, user = messages[0]["content"], messages[1]["content"]
    assert "geolocation (" in system
    assert "transfers_outside_ksa" in system
    assert "3,000 drivers" in user  # counts are facts and stay readable
    for raw in ("fleet.ops@rawabi.example", "123 4567", "1012345678"):
        assert raw not in user
    assert "9999999978" in user  # the ID keeps its shape and at most two characters


def test_redaction_keeps_counts_and_masks_identifiers() -> None:
    counts = "1500000 visitors, 2,000,000 members"
    assert redact_text(counts) == counts
    assert "0551234567" not in redact_text("call 0551234567")
    assert "SA0380000000608010167519" not in redact_text("IBAN SA0380000000608010167519")
    assert "١٠١٢٣٤٥٦٧٨" not in redact_text("الهوية ١٠١٢٣٤٥٦٧٨")


def test_registered_schemas_are_self_contained_with_enums() -> None:
    schema = EXTRACT_FACTS.json_schema
    text = json.dumps(schema)
    assert "$ref" not in text
    assert "$defs" not in text
    assert schema["required"] == ["evidence"]
    assert next(iter(schema["properties"])) == "evidence"  # quotes first, then facts
    assert set(schema["properties"]["data_types"]["items"]["enum"]) == set(taxonomy().types)
    assert "enum" in json.dumps(schema["properties"]["legal_basis"])
    assert "$ref" not in json.dumps(EXPLAIN.json_schema)


# ---------------------------------------------------------------------- extraction
GOOD = {
    "evidence": [
        {"quote": "Continuous GPS tracking", "field": "continuous_monitoring"},
        {"quote": "GPS tracking", "field": "geolocation"},
        {"quote": "telematics vendor in the UAE", "field": "transfers_outside_ksa"},
    ],
    "continuous_monitoring": True,
    "data_subject_categories": ["employees"],
    "data_subjects_count": 3000,
    "transfers_outside_ksa": True,
    "transfer_countries": ["ae"],
    "recipients": [{"name": "Telematics vendor", "role": "processor", "country": "AE"}],
    "data_types": ["geolocation"],
}


def test_model_extraction_records_the_model_and_grounds_evidence() -> None:
    svc, provider = service(lambda task, prompt: GOOD)
    out = ModelFactExtractor(svc).extract(TEXT, required=REQUIRED)
    assert out.engine == "model"
    assert out.model == MODEL
    assert provider.calls[0]["model"] == MODEL
    assert provider.calls[0]["schema"] == EXTRACT_FACTS.json_schema  # format = the contract
    facts = {f.path: f for f in out.facts}
    assert facts["continuous_monitoring"].value is True
    assert facts["continuous_monitoring"].evidence == "Continuous GPS tracking"
    assert facts["transfer_countries"].value == ["AE"]
    assert facts["data_subjects_count"].evidence == "3000"  # the count is checked by code
    assert [d.type for d in out.data_types] == ["geolocation"]
    assert "retention_period" in out.missing
    assert "continuous_monitoring" not in out.missing


def test_invalid_values_are_dropped_and_listed() -> None:
    bad = {
        "evidence": [],
        "retention_period": "for a while",
        "transfer_countries": ["United Arab Emirates"],
        "data_types": ["geolocation", "favourite_colour"],
        "profiling": True,
    }
    svc, _ = service(lambda task, prompt: bad)
    out = ModelFactExtractor(svc).extract(TEXT, required=REQUIRED)
    dropped = {(d.path, d.reason) for d in out.dropped}
    assert ("retention_period", "invalid") in dropped
    assert ("transfer_countries", "invalid") in dropped
    assert ("data_types.favourite_colour", "unknown_type") in dropped
    assert {f.path for f in out.facts} == {"profiling"}  # raising answers need no quote
    assert [d.type for d in out.data_types] == ["geolocation"]


def test_risk_lowering_answers_need_a_verbatim_quote() -> None:
    lowering = {
        "evidence": [
            {"quote": "stays inside the Kingdom", "field": "transfers_outside_ksa"},
            {"quote": "no recipients at all", "field": "recipients"},  # not in the text
        ],
        "transfers_outside_ksa": False,
        "recipients": [],
        "new_technology": False,
        "retention_period": "P1Y",
    }
    text = "Visitor log kept at reception; the data stays inside the Kingdom."
    svc, _ = service(lambda task, prompt: lowering)
    out = ModelFactExtractor(svc).extract(text, required=REQUIRED)
    assert {f.path for f in out.facts} == {"transfers_outside_ksa"}
    assert {d.path for d in out.dropped if d.reason == "ungrounded_lowering"} == {
        "recipients",
        "new_technology",
        "retention_period",
    }


def test_an_answer_that_lowers_only_once_other_facts_are_known_still_needs_a_quote() -> None:
    """Seen in the UI: "no transfer abroad" changes nothing while the recipients are unknown,
    but lowers the result as soon as they are answered. It is checked against a low-risk
    completion of the unknowns too."""
    reply = {"evidence": [], "transfers_outside_ksa": False, "large_scale": False}
    svc, _ = service(lambda task, prompt: reply)
    out = ModelFactExtractor(svc).extract(TEXT, required=REQUIRED)
    assert "transfers_outside_ksa" in {d.path for d in out.dropped}
    # A declared "not large" never lowers the result without the count (engine rule): kept.
    assert {f.path for f in out.facts} == {"large_scale"}


def test_an_enumerated_taxonomy_is_not_extraction() -> None:
    keys = list(taxonomy().types)[:15]
    reply = {
        "evidence": [
            {"quote": "GPS tracking", "field": "geolocation"},
            {"quote": "drivers", "field": "data_types"},
        ],
        "data_types": [*keys, "geolocation"],
    }
    svc, _ = service(lambda task, prompt: reply)
    out = ModelFactExtractor(svc).extract(TEXT, required=REQUIRED)
    assert [d.type for d in out.data_types] == ["geolocation"]  # only the type with its own quote
    assert sum(d.reason == "ungrounded" for d in out.dropped) == 15


def test_a_whole_description_is_not_specific_evidence() -> None:
    text = "Customer analytics run in a data warehouse hosted in Ireland for the loyalty team."
    assert extract_prompt.grounded("data warehouse hosted in Ireland", text)
    assert not extract_prompt.grounded(text, text)
    assert not extract_prompt.grounded("hosted in Dublin", text)


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (AiUnavailableError("ai_timeout"), "ai_timeout"),
        (AiUnavailableError("ai_unreachable"), "ai_unreachable"),
        ({"evidence": "not a list", "profiling": "maybe"}, "ai_invalid_output"),
    ],
)
def test_extraction_falls_back_to_the_heuristic(answer: Any, code: str) -> None:
    svc, _ = service(lambda task, prompt: answer)
    out = ModelFactExtractor(svc).extract("SMS marketing campaign to customers", required=[])
    assert out.engine == "heuristic"
    assert out.model is None
    assert out.fallback_reason == code
    expected = HeuristicFactExtractor().extract("SMS marketing campaign to customers", required=[])
    assert out.facts == expected.facts


def test_factories_pick_the_heuristic_when_ai_is_off() -> None:
    from app.core.ai.providers import NullProvider

    off = AiService(NullProvider(), models={}, timeout_s=5)
    assert isinstance(fact_extractor(off), HeuristicFactExtractor)
    assert isinstance(explainer(off), TemplateExplainer)
    assert isinstance(fact_extractor(None), HeuristicFactExtractor)
    on, _ = service(lambda task, prompt: GOOD)
    assert isinstance(fact_extractor(on), ModelFactExtractor)
    assert isinstance(explainer(on), ModelExplainer)


# ---------------------------------------------------------------------- explanation
def _result(scenario: str) -> Any:
    sc = load_scenario(scenario)
    mitigations = [MitigationInput(id=m["id"], evidenced=m["evidenced"]) for m in sc["mitigations"]]
    return assess(sc["facts"], mitigations, active_rules(), taxonomy())


def test_explain_prompt_holds_only_the_result() -> None:
    result = _result("RK-005")
    content = explain_prompt.build_messages(result, active_rules())[1]["content"]
    assert "Missing facts" in content
    assert "retention_period" in content
    for factor in result.likelihood_factors:
        assert factor in content
    assert "Loyalty analytics" not in content  # no activity name, purpose or people


def test_explanation_never_cites_a_factor_outside_the_result() -> None:
    result = _result("RK-006")
    rules = active_rules()
    present = result.likelihood_factors[0]
    absent = next(
        f.id for f in rules.likelihood.factors if f.id not in explain_prompt.allowed_ids(result)
    )
    reply = {
        "summary_en": "The residual risk is low after the safeguards.",
        "summary_ar": "المخاطر المتبقية منخفضة بعد الضوابط.",
        "points": [
            {"factor_ids": [present], "en": "This factor is present.", "ar": "هذا العامل قائم."},
            {"factor_ids": [absent], "en": "Invented factor.", "ar": "عامل مختلق."},
            {"factor_ids": [present], "en": f"Also {absent} applies.", "ar": "كذلك."},
            {"factor_ids": ["LIK-99"], "en": "Made up.", "ar": "مختلق."},
            {"factor_ids": [], "en": "No anchor.", "ar": "بلا مرجع."},
        ],
    }
    svc, provider = service(lambda task, prompt: reply)
    # v1 contract: the model may write any id; v2's per-result schema rules these answers out
    # before the check (test_ai_v2), so the check is exercised on v1.
    out = ModelExplainer(svc, pipeline="v1").explain(result, rules)
    assert out.engine == "model"
    assert out.model == MODEL
    assert [p.en for p in out.points] == ["This factor is present."]
    assert out.dropped == 4
    allowed = explain_prompt.allowed_ids(result)
    mentioned = set(out.cited)
    for text in [out.summary.en, out.summary.ar, *(p.en for p in out.points)]:
        mentioned |= set(explain_prompt.RULE_ID.findall(text))
    assert mentioned <= allowed
    assert provider.calls[0]["task"] == EXPLAIN.key


def test_explanation_summary_with_a_wrong_level_is_replaced() -> None:
    result = _result("RK-005")  # residual high
    rules = active_rules()
    reply = {
        "summary_en": "Overall the risk is low.",
        "summary_ar": "المخاطر منخفضة.",
        "points": [
            {
                "factor_ids": [result.likelihood_factors[0]],
                "en": "Profiling adds likelihood.",
                "ar": "التنميط يرفع الاحتمال.",
            }
        ],
    }
    svc, _ = service(lambda task, prompt: reply)
    out = ModelExplainer(svc).explain(result, rules)
    assert out.summary == TemplateExplainer().explain(result, rules).summary
    assert out.dropped == 1


def test_explanation_falls_back_when_nothing_is_grounded() -> None:
    result = _result("RK-001")
    reply = {"summary_en": "x", "summary_ar": "x", "points": []}
    svc, _ = service(lambda task, prompt: reply)
    out = ModelExplainer(svc).explain(result, active_rules())
    assert out.engine == "heuristic"
    assert out.fallback_reason == "ai_ungrounded"
    svc, _ = service(lambda task, prompt: AiUnavailableError("ai_timeout"))
    assert ModelExplainer(svc).explain(result, active_rules()).fallback_reason == "ai_timeout"


# ---------------------------------------------------------------------- the engine ignores them
def _activity(facts: dict[str, Any], bases: dict[str, str]) -> Any:
    return SimpleNamespace(
        key="act-test",
        name={"en": "Test", "ar": "اختبار"},
        purpose={"en": "Test purpose", "ar": "غرض"},
        facts=facts,
        fact_basis={path: {"basis": basis} for path, basis in bases.items()},
    )


def test_engine_ignores_unconfirmed_suggestions() -> None:
    """An AI-suggested answer is unknown to the engine until a person confirms it, so it can
    never lower the provisional risk; once declared, the same answer counts."""
    facts = dict(load_scenario("RK-001")["facts"])
    form = {k: v for k, v in facts.items() if k not in ("activity_id", "activity_name", "purpose")}
    form.pop("data_categories")
    pair = ("transfers_outside_ksa", "recipients")
    suggested = _activity(form, dict.fromkeys(pair, "ai_suggested"))
    declared = _activity(form, {"transfers_outside_ksa": "declared", "recipients": "declared"})
    seen_suggested = engine_facts(suggested, [])
    seen_declared = engine_facts(declared, [])
    assert "transfers_outside_ksa" not in seen_suggested
    assert "recipients" not in seen_suggested
    assert seen_declared["transfers_outside_ksa"] is False
    rules, tax = active_rules(), taxonomy()
    unknown = {k: v for k, v in seen_declared.items() if k not in pair}
    assert assess(seen_suggested, [], rules, tax) == assess(unknown, [], rules, tax)
    with_suggestion = assess(seen_suggested, [], rules, tax)
    confirmed = assess(seen_declared, [], rules, tax)
    assert "transfers_outside_ksa" in with_suggestion.missing_fields
    assert "transfers_outside_ksa" not in confirmed.missing_fields
    assert with_suggestion.likelihood_points >= confirmed.likelihood_points


def test_the_model_is_recorded_on_a_suggested_answer_and_kept_on_confirmation() -> None:
    from app.core.ai.types import Basis
    from app.modules.risk.service import set_fact_basis

    activity = _activity({"profiling": True, "large_scale": True}, {})
    set_fact_basis(activity, ["profiling", "large_scale"], Basis.AI_SUGGESTED, None, model=MODEL)
    assert activity.fact_basis["profiling"]["model"] == MODEL
    set_fact_basis(activity, ["profiling"], Basis.DECLARED, None, keep_model=True)  # confirmed
    set_fact_basis(activity, ["large_scale"], Basis.DECLARED, None)  # re-answered by a person
    assert activity.fact_basis["profiling"] == {
        "basis": "declared",
        "by": "system",
        "at": activity.fact_basis["profiling"]["at"],
        "model": MODEL,
    }
    assert "model" not in activity.fact_basis["large_scale"]


def _element(type_key: str, basis: str, pdpl: str = "personal") -> Any:
    return SimpleNamespace(type_key=type_key, pdpl_category=pdpl, flags=[], basis=basis)


def test_suggested_categories_alone_never_make_the_data_known() -> None:
    """A list of AI-suggested categories would claim nothing sensitive is missing: alone it is
    ignored (data unknown, sensitive assumed); added to declared categories it can only raise."""
    activity = _activity({}, {})
    alone = engine_facts(activity, [_element("email", "ai_suggested")])
    assert "data_categories" not in alone
    mixed = engine_facts(
        activity,
        [_element("email", "declared"), _element("health_condition", "ai_suggested", "sensitive")],
    )
    assert {c["type"] for c in mixed["data_categories"]} == {"email", "health_condition"}
    rules, tax = active_rules(), taxonomy()
    declared_only = engine_facts(activity, [_element("email", "declared")])
    assert assess(mixed, [], rules, tax).severity >= assess(declared_only, [], rules, tax).severity
    unknown = assess(alone, [], rules, tax)
    assert "DPIA-T01" in unknown.dpia_triggers  # sensitive data assumed while unknown
