"""Phase 8 pipelines of the Risk AI tasks, with a mocked provider (no model, no database).

Extraction v2: grouped prompts, normalisation, the evidence pass, and the unchanged safety rule
(a lowering answer is shown only with a verbatim quote). Explain v2: the per-result contract.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from app.core.ai.providers import AiUnavailableError, ModelInfo, ProviderHealth
from app.core.ai.service import AiService
from app.modules.risk.ai import (
    EXPLAIN,
    EXTRACT_FACTS,
    ModelExplainer,
    ModelFactExtractor,
    extract_v2,
)
from app.modules.risk.engine import assess
from app.modules.risk.prompts import explain as explain_prompt
from app.modules.risk.prompts import extract_facts_v2 as v2
from app.modules.risk.prompts.cues import supports, supports_type
from app.modules.risk.prompts.extract_facts import grounded, present_factors
from app.modules.risk.prompts.normalise import (
    country_code,
    country_named,
    counts_in_text,
    retention_code,
)
from app.modules.risk.rules import active_rules
from app.modules.risk.taxonomy import taxonomy

REQUIRED = [f.path for f in active_rules().required_facts]
TEXT = (
    "Continuous GPS tracking of 3,000 drivers by a telematics vendor in the UAE. Records are "
    "kept for two years and are not shared with anyone else."
)
MARKERS = {
    "purpose": "purpose_category (the main",
    "people": "data_subject_categories (a list",
    "sharing": "recipients (a list)",
    "processing": "automated_decisions: solely",
    "types": "data_types (a list)",
}


class GroupProvider:
    """Answers each group prompt from `replies` (a dict or an exception) and the evidence pass
    from `evidence` (key -> quote, "" meaning not stated)."""

    name = "fake"
    base_url = "http://fake"

    def __init__(self, replies: Mapping[str, Any], evidence: Mapping[str, str] | None = None):
        self.replies = replies
        self.evidence = dict(evidence or {})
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
        assert system is not None
        self.calls.append({"task": task, "prompt": prompt, "system": system, "schema": schema})
        if system.startswith("You check answers"):
            keys = schema["properties"]["answers"]["items"]["properties"]["key"]["enum"]
            return {
                "answers": [
                    {
                        "key": k,
                        "stated": bool(self.evidence.get(k)),
                        "quote": self.evidence.get(k, ""),
                    }
                    for k in keys
                ]
            }
        group = next(g for g, marker in MARKERS.items() if marker in system)
        reply = self.replies.get(group, {})
        if isinstance(reply, Exception):
            raise reply
        return dict(reply)

    def list_models(self) -> list[ModelInfo]:
        return []

    def health(self) -> ProviderHealth:
        return ProviderHealth(connected=True)


def service(provider: GroupProvider) -> AiService:
    models = {EXTRACT_FACTS.key: "m", EXPLAIN.key: "m"}
    return AiService(provider, models=models, timeout_s=5)


REPLIES: dict[str, Any] = {
    "purpose": {
        "purpose_category": {"quote": "GPS tracking of 3,000 drivers", "value": "employment_hr"}
    },
    "people": {
        "data_subject_categories": [{"quote": "3,000 drivers", "value": "employees"}],
        "data_subjects_count": {"quote": "three thousand", "value": 3000},
    },
    "sharing": {
        "recipients": [
            {
                "quote": "a telematics vendor in the UAE",
                "name": "Telematics vendor",
                "role": "processor",
                "country": "United Arab Emirates",
            }
        ],
        "transfers_outside_ksa": {"quote": "vendor in the UAE", "value": True},
        "transfer_countries": [{"quote": "in the UAE", "value": "الإمارات"}],
        "retention_period": {"quote": "kept for 2 years", "value": "two years"},
    },
    "processing": {
        "continuous_monitoring": {"quote": "Continuous GPS tracking", "value": True},
        "new_technology": {"quote": "", "value": False},
    },
    "types": {"data_types": [{"quote": "GPS tracking", "value": "geolocation"}]},
}


# ---------------------------------------------------------------------- normalisation
@pytest.mark.parametrize(
    ("words", "code"),
    [
        ("P2Y", "P2Y"),
        ("7 years", "P7Y"),
        ("seven years", "P7Y"),
        ("for 30 days", "P30D"),
        ("6 months", "P6M"),
        ("سنتين", "P2Y"),
        ("عشر سنوات", "P10Y"),
        ("لمدة ستة أشهر", "P6M"),
        ("14 يومًا", "P14D"),
        ("سنة", "P1Y"),
        ("indefinitely", "indefinite"),
        ("as long as necessary", "until_purpose_ends"),
        ("for a while", None),
        ("2 to 5 years", None),
    ],
)
def test_retention_words_become_iso_durations(words: str, code: str | None) -> None:
    assert retention_code(words) == code


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("United Arab Emirates", "AE"),
        ("الإمارات", "AE"),
        ("UAE", "AE"),
        ("Ireland", "IE"),
        ("ae", "AE"),
        ("UK", "GB"),
        ("the EU", None),
        ("abroad", None),
    ],
)
def test_country_names_become_iso_codes(name: str, code: str | None) -> None:
    assert country_code(name) == code


def test_counts_are_read_with_scale_words() -> None:
    assert 3000 in counts_in_text("3,000 drivers")
    assert 2_000_000 in counts_in_text("2 million customers")
    assert 300_000 in counts_in_text("حوالي 300 ألف مستفيد")


# ---------------------------------------------------------------------- extraction v2
def test_v2_groups_normalise_and_ground_every_answer() -> None:
    provider = GroupProvider(REPLIES, evidence={"retention_period": "kept for two years"})
    run = extract_v2(service(provider), TEXT, required=REQUIRED)
    facts = {f.path: f for f in run.shipped.facts}
    assert facts["transfer_countries"].value == ["AE"]
    assert facts["recipients"].value[0]["country"] == "AE"
    # "kept for 2 years" is not in the text: the evidence pass found the real words.
    assert facts["retention_period"].value == "P2Y"
    assert facts["retention_period"].evidence == "kept for two years"
    # The count's quote ("three thousand") is not in the text: code finds the digits.
    assert facts["data_subjects_count"].evidence == "3,000 drivers"
    assert run.calls == 6
    # The five group prompts all carry the masked description and their own contract.
    assert len({c["system"] for c in provider.calls}) == 6
    assert all("3,000 drivers" in c["prompt"] for c in provider.calls)


def test_v2_keeps_the_quote_rule_for_lowering_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Even with the cue check off, `new_technology: false` without a quote (and with the
    evidence pass saying it is not stated) is withheld by the shipped `parse`. A quote the text
    does not contain is never accepted."""
    monkeypatch.setattr(v2, "CUE_MODE", "off")
    provider = GroupProvider(REPLIES, evidence={"retention_period": "kept for ten years"})
    run = extract_v2(service(provider), TEXT, required=REQUIRED)
    shipped = {f.path for f in run.shipped.facts}
    assert "new_technology" not in shipped
    assert "retention_period" not in shipped
    dropped = {(d.path, d.reason) for d in run.shipped.dropped}
    assert ("new_technology", "ungrounded_lowering") in dropped
    assert {f.path for f in run.raw.facts} >= {"new_technology", "retention_period"}


