"""Signal producers: independent, pluggable evidence sources for one column.

Column phase: checksum validators (hard), value patterns, the bilingual name lexicon, the
declared comment, type/profile heuristics and the free-text content scan.
Table phase: table context, which may only *raise* a column (never lower it).
Correction memory is applied by the pipeline after the referee (a specialist decides).

Evidence never carries raw values: only counts, rates and the matched vocabulary.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from statistics import median

from app.core.ai.types import Basis
from app.modules.discovery.classification import gazetteers as gz
from app.modules.discovery.classification import validators as v
from app.modules.discovery.classification.datatypes import (
    ClassificationContext,
    ColumnProfile,
    Phase,
    SignalProducer,
    TableView,
    TypeEvidence,
)
from app.modules.discovery.classification.lexicon import (
    CATEGORY_MARKERS,
    CONSENT_MARKERS,
    CONTACT_ID_TYPES,
    FLAG_MARKERS,
    ID_MARKERS,
    LOCATION_CONTACT_TYPES,
    PERSON_MODIFIERS,
    NameMatch,
    entity_of,
    match_name,
    table_subject,
)
from app.modules.discovery.classification.text import (
    alternatives,
    has_arabic,
    name_tokens,
    norm_ar,
    singular,
    tokens,
)
from app.modules.discovery.taxonomy import derive_labels, pdpl_rank

MIN_VALUES = 3
VALUE_CAP = 250  # values each value-based producer inspects (speed; rates are stable at this size)
GENERIC_TYPES = frozenset({"internal_reference", "timestamp"})
WEAK_TYPES = frozenset(
    {"internal_reference", "timestamp", "free_text_personal", "transaction_amount"}
)
PERSON_ID_TYPES = frozenset(
    {"username_or_account", "employee_id", "medical_record_number", "family_member"}
)
NAME_WORDS = frozenset({"name", "nm", "ism", "alism", "اسم", "esm", "nom"})
DATE_MARKERS = frozenset({"date", "dt", "at", "on", "time", "ts", "timestamp", "tarikh", "تاريخ"})
CLINICAL_WORDS = frozenset(
    [
        "diagnosis",
        "diagnoses",
        "dx",
        "prescription",
        "rx",
        "medication",
        "medications",
        "lab",
        # Phase 8: "result(s)" alone no longer marks a clinical table (election, race and
        # exam results were read as health data); lab results still are ("lab").
        "encounter",
        "encounters",
        "condition",
        "conditions",
        "allergy",
        "allergies",
        "immunization",
        "immunizations",
        "procedure",
        "procedures",
        "observation",
        "observations",
        "vital",
        "vitals",
        "clinical",
        "emr",
        "ehr",
        "medical",
        "screening",
        "premarital",
        "careplan",
        "careplans",
        "symptom",
        "symptoms",
        "lis",
        "laboratory",
        "examination",
        "exam",
        "exams",
        "pathology",
        "radiology",
    ]
)
TRANSLIT_WORDS = frozenset(
    [
        "hawiya",
        "hawiyah",
        "hawiyat",
        "huwiya",
        "jawal",
        "jawwal",
        "jwal",
        "raqam",
        "tarikh",
        "tareekh",
        "milad",
        "meelad",
        "iqama",
        "iqamat",
        "jinsiya",
        "jins",
        "ism",
        "wali",
        "talib",
        "qabila",
        "qasir",
        "tamin",
        "ratib",
        "dakhl",
        "unwan",
        "barid",
        "sura",
        "basma",
        "sabiqa",
        "mulahazat",
        "mulahaza",
        "nass",
        "sabab",
        "tashkhis",
        "hassasiya",
        "madda",
        "daraja",
        "taqdir",
        "saf",
        "mihna",
        "takhassus",
        "muahhal",
        "khat",
        "ard",
        "tool",
    ]
)


def _ev(
    producer: str,
    rule: str,
    type_key: str,
    strength: float,
    basis: Basis,
    reason: str,
    **params: str | int | float | bool | None,
) -> TypeEvidence:
    return TypeEvidence(
        producer=producer,
        rule=rule,
        type_key=type_key,
        strength=round(min(max(strength, 0.0), 1.0), 3),
        basis=basis,
        reason_key=reason,
        params=dict(params),
    )


def _non_empty(values: Sequence[str]) -> list[str]:
    return [x for x in values if x is not None and str(x).strip()]


def _phrase_origin(text: str) -> str:
    if has_arabic(text):
        return "arabic"
    words = tokens(text)
    if any(w in TRANSLIT_WORDS or w.removeprefix("al") in TRANSLIT_WORDS for w in words):
        return "transliteration"
    if len("".join(words)) <= 4:
        return "abbreviation"
    return "english"


def _base_type(data_type: str) -> str:
    return data_type.lower().split("(")[0].strip()


def is_textual(data_type: str) -> bool:
    base = _base_type(data_type)
    return base in (
        "",
        "text",
        "varchar",
        "character varying",
        "char",
        "character",
        "string",
        "nvarchar",
        "nchar",
        "bpchar",
        "citext",
        "clob",
        "ntext",
        "mediumtext",
        "longtext",
        "tinytext",
        "object",
    )


# ============================================================== name lexicon
@dataclass(frozen=True)
class NameReading:
    type_key: str
    strength: float
    rule: str
    phrase: str
    origin: str
    note: str  # "attribute" | "entity_key" | "contextual_name" | "org_contact" | ...


def _has_any(words: Sequence[str], vocabulary: frozenset[str]) -> bool:
    return any(alternatives(w) & vocabulary for w in words)


def _drop_nested(matches: Sequence[NameMatch]) -> list[NameMatch]:
    """A longer phrase beats a phrase inside it ("blood type" beats "type")."""
    kept = []
    for m in matches:
        inside = any(
            o is not m and o.start <= m.start and m.end <= o.end and o.span > m.span
            for o in matches
        )
        if not inside:
            kept.append(m)
    return kept


def _reading(type_key: str, strength: float, match: NameMatch, note: str) -> NameReading:
    text = match.phrase.text
    return NameReading(type_key, strength, f"name:{text}", text, _phrase_origin(text), note)


# Types whose own name contains "id/no/number" (national id, phone no): a marker next to them
# is part of the identifier, not a key to something else (unlike race_id or address_id).
IDENTIFIER_TYPES = frozenset(
    {
        "national_id",
        "iqama_number",
        "passport_number",
        "border_number",
        "phone",
        "iban",
        "card_number",
        "username_or_account",
        "employee_id",
        "medical_record_number",
        "insurance_policy",
        "company_identifier",
        "device_id",
        "card_token_or_last4",
        "credential_secret",
        "national_address",
    }
)
COUNT_WORDS = frozenset({"count", "cnt", "counts"})
END_DATE_MARKERS = frozenset({"at", "on", "dt", "date", "ts", "time", "datetime", "timestamp"})
LOOKUP_WORDS = frozenset(
    [
        "type",
        "types",
        "catalog",
        "catalogue",
        "code",
        "codes",
        "list",
        "lookup",
        "ref",
        "master",
        "dict",
        "dictionary",
    ]
)
PERSON_ATTRIBUTE_WEAK = 0.6  # below this, a person attribute in a non-person table is noise
# Phase 8: a column named after a year or a span of years (2021, 2019_2020, ٢٠٢١, FY2022) is a
# column of figures in a statistics table (one column per year).
_YEAR_NAME = re.compile(r"^(?:fy|y|year)?[_ ]?(?:19|20)\d{2}(?:[_\-/ ]+(?:19|20)?\d{2})?$")
_EASTERN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


@lru_cache(maxsize=16384)
def read_name(name: str, table: str, schema: str | None, data_type: str) -> NameReading | None:  # noqa: PLR0911, PLR0912, PLR0915
    """Interpret a column (or JSON key) name in the context of the table's subject."""
    words = name_tokens(name)
    if not words:
        return None
    if _YEAR_NAME.match(name.strip().lower().translate(_EASTERN_DIGITS)):
        return NameReading("business_metric", 0.62, "year_column", name, "english", "year_column")
    subject, subject_person = table_subject(table, schema)
    table_words = {singular(t) for t in name_tokens(table)}
    matches = _drop_nested(match_name(name))
    specific = [m for m in matches if m.phrase.type_key not in GENERIC_TYPES]
    person_modifier = _has_any(words, PERSON_MODIFIERS)
    boolean = _base_type(data_type) in ("boolean", "bool", "bit", "tinyint(1)")
    marker_at = [i for i, w in enumerate(words) if alternatives(w) & ID_MARKERS]
    id_marker = bool(marker_at)
    entities = [(w, entity_of(w)) for w in words]
    person_entities = [(w, e) for w, e in entities if e and e[0] == "person"]
    # Rows that belong to no one: an organisation's, a catalogue's or a reference list's.
    personless = subject in ("org", "catalog", "reference")

    # The table's own key: payroll.payroll_id, customer_addresses.address_id, devices.device_pk.
    if len(words) == 2 and marker_at in ([1], [0]):
        stem = words[1 - marker_at[0]]
        entity = entity_of(stem)
        if singular(stem) in table_words and not (entity and entity[0] == "person"):
            return NameReading(
                "internal_reference", 0.62, f"key:{stem}", stem, _phrase_origin(stem), "own_key"
            )

    # Entity keys: customer_id, raqam_altalib, رقم_العميل, processed_by.
    if id_marker and person_entities and not specific:
        word, (_, id_type) = person_entities[0]
        if word in ("parent",) and subject != "person":  # categories.parent_id: a hierarchy
            return NameReading(
                "internal_reference", 0.6, f"key:{word}", word, "english", "thing_key"
            )
        return NameReading(id_type, 0.8, f"key:{word}", word, _phrase_origin(word), "entity_key")
    if (words[-1] in ("by", "katib") or words[0] == "katib") and not specific:
        return NameReading("employee_id", 0.62, "key:by", words[-1], "english", "actor_key")

    if specific:
        best = max(specific, key=lambda m: (m.phrase.strength + 0.03 * m.span, m.span))
        type_key = best.phrase.type_key
        strength = best.phrase.strength
        rest = [w for i, w in enumerate(words) if not best.start <= i < best.end]
        phrase_words = {singular(w) for w in best.phrase.words}
        own_attribute = phrase_words <= table_words
        # A lookup table of the attribute itself (gender, major, race, zip_code, Allergy_Type).
        if (
            own_attribute
            and table_words - phrase_words <= LOOKUP_WORDS
            and subject != "person"
            and type_key not in IDENTIFIER_TYPES
        ):
            return _reading("public_info", 0.64, best, "lookup_table")
        # Events recorded at a time: paid_on, approved_at, consent_dt (not birth dates).
        if words[-1] in END_DATE_MARKERS and type_key not in ("date_of_birth",) and len(words) > 1:
            return _reading("timestamp", 0.7, best, "event_date")
        # A key to a lookup or thing named after an attribute: race_id, income_id, major_id.
        outside_marker = any(not best.start <= i < best.end for i in marker_at)
        if outside_marker and type_key not in IDENTIFIER_TYPES:
            if subject == "person" or (subject == "unknown" and not own_attribute):
                return _reading(type_key, strength * 0.8, best, "coded_attribute")
            return _reading("internal_reference", 0.6, best, "attribute_key")
        # Counts of something (comment_count, dep_cnt is an explicit phrase) are figures.
        if _has_any(rest, COUNT_WORDS) and type_key != "family_member":
            return _reading("business_metric", 0.55, best, "count")
        # Attributes *about* an identifier: id_type, email_verified, phone_verified_at.
        if type_key in CONTACT_ID_TYPES or type_key in ("geolocation", "city_region"):
            if _has_any(rest, CONSENT_MARKERS):
                return _reading("consent_or_preference", 0.78, best, "consent_flag")
            if _has_any(rest, FLAG_MARKERS) or (boolean and type_key in CONTACT_ID_TYPES):
                return _reading("internal_reference", 0.6, best, "flag")
            if _has_any(rest, CATEGORY_MARKERS):
                return _reading("internal_reference", 0.62, best, "category")
            if _has_any(rest, DATE_MARKERS) and type_key in CONTACT_ID_TYPES:
                return _reading("timestamp", 0.62, best, "event_date")
        # Contact data of an organisation (store phone, supplier city) is not personal.
        # (A company's IBAN cannot be told from its name: it stays personal, safe side.)
        if type_key in LOCATION_CONTACT_TYPES and not person_modifier and personless:
            return _reading("public_info", 0.64, best, "org_contact")
        if type_key == "free_text_personal" and subject == "catalog":
            return _reading("public_info", 0.55, best, "catalog_text")
        if type_key in ("transaction_amount", "purchase_history") and subject == "catalog":
            return _reading("product_catalog", 0.62, best, "catalog_price")
        if type_key in ("transaction_amount", "purchase_history") and subject == "org":
            return _reading("business_metric", 0.62, best, "org_amount")
        # Weak person attributes (position, rank, title) mean little outside person tables.
        weak = strength < PERSON_ATTRIBUTE_WEAK + 0.01 and not person_modifier
        if weak and (
            personless
            or (
                subject == "thing"
                and type_key in ("job_info", "performance_or_discipline", "health_condition")
            )
        ):
            return _reading("internal_reference", 0.5, best, "weak_attribute")
        return _reading(type_key, strength, best, "attribute")

    # Bare names: what a "name" is depends on whose row it is.
    if _has_any(words, NAME_WORDS):
        word = next(w for w in words if alternatives(w) & NAME_WORDS)
        if person_modifier or person_entities:
            return NameReading(
                "full_name", 0.84, f"name:{word}", word, _phrase_origin(word), "person_name"
            )
        reading = {
            "person": ("full_name", 0.8),
            "org": ("public_info", 0.68),
            "reference": ("public_info", 0.66),
            "catalog": ("product_catalog", 0.7),
            "thing": ("full_name", 0.5),
            "unknown": ("full_name", 0.55),
        }[subject]
        if (
            subject == "unknown"
            and len(table_words) <= 2
            and any(w not in NAME_WORDS and singular(w) in table_words for w in words)
        ):
            reading = ("public_info", 0.62)  # major_name in table major: a lookup label
        return NameReading(
            reading[0], reading[1], f"name:{word}", word, _phrase_origin(word), "contextual_name"
        )

    # Keys of things and organisations: order_id, store_id, supplier_id, id.
    if id_marker or (len(words) == 1 and words[0] in ("id", "pk", "key", "uuid", "guid")):
        thing = next(((w, e) for w, e in entities if e and e[0] != "person"), None)
        if thing is not None:
            kind, detail = thing[1]
            if kind == "org" and detail in (
                "supplier",
                "vendor",
                "company",
                "comp",
                "merchant",
                "partner",
                "shipper",
            ):
                return NameReading(
                    "company_identifier",
                    0.66,
                    f"key:{thing[0]}",
                    thing[0],
                    _phrase_origin(thing[0]),
                    "org_key",
                )
            if kind == "catalog" and subject == "catalog":
                return NameReading(
                    "product_catalog",
                    0.62,
                    f"key:{thing[0]}",
                    thing[0],
                    _phrase_origin(thing[0]),
                    "catalog_key",
                )
            if detail == "card":  # an internal id of a payment card still points to its holder
                return NameReading(
                    "card_token_or_last4",
                    0.6,
                    f"key:{thing[0]}",
                    thing[0],
                    _phrase_origin(thing[0]),
                    "card_key",
                )
            return NameReading(
                "internal_reference",
                0.62,
                f"key:{thing[0]}",
                thing[0],
                _phrase_origin(thing[0]),
                "thing_key",
            )
        own_key = len(words) == 1 or (
            len(words) == 2
            and singular(words[0] if marker_at[-1:] == [1] else words[1]) in table_words
        )
        if own_key and subject == "person" and subject_person:
            return NameReading(
                subject_person, 0.7, "key:own", words[0], "english", "own_person_key"
            )
        return NameReading("internal_reference", 0.55, "key:other", words[0], "english", "own_key")
    if matches:  # only generic words matched (status, type, created_at)
        best = max(matches, key=lambda m: (m.phrase.strength, m.span))
        return _reading(best.phrase.type_key, best.phrase.strength, best, "generic")
    return None


