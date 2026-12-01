"""verify.py must pass on the real rules and fail on each kind of corruption."""

import copy

import pytest

import verify
from conftest import REPO, sources_present
from verify import Library, Report


@pytest.fixture()
def fresh() -> Library:
    return Library(REPO)


def _failed_groups(check, lib, *args) -> int:
    report = Report()
    check(lib, report, *args)
    return report.failed


def test_full_verification_passes(lib):
    allow_missing = not sources_present(lib)
    assert verify.run(allow_missing=allow_missing, show_counts=False) == 0


def test_missing_article_is_detected(fresh):
    if not sources_present(fresh):
        pytest.skip("official texts not present locally")
    fresh.risk_rules["dpia_triggers"][0]["related_articles"] = ["IR Art. 25(9)"]
    assert _failed_groups(verify.check_articles, fresh, False) == 1


AR_PDPL = "المادة الحادية والثلاثون\nمقدمة:\n1- أولى\n2- ثانية:\nأ- بند\nب- بند\nالمادة الثانية والثلاثون\nنص.\n"
EN_PDPL = "Article 31\nIntro:\n1- one\n2- two:\nA. item\nB. item\n3- three\nArticle 32\nText.\n"


def test_reference_resolves_in_the_arabic_text_and_the_english_translation(fresh):
    fresh._texts.update({"pdpl-ar": (AR_PDPL, "extract"), "pdpl-en": (EN_PDPL, "extract")})
    report = Report()
    located, problem = verify.resolve_reference(fresh, "PDPL Art. 31(2)(b)", "pdpl-ar", report, False)
    assert problem is None
    assert set(located) == {"pdpl-ar", "pdpl-en"}
    assert located["pdpl-ar"].startswith("ب- بند")
    # the English has a paragraph (3) the Arabic does not: reported, never silently accepted
    located, problem = verify.resolve_reference(fresh, "PDPL Art. 31(3)", "pdpl-ar", report, False)
    assert not located
    assert "numbering differs" in problem and "not in pdpl-ar" in problem
    # a whole-article reference resolves; the different paragraph layout is printed as a note
    assert report.notes and "PDPL Art. 31" in report.notes[0]


@pytest.mark.parametrize(("prefix", "source_id"), [("PDPL ", "pdpl-ar"), ("IR ", "ir-ar")])
def test_citations_name_the_authoritative_arabic_text(lib, prefix, source_id):
    cited = [item["citation"] for _, item in verify._cited_items(lib) if isinstance(item.get("citation"), dict)]
    of_prefix = [c for c in cited if c["article"].startswith(prefix)]
    assert of_prefix
    assert {c["source_id"] for c in of_prefix} == {source_id}


def test_an_official_text_that_cannot_be_read_fails_even_when_missing_files_are_allowed(fresh):
    fresh._texts["ir-ar"] = (None, "unreadable: page 3: unrecognised characters ['U+FFFD']")
    located, problem = verify.resolve_reference(fresh, "IR Art. 25(1)(a)", "ir-ar", Report(), True)
    assert not located
    assert "unreadable" in problem


def test_citing_the_translation_while_the_arabic_text_is_in_force_is_detected(fresh):
    fresh.risk_rules["severity"]["floors"][0]["citation"] = {"source_id": "pdpl-en", "article": "PDPL Art. 1(11)"}
    assert _failed_groups(verify.check_articles, fresh, True) == 1


def test_web_page_extract_hash_mismatch_is_detected(fresh):
    if not sources_present(fresh):
        pytest.skip("official texts not present locally")
    fresh.sources["pdpl-ar"]["sha256"] = "0" * 64
    assert _failed_groups(verify.check_sources, fresh, False) == 1


def test_rule_citing_a_draft_is_detected(fresh):
    fresh.risk_rules["dpia_triggers"][0]["citation"] = {"source_id": "ir-draft-2026-10", "article": "IR Art. 25(1)(a)"}
    assert _failed_groups(verify.check_articles, fresh, True) == 1


def test_rule_citing_a_superseded_source_is_detected(fresh):
    fresh.risk_rules["dpia_triggers"][0]["citation"] = {"source_id": "tr-2023-en", "article": "IR Art. 25(1)(a)"}
    assert _failed_groups(verify.check_articles, fresh, True) == 1


def test_unknown_risk_field_is_detected(fresh):
    fresh.risk_rules["likelihood"]["factors"][0]["condition"] = {"var": "no_such_fact"}
    assert _failed_groups(verify.check_fields, fresh) == 1


def test_hash_mismatch_is_detected(fresh):
    if not sources_present(fresh):
        pytest.skip("official PDFs not present locally")
    fresh.sources["pdpl-en"]["sha256"] = "0" * 64
    assert _failed_groups(verify.check_sources, fresh, False) == 1


def test_duplicate_rule_id_is_detected(fresh):
    fresh.risk_rules["mitigations"][1]["id"] = fresh.risk_rules["mitigations"][0]["id"]
    assert _failed_groups(verify.check_integrity, fresh) == 1


def test_taxonomy_drift_is_detected(fresh):
    fresh.facts_schema = copy.deepcopy(fresh.facts_schema)
    flags = fresh.facts_schema["properties"]["data_categories"]["items"]["properties"]["flags"]["items"]["enum"]
    flags.append("made_up_flag")
    assert _failed_groups(verify.check_integrity, fresh) == 1


def test_schema_violation_is_detected(fresh):
    fresh.risk_rules = copy.deepcopy(fresh.risk_rules)
    fresh.risk_rules["version"] = "one"
    assert _failed_groups(verify.check_schemas, fresh) == 1


def test_unknown_trigger_in_scenario_is_detected(fresh):
    _, doc = fresh.scenarios[0]
    doc["expected_dpia_triggers"].append("DPIA-T99")
    assert _failed_groups(verify.check_scenarios, fresh) == 1


def test_clean_clone_without_official_files(tmp_path):
    """In a clean clone (PDFs and extracts are gitignored) the verifier fails unless told to skip them."""
    import shutil

    for sub in ("data/legal", "data/scenarios", "data/taxonomy"):
        shutil.copytree(REPO / sub, tmp_path / sub, ignore=shutil.ignore_patterns(".venv", "__pycache__", ".pytest_cache"))
    assert verify.run(allow_missing=False, repo=tmp_path, show_counts=False) == 1
    assert verify.run(allow_missing=True, repo=tmp_path, show_counts=False) == 0


def test_acceptance_cases_are_covered(lib):
    assert {d.get("acceptance_case") for _, d in lib.scenarios} >= verify.ACCEPTANCE_CASES
