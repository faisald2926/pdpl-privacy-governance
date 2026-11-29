"""AI note drafting without a database: refs, facts, guards, template and the model path."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.ai.providers import NullProvider
from app.core.ai.service import AiService
from app.core.contracts.common import ModuleStatus
from app.core.i18n import l10n
from app.core.module_spec import ModuleSpec, NoteTargetSpec
from app.core.notes import templates
from app.core.notes.drafting import NOTES_DRAFT, DraftLlm, draft_note, template_result
from app.core.notes.facts import (
    DraftFacts,
    catalog_domain,
    catalog_source,
    catalog_table,
    normalize_number,
    risk_activity,
    risk_assessment,
)
from app.core.notes.guards import GuardReport, NameIndex, check_sentence, guard_text
from app.core.notes.refs import InvalidRefError, ObjectRef
from tests.notes import fakes

REPO = Path(__file__).resolve().parents[3]


def _ai(answer: object) -> tuple[AiService, fakes.ScriptedProvider]:
    provider = fakes.ScriptedProvider(answer)  # type: ignore[arg-type]
    return AiService(provider, models={}, timeout_s=5), provider


def _all_facts() -> list[DraftFacts]:
    catalog, risk = fakes.FakeExplore(), fakes.FakeRisk()
    return [
        catalog_table(catalog, fakes.CUSTOMERS, None),
        catalog_table(catalog, fakes.ORDERS, None),
        catalog_table(catalog, fakes.LOYALTY, None),
        catalog_domain(catalog, "d-customers", None),
        catalog_source(catalog, fakes.PUBLIC, None),
        risk_activity(risk, fakes.ACTIVITY.id),
        risk_assessment(risk, fakes.ASSESSMENT.id),
    ]


# ------------------------------------------------------------------ refs


def test_refs_parse_and_print() -> None:
    ref = ObjectRef.parse("discovery:table:6f1c-22")
    assert (ref.module, ref.kind, ref.object_id) == ("discovery", "table", "6f1c-22")
    assert str(ref) == "discovery:table:6f1c-22"
    assert ObjectRef.parse("discovery:domain:src:customers").object_id == "src:customers"
    for bad in ("discovery:table", "Discovery:table:1", "discovery::1", "x:table:1", "a:b:c d"):
        with pytest.raises(InvalidRefError):
            ObjectRef.parse(bad)


def test_module_spec_validates_note_targets() -> None:
    def spec(**targets: NoteTargetSpec) -> ModuleSpec:
        return ModuleSpec(
            key="gamma",
            name=l10n("G", "ج"),
            description=l10n("G", "ج"),
            order=1,
            status=lambda _ctx: ModuleStatus.ready(),
            note_targets=targets,
        )

    assert spec(table=NoteTargetSpec("gamma.read", "gamma.write")).note_targets
    with pytest.raises(ValueError, match="kind"):
        spec(**{"Bad-Kind": NoteTargetSpec("gamma.read", "gamma.write")})
    with pytest.raises(ValueError, match="bad"):
        spec(table=NoteTargetSpec("read", "gamma.write"))


# ------------------------------------------------------------------ facts


def test_table_facts_hold_names_and_numbers_but_no_values() -> None:
    facts = catalog_table(fakes.FakeExplore(), fakes.CUSTOMERS, None)
    assert {"customers", "public.customers", "national_id", "orders", "Rawabi Retail"} <= (
        facts.names
    )
    assert {"1200", "4", "3", "1", "2", "80"} <= facts.numbers
    assert "Relationships (1):" in facts.sheet
    assert "masked" not in facts.sheet.casefold()
    assert all("quality" not in c and "reasons" not in c for c in facts.data["columns"])


def test_hidden_objects_have_no_facts() -> None:
    from app.core.notes.facts import FactsUnavailableError

    with pytest.raises(FactsUnavailableError):
        catalog_table(fakes.FakeExplore(), fakes.VAULT, frozenset({"auditor"}))
    assert catalog_table(fakes.FakeExplore(), fakes.VAULT, frozenset({"privacy_officer"}))


def test_unconfirmed_ai_facts_are_not_facts() -> None:
    activity = fakes.ACTIVITY.model_copy(
        update={"fact_basis": {"retention.period_months": "ai_suggested", "profiling": "x" * 40}}
    )

    class Risk(fakes.FakeRisk):
        def activity(self, activity_id: str) -> fakes.ActivityRef | None:
            return activity

    facts = risk_activity(Risk(), activity.id)
    assert "retention.period_months: 24" not in facts.sheet
    assert "Unconfirmed AI suggestions (not facts yet): retention.period_months" in facts.sheet
    assert "- profiling: True\n" in facts.sheet + "\n"  # an odd basis value is not shown
    assert "24" not in facts.numbers


def test_number_normalisation() -> None:
    assert normalize_number("1,200") == normalize_number("١٢٠٠") == "1200"
    assert normalize_number("1200.0") == "1200"
    assert normalize_number("0.50") == "0.5"


# ------------------------------------------------------------------ guards

NAMES = NameIndex(["customers", "public.customers", "national_id", "Rawabi Retail", "orders"])
NUMBERS = frozenset({"1200", "3"})


@pytest.mark.parametrize(
    ("sentence", "reason"),
    [
        ("The customers table has 1200 rows.", None),
        ("يضم الجدول customers ١٢٠٠ صف.", None),
        ("The customers table has 1,200 rows.", None),
        ("It holds 3 personal columns.", None),
        ("About 58% of the columns are personal.", "unsupported_number"),
        ("The payments table links to it.", "unsupported_name"),
        ("The column card_pan is sensitive.", "unsupported_name"),
        ('It is called "Loyalty Archive".', "unsupported_name"),
        ("يرتبط بالجدول invoices.", "unsupported_name"),
        ("This table is compliant with the PDPL.", "legal_conclusion"),
        ("Processing is in compliance with the law.", "legal_conclusion"),
        ("The safeguard adds periodic compliance checks.", None),
        ("Processing here is lawful.", "legal_conclusion"),
        ("المعالجة متوافقة مع النظام.", "legal_conclusion"),
        ("المعالجة مشروعة.", "legal_conclusion"),
        ("The legal basis is consent.", "legal_conclusion"),
        ("What is the legal basis?", None),
        ("Values look like ahmed@example.com.", "sample_value"),
        ("Values look like 9999-9999.", "sample_value"),
        ("One ID is 1012345678.", "sample_value"),
        ("يقع في نظامين مختلفين.", None),
        ("See e.g. the national_id column.", None),
    ],
)
def test_check_sentence(sentence: str, reason: str | None) -> None:
    assert check_sentence(sentence, NAMES, NUMBERS) == reason


def test_guard_text_counts_what_it_drops() -> None:
    report = GuardReport()
    kept = guard_text(
        "The customers table has 1200 rows. It is compliant. It has 7 copies.",
        NAMES,
        NUMBERS,
        report,
    )
    assert kept == "The customers table has 1200 rows."
    assert report.as_dict() == {
        "checked": 3,
        "dropped": {"legal_conclusion": 1, "unsupported_number": 1},
    }


# ------------------------------------------------------------------ template


@pytest.mark.parametrize("facts", _all_facts(), ids=lambda f: f.facts_key)
def test_template_always_passes_the_guards(facts: DraftFacts) -> None:
    names, numbers = NameIndex(facts.names), facts.numbers
    for lang in ("ar", "en"):
        parts = templates.sections(facts, lang)
        assert parts["about"]
        for text in [parts["about"], *parts["points"], *parts["questions"]]:
            report = GuardReport()
            guard_text(text, names, numbers, report, lang=lang)
            assert report.dropped_total == 0, (lang, text, report.as_dict())


def test_each_half_must_be_in_its_language() -> None:
    report = GuardReport()
    kept = guard_text(
        "The customers table holds 3 personal columns. يضم الجدول customers ثلاثة أعمدة.",
        NAMES,
        NUMBERS,
        report,
        lang="ar",
    )
    assert kept == "يضم الجدول customers ثلاثة أعمدة."
    assert report.dropped == {"wrong_language": 1}
    report = GuardReport()
    assert guard_text("1. The customers table.", NAMES, NUMBERS, report, lang="en") == (
        "The customers table."
    )


def test_an_arabic_half_in_english_falls_back_to_the_template() -> None:
    answer = {**fakes.GOOD_ANSWER, "about_ar": "This table holds customer records."}
    ai, _ = _ai(answer)
    result = draft_note(catalog_table(fakes.FakeExplore(), fakes.CUSTOMERS, None), ai)
    assert (result.generator, result.fallback_reason) == ("template", "guard_rejected")
    assert result.guard.dropped["wrong_language"] == 1


def test_template_labels_match_the_taxonomy() -> None:
    taxonomy = json.loads(
        (REPO / "data" / "taxonomy" / "classification-taxonomy.json").read_text(encoding="utf-8")
    )
    for group, ours in (("pdpl_categories", templates.PDPL), ("ndmo_levels", templates.NDMO)):
        theirs = {i["key"]: {"en": i["en"], "ar": i["ar"]} for i in taxonomy[group]}
        assert ours == theirs


def test_template_note_is_bilingual_and_marked() -> None:
    result = template_result(catalog_table(fakes.FakeExplore(), fakes.CUSTOMERS, None), "x")
    arabic, english = result.body.split("\n\n---\n\n")
    assert arabic.startswith("**ما يحتويه**")
    assert english.startswith("**What it holds**")
    assert "health_notes" in english
    assert result.generator == "template"
    assert result.model is None
    assert result.fallback_reason == "x"


# ------------------------------------------------------------------ model path


def test_schema_is_inline_and_bounded() -> None:
    schema = NOTES_DRAFT.json_schema
    text = json.dumps(schema)
    assert "$ref" not in text
    assert "$defs" not in text
    assert schema["properties"]["privacy_points_en"]["maxItems"] == 4
    assert schema["properties"]["open_questions_ar"]["maxItems"] == 3
    assert NOTES_DRAFT.default_model == "qwen3:8b"
    assert NOTES_DRAFT.core


def test_model_draft_keeps_supported_sentences_only() -> None:
    ai, provider = _ai(fakes.GOOD_ANSWER)
    facts = catalog_table(fakes.FakeExplore(), fakes.CUSTOMERS, None)
    result = draft_note(facts, ai)
    assert result.generator == "model"
    assert result.model == "qwen3:8b"
    assert result.fallback_reason is None
    assert "payments_archive" not in result.body
    assert "legal basis" in result.body  # a question may ask about it
    assert result.guard.dropped == {"unsupported_name": 1}
    # The model saw the fact sheet only: names and counts, never a value.
    call = provider.calls[0]
    assert call["task"] == "notes.draft"
    assert "customers" in call["prompt"]
    assert call["schema"] == DraftLlm.model_json_schema()


def test_bad_model_answer_falls_back_to_the_template() -> None:
    ai, _ = _ai(fakes.BAD_ANSWER)
    result = draft_note(catalog_table(fakes.FakeExplore(), fakes.CUSTOMERS, None), ai)
    assert result.generator == "template"
    assert result.fallback_reason == "guard_rejected"
    assert result.model == "qwen3:8b"  # the model that was tried
    assert result.guard.dropped["legal_conclusion"] == 2
    assert "compliant" not in result.body


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (fakes.UNAVAILABLE, "ai_timeout"),
        (fakes.INVALID, "ai_invalid_output"),
        ({}, "ai_invalid_output"),
    ],
)
def test_model_failures_fall_back_with_the_reason(answer: object, reason: str) -> None:
    ai, _ = _ai(answer)
    result = draft_note(risk_activity(fakes.FakeRisk(), fakes.ACTIVITY.id), ai)
    assert (result.generator, result.fallback_reason) == ("template", reason)
    assert "**ما يقوم به**" in result.body


def test_ai_off_uses_the_template() -> None:
    off = AiService(NullProvider(), models={}, timeout_s=5)
    for ai in (off, None):
        result = draft_note(catalog_source(fakes.FakeExplore(), fakes.PUBLIC, None), ai)
        assert (result.generator, result.fallback_reason) == ("template", "ai_disabled")


def test_model_choice_comes_from_the_settings() -> None:
    provider = fakes.ScriptedProvider(fakes.GOOD_ANSWER)
    ai = AiService(provider, models={"notes.draft": "qwen3:8b"}, timeout_s=5)
    result = draft_note(catalog_table(fakes.FakeExplore(), fakes.CUSTOMERS, None), ai)
    assert result.model == "qwen3:8b"
    assert provider.calls[0]["model"] == "qwen3:8b"


def test_names_may_be_named_by_their_tail() -> None:
    names = NameIndex(["Rawabi Retail.support.tickets.body"])
    assert check_sentence("Sensitive: Rawabi Retail.support.tickets.body.", names, NUMBERS) is None
    assert check_sentence("It reads support.tickets.body daily.", names, NUMBERS) is None
    unknown = check_sentence("It reads support.tickets.subject daily.", names, NUMBERS)
    assert unknown == "unsupported_name"


def test_template_leaves_out_declared_text_with_legal_wording() -> None:
    purpose = l10n("Marketing, in compliance with the law.", "تسويق متوافق مع النظام.")
    activity = fakes.ACTIVITY.model_copy(update={"purpose": purpose})

    class Risk(fakes.FakeRisk):
        def activity(self, activity_id: str) -> fakes.ActivityRef | None:
            return activity

    result = template_result(risk_activity(Risk(), activity.id), "x")
    assert "compliance" not in result.body
    assert "متوافق" not in result.body


def test_free_text_is_masked_before_the_model_sees_it() -> None:
    from app.core.notes.drafting import mask_free_text

    text = (
        "Owner: sara@example.com, mobile 0551234567, IBAN SA0380000000608010167519, "
        "ID ١٠١٢٣٤٥٦٧٨. 350,000 customers since 2026-11-26 10:44; 23 columns."
    )
    masked = mask_free_text(text)
    for value in ("sara@example.com", "0551234567", "SA0380000000608010167519", "1012345678"):
        assert value not in masked
    for tag in ("[EMAIL]", "[PHONE]", "[IBAN]", "[NUMBER]"):
        assert tag in masked
    assert "[NUMBER]" in masked
    assert "350,000 customers since 2026-11-26 10:44; 23 columns." in masked