class NameLexiconProducer:
    name = "lexicon"
    phase: Phase = "column"

    def produce(
        self, column: ColumnProfile, table: TableView, context: ClassificationContext
    ) -> list[TypeEvidence]:
        reading = read_name(column.column, column.table, column.schema, column.data_type)
        if reading is None:
            return []
        return [
            _ev(
                "lexicon",
                reading.rule,
                reading.type_key,
                reading.strength,
                Basis.DECLARED,
                f"name_{reading.note}",
                phrase=reading.phrase,
                origin=reading.origin,
            )
        ]


WEAK_COMMENT_PHRASES = frozenset({"id no", "id number", "id num", "identity", "id card", "idno"})
_CRYPTIC_TOKEN = re.compile(r"^(?:[a-z]{1,4}|[a-z]+\d+|\d+)$")


def _cryptic(name: str) -> bool:
    """Abbreviation-only names (KCT, A14, aCL_IgG, fld_3) that only a description explains."""
    words = tokens(name)
    return bool(words) and all(_CRYPTIC_TOKEN.match(w) for w in words)


class CommentProducer:
    """The declared column comment / data-dictionary description, read with the lexicon.
    It decides for cryptic names; for clear names it may only add support or a specific,
    multi-word reading (`date of birth`), so a passing word in a sentence cannot raise it."""

    name = "comment"
    phase: Phase = "column"

    def produce(
        self, column: ColumnProfile, table: TableView, context: ClassificationContext
    ) -> list[TypeEvidence]:
        comment = (column.comment or "").strip()
        if not comment:
            return []
        matches = [
            m
            for m in _drop_nested(match_name(comment[:400]))
            if m.phrase.text not in WEAK_COMMENT_PHRASES and m.phrase.strength >= 0.7
        ]
        specific = [m for m in matches if m.phrase.type_key not in GENERIC_TYPES]
        pool = specific or matches
        if not pool:
            return []
        best = max(pool, key=lambda m: (m.phrase.strength + 0.03 * m.span, m.span))
        type_key = best.phrase.type_key
        subject, _ = table_subject(column.table, column.schema)
        if type_key in LOCATION_CONTACT_TYPES and subject in (
            "org",
            "catalog",
            "reference",
            "thing",
        ):
            type_key = "public_info"
        name_reading = read_name(column.column, column.table, column.schema, column.data_type)
        if name_reading is not None and name_reading.rule.startswith("key:"):
            # A key whose description names a person: "id of the patient" -> patient key.
            person = next(
                (e for w in name_tokens(comment[:200]) if (e := entity_of(w)) and e[0] == "person"),
                None,
            )
            if person is None or person[1] == name_reading.type_key:
                return []
            return [
                _ev(
                    "comment",
                    "comment:person_key",
                    person[1],
                    0.66,
                    Basis.DECLARED,
                    "comment_person_key",
                )
            ]
        if name_reading is None:
            factor = 0.78 if _cryptic(column.column) else 0.55
            strength = best.phrase.strength * (factor if specific else 0.5)
        elif type_key == name_reading.type_key:
            strength = best.phrase.strength * 0.6
        else:
            return []
        return [
            _ev(
                "comment",
                f"comment:{best.phrase.text}",
                type_key,
                strength,
                Basis.DECLARED,
                "comment_lexicon",
                phrase=best.phrase.text,
            )
        ]


