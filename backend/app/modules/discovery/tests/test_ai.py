# ruff: noqa: PT018 - pytest asserts (backend/tests gets the same exemption in pyproject)
"""The local-AI layer with a mocked provider: no model is ever called.

Covers the prompt contract, masking (asserted on the captured requests), validation of bad
answers, raise-only, selective invocation and per-model calibrator selection.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.core.ai.calibration import DefaultCalibrator, IsotonicCalibrator
from app.core.ai.providers import (
    AiUnavailableError,
    ModelInfo,
    OllamaProvider,
    ProviderHealth,
)
from app.core.ai.types import Basis
from app.modules.discovery.ai import calibration as cal
from app.modules.discovery.ai import prompt as p
from app.modules.discovery.ai.hybrid import (
    AgreementBand,
    AiPlan,
    classify_hybrid,
    is_given_name,
)
from app.modules.discovery.ai.labeler import ProviderLabeler
from app.modules.discovery.ai.producer import ai_evidence, answer_category
from app.modules.discovery.classification import (
    ClassificationContext,
    ColumnDecision,
    ColumnProfile,
    CorrectionMemo,
    classify_columns,
)

NIDS = ["1000000008", "1000000016", "1000000024", "1000000032", "1000000040", "1000000057"]
PHONES = ["0551234567", "0509876543", "0561234598", "0533334444", "0544445555", "0522223333"]
NAMES = ["Ahmed Al-Harbi", "Sara Al-Qahtani", "Faisal Al-Otaibi", "Noura Al-Zahrani"]
EMAILS = ["ahmed.harbi@example.com", "sara.q@example.org", "faisal@example.net"]
NOTES = [
    "Customer Mohammed called from 0551234567 about order 88231, ID 1000000008",
    "Mr Khalid Al-Shehri reports diabetes; email khalid.s@example.com, "
    "IBAN SA0380000000608010167519",
    "Delivered to the reception; contact +966509876543 if late again next week",
    "العميل أحمد مريض ضغط ويطلب الاتصال على 0561234598 مساءً قبل التوصيل",
]
RAW_VALUES = [*NIDS, *PHONES, *NAMES, *EMAILS, "SA0380000000608010167519", "88231"]


# ------------------------------------------------------------------ fakes
Answer = Callable[[str, str | None, Mapping[str, Any]], dict[str, Any]]


class FakeProvider:
    """Records every request; answers with `answer(prompt, system, schema)`."""

    name = "fake"
    base_url = "http://fake"

    def __init__(self, answer: Answer | None = None, *, error: Exception | None = None) -> None:
        self.answer = answer or echo_answer()
        self.error = error
        self.requests: list[dict[str, Any]] = []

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
        self.requests.append(
            {"task": task, "prompt": prompt, "system": system, "schema": schema, "model": model}
        )
        if self.error is not None:
            raise self.error
        return self.answer(prompt, system, schema)

    def list_models(self) -> list[ModelInfo]:
        return [ModelInfo("fake:1b", None, None, None, None)]

    def health(self) -> ProviderHealth:
        return ProviderHealth(connected=True)


def columns_in(schema: Mapping[str, Any]) -> list[str]:
    return list(schema["properties"]["columns"]["items"]["properties"]["column"]["enum"])


def echo_answer(
    by_name: Mapping[str, tuple[str, str, list[str]]] | None = None,
    default: tuple[str, str, list[str]] = ("internal_reference", "non_personal", []),
) -> Answer:
    """Answer each requested column with (type, pdpl, flags) from `by_name`, else `default`."""

    def answer(prompt: str, system: str | None, schema: Mapping[str, Any]) -> dict[str, Any]:
        items = []
        for name in columns_in(schema):
            type_key, pdpl, flags = (by_name or {}).get(name, default)
            items.append(
                {
                    "column": name,
                    "meaning_en": f"meaning of {name}",
                    "type": type_key,
                    "flags": flags,
                    "pdpl": pdpl,
                    "ndmo": "confidential",
                    "meaning_ar": "معنى",
                    "rationale": "test answer",
                }
            )
        return {"columns": items}

    return answer


def col(
    name: str,
    values: Sequence[str] = (),
    table: str = "customers",
    data_type: str = "varchar(80)",
    **kw: Any,
) -> ColumnProfile:
    return ColumnProfile(
        key=f"crm.{table}.{name}",
        schema="crm",
        table=table,
        column=name,
        data_type=data_type,
        values=tuple(values),
        **kw,
    )


def plan(provider: FakeProvider, **kw: Any) -> AiPlan:
    labeler = ProviderLabeler(provider, "fake:1b", timeout_s=5, is_name=is_given_name)
    kw.setdefault("calibrator", DefaultCalibrator())
    return AiPlan(labeler=labeler, **kw)


def by_key(decisions: Sequence[ColumnDecision]) -> dict[str, ColumnDecision]:
    return {d.key.rsplit(".", 1)[-1]: d for d in decisions}


def reason_keys(decision: ColumnDecision) -> set[str]:
    return {r.key for r in decision.reasons}


# ------------------------------------------------------------------ prompt contract
def test_prompt_is_bilingual_batched_and_lists_the_label_set() -> None:
    table = p.TableContext(name="customers", schema="crm", columns=("id", "c_nm", "hwyh"))
    columns = [p.ColumnInput("c_nm", "varchar(80)"), p.ColumnInput("hwyh", "varchar(10)")]
    system, user = p.build_messages(table, columns)
    assert system["role"] == "system" and user["role"] == "user"
    assert re.search(r"[؀-ۿ]", system["content"])  # Arabic instructions
    assert "Personal Data Protection Law" in system["content"]
    for key in p.type_keys():
        assert key in system["content"]
    assert "Example input" in system["content"] and "Example output" in system["content"]
    assert "Table: crm.customers" in user["content"]
    assert "Neighbouring columns: id, c_nm, hwyh" in user["content"]
    assert "1. c_nm" in user["content"] and "2. hwyh" in user["content"]
    schema = p.response_schema(columns)
    array = schema["properties"]["columns"]
    assert array["minItems"] == array["maxItems"] == 2
    assert columns_in(schema) == ["c_nm", "hwyh"]
    assert array["items"]["properties"]["type"]["enum"] == list(p.type_keys())
    with pytest.raises(ValueError, match="at most"):
        p.build_messages(table, [p.ColumnInput(f"c{i}") for i in range(p.MAX_BATCH + 1)])
    with pytest.raises(ValueError, match="at least one"):
        p.build_messages(table, [])


def test_batches_stay_within_one_table_and_the_token_budget() -> None:
    table = p.TableContext(name="t", columns=tuple(f"c{i}" for i in range(30)))
    columns = [p.ColumnInput(f"c{i}", "text", values=("ab", "cd", "ef")) for i in range(30)]
    batches = p.plan_batches(table, columns, size=12)
    assert [len(b) for b in batches] == [12, 12, 6]
    tiny = p.plan_batches(table, columns[:10], size=10, budget=1)
    assert all(len(b) == 1 for b in tiny)  # halved until each batch fits (or holds one column)


def test_prompt_hash_changes_with_the_request() -> None:
    table = p.TableContext(name="t")
    a = [p.ColumnInput("a")]
    b = [p.ColumnInput("b")]
    ha = p.prompt_hash(p.build_messages(table, a), p.response_schema(a))
    assert ha == p.prompt_hash(p.build_messages(table, a), p.response_schema(a))
    assert ha != p.prompt_hash(p.build_messages(table, b), p.response_schema(b))


def test_prompt_module_loads_without_the_web_stack() -> None:
    backend = Path(__file__).resolve().parents[4]
    path = backend / "app" / "modules" / "discovery" / "ai" / "prompt.py"
    code = (
        "import importlib.util, sys\n"
        f"sys.path.insert(0, {str(backend)!r})\n"
        f"spec = importlib.util.spec_from_file_location('prompt_contract', {str(path)!r})\n"
        "m = importlib.util.module_from_spec(spec); sys.modules['prompt_contract'] = m\n"
        "spec.loader.exec_module(m)\n"
        "msgs = m.build_messages(m.TableContext('t'), [m.ColumnInput('a')])\n"
        "names = ('fastapi', 'sqlalchemy', 'app.modules.discovery')\n"
        "heavy = [x for x in names if x in sys.modules]\n"
        "print(len(msgs), heavy)\n"
    )
    out = subprocess.run(  # noqa: S603 - our own interpreter and code
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60
    )
    assert out.stdout.strip() == "2 []"


# ------------------------------------------------------------------ masking
def test_no_raw_value_reaches_the_provider() -> None:
    profiles = [
        col("hwyh", NIDS, data_type="varchar(10)"),
        col("jawal", PHONES, data_type="varchar(20)"),
        col("c_nm", NAMES),
        col("mail", EMAILS),
        col("notes", NOTES, data_type="text"),
        col("iban_no", ["SA0380000000608010167519"] * 4, data_type="varchar(34)"),
    ]
    provider = FakeProvider()
    classify_hybrid(profiles, ClassificationContext(), plan(provider, mode="all"))
    assert provider.requests, "the model was asked"
    sent = "\n".join(f"{r['system']}\n{r['prompt']}" for r in provider.requests)
    for raw in RAW_VALUES:
        assert raw not in sent, raw
    for token in ("Mohammed", "Khalid", "Shehri", "khalid.s", "أحمد", "Harbi", "Qahtani"):
        assert token not in sent, token
    prompts = "\n".join(r["prompt"] for r in provider.requests)
    assert all(set(run) == {"9"} for run in re.findall(r"\d{5,}", prompts))  # only masks
    notes = next(r["prompt"] for r in provider.requests if "notes" in r["prompt"])
    assert "[PHONE]" in notes and "[NATIONAL_ID]" in notes and "[EMAIL]" in notes
    assert "[NAME]" in notes and "[IBAN]" in notes
    assert "diabetes" in notes  # the words a reader needs stay


def test_redaction_tags_identifiers_and_masks_digits() -> None:
    text = p.redact_text(
        "Call ٠٥٥١٢٣٤٥٦٧ or +966 55 123 4567, iqama 2000000006, card 4111 1111 1111 1111, "
        "passport A12345678, https://x.example/a?id=1, age 37",
        is_name=is_given_name,
    )
    assert "[PHONE]" in text and "[IQAMA]" in text and "[CARD]" in text
    assert "[PASSPORT]" in text and "[URL]" in text
    assert "37" not in text and "age 99" in text


def test_masked_samples_keep_no_character() -> None:
    digest = p.column_digest(p.ColumnInput("x", "varchar(10)", values=tuple(NIDS)))
    assert digest["masked"] == ["9999999999"]
    assert digest["shapes"] == ["9{10} (100%)"]


# ------------------------------------------------------------------ parsing and validation
def test_parse_response_drops_anything_malformed() -> None:
    columns = [p.ColumnInput("a"), p.ColumnInput("B")]
    good = {
        "column": "a",
        "meaning_en": "x" * 500,
        "type": "full_name",
        "flags": ["health", "not_a_flag", 3],
        "pdpl": "personal",
        "ndmo": "confidential",
        "meaning_ar": "س",
        "rationale": "r",
    }
    assert p.parse_response("not json", columns) == []
    assert p.parse_response("[1, 2]", columns) == []
    assert p.parse_response('{"columns": "x"}', columns) == []
    labels = p.parse_response(
        json.dumps(
            {
                "columns": [
                    good,
                    {**good, "type": "full_name", "pdpl": "sensitive"},  # duplicate: first wins
                    {**good, "column": "b", "type": "not_a_type"},  # unknown type
                    {**good, "column": "zzz"},  # not asked for
                    {**good, "column": "b", "pdpl": "very"},  # bad category
                ]
            }
        ),
        columns,
    )
    assert [label.column for label in labels] == ["a"]
    assert labels[0].pdpl == "personal" and labels[0].flags == ("health",)
    assert len(labels[0].meaning_en) <= p.MEANING_CHARS
    case = p.parse_response(json.dumps({"columns": [{**good, "column": "b"}]}), columns)
    assert case[0].column == "B"  # matched case-insensitively, reported as asked


def test_rendered_answers_round_trip() -> None:
    columns = [p.ColumnInput("a"), p.ColumnInput("b")]
    labels = [
        p.ColumnAiLabel("a", "full_name", "personal", (), "confidential", "Name", "الاسم", "r"),
        p.ColumnAiLabel("b", "medication", "sensitive", ("health",), "secret", "Drug", "دواء", "r"),
    ]
    text = p.render_answer(labels)
    assert p.parse_response(text, columns) == labels
    assert list(json.loads(text)["columns"][0]) == list(p.item_schema()["properties"])


def test_invalid_output_means_rules_only_with_a_reason() -> None:
    profiles = [col("remarks", [], data_type="text"), col("fld_x", [])]
    rules = by_key(classify_columns(profiles))
    provider = FakeProvider(lambda *_: {"columns": [{"column": "remarks", "type": "bogus"}]})
    decisions, report = classify_hybrid(profiles, ClassificationContext(), plan(provider))
    got = by_key(decisions)
    assert report.status == "unavailable" and report.invalid_calls == 1
    assert got["remarks"].pdpl_category == rules["remarks"].pdpl_category
    assert "ai_unavailable" in reason_keys(got["remarks"])
    assert not any(ev.ai for ev in got["remarks"].evidence)
    # no usable rule signal and no AI signal: the safe default
    assert got["fld_x"].pdpl_category == "personal" and got["fld_x"].band == "safe_default"


def test_unreachable_model_stops_after_repeated_failures() -> None:
    profiles = [col(f"f{i}", [], table=f"t{i}") for i in range(6)]
    provider = FakeProvider(error=AiUnavailableError("ai_timeout"))
    decisions, report = classify_hybrid(
        profiles, ClassificationContext(), plan(provider, max_failures=3)
    )
    assert len(provider.requests) == 3 and report.skipped_calls == 3
    assert report.status == "unavailable" and report.errors["ai_timeout"] == 3
    params = [r.params for d in decisions for r in d.reasons if r.key == "ai_unavailable"]
    assert {x["error"] for x in params} == {"ai_timeout", "ai_stopped_after_failures"}
    assert all(d.pdpl_category == "personal" for d in decisions)  # safe default


def test_ai_off_is_rules_only_with_the_reason() -> None:
    profiles = [col("remarks", [], data_type="text"), col("hwyh", NIDS)]
    rules = classify_columns(profiles)
    decisions, report = classify_hybrid(
        profiles, ClassificationContext(), AiPlan(off_reason="ai_disabled")
    )
    assert report.status == "off"
    assert [d.pdpl_category for d in decisions] == [d.pdpl_category for d in rules]
    hwyh = by_key(decisions)["hwyh"]
    assert hwyh.band == "high" and "ai_unavailable" not in reason_keys(hwyh)  # not selected
    assert "ai_unavailable" in reason_keys(by_key(decisions)["remarks"])


# ------------------------------------------------------------------ raise-only
def test_ai_can_raise_a_category() -> None:
    profiles = [col("remarks", [], data_type="text"), col("c_nm", NAMES)]
    provider = FakeProvider(echo_answer({"remarks": ("health_condition", "sensitive", ["health"])}))
    decisions, report = classify_hybrid(profiles, ClassificationContext(), plan(provider))
    c_nm = by_key(decisions)["remarks"]
    assert c_nm.pdpl_category == "sensitive" and c_nm.basis == Basis.AI_SUGGESTED
    assert "referee.ai_raised" in reason_keys(c_nm)
    assert c_nm.needs_review and c_nm.band != "high"  # an AI raise is never bulk-confirmable
    assert report.columns_raised >= 1
    ai = next(ev for ev in c_nm.evidence if ev.ai)
    assert ai.source == "llm:fake:1b" and not ai.hard and ai.params["model"] == "fake:1b"


def test_ai_can_never_lower_a_category() -> None:
    profiles = [col("remarks", [], data_type="text"), col("fld_q", [])]
    rules = by_key(classify_columns(profiles))
    assert rules["remarks"].pdpl_category == "personal" and rules["remarks"].band != "high"
    provider = FakeProvider(echo_answer(default=("internal_reference", "non_personal", [])))
    decisions, _ = classify_hybrid(profiles, ClassificationContext(), plan(provider))
    got = by_key(decisions)
    assert got["remarks"].pdpl_category == "personal"
    assert "referee.ai_lower_ignored" in reason_keys(got["remarks"])
    # No rule signal at all: an AI "non-personal" cannot undercut the safe default either.
    assert got["fld_q"].pdpl_category == "personal"
    assert "referee.ai_lower_ignored" in reason_keys(got["fld_q"])


def test_ai_never_lowers_flags_or_ndmo() -> None:
    profiles = [col("hwyh", NIDS, data_type="varchar(10)")]
    rules = classify_columns(profiles)[0]
    assert rules.ndmo_level == "secret" and "official_id" in rules.special_flags
    provider = FakeProvider(echo_answer(default=("full_name", "personal", [])))
    decided, _ = classify_hybrid(profiles, ClassificationContext(), plan(provider, mode="all"))
    assert decided[0].ndmo_level == "secret" and "official_id" in decided[0].special_flags


def test_answer_category_reads_the_stated_category_with_a_sensitive_floor() -> None:
    label = p.ColumnAiLabel("c", "free_text_personal", "non_personal", (), "public", "", "", "")
    assert answer_category(label) == "non_personal"
    assert answer_category(label, "type") == "personal"
    assert answer_category(label, "max") == "personal"
    sensitive = p.ColumnAiLabel("c", "medication", "personal", (), "secret", "", "", "")
    assert answer_category(sensitive) == "sensitive"
    evidence = ai_evidence(label, "m", 0.6)
    assert evidence is not None and evidence.category == "non_personal"  # not a type vote
    assert (
        ai_evidence(p.ColumnAiLabel("c", "unknown", "personal", (), "", "", "", ""), "m", 0.6)
        is None
    )


# ------------------------------------------------------------------ selective invocation
def test_selective_invocation_skips_high_band_and_corrected_columns() -> None:
    profiles = [
        col("hwyh", NIDS, data_type="varchar(10)"),  # checksum + name: high band
        col("remarks", [], data_type="text"),
        col("fld_7", [], fingerprint="fp-7"),
    ]
    memo = CorrectionMemo("internal_reference", "non_personal", (), "confidential", "checked")
    context = ClassificationContext(corrections={"fp-7": memo})
    assert by_key(classify_columns(profiles, context))["hwyh"].band == "high"

    selective = FakeProvider()
    _, report = classify_hybrid(profiles, context, plan(selective))
    sent = [name for r in selective.requests for name in columns_in(r["schema"])]
    assert sent == ["remarks"] and report.columns_selected == 1

    everything = FakeProvider()
    classify_hybrid(profiles, context, plan(everything, mode="all"))
    sent = [name for r in everything.requests for name in columns_in(r["schema"])]
    assert sorted(sent) == ["hwyh", "remarks"]  # a specialist's correction is never sent


def test_batches_are_per_table_and_capped() -> None:
    profiles = [col(f"a{i}", [], table="alpha") for i in range(14)]
    profiles += [col(f"b{i}", [], table="beta") for i in range(3)]
    provider = FakeProvider()
    classify_hybrid(profiles, ClassificationContext(), plan(provider, batch_size=10))
    sizes = sorted(len(columns_in(r["schema"])) for r in provider.requests)
    assert sizes == [3, 4, 10]
    for request in provider.requests:
        tables = {n[0] for n in columns_in(request["schema"])}
        assert len(tables) == 1


# ------------------------------------------------------------------ agreement band (Phase 5)
def test_model_agreement_never_reaches_high_without_an_agreement_band() -> None:
    profiles = [col("full_name", [])]
    assert classify_columns(profiles)[0].band == "review"  # the name alone: single source
    provider = FakeProvider(echo_answer(default=("full_name", "personal", [])))
    decided, _ = classify_hybrid(profiles, ClassificationContext(), plan(provider))
    assert decided[0].band == "review" and decided[0].needs_review


def test_agreement_band_makes_agreeing_columns_eligible_for_bulk_confirmation() -> None:
    profiles = [col("full_name", []), col("email", [])]
    provider = FakeProvider(
        echo_answer(
            {"full_name": ("full_name", "personal", []), "email": ("phone", "personal", [])}
        )
    )
    band = AgreementBand(min_certainty=0.0, match="type")
    decided = by_key(
        classify_hybrid(profiles, ClassificationContext(), plan(provider, agreement_band=band))[0]
    )
    assert decided["full_name"].band == "high" and not decided["full_name"].needs_review
    assert "ai_agreement_high" in reason_keys(decided["full_name"])
    assert decided["email"].band == "review"  # same category, another type: not with match=type
    loose = AgreementBand(min_certainty=0.0, match="category")
    decided = by_key(
        classify_hybrid(profiles, ClassificationContext(), plan(provider, agreement_band=loose))[0]
    )
    assert decided["email"].band == "high"
    strict = AgreementBand(min_certainty=1.01)
    decided = by_key(
        classify_hybrid(profiles, ClassificationContext(), plan(provider, agreement_band=strict))[0]
    )
    assert decided["full_name"].band == "review"  # below the band's certainty threshold


def test_agreement_band_never_applies_to_an_ai_raise_or_the_safe_default() -> None:
    profiles = [col("remarks", [], data_type="text"), col("fld_q", [])]
    provider = FakeProvider(
        echo_answer(
            {
                "remarks": ("health_condition", "sensitive", ["health"]),
                "fld_q": ("username_or_account", "personal", []),
            }
        )
    )
    band = AgreementBand(min_certainty=0.0, match="category")
    decided = by_key(
        classify_hybrid(profiles, ClassificationContext(), plan(provider, agreement_band=band))[0]
    )
    assert decided["remarks"].pdpl_category == "sensitive" and decided["remarks"].band != "high"
    assert decided["fld_q"].band != "high"  # no rule evidence: the safe default stays in review


def test_agreement_band_is_read_from_the_model_artifact(tmp_path: Path) -> None:
    artifact = cal.ModelCalibration(
        model="ft:7b",
        x=[0.0, 1.0],
        y=[0.4, 0.9],
        n_samples=10,
        ai_strength=0.5,
        prompt_version=p.PROMPT_VERSION,
    )
    cal.save_artifact(artifact, tmp_path)
    assert cal.agreement_band_for("ft:7b", tmp_path) is None
    artifact.agreement_band = cal.AgreementBandSpec(min_certainty=0.8, match="type")
    cal.save_artifact(artifact, tmp_path)
    assert cal.agreement_band_for("ft:7b", tmp_path) == AgreementBand(0.8, "type")


# ------------------------------------------------------------------ calibration per model
def test_calibrator_is_selected_for_the_active_model(tmp_path: Path) -> None:
    assert cal.calibrator_for(None).calibrated  # rules artifact ships with the module
    assert cal.calibrated_for(None) == "rules"
    unknown = cal.calibrator_for("no-such-model:1b", tmp_path)
    assert isinstance(unknown, DefaultCalibrator) and not unknown.calibrated
    assert cal.calibrated_for("no-such-model:1b", tmp_path) is None
    assert cal.strength_for("qwen3:8b", tmp_path) == cal.DEFAULT_STRENGTHS["qwen3:8b"]

    artifact = cal.ModelCalibration(
        model="org/Model:7b",
        x=[0.0, 1.0],
        y=[0.4, 0.9],
        n_samples=10,
        ai_strength=0.45,
        category_policy="type",
        prompt_version=p.PROMPT_VERSION,
    )
    path = cal.save_artifact(artifact, tmp_path)
    assert path.name == "org_model_7b.json"
    chosen = cal.calibrator_for("org/Model:7b", tmp_path)
    assert isinstance(chosen, IsotonicCalibrator) and "org/Model:7b" in chosen.name
    assert cal.strength_for("org/Model:7b", tmp_path) == 0.45
    assert cal.policy_for("org/Model:7b", tmp_path) == "type"
    assert cal.policy_for("no-such-model:1b", tmp_path) == "stated"
    assert cal.calibrated_for("org/Model:7b", tmp_path) == "org/Model:7b"
    assert cal.fitted_models(tmp_path) == ["org/Model:7b"]

    stale = artifact.model_copy(update={"model": "old:1b", "prompt_version": "v0"})
    cal.save_artifact(stale, tmp_path)
    assert isinstance(cal.calibrator_for("old:1b", tmp_path), DefaultCalibrator)


def test_shipped_calibrators_match_the_prompt_contract() -> None:
    for path in cal.ARTIFACT_DIR.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        artifact = cal.ModelCalibration.model_validate(data)
        assert artifact.prompt_version == p.PROMPT_VERSION, path.name
        assert not {"gold_test", "shifa_clinic", "masar_fintech"} & set(artifact.fitted_on)


def test_hybrid_reports_the_model_calibrator() -> None:
    provider = FakeProvider(echo_answer(default=("full_name", "personal", [])))
    profiles = [col("remarks", [], data_type="text")]
    decided, report = classify_hybrid(profiles, ClassificationContext(), plan(provider))
    assert report.status == "ok" and report.calibrator == "default" and not report.calibrated
    assert not decided[0].calibrated


# ------------------------------------------------------------------ the real Ollama request
def test_ollama_request_uses_the_schema_temperature_zero_and_masked_prompt() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        answer = echo_answer()("", None, body["format"])
        return httpx.Response(200, json={"message": {"content": json.dumps(answer)}})

    provider = OllamaProvider("http://ollama.test", transport=httpx.MockTransport(handler))
    labeler = ProviderLabeler(provider, "qwen3:8b", timeout_s=5)
    labels = labeler.label(
        p.TableContext("customers"), [p.ColumnInput("jawal", "text", values=tuple(PHONES))]
    )
    assert labels[0].column == "jawal"
    body = seen[0]
    assert body["model"] == "qwen3:8b" and body["options"]["temperature"] == 0
    assert body["format"]["properties"]["columns"]["minItems"] == 1
    assert body["messages"][0]["role"] == "system"
    assert not any(phone in json.dumps(body) for phone in PHONES)


def test_domain_drafts_keep_only_fields_in_the_right_language() -> None:
    from app.modules.discovery.ai.domains import in_language, merge_draft

    assert in_language("Customer contact data in crm.customers.", "en")
    assert not in_language("بيانات الاتصال بالعملاء", "en")
    assert in_language("بيانات الاتصال في crm.customers و hr.employees", "ar")
    assert not in_language("Customer contact data", "ar")
    template = {
        s: {"en": f"T {s}", "ar": f"ق {s}"}
        for s in ("meaning", "contents", "boundaries", "relations")
    }
    draft = {
        "meaning": {"en": "Who a person is.", "ar": "من هو الشخص."},
        "contents": {"en": "عناصر في جداول", "ar": "عناصر في جداول"},  # Arabic in the English field
        "boundaries": {"en": "", "ar": ""},
        "relations": {"en": "Linked to contact.", "ar": "Linked to contact."},
    }
    merged, kept = merge_draft(draft, template)
    assert kept == 4
    assert merged["meaning"] == {"en": "Who a person is.", "ar": "من هو الشخص."}
    assert merged["contents"] == {"en": "T contents", "ar": "عناصر في جداول"}
    assert merged["boundaries"] == {"en": "T boundaries", "ar": "ق boundaries"}
    assert merged["relations"] == {"en": "Linked to contact.", "ar": "ق relations"}


def test_classifier_default_falls_back_when_the_fine_tuned_model_is_missing() -> None:
    from app.modules.discovery.ai.runtime import _with_fallback
    from app.modules.discovery.ai.tasks import (
        ALLAM_FT_MODEL,
        CLASSIFY_COLUMN,
        CLASSIFY_DEFAULT_MODEL,
        DEFAULT_MODEL,
        DESCRIBE_DEFAULT_MODEL,
        DESCRIBE_DOMAIN,
    )

    assert CLASSIFY_COLUMN.default_model == CLASSIFY_DEFAULT_MODEL
    assert DESCRIBE_DOMAIN.default_model == DESCRIBE_DEFAULT_MODEL == "qwen3:8b"
    every = {CLASSIFY_DEFAULT_MODEL, ALLAM_FT_MODEL, DEFAULT_MODEL}
    assert _with_fallback(CLASSIFY_DEFAULT_MODEL, every, explicit=False) == CLASSIFY_DEFAULT_MODEL
    fallbacks = {ALLAM_FT_MODEL, DEFAULT_MODEL}
    assert _with_fallback(CLASSIFY_DEFAULT_MODEL, fallbacks, explicit=False) == ALLAM_FT_MODEL
    assert _with_fallback(CLASSIFY_DEFAULT_MODEL, {DEFAULT_MODEL}, explicit=False) == DEFAULT_MODEL
    assert _with_fallback(CLASSIFY_DEFAULT_MODEL, {DEFAULT_MODEL}, explicit=True) is None
    assert _with_fallback(CLASSIFY_DEFAULT_MODEL, set(), explicit=False) is None
    assert _with_fallback("qwen3:8b", {DEFAULT_MODEL}, explicit=False) is None
