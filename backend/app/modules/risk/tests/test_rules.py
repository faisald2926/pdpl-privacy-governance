"""Packaged rules: equal to the canonical files, validated at startup, invalid rules rejected."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, get_args

import pytest
import yaml

from app.modules.risk import facts as facts_module
from app.modules.risk.citations import SOURCES_PATH
from app.modules.risk.rules import (
    FACTS_SCHEMA_PATH,
    RULES_PATH,
    TAXONOMY_PATH,
    RulesError,
    active_rules,
    facts_schema,
    load_rules,
    parse_rules,
)
from app.modules.risk.taxonomy import SENSITIVE_FLAGS, taxonomy
from app.modules.risk.tests.conftest import REPO_ROOT

CANONICAL = {
    RULES_PATH: REPO_ROOT / "data" / "legal" / "risk-rules.yaml",
    FACTS_SCHEMA_PATH: REPO_ROOT / "data" / "legal" / "risk-facts.schema.json",
    TAXONOMY_PATH: REPO_ROOT / "data" / "taxonomy" / "classification-taxonomy.json",
    SOURCES_PATH: REPO_ROOT / "data" / "legal" / "sources.json",
}


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


@pytest.mark.parametrize("copy_path", list(CANONICAL), ids=lambda p: p.name)
def test_packaged_copy_equals_canonical_file(copy_path: Path) -> None:
    assert _text(copy_path) == _text(CANONICAL[copy_path]), (
        f"{copy_path.name} drifted from {CANONICAL[copy_path]}: copy the canonical file again"
    )


def test_packaged_rules_are_valid() -> None:
    rules = active_rules()
    assert rules.version
    assert len(rules.dpia_triggers) == 7
    assert rules.large_volume_threshold == 100000
    assert {f.path for f in rules.required_facts} >= {"purpose", "legal_basis", "recipients"}


def _document() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))
    return copy.deepcopy(data)


def _problems(document: dict[str, Any]) -> list[str]:
    with pytest.raises(RulesError) as caught:
        parse_rules(document, facts_schema())
    return caught.value.problems


def test_unknown_operator_is_rejected() -> None:
    doc = _document()
    doc["dpia_triggers"][0]["condition"] = {"regex": [{"var": "purpose"}, ".*"]}
    assert any("operator not allowed" in p for p in _problems(doc))


def test_unknown_fact_field_is_rejected() -> None:
    doc = _document()
    doc["severity"]["floors"][0]["condition"] = {"var": "derived.not_a_field"}
    assert any("derived.not_a_field" in p for p in _problems(doc))


def test_computed_field_only_after_inherent() -> None:
    doc = _document()
    doc["dpia_triggers"][0]["condition"] = {"var": "computed.inherent_level"}
    assert any("computed.inherent_level" in p for p in _problems(doc))


def test_duplicate_ids_are_rejected() -> None:
    doc = _document()
    doc["likelihood"]["factors"][1]["id"] = doc["likelihood"]["factors"][0]["id"]
    assert any("duplicate rule id" in p for p in _problems(doc))


def test_incomplete_matrix_is_rejected() -> None:
    doc = _document()
    del doc["matrix"]["rows"]["3"]["4"]
    assert any("matrix" in p for p in _problems(doc))


def test_bad_matrix_level_and_typo_keys_are_rejected() -> None:
    doc = _document()
    doc["matrix"]["rows"]["1"]["1"] = "tiny"
    doc["mitigations"][0]["reduce"] = "likelihood_points"  # typo of `reduces`
    problems = _problems(doc)
    assert any("matrix" in p for p in problems)
    assert any("reduce" in p for p in problems)


def test_unknown_required_fact_is_rejected() -> None:
    doc = _document()
    doc["required_facts"].append(
        {"path": "favourite_colour", "citation": "platform_proposed", "en": "x", "ar": "x"}
    )
    assert any("favourite_colour" in p for p in _problems(doc))


def test_unreadable_rules_file_fails_fast(tmp_path: Path) -> None:
    broken = tmp_path / "risk-rules.yaml"
    broken.write_text("version: [unclosed", encoding="utf-8")
    with pytest.raises(RulesError):
        load_rules(broken)


def test_facts_model_matches_schema() -> None:
    """The typed form model covers exactly the schema's answerable properties and enums."""
    schema = json.loads(FACTS_SCHEMA_PATH.read_text(encoding="utf-8"))
    props = schema["properties"]
    record = set(facts_module.RECORD_FACTS)
    answerable = {k for k in props if k not in ("derived", "computed")} - record
    assert set(facts_module.FORM_FACTS) == answerable
    assert set(facts_module.FactsIn.model_fields) == answerable

    def enum(name: str) -> set[str]:
        return {v for v in props[name]["enum"] if v is not None}

    assert set(get_args(facts_module.PurposeCategory)) == enum("purpose_category")
    assert set(get_args(facts_module.LegalBasis)) == enum("legal_basis")
    assert set(get_args(facts_module.AccessScope)) == enum("access_scope")
    assert set(get_args(facts_module.AutomatedDecisions)) == enum("automated_decisions")
    assert set(get_args(facts_module.SubjectCategory)) == set(
        props["data_subject_categories"]["items"]["enum"]
    )
    assert set(get_args(facts_module.CollectionSource)) == set(
        props["collection_sources"]["items"]["enum"]
    )
    assert set(get_args(facts_module.RecipientRole)) == set(
        props["recipients"]["items"]["properties"]["role"]["enum"]
    )
    flags = props["data_categories"]["items"]["properties"]["flags"]["items"]["enum"]
    assert set(get_args(facts_module.SpecialFlag)) == set(flags)


def test_sensitive_flags_exist_in_taxonomy() -> None:
    assert set(taxonomy().flags) >= SENSITIVE_FLAGS