# ============================================================== checksums (hard)
class ChecksumProducer:
    """Saudi ID/Iqama (Luhn), IBAN (mod-97) and payment cards (Luhn + network prefix).
    At a high pass rate the evidence is hard: a floor the referee never goes below."""

    name = "checksum"
    phase: Phase = "column"
    hard_rate = 0.8
    soft_rate = 0.5

    def produce(
        self, column: ColumnProfile, table: TableView, context: ClassificationContext
    ) -> list[TypeEvidence]:
        values = _non_empty(column.values)[:VALUE_CAP]
        if len(values) < MIN_VALUES:
            return []
        out: list[TypeEvidence] = []
        shaped = v.rate(values, v.saudi_id_shaped)
        if shaped.rate >= self.soft_rate:
            valid = v.rate(values, v.saudi_id_ok)
            iqama = sum(1 for x in values if v.saudi_id_ok(x) and v.compact(x)[0] == "2")
            type_key = "iqama_number" if iqama > valid.matched / 2 else "national_id"
            out.extend(self._evidence("saudi_id_luhn", type_key, valid, shaped.checked))
        iban_shape = v.rate(values, v.iban_shaped)
        if iban_shape.rate >= self.soft_rate:
            out.extend(
                self._evidence("iban_mod97", "iban", v.rate(values, v.iban_ok), iban_shape.checked)
            )
        card_shape = v.rate(values, v.card_shaped)
        if card_shape.rate >= self.soft_rate:
            out.extend(
                self._evidence(
                    "card_luhn", "card_number", v.rate(values, v.card_ok), card_shape.checked
                )
            )
        return out

    def _evidence(
        self, rule: str, type_key: str, valid: v.RateResult, checked: int
    ) -> list[TypeEvidence]:
        pass_rate = valid.matched / checked if checked else 0.0
        failed = checked - valid.matched
        if pass_rate >= self.hard_rate and valid.matched >= MIN_VALUES:
            evidence = _ev(
                "checksum",
                rule,
                type_key,
                0.9 + 0.08 * pass_rate,
                Basis.OBSERVED,
                "checksum_pass",
                check=rule,
                checked=checked,
                passed=valid.matched,
                failed=failed,
                rate=round(pass_rate, 3),
            )
            return [replace(evidence, hard=True)]
        if pass_rate >= 0.3:
            # Shaped like the identifier but many fail: a real identifier column with defects
            # (or a look-alike). Strong soft evidence, and a quality finding.
            return [
                _ev(
                    "checksum",
                    rule,
                    type_key,
                    0.55 + 0.3 * pass_rate,
                    Basis.OBSERVED,
                    "checksum_partial",
                    check=rule,
                    checked=checked,
                    passed=valid.matched,
                    failed=failed,
                    rate=round(pass_rate, 3),
                )
            ]
        return []