def test_v2_cue_check_withholds_answers_whose_quote_does_not_fit() -> None:
    """A negative answer needs its topic and a negation; a quote about something else (or none)
    withholds the answer before `parse`, even from the raw output."""
    replies = {
        **REPLIES,
        "processing": {
            "continuous_monitoring": {"quote": "Continuous GPS tracking", "value": True},
            "new_technology": {"quote": "a telematics vendor in the UAE", "value": False},
            "profiling": {"quote": "not shared with anyone else", "value": False},
        },
        "types": {
            "data_types": [
                {"quote": "GPS tracking", "value": "geolocation"},
                {"quote": "3,000 drivers", "value": "health_condition"},  # wrong kind
                {"quote": "drivers' home address", "value": "street_address"},  # not in text
            ]
        },
    }
    run = extract_v2(service(GroupProvider(replies)), TEXT, required=REQUIRED)
    raw = {f.path for f in run.raw.facts}
    assert "continuous_monitoring" in raw
    assert not raw & {"new_technology", "profiling"}
    assert [d.type for d in run.shipped.data_types] == ["geolocation"]


@pytest.mark.parametrize(
    ("path", "value", "quote", "fits"),
    [
        ("transfers_outside_ksa", False, "No information will be transferred abroad", True),
        ("transfers_outside_ksa", False, "داخل الحدود الجغرافية للمملكة", True),
        ("transfers_outside_ksa", False, "not shared with any external party", False),
        ("recipients", [], "لا يتم مشاركة بيانات الموظفين مع أي جهة", True),
        ("recipients", [], "shared only with HMRC", False),
        ("automated_decisions", "none", "ولا تُتخذ أي قرارات آلية بشأنهم", True),
        ("profiling", False, "ولا تُتخذ أي قرارات آلية بشأنهم", False),
        ("new_technology", True, "أداة ذكاء اصطناعي توليدية", True),
        ("access_scope", "need_to_know", "ولا يطلع عليها إلا الموظفون المخولون", True),
        ("controller_type", "private_entity", "we collect", False),
        ("legal_basis", "another_law", "authorised by 5 U.S.C. 301", True),
        ("purpose_category", "marketing", "anything", True),  # not checked
    ],
)
def test_cue_check(path: str, value: Any, quote: str, fits: bool) -> None:
    assert supports(path, value, quote) is fits


