"""Citation labels (both UI languages) and links to the authoritative Arabic text."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.modules.risk.citations import citation_label, official_url, sources
from app.modules.risk.rules import CitationRef, active_rules
from app.modules.risk.tests.conftest import BASE

BOE_PDPL = "https://laws.boe.gov.sa/BoeLaws/Laws/LawDetails/b7cfae89-828e-4994-b167-adaa00e37188/1"
SDAIA_IR = (
    "https://sdaia.gov.sa/ar/SDAIA/about/Documents/"
    "ImplementingRegulationPersonalDataProtectionLawAr.pdf"
)
LAW = "نظام حماية البيانات الشخصية، المادة"
REG = "اللائحة التنفيذية، المادة"


@pytest.mark.parametrize(
    ("source_id", "article", "en", "ar"),
    [
        ("pdpl-ar", "PDPL Art. 31", "PDPL Art. 31", f"{LAW} 31"),
        ("pdpl-ar", "PDPL Art. 31(3)", "PDPL Art. 31(3)", f"{LAW} 31 (3)"),
        ("pdpl-ar", "PDPL Art. 1(11)", "PDPL Art. 1(11)", f"{LAW} 1 (11)"),
        ("ir-ar", "IR Art. 25(2)(a)", "IR Art. 25(2)(a)", "اللائحة التنفيذية، المادة 25 (2/أ)"),
        ("ir-ar", "IR Art. 25(1)(c)", "IR Art. 25(1)(c)", f"{REG} 25 (1/ج)"),
        ("ir-ar", "IR Art. 25(1)(e)", "IR Art. 25(1)(e)", f"{REG} 25 (1/هـ)"),
        ("ir-ar", "IR Art. 25(2)(f)", "IR Art. 25(2)(f)", f"{REG} 25 (2/و)"),
        (
            "ndmo-data-classification-policy-ar",
            "§ المبدأ الرابع",
            "NDMO Data Classification Policy § المبدأ الرابع",
            "سياسة تصنيف البيانات، المبدأ الرابع",
        ),
        ("unknown-source", "Some reference", "Some reference", "Some reference"),
    ],
)
def test_label_in_each_language(source_id: str, article: str, en: str, ar: str) -> None:
    label = citation_label(source_id, article)
    assert (label.en, label.ar) == (en, ar)


def test_links_go_to_the_authoritative_arabic_text() -> None:
    assert official_url("pdpl-ar") == BOE_PDPL
    assert official_url("pdpl-en") == BOE_PDPL  # a translation links to its Arabic original
    assert official_url("ir-ar") == SDAIA_IR
    assert official_url("ir-en") == SDAIA_IR
    assert sources()["ir-ar"]["official_url"] == SDAIA_IR
    assert official_url("no-such-source") is None


def _citations(node: Any) -> list[dict[str, Any]]:
    if isinstance(node, dict):
        found = [node] if {"source_id", "article"} <= node.keys() else []
        return found + [c for v in node.values() for c in _citations(v)]
    if isinstance(node, list):
        return [c for v in node for c in _citations(v)]
    return []


def test_every_rule_citation_is_labelled_and_linked() -> None:
    cited = _citations(active_rules().model_dump(mode="json"))
    assert len(cited) >= 40
    for c in cited:
        assert c["url"].startswith("https://"), c
        assert c["label"]["en"], c
        assert c["label"]["ar"], c
        if c["article"].startswith(("PDPL ", "IR ")):
            assert "المادة" in c["label"]["ar"], c
    for prefix, source_id, url in (("PDPL ", "pdpl-ar", BOE_PDPL), ("IR ", "ir-ar", SDAIA_IR)):
        of_prefix = [c for c in cited if c["article"].startswith(prefix)]
        assert of_prefix
        assert {c["source_id"] for c in of_prefix} == {source_id}  # the authoritative text is cited
        assert {c["url"] for c in of_prefix} == {url}


def test_serialized_citation_keeps_its_fields_and_adds_label_and_url() -> None:
    citation = CitationRef(source_id="pdpl-ar", article="PDPL Art. 19")
    dumped = citation.model_dump(mode="json")
    assert dumped == {
        "source_id": "pdpl-ar",
        "article": "PDPL Art. 19",
        "label": {"en": "PDPL Art. 19", "ar": "نظام حماية البيانات الشخصية، المادة 19"},
        "url": BOE_PDPL,
    }
    assert CitationRef.model_validate(dumped) == citation  # the derived keys round-trip
    with pytest.raises(ValidationError):
        CitationRef.model_validate({**dumped, "page": 3})  # other unknown keys are still refused


def test_api_citations_carry_label_and_link(pm: TestClient) -> None:
    meta = pm.get(f"{BASE}/meta").json()
    encryption = next(m for m in meta["mitigations"] if m["id"] == "MIT-ENCRYPTION")
    assert encryption["citation"]["source_id"] == "pdpl-ar"
    assert encryption["citation"]["article"] == "PDPL Art. 19"
    assert encryption["citation"]["url"] == BOE_PDPL
    assert encryption["citation"]["label"]["ar"] == "نظام حماية البيانات الشخصية، المادة 19"
    purpose = next(f for f in meta["required_facts"] if f["path"] == "purpose")
    assert purpose["citation"]["source_id"] == "ir-ar"
    assert purpose["citation"]["url"] == SDAIA_IR
    assert purpose["citation"]["label"]["ar"] == "اللائحة التنفيذية، المادة 25 (2/أ)"
