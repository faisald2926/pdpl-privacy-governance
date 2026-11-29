# ruff: noqa: PT018 - pytest asserts (backend/tests gets the same exemption in pyproject)
"""The pure pipeline: no database, no web stack (scenario D1 and the referee's safety rules)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from app.core.ai.types import Basis
from app.modules.discovery.classification import (
    ClassificationContext,
    ColumnDecision,
    ColumnProfile,
    CorrectionMemo,
    TypeEvidence,
    classify_columns,
    default_producers,
)
from app.modules.discovery.classification import validators as v
from app.modules.discovery.classification.datatypes import Phase, TableView
from app.modules.discovery.classification.text import norm_ar, tokens
from app.modules.discovery.taxonomy import TAXONOMY_FILE, derive_labels

REPO = Path(__file__).resolve().parents[5]

# Checksum-valid fictional identifiers (Luhn / mod-97).
NIDS = ["1000000008", "1000000016", "1000000024", "1000000032", "1000000040", "1000000057"]
IQAMAS = ["2000000006", "2000000014", "2000000022", "2000000030", "2000000048"]
PHONES = ["0551234567", "0509876543", "+966551112233", "0561234598", "0533334444"]
IBANS = ["SA0380000000608010167519", "SA4420000001234567891234", "SA0380000000608010167519"]


def one(profile: ColumnProfile, *siblings: ColumnProfile, **context: object) -> ColumnDecision:
    decisions = classify_columns([profile, *siblings], ClassificationContext(**context))  # type: ignore[arg-type]
    return decisions[0]


def col(
    name: str,
    values: Sequence[str] = (),
    table: str = "t",
    data_type: str = "varchar(40)",
    **kw: object,
) -> ColumnProfile:
    return ColumnProfile(
        key=f"{table}.{name}",
        table=table,
        column=name,
        data_type=data_type,
        values=tuple(values),
        **kw,  # type: ignore[arg-type]
    )


def test_taxonomy_copy_equals_canonical_file() -> None:
    canonical = REPO / "data" / "taxonomy" / "classification-taxonomy.json"
    assert json.loads(TAXONOMY_FILE.read_text(encoding="utf-8")) == json.loads(
        canonical.read_text(encoding="utf-8")
    )


def test_validators() -> None:
    assert all(v.saudi_id_ok(x) for x in NIDS + IQAMAS)
    assert not v.saudi_id_ok("1000000009")
    assert v.iban_ok("SA03 8000 0000 6080 1016 7519")
    assert not v.iban_ok("SA0380000000608010167518")
    assert v.card_ok("4111111111111111") and not v.card_ok("4111111111111112")
    assert all(v.saudi_phone_ok(x) for x in PHONES)
    assert v.email_ok("a.b@example.com") and not v.email_ok("not-an-email")
    assert v.vat_ok("300000000000003")


def test_arabic_normalisation_and_tokens() -> None:
    assert norm_ar("رقم الهويّة") == norm_ar("رقم الهوية") == "رقم الهويه"
    assert tokens("customerEmailAddr") == ("customer", "email", "addr")
    assert tokens("PT_NM_AR") == ("pt", "nm", "ar")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("national_id", "national_id"),
        ("nid", "national_id"),
        ("emp_iqm", "iqama_number"),
        ("hawiyat_wali", "national_id"),
        ("رقم_الهوية", "national_id"),
        ("jawal_wali", "phone"),
        ("الجوال", "phone"),
        ("tarikh_almilad", "date_of_birth"),
        ("tareekh_milad", "date_of_birth"),
        ("dateOfBirth", "date_of_birth"),
        ("EMAILADDRESS", "email"),
        ("blood_grp", "blood_type"),
        ("al_qabila", "tribe_or_ethnicity"),
        ("monthly_sal", "salary_income"),
        ("ملاحظات_الطبيب", "free_text_personal"),
    ],
)
def test_bilingual_name_lexicon(name: str, expected: str) -> None:
    assert one(col(name, table="customers")).type_key == expected


def test_d1_cryptic_column_classified_from_content_with_reasons() -> None:
    decision = one(col("col_04", NIDS * 3, table="tmp_import_2019"))
    assert decision.type_key == "national_id"
    assert decision.pdpl_category == "personal"
    assert decision.ndmo_level == "secret"
    hard = [ev for ev in decision.evidence if ev.hard]
    assert hard and hard[0].reason_key == "checksum_pass"
    assert hard[0].params["passed"] == len(NIDS) * 3
    assert decision.basis == Basis.OBSERVED
    assert any(r.key == "checksum_pass" for r in decision.reasons)


def test_d1_misleading_name_content_wins() -> None:
    phones = one(col("notes", PHONES * 3, table="customer_contacts"))
    assert phones.type_key == "phone"
    ids = one(col("ref_code", NIDS * 3, table="returns"))
    assert ids.type_key == "national_id" and ids.pdpl_category == "personal"
    ibans = one(col("memo", IBANS * 3, table="fees"))
    assert ibans.type_key == "iban"


def test_hard_checksum_is_a_floor_over_a_non_personal_name() -> None:
    decision = one(col("status_code", NIDS * 3, table="orders"))
    assert decision.pdpl_category == "personal"
    assert "referee.hard_evidence" in {r.key for r in decision.reasons}


def test_free_text_content_scan_finds_pii_and_health() -> None:
    bodies = [
        f"Please call me on {PHONES[0]}, my id is {NIDS[0]}",
        "I am diabetic and need the sugar-free order",
        "عندي حساسية من الفول السوداني، تواصل على 0551234567",
        "order arrived late, the box was damaged",
    ] * 3
    decision = one(col("body", bodies, table="tickets", data_type="text"))
    assert decision.type_key == "free_text_personal"
    assert decision.pdpl_category == "sensitive"
    assert {"health_condition", "phone", "national_id"} <= set(decision.contains)
    assert "health" in decision.special_flags


def test_health_words_in_a_product_catalog_are_not_health_data() -> None:
    texts = ["Sugar-free biscuits suitable for diabetic diets, 200 g pack"] * 6
    decision = one(
        col("description_en", texts, table="products", data_type="text", schema="catalog")
    )
    assert decision.pdpl_category == "non_personal"


def test_unknown_column_falls_to_the_safe_default() -> None:
    decision = one(col("zz9", (), table="x"))
    assert decision.type_key == "unknown"
    assert decision.pdpl_category == "personal"
    assert decision.band == "safe_default" and decision.needs_review


def test_organisation_contact_is_not_personal_but_contact_person_is() -> None:
    store_phone = one(col("phone", PHONES * 2, table="stores", schema="catalog"))
    assert store_phone.pdpl_category == "non_personal"
    contact = one(col("contact_mobile", PHONES * 2, table="suppliers", schema="finance"))
    assert contact.type_key == "phone" and contact.pdpl_category == "personal"


def test_table_context_raises_patient_keys_in_clinical_tables() -> None:
    profiles = [
        col("pt_id", ["1", "2", "3"], table="diagnoses", data_type="integer"),
        col("dx_code", ["E11.9", "I10", "J45.0", "E11.9"], table="diagnoses"),
    ]
    decisions = {d.key: d for d in classify_columns(profiles)}
    assert decisions["diagnoses.pt_id"].type_key == "medical_record_number"
    assert decisions["diagnoses.pt_id"].pdpl_category == "sensitive"
    assert decisions["diagnoses.dx_code"].pdpl_category == "sensitive"


class _Fake:
    """A pluggable producer for tests."""

    def __init__(
        self, name: str, phase: Phase, type_key: str, strength: float, *, ai: bool = False
    ) -> None:
        self.name, self.phase, self._type, self._strength, self._ai = (
            name,
            phase,
            type_key,
            strength,
            ai,
        )

    def produce(
        self, column: ColumnProfile, table: TableView, context: ClassificationContext
    ) -> list[TypeEvidence]:
        return [
            TypeEvidence(
                producer=self.name,
                rule="fake",
                type_key=self._type,
                strength=self._strength,
                basis=Basis.AI_SUGGESTED if self._ai else Basis.RULE,
                reason_key="fake",
                ai=self._ai,
            )
        ]


def test_table_context_can_raise_but_not_lower() -> None:
    profile = col("mobile", PHONES * 2, table="customers")
    lower = classify_columns(
        [profile], producers=[*default_producers(), _Fake("table", "table", "public_info", 0.9)]
    )
    assert lower[0].pdpl_category == "personal"
    assert all(ev.type_key != "public_info" for ev in lower[0].evidence)
    higher = classify_columns(
        [profile],
        producers=[*default_producers(), _Fake("table", "table", "health_condition", 0.9)],
    )
    assert higher[0].pdpl_category == "sensitive"


def test_ai_may_raise_but_never_lower() -> None:
    profile = col("mobile", PHONES * 2, table="customers")
    lowered = classify_columns(
        [profile],
        producers=[*default_producers(), _Fake("llm", "column", "public_info", 0.99, ai=True)],
    )
    assert lowered[0].pdpl_category == "personal"
    assert "referee.ai_lower_ignored" in {r.key for r in lowered[0].reasons}
    raised = classify_columns(
        [profile],
        producers=[*default_producers(), _Fake("llm", "column", "health_condition", 0.8, ai=True)],
    )
    assert raised[0].pdpl_category == "sensitive"
    assert raised[0].basis == Basis.AI_SUGGESTED


def test_strong_disagreement_goes_to_the_more_severe_label_and_review() -> None:
    profile = col("x", (), table="t")
    decision = classify_columns(
        [profile],
        producers=[
            _Fake("a", "column", "internal_reference", 0.9),
            _Fake("b", "column", "health_condition", 0.9),
        ],
    )[0]
    assert decision.pdpl_category == "sensitive" and decision.needs_review
    assert "referee.strong_disagreement" in {r.key for r in decision.reasons}


def test_correction_memory_applies_and_goes_stale_on_new_hard_evidence() -> None:
    profile = col("iban", IBANS * 3, table="suppliers", fingerprint="fp1")
    memo = CorrectionMemo(
        "iban", "non_personal", ("financial",), "confidential", reason="company account"
    )
    remembered = one(profile, corrections={"fp1": memo})
    assert remembered.memory_applied and remembered.pdpl_category == "non_personal"
    assert remembered.basis == Basis.SPECIALIST_CONFIRMED and not remembered.needs_review
    stale_memo = CorrectionMemo(
        "iban", "non_personal", (), "confidential", evidence_digest="old-evidence"
    )
    stale = one(profile, corrections={"fp1": stale_memo})
    assert stale.memory_applied and stale.needs_review
    assert stale.reasons[0].key == "memory_stale_new_evidence"


def test_pipeline_is_pure_and_deterministic() -> None:
    profiles = [
        col("national_id", NIDS, table="customers"),
        col("city", ["Riyadh", "Jeddah", "الرياض"], table="customers"),
    ]
    assert classify_columns(profiles) == classify_columns(profiles)


def test_sensitive_floor_and_highest_wins() -> None:
    pdpl, flags, ndmo = derive_labels("free_text_personal", contains=("health_condition", "phone"))
    assert (pdpl, ndmo) == ("sensitive", "secret") and "health" in flags