def test_type_cues_and_named_countries() -> None:
    assert supports_type("email", "البريد الإلكتروني")
    assert not supports_type("national_address", "personal information")
    assert supports_type("timestamp", "anything")  # no cues: not checked
    assert country_named("AE", "hosted by a vendor in the UAE")
    assert country_named("IE", "مزود في إيرلندا")
    assert not country_named("US", "they send it to us")


def test_v2_count_needs_digits_next_to_people() -> None:
    replies = {**REPLIES, "people": {"data_subjects_count": {"quote": "", "value": 2026}}}
    text = "From 2026 the app tracks the GPS location of couriers."
    run = extract_v2(service(GroupProvider(replies)), text, required=REQUIRED)
    assert "data_subjects_count" not in {f.path for f in run.raw.facts}


def test_every_shipped_lowering_answer_has_a_verbatim_quote() -> None:
    provider = GroupProvider(REPLIES, evidence={"new_technology": "Continuous GPS tracking"})
    run = extract_v2(service(provider), TEXT, required=REQUIRED)
    rules, tax = active_rules(), taxonomy()
    facts = {f.path: f.value for f in run.shipped.facts}
    types = [d.type for d in run.shipped.data_types]
    full = present_factors(facts, types, rules, tax)
    for fact in run.shipped.facts:
        without = {k: v for k, v in facts.items() if k != fact.path}
        if not present_factors(without, types, rules, tax) <= full:
            assert grounded(fact.evidence, TEXT), fact.path


def test_v2_survives_a_failed_group_and_falls_back_when_all_fail() -> None:
    partial = {**REPLIES, "types": AiUnavailableError("ai_timeout")}
    run = extract_v2(service(GroupProvider(partial)), TEXT, required=REQUIRED)
    assert run.failed == ["types:ai_timeout"]
    assert not run.shipped.data_types
    assert any(f.path == "continuous_monitoring" for f in run.shipped.facts)

    down = dict.fromkeys(MARKERS, AiUnavailableError("ai_unreachable"))
    out = ModelFactExtractor(service(GroupProvider(down)), pipeline="v2").extract(
        "SMS marketing campaign to customers", required=REQUIRED
    )
    assert out.engine == "heuristic"
    assert out.fallback_reason == "ai_unreachable"


def test_v2_type_contract_only_offers_personal_taxonomy_keys() -> None:
    contract = v2.types_group_with(["email", "phone"])
    schema = contract.model_json_schema()
    item = schema["properties"]["data_types"]["items"]
    assert item["properties"]["value"]["enum"] == ["email", "phone"]
    assert next(iter(item["properties"])) == "quote"  # the words first, then the value


# ---------------------------------------------------------------------- explain v2
def _result() -> Any:
    facts = {
        "activity_id": "a",
        "purpose_category": "marketing",
        "continuous_monitoring": True,
        "data_categories": [
            {"type": "geolocation", "pdpl_category": "personal", "flags": ["location"]}
        ],
    }
    return assess(facts, [], active_rules(), taxonomy())


def test_explain_v2_contract_allows_only_the_results_ids() -> None:
    result = _result()
    schema = explain_prompt.contract_for(result).model_json_schema()
    ids = schema["properties"]["points"]["items"]["properties"]["factor_ids"]
    assert set(ids["items"]["enum"]) == explain_prompt.allowed_ids(result)
    assert ids["minItems"] == 1
    user = explain_prompt.build_messages_v2(result, active_rules())[1]["content"]
    assert "Allowed ids for factor_ids" in user
    assert all(i in user for i in explain_prompt.allowed_ids(result))


def test_explain_v2_runs_through_the_same_grounding_check() -> None:
    result = _result()
    cited = sorted(explain_prompt.allowed_ids(result))[0]

    class Reply(GroupProvider):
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
            self.calls.append({"schema": schema, "system": system})
            return {
                "summary_en": "Overall the risk is explained.",
                "summary_ar": "تم شرح المخاطر.",
                "points": [
                    {"factor_ids": [cited], "en": "Tracking is continuous.", "ar": "التتبع مستمر."},
                    {"factor_ids": [cited], "en": "See SEV-99.", "ar": "انظر SEV-99."},
                ],
            }

    provider = Reply({})
    out = ModelExplainer(service(provider), pipeline="v2").explain(result, active_rules())
    assert out.engine == "model"
    assert len(out.points) == 1  # the point naming a foreign id in its text is still dropped
    assert out.dropped == 1
    assert provider.calls[0]["system"].startswith("You explain")