# ============================================================== value patterns
def _share(values: Sequence[str], predicate: Callable[[str], bool]) -> float:
    if not values:
        return 0.0
    return sum(1 for x in values if predicate(x)) / len(values)


def _norm_values(values: Sequence[str]) -> list[str]:
    return [norm_ar(x) for x in values]


_URL_IMAGE = re.compile(
    r"(\.(jpe?g|png|gif|webp|bmp|heic)(\?.*)?$)|/(photos?|images?|avatars?)/", re.I
)
_EXPIRY = re.compile(r"^(0[1-9]|1[0-2])/?\d{2}$")
_HAS_LETTER = re.compile(r"[A-Za-z؀-ۿ]")


_PLACE_WORDS = frozenset(
    norm_ar(w)
    for w in [
        "street",
        "st",
        "road",
        "rd",
        "avenue",
        "ave",
        "district",
        "dist",
        "king",
        "prince",
        "mall",
        "center",
        "centre",
        "branch",
        "store",
        "shop",
        "company",
        "co",
        "est",
        "hospital",
        "clinic",
        "school",
        "city",
        "region",
        "area",
        "tower",
        "plaza",
        "market",
        "شارع",
        "طريق",
        "حي",
        "الملك",
        "الامير",
        "مدينة",
        "منطقة",
        "فرع",
        "متجر",
        "شركة",
        "مؤسسة",
        "مستشفى",
        "عيادة",
        "مدرسة",
        "سوق",
        "برج",
    ]
)


def _looks_like_person_name(value: str) -> int:
    """2 = full name, 1 = single given name, 0 = not a name (place names excluded)."""
    text = norm_ar(value).lower()
    if not text or any(ch.isdigit() for ch in text) or len(text) > 80:
        return 0
    parts = [p.strip(".,") for p in re.split(r"[\s\-]+", text) if p.strip(".,")]
    if not parts or not all(_HAS_LETTER.search(p) for p in parts):
        return 0
    if any(p in _PLACE_WORDS for p in parts):
        return 0
    known = sum(1 for p in parts if p in gz.FIRST_NAMES)
    lineage = sum(1 for p in parts if p in ("bin", "bint", "ibn", "بن", "بنت", "ابن"))
    if 2 <= len(parts) <= 6 and (known >= 1 or lineage >= 1):
        return 2
    if len(parts) == 1 and known == 1:
        return 1
    return 0


class PatternProducer:
    """What the values look like: e-mails, phones, IPs, short addresses, dates of birth,
    categorical vocabularies (gender, blood group, religion, nationality, cities), names."""

    name = "pattern"
    phase: Phase = "column"

    def produce(  # noqa: PLR0912, PLR0915 - one flat list of independent checks
        self, column: ColumnProfile, table: TableView, context: ClassificationContext
    ) -> list[TypeEvidence]:
        values = _non_empty(column.values)[:VALUE_CAP]
        n = len(values)
        if n < MIN_VALUES:
            return []
        out: list[TypeEvidence] = []
        subject, _ = table_subject(column.table, column.schema)
        organisation = subject in ("org", "catalog", "reference") and not _has_any(
            name_tokens(column.column), PERSON_MODIFIERS
        )

        def add(rule: str, type_key: str, strength: float, share: float, reason: str = "") -> None:
            reason = reason or f"pattern_{rule}"
            if organisation and type_key in LOCATION_CONTACT_TYPES | {"full_name", "name_part"}:
                # A store's phone or a supplier's city: contact data of an organisation.
                type_key, strength, reason = "public_info", 0.55, "pattern_org_contact"
            out.append(
                _ev(
                    "pattern",
                    rule,
                    type_key,
                    strength,
                    Basis.OBSERVED,
                    reason,
                    share=round(share, 3),
                    checked=n,
                )
            )

        email = _share(values, v.email_ok)
        if email >= 0.6:
            add("email", "email", 0.6 + 0.35 * email, email)
        phone = _share(values, v.saudi_phone_ok)
        if phone >= 0.5:
            add("saudi_phone", "phone", 0.55 + 0.4 * phone, phone)
        elif _share(values, v.phone_shaped) >= 0.7:
            add("phone_shape", "phone", 0.6, _share(values, v.phone_shaped))
        ip = _share(values, v.ip_ok)
        if ip >= 0.8:
            add("ip_address", "ip_address", 0.92, ip)
        short = _share(values, v.short_address_ok)
        if short >= 0.7:
            add("short_address", "national_address", 0.9, short)
        secret = _share(values, v.secret_shaped)
        if secret >= 0.8:
            add("hash", "credential_secret", 0.86, secret)
        elif _share(values, v.base32_secret_shaped) >= 0.9:
            add("base32_secret", "credential_secret", 0.6, 1.0)
        if _share(values, v.uuid_shaped) >= 0.9:
            add("uuid", "internal_reference", 0.4, 1.0)
        passport = _share(values, v.passport_shaped)
        if passport >= 0.8 and _share(values, lambda x: x.strip()[:1].isalpha()) >= 0.8:
            add("passport_shape", "passport_number", 0.5, passport)
        expiry = _share(values, lambda x: bool(_EXPIRY.match(x.strip())))
        if expiry >= 0.8:
            add("card_expiry", "card_token_or_last4", 0.5, expiry)
        icd = _share(values, v.icd10_shaped)
        distinct = len(set(values))
        if icd >= 0.7 and distinct >= 3:
            add("icd10", "health_condition", 0.72, icd)
        images = _share(values, lambda x: bool(_URL_IMAGE.search(x.strip())))
        if images >= 0.6 and subject not in ("catalog", "org"):
            add("photo_url", "photo", 0.72, images)

        # Dates: of birth or of events?
        date_share = _share(values, lambda x: v.date_shaped(x) or v.hijri_shaped(x))
        if date_share >= 0.6:
            out.extend(self._dates(values, date_share, n, context))

        # Coordinates
        numbers = [v.number_of(x) for x in values]
        nums = [x for x in numbers if x is not None]
        if len(nums) >= 0.9 * n and nums:
            decimals = _share(values, lambda x: bool(re.search(r"\.\d{4,}$", x.strip())))
            if decimals >= 0.8:
                lat = sum(1 for x in nums if 15.0 <= x <= 33.0) / len(nums)
                lon = sum(1 for x in nums if 34.0 <= x <= 56.5) / len(nums)
                if max(lat, lon) >= 0.9:
                    add("coordinates", "geolocation", 0.62, max(lat, lon))

        # JSON documents: lat/lng objects, contact blocks, clinical measures.
        parsed = [v.parse_json_object(x) for x in values[:200]]
        objects = [p for p in parsed if isinstance(p, (dict, list))]
        if len(objects) >= 0.8 * min(n, 200):
            out.extend(self._json(objects, column))

        # Categorical vocabularies
        normed = _norm_values(values)
        low = [x.lower() for x in normed]
        uniq = set(low)
        gender = sum(1 for x in low if x in gz.GENDER_VALUES) / n
        if gender >= 0.9 and len(uniq) <= 8:
            add("gender_values", "gender", 0.86, gender)
        if uniq and len(uniq & gz.BLOOD_VALUES) / len(uniq) >= 0.9:
            add("blood_values", "blood_type", 0.92, 1.0)
        share = sum(1 for x in low if x in gz.MARITAL_VALUES) / n
        if share >= 0.8:
            add("marital_values", "marital_status", 0.86, share)
        share = sum(1 for x in low if x in gz.RELIGION_VALUES) / n
        if share >= 0.7:
            add("religion_values", "religion_or_belief", 0.88, share)
        share = sum(1 for x in low if x in gz.RELATION_VALUES) / n
        if share >= 0.7:
            add("relation_values", "family_member", 0.8, share)
        share = sum(1 for x in low if x in gz.NATIONALITY_WORDS) / n
        if share >= 0.6:
            add("nationality_values", "nationality", 0.8, share)
        upper = [x.strip().upper() for x in values]
        if all(len(x) == 2 and x.isalpha() for x in upper):
            iso = sum(1 for x in upper if x in gz.ISO_COUNTRIES) / n
            lang = sum(1 for x in values if x.strip().lower() in gz.LANGUAGE_CODES) / n
            if lang >= 0.8:
                add("language_codes", "consent_or_preference", 0.45, lang)
            elif iso >= 0.8 and distinct >= 2:
                add("iso_country", "nationality", 0.6, iso)
        share = (
            sum(1 for x in low if x in gz.SAUDI_CITIES or x.removeprefix("ال") in gz.SAUDI_CITIES)
            / n
        )
        if share >= 0.6:
            add("city_values", "city_region", 0.74, share)
        share = sum(1 for x in low if x in gz.CARD_BRANDS) / n
        if share >= 0.8:
            add("card_brand", "internal_reference", 0.5, share)

        # Person names (cryptic columns such as col_02 or fld_a4)
        name_scores = [_looks_like_person_name(x) for x in values[:300]]
        sample = len(name_scores)
        full = sum(1 for s in name_scores if s == 2) / sample
        single = sum(1 for s in name_scores if s == 1) / sample
        if full >= 0.5:
            add("person_names", "full_name", 0.55 + 0.23 * full, full)
        elif single >= 0.6:
            add("given_names", "name_part", 0.7, single)
        return out

    def _dates(
        self, values: Sequence[str], share: float, n: int, context: ClassificationContext
    ) -> list[TypeEvidence]:
        years = [v.year_of(x) for x in values]
        gregorian = [y for y in years if y is not None]
        hijri = [
            int(m.group(0))
            for x in values
            if (m := re.search(r"14\d{2}|13[5-9]\d", v.ascii_digits(x)))
        ]
        ages: list[int] = []
        if len(gregorian) >= max(3, 0.5 * n):
            ages = [context.as_of_year - y for y in gregorian]
        elif len(hijri) >= max(3, 0.5 * n):
            ages = [int((1448 - y) * 0.97) for y in hijri]
        if not ages:
            return [
                _ev(
                    "pattern",
                    "dates",
                    "timestamp",
                    0.5,
                    Basis.OBSERVED,
                    "pattern_dates",
                    share=round(share, 3),
                    checked=n,
                )
            ]
        ages.sort()
        p10, p90 = ages[len(ages) // 10], ages[(len(ages) * 9) // 10]
        med = median(ages)
        if 16 <= med <= 75 and p90 - p10 >= 15 and p10 >= 3:
            return [
                _ev(
                    "pattern",
                    "birth_dates",
                    "date_of_birth",
                    0.62,
                    Basis.OBSERVED,
                    "pattern_birth_dates",
                    median_age=int(med),
                    checked=n,
                )
            ]
        return [
            _ev(
                "pattern",
                "dates",
                "timestamp",
                0.55,
                Basis.OBSERVED,
                "pattern_dates",
                share=round(share, 3),
                checked=n,
            )
        ]

    def _json(self, objects: Sequence[object], column: ColumnProfile) -> list[TypeEvidence]:
        found: Counter[str] = Counter()
        for obj in objects:
            seen: set[str] = set()
            for key, leaf in v.iter_json(obj):
                reading = read_name(key, column.table, column.schema, "")
                if (
                    reading is not None
                    and reading.type_key not in GENERIC_TYPES
                    and reading.strength >= 0.6
                ):
                    seen.add(reading.type_key)
                if isinstance(leaf, str):
                    if v.saudi_id_ok(leaf):
                        seen.add("national_id")
                    elif v.email_ok(leaf):
                        seen.add("email")
                    elif v.saudi_phone_ok(leaf):
                        seen.add("phone")
            found.update(seen)
        if not found:
            return [
                _ev(
                    "pattern",
                    "json",
                    "internal_reference",
                    0.3,
                    Basis.OBSERVED,
                    "json_no_pii",
                    documents=len(objects),
                )
            ]
        common = {t for t, c in found.items() if c >= max(1, 0.05 * len(objects))}
        if not common:
            return []
        main = max(common, key=lambda t: (pdpl_rank(derive_labels(t)[0]), found[t]))
        evidence = _ev(
            "pattern",
            "json_keys",
            main,
            0.72,
            Basis.OBSERVED,
            "json_keys",
            types=", ".join(sorted(common)),
            documents=len(objects),
        )
        return [replace(evidence, contains=tuple(sorted(common - {main})))]


# ============================================================== profile heuristics
NUMERIC_TYPES = frozenset(
    {
        "bigint",
        "integer",
        "int",
        "smallint",
        "numeric",
        "decimal",
        "money",
        "real",
        "double precision",
        "float",
    }
)
# Readings that mean the table lists people (it is then never a statistics table).
PERSON_READINGS = frozenset(
    {
        "full_name",
        "name_part",
        "national_id",
        "iqama_number",
        "passport_number",
        "border_number",
        "email",
        "phone",
        "username_or_account",
        "employee_id",
        "medical_record_number",
        "date_of_birth",
        "iban",
        "card_number",
    }
)
STATS_MAX_ROWS = 1000
STATS_MAX_GROUPS = 60


def statistics_table(table: TableView) -> bool:
    """Phase 8, value-shape evidence: a table of figures per group (a published statistic).

    Small (at most STATS_MAX_ROWS rows), at least one numeric column, at least one fully
    filled text column, every text column with at most STATS_MAX_GROUPS distinct values, no
    column read as a person identifier or name, and every sampled row a *different*
    combination of the text columns (one row per group, as in a cross-tabulation; rows about
    people repeat such combinations)."""
    columns = table.columns
    rows = max((c.row_count or 0 for c in columns), default=0)
    if len(columns) < 2 or not 3 <= rows <= STATS_MAX_ROWS:
        return False
    groups: list[tuple[str, ...]] = []
    numeric = 0
    for c in columns:
        reading = read_name(c.column, c.table, c.schema, c.data_type)
        if reading is not None and reading.type_key in PERSON_READINGS:
            return False
        if _base_type(c.data_type) in NUMERIC_TYPES:
            numeric += 1
            continue
        if not is_textual(c.data_type):
            continue
        if (c.null_rate or 0) > 0 or not c.values or len(set(c.values)) > STATS_MAX_GROUPS:
            return False
        groups.append(tuple(c.values))
    if not groups or not numeric:
        return False
    n = len(groups[0])
    if n < 3 or any(len(g) != n for g in groups):
        return False
    return len(set(zip(*groups, strict=True))) == n


class ProfileProducer:
    """Declared data type and column statistics. Weak fallbacks, mostly for cryptic names."""

    name = "profile"
    phase: Phase = "column"

    def produce(  # noqa: PLR0912 - flat rule list
        self, column: ColumnProfile, table: TableView, context: ClassificationContext
    ) -> list[TypeEvidence]:
        base = _base_type(column.data_type)
        out: list[TypeEvidence] = []

        def add(rule: str, type_key: str, strength: float, reason: str = "profile_type") -> None:
            out.append(
                _ev(
                    "profile",
                    rule,
                    type_key,
                    strength,
                    Basis.OBSERVED,
                    reason,
                    data_type=column.data_type or "?",
                )
            )

        reading = read_name(column.column, column.table, column.schema, column.data_type)
        named = reading is not None
        subject, _ = table_subject(column.table, column.schema)
        if (
            base in NUMERIC_TYPES
            and (reading is None or derive_labels(reading.type_key)[0] == "non_personal")
            and statistics_table(table)
        ):
            # Phase 8: a figure in a table of one row per group describes no one.
            add("statistics_table", "business_metric", 0.6, "profile_aggregate")
        if base in ("inet", "cidr"):
            add("inet", "ip_address", 0.92)
        elif base in ("macaddr", "macaddr8"):
            add("macaddr", "device_id", 0.8)
        elif base in ("bytea", "blob", "longblob", "varbinary", "binary", "image"):
            add("binary", "internal_reference", 0.3)
        elif base in ("uuid", "uniqueidentifier"):
            add("uuid", "internal_reference", 0.4)
        elif base in ("boolean", "bool", "bit"):
            add("boolean", "internal_reference", 0.42)
        elif base.startswith(("timestamp", "datetime", "date", "time")):
            add("temporal", "timestamp", 0.5)
        elif column.is_primary_key and not column.is_foreign_key:
            add("primary_key", "internal_reference", 0.45, "profile_primary_key")
        elif not named and base in (
            "numeric",
            "decimal",
            "money",
            "real",
            "double precision",
            "float",
        ):
            values = _non_empty(column.values)
            two_dp = (
                _share(values, lambda x: bool(re.match(r"^-?\d+\.\d{2}$", x.strip())))
                if values
                else 0
            )
            if two_dp >= 0.8:
                # Phase 8: money in a table of organisations or of a catalogue is a business
                # figure (in logs, imports and tables of people it may be a person's payment).
                if subject in ("org", "catalog"):
                    add("money_like", "business_metric", 0.52, "profile_money")
                else:
                    add("money_like", "transaction_amount", 0.35, "profile_money")
        values = _non_empty(column.values)
        if values and is_textual(column.data_type):
            lengths = [len(x) for x in values]
            words = [len(x.split()) for x in values]
            if median(lengths) >= 25 and median(words) >= 4 and subject != "catalog":
                out.append(
                    _ev(
                        "profile",
                        "free_text",
                        "free_text_personal",
                        0.45,
                        Basis.OBSERVED,
                        "profile_free_text",
                        median_length=int(median(lengths)),
                    )
                )
        if values and len(set(values)) == 1 and len(values) >= 10:
            out.append(
                _ev(
                    "profile",
                    "constant",
                    "internal_reference",
                    0.3,
                    Basis.OBSERVED,
                    "profile_constant",
                )
            )
        return out


# ============================================================== free-text content scan
_NUM_TOKEN = re.compile(r"(?<!\d)(?:\+?\d[\d\s\-]{7,22}\d)(?!\d)")
_IBAN_TOKEN = re.compile(r"\bSA\d{2}(?:\s?[0-9A-Z]{4}){5}\b|\bSA\d{22}\b", re.IGNORECASE)


def scan_text(text: str, counts: Counter[str]) -> None:
    """Count personal data found inside one free-text value (no value is kept)."""
    raw = v.ascii_digits(text)
    found: set[str] = set()
    for match in _IBAN_TOKEN.finditer(raw):
        if v.iban_ok(match.group(0)):
            found.add("iban")
    for match in _NUM_TOKEN.finditer(raw):
        token = v.compact(match.group(0))
        if len(token) == 10 and v.saudi_id_ok(token):
            found.add("iqama_number" if token[0] == "2" else "national_id")
        elif 13 <= len(token) <= 19 and v.card_ok(token):
            found.add("card_number")
        elif v.saudi_phone_ok(match.group(0)):
            found.add("phone")
    if v.EMAIL_IN_TEXT.search(raw):
        found.add("email")
    folded = norm_ar(raw)
    if gz.HEALTH_EN_RE.search(raw) or gz.HEALTH_AR_RE.search(folded):
        found.add("health_condition")
    if gz.CRIMINAL_EN_RE.search(raw) or gz.CRIMINAL_AR_RE.search(folded):
        found.add("criminal_record")
    if gz.DISABILITY_RE.search(folded) or gz.DISABILITY_RE.search(raw.lower()):
        found.add("disability")
    counts.update(found)


class ContentScanProducer:
    """PII inside free text: IDs (checksum), IBANs, phones, e-mails, cards, and health,
    disability and criminal terms in Arabic and English. One sensitive mention is enough to
    raise the column (safe side); the reasons state how many values matched."""

    name = "content"
    phase: Phase = "column"

    def produce(
        self, column: ColumnProfile, table: TableView, context: ClassificationContext
    ) -> list[TypeEvidence]:
        values = _non_empty(column.values)[:VALUE_CAP]
        if len(values) < MIN_VALUES or not (
            is_textual(column.data_type) or column.data_type.endswith("[]")
        ):
            return []
        lengths = sorted(len(x) for x in values)
        words = sorted(len(x.split()) for x in values)
        reading = read_name(column.column, column.table, column.schema, column.data_type)
        named_text = reading is not None and reading.type_key == "free_text_personal"
        free_text = named_text or (median(lengths) >= 18 and median(words) >= 3)
        subject, _ = table_subject(column.table, column.schema)
        counts: Counter[str] = Counter()
        for value in values:
            scan_text(value, counts)
        # Health words in a product description or an address are not health data.
        descriptive = reading is not None and reading.type_key in NOT_ABOUT_HEALTH
        if subject in ("catalog", "org", "reference") or descriptive:
            for sensitive in ("health_condition", "disability", "criminal_record"):
                counts.pop(sensitive, None)
        if not free_text:
            # Short categorical text about health (chief complaint, allergies, lab codes).
            health = counts.get("health_condition", 0)
            if health / len(values) >= 0.3:
                return [
                    _ev(
                        "content",
                        "health_terms",
                        "health_condition",
                        0.66,
                        Basis.OBSERVED,
                        "content_health_terms",
                        matched=health,
                        checked=len(values),
                    )
                ]
            return []
        if not counts:
            if subject in ("catalog", "org", "reference"):
                return []
            return [
                _ev(
                    "content",
                    "free_text",
                    "free_text_personal",
                    0.42,
                    Basis.OBSERVED,
                    "content_free_text_clean",
                    checked=len(values),
                )
            ]
        kinds = sorted(counts)
        strength = min(0.55 + 0.08 * len(kinds), 0.85)
        evidence = _ev(
            "content",
            "embedded_pii",
            "free_text_personal",
            strength,
            Basis.OBSERVED,
            "content_embedded",
            checked=len(values),
            found=", ".join(f"{k}:{counts[k]}" for k in kinds),
        )
        return [replace(evidence, contains=tuple(kinds))]


NOT_ABOUT_HEALTH = LOCATION_CONTACT_TYPES | {
    "full_name",
    "name_part",
    "product_catalog",
    "public_info",
    "job_info",
    "education",
}


# ============================================================== table context (raise only)
SENSITIVE_OR_ID_TYPES = (
    frozenset(
        {
            "medical_record_number",
            "health_condition",
            "medication",
            "genetic",
            "blood_type",
            "disability",
            "sick_leave",
            "biometric",
            "criminal_record",
            "religion_or_belief",
            "tribe_or_ethnicity",
            "political_opinion",
            "parent_unknown_indicator",
            "timestamp",
            "employee_id",
            "username_or_account",
            "full_name",
            "name_part",
            "date_of_birth",
            "insurance_policy",
        }
    )
    | CONTACT_ID_TYPES
)


CLINICAL_SCHEMAS = frozenset({"emr", "ehr", "clinical", "lab", "lis", "medical", "health"})
CRIMINAL_WORDS = frozenset(
    [
        "perpetrator",
        "perpetrators",
        "offender",
        "offenders",
        "criminal",
        "criminals",
        "suspect",
        "suspects",
        "inmate",
        "inmates",
        "prisoner",
        "prisoners",
        "convict",
        "convicts",
        "conviction",
        "convictions",
        "offence",
        "offense",
        "arrest",
        "arrests",
    ]
)


def _person_anchor(table: TableView, column: ColumnProfile) -> bool:
    """The table is about individuals: some sibling identifies a person."""
    others = [t for key, t in table.preliminary.items() if key != column.key]
    return any(
        t in PERSON_ID_TYPES or t in ("national_id", "iqama_number", "full_name") for t in others
    )


CONSENT_TABLE_WORDS = frozenset({"consent", "preference", "optin", "subscription", "permission"})
LINE_ITEM_WORDS = frozenset({"item", "line", "basket", "cart", "purchase"})


def _clinical(table: TableView) -> bool:
    words = set(name_tokens(table.name))
    if any(alternatives(w) & CLINICAL_WORDS for w in words):
        return True
    return (table.schema or "").lower() in CLINICAL_SCHEMAS


def _lookupish(table: TableView) -> bool:
    """Reference lists (Allergy_Type, lab_test_catalog) describe no one."""
    return any(alternatives(w) & LOOKUP_WORDS for w in name_tokens(table.name))


def _criminal(table: TableView) -> bool:
    return any(alternatives(w) & CRIMINAL_WORDS for w in name_tokens(table.name))


class TableContextProducer:
    """Sibling columns and the table's subject can raise a column, never lower it:
    patient keys in clinical tables, CVV next to a card number, person keys by reference."""

    name = "table"
    phase: Phase = "table"

    def produce(
        self, column: ColumnProfile, table: TableView, context: ClassificationContext
    ) -> list[TypeEvidence]:
        out: list[TypeEvidence] = []
        mine = table.preliminary.get(column.key, "unknown")
        siblings = {table.preliminary.get(c.key) for c in table.columns if c.key != column.key}
        values = _non_empty(column.values)
        words = name_tokens(column.column)

        # A key that references a person table carries that person's identifier type.
        target = column.references and table.batch_preliminary.get(column.references)
        if target in PERSON_ID_TYPES and mine not in PERSON_ID_TYPES | CONTACT_ID_TYPES:
            out.append(
                _ev(
                    "table",
                    "references_person",
                    target,
                    0.72,
                    Basis.RULE,
                    "table_references_person",
                    target=column.references or "",
                )
            )

        subject, subject_person = table_subject(table.name, table.schema)
        table_words = {singular(w) for w in name_tokens(table.name)}
        own_words = {singular(w) for w in words if not alternatives(w) & ID_MARKERS}
        if (
            column.is_primary_key
            and subject == "person"
            and subject_person
            and mine == "internal_reference"
            and own_words <= table_words
            # customers.id is a person key; payroll.payroll_id or addresses.address_id are not.
            and table_subject(table.name)[0] == "person"
            and all((e := entity_of(w)) is not None and e[0] == "person" for w in own_words)
        ):
            out.append(
                _ev(
                    "table",
                    "person_primary_key",
                    subject_person,
                    0.66,
                    Basis.RULE,
                    "table_person_key",
                    table=table.name,
                )
            )
        plain = mine in (
            "internal_reference",
            "unknown",
            "public_info",
            "product_catalog",
        ) and not (
            column.is_primary_key
            or _base_type(column.data_type).startswith(("date", "timestamp", "time"))
        )
        if plain and table_words & CONSENT_TABLE_WORDS and not _has_any(words, ID_MARKERS):
            out.append(
                _ev(
                    "table",
                    "consent_table",
                    "consent_or_preference",
                    0.6,
                    Basis.RULE,
                    "table_consent",
                    table=table.name,
                )
            )
        if (
            plain
            and table_words & LINE_ITEM_WORDS
            and _has_any(words, frozenset({"product", "sku", "item"}))
        ):
            out.append(
                _ev(
                    "table",
                    "line_item",
                    "purchase_history",
                    0.6,
                    Basis.RULE,
                    "table_purchase",
                    table=table.name,
                )
            )

        if "card_number" in siblings:
            if (
                values
                and all(re.fullmatch(r"\d{3}", x.strip()) for x in values)
                and mine != "card_token_or_last4"
            ):
                out.append(
                    _ev(
                        "table",
                        "cvv_next_to_pan",
                        "credential_secret",
                        0.74,
                        Basis.RULE,
                        "table_cvv",
                    )
                )
            if mine == "full_name" or (
                values and _share(values, lambda x: _looks_like_person_name(x) > 0) >= 0.5
            ):
                out.append(
                    _ev("table", "cardholder", "full_name", 0.6, Basis.RULE, "table_cardholder")
                )

        descriptive = mine not in SENSITIVE_OR_ID_TYPES and not (
            column.is_primary_key
            or column.is_foreign_key
            or _has_any(words, ID_MARKERS)
            or _base_type(column.data_type).startswith(("date", "timestamp", "time"))
        )
        keyish = (
            column.is_primary_key
            or column.is_foreign_key
            or _has_any(words, ID_MARKERS)
            or _base_type(column.data_type).startswith(("date", "timestamp"))
        )
        plain_or_text = mine in (
            "internal_reference",
            "free_text_personal",
            "unknown",
            "public_info",
            "timestamp",
        )
        if _criminal(table) and descriptive:
            out.append(
                _ev(
                    "table",
                    "criminal_table",
                    "criminal_record",
                    0.6,
                    Basis.RULE,
                    "table_criminal",
                    table=table.name,
                )
            )
        if _clinical(table):
            patient_word = any(
                alternatives(w) & {"patient", "pt", "pat", "mareed", "مريض"} for w in words
            )
            if patient_word and mine not in ("medical_record_number",):
                out.append(
                    _ev(
                        "table",
                        "patient_key",
                        "medical_record_number",
                        0.75,
                        Basis.RULE,
                        "table_patient_key",
                        table=table.name,
                    )
                )
            elif (
                (_person_anchor(table, column) or not _lookupish(table))
                and mine not in SENSITIVE_OR_ID_TYPES
                and not (
                    column.is_primary_key
                    or column.is_foreign_key
                    or _has_any(words, ID_MARKERS)
                    or _base_type(column.data_type).startswith(("date", "timestamp", "time"))
                )
            ):
                leave = any("leave" in alternatives(w) for w in name_tokens(table.name))
                out.append(
                    _ev(
                        "table",
                        "clinical_table",
                        "sick_leave" if leave else "health_condition",
                        0.58,
                        Basis.RULE,
                        "table_clinical",
                        table=table.name,
                    )
                )
        elif _sick_leave_table(table) and plain_or_text and not keyish:
            out.append(
                _ev(
                    "table",
                    "sick_leave_table",
                    "sick_leave",
                    0.62,
                    Basis.RULE,
                    "table_clinical",
                    table=table.name,
                )
            )
        return out


def _sick_leave_table(table: TableView) -> bool:
    words = name_tokens(table.name)
    return any(w in ("leave", "leaves") for w in words) and any(
        w in ("sick", "medical") for w in words
    )


def default_producers() -> list[SignalProducer]:
    """The rules-only producer list (Phase 4 appends the LLM producer)."""
    return [
        ChecksumProducer(),
        PatternProducer(),
        NameLexiconProducer(),
        CommentProducer(),
        ProfileProducer(),
        ContentScanProducer(),
        TableContextProducer(),
    ]
