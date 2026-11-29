"""`risk.extract_facts`: a free-text activity description (Arabic or English) -> suggested facts.

Pure functions only. `build_messages` masks the description and writes the prompt; `parse`
turns the model's JSON (already validated against `ExtractFactsLlm`) into suggestions:

* every value is re-validated against the facts schema (`FactsIn`); invalid ones are dropped and
  listed, never repaired by guessing;
* a value that would *lower* the provisional risk (a `false`, `none`, an empty list, a narrow
  access scope, a stated retention, a small count, a non-marketing purpose...) is kept only when
  the model quotes words that really are in the description. "Lower" is checked with the engine
  itself, incrementally (`_ground`): the unquoted answers kept remove no factor or DPIA trigger
  that the quoted answers leave present. Raising answers need no quote: they can only make the
  assessment more cautious;
* a quote counts only if it is verbatim and specific (a phrase, not the whole description);
* the missing list is computed by code from the required facts, not asked of the model.

Everything returned is a suggestion (`ai_suggested`): a person confirms it, and until then the
engine ignores it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal

from pydantic import Field, ValidationError, WithJsonSchema, create_model

from app.modules.risk.ai_types import (
    DroppedSuggestion,
    ExtractFactsOutput,
    SuggestedDataType,
    SuggestedFact,
)
from app.modules.risk.engine import assess
from app.modules.risk.facts import (
    RETENTION_PATTERN,
    AccessScope,
    AutomatedDecisions,
    CollectionSource,
    ControllerType,
    FactsIn,
    LegalBasis,
    PurposeCategory,
    RecipientRole,
    SubjectCategory,
)
from app.modules.risk.llm import LlmOutput, Message, redact_text
from app.modules.risk.rules import RiskRules
from app.modules.risk.taxonomy import Taxonomy

MAX_TEXT = 4000
GROUNDED_CONFIDENCE = 0.6
UNGROUNDED_CONFIDENCE = 0.4


# ---------------------------------------------------------------------- model contract
class LlmRecipient(LlmOutput):
    name: str = Field(max_length=120, description="Who receives the data")
    role: RecipientRole
    country: str | None = Field(default=None, max_length=2, description="ISO code, e.g. US")


class LlmEvidence(LlmOutput):
    quote: str = Field(max_length=200, description="Exact words copied from the description")
    field: str = Field(max_length=60, description="The field or data type code it supports")


class ExtractFactsLlm(LlmOutput):
    """What the model must return: the evidence first (quotes from the description), then the
    facts. Every fact is optional: absent means not stated."""

    evidence: list[LlmEvidence] = Field(max_length=30)
    purpose_category: PurposeCategory | None = None
    legal_basis: LegalBasis | None = None
    controller_type: ControllerType | None = None
    data_subject_categories: list[SubjectCategory] | None = Field(default=None, max_length=10)
    data_subjects_count: int | None = Field(default=None, ge=0)
    large_scale: bool | None = None
    collection_sources: list[CollectionSource] | None = Field(default=None, max_length=5)
    recipients: list[LlmRecipient] | None = Field(default=None, max_length=10)
    transfers_outside_ksa: bool | None = None
    transfer_countries: list[str] | None = Field(default=None, max_length=10)
    retention_period: str | None = Field(default=None, max_length=40)
    automated_decisions: AutomatedDecisions | None = None
    profiling: bool | None = None
    continuous_monitoring: bool | None = None
    new_technology: bool | None = None
    links_datasets_from_different_sources: bool | None = None
    access_scope: AccessScope | None = None
    serious_harm_likely: bool | None = None
    data_types: list[str] = Field(default_factory=list, max_length=20)


def contract_with_types(type_keys: Sequence[str]) -> type[ExtractFactsLlm]:
    """`ExtractFactsLlm` whose `data_types` items are limited to `type_keys` in the schema
    (the model's grammar can then only produce known taxonomy keys)."""
    item = Annotated[str, WithJsonSchema({"type": "string", "enum": list(type_keys)})]
    return create_model(
        "ExtractFactsLlm",
        __base__=ExtractFactsLlm,
        data_types=(list[item], Field(default_factory=list, max_length=20)),
    )


FACT_FIELDS: tuple[str, ...] = tuple(
    name for name in ExtractFactsLlm.model_fields if name not in ("data_types", "evidence")
)

# ---------------------------------------------------------------------- prompt
SYSTEM = """You read a short description of one way an organisation uses personal data (a \
processing activity) and fill in facts for a privacy risk assessment under the Saudi Personal \
Data Protection Law (PDPL). Answer with one JSON object.

Rules:
1. First write the evidence: for each fact, copy 2 to 8 exact words from the description that \
state it (quote) and name the field or data type code they support (field). One item per field.
2. Then fill ONLY the fields that have an evidence item, using only what the description states \
or clearly implies. Leave every other field out: a short description supports only a few \
fields. Never guess and never fill a field just because it exists.
3. false, "none", "need_to_know" and empty lists are answers too: give them only when the \
description says so (for example "no recipients", "the data stays in the Kingdom").
4. Use the codes below exactly. Codes stay in English even when the description is in Arabic; \
quotes stay in the language of the description.

Fields:
- purpose_category: service_delivery | account_management | marketing | advertising_awareness | \
analytics | profiling_personalisation | research_statistics | security_fraud_prevention | \
legal_compliance | employment_hr | health_care | other
- legal_basis: consent | previous_agreement (a contract with the person) | another_law (a legal \
obligation) | actual_interest | vital_interest | public_entity_security_judicial | \
public_interest | legitimate_interest | undetermined (the description says it is not decided)
- controller_type: private_entity | public_entity (a government body) | natural_person
- data_subject_categories: customers | employees | job_applicants | patients | students | \
minors (children) | website_visitors | business_contacts | public | other
- data_subjects_count: number of people as an integer (300,000 -> 300000; two million -> 2000000)
- large_scale: true only when the description calls the processing large-scale
- collection_sources: data_subject | legal_guardian (parents) | third_party (brokers, bureaus, \
other companies) | publicly_available | other_internal_system
- recipients: organisations that receive the data. role: processor (a vendor or provider acting \
for the organisation: hosting, cloud, payroll, telematics, analytics) | sub_processor | \
independent_controller (uses the data for its own purposes: insurers, banks, credit bureaus, \
hospitals) | public_entity (a ministry or authority) | other. country: 2-letter ISO code when \
stated (US, AE, IE, GB, IN, SA)
- transfers_outside_ksa: true when data is hosted, sent or accessed outside Saudi Arabia; false \
only when the description says it stays in the Kingdom
- transfer_countries: 2-letter ISO codes of the countries outside Saudi Arabia
- retention_period: ISO 8601 duration (P90D, P6M, P2Y), or indefinite (no end date), or \
until_purpose_ends
- automated_decisions: none | assistive (a system scores or flags, a person decides) | \
solely_automated (the system decides alone)
- profiling: true when people are profiled, scored, segmented or shown personalised content
- continuous_monitoring: true for continuous tracking, CCTV, GPS, constant scanning of \
messages or meter readings
- new_technology: true for AI or machine-learning models, face recognition, biometrics or other \
new technology
- links_datasets_from_different_sources: true when datasets from different sources are linked, \
combined or enriched
- access_scope: need_to_know | team | organisation_wide (everyone in the organisation can open it)
- serious_harm_likely: true only when the description says serious harm is likely
- data_types: kinds of personal data, using these codes:
{types}"""


def type_lines(type_labels: Mapping[str, str]) -> str:
    return "; ".join(f"{key} ({label})" for key, label in type_labels.items())


def build_messages(text: str, *, type_labels: Mapping[str, str]) -> list[Message]:
    """The chat messages for one description. The description is masked first."""
    masked = redact_text(text)[:MAX_TEXT]
    return [
        {"role": "system", "content": SYSTEM.replace("{types}", type_lines(type_labels))},
        {
            "role": "user",
            "content": f"Description:\n<<<\n{masked}\n>>>\nReturn the JSON object.",
        },
    ]


# ---------------------------------------------------------------------- parsing
_PUNCT_EDGES = re.compile(r"^[\W_]+|[\W_]+$")
_WS = re.compile(r"\s+")
_DURATION = re.compile(
    r"^(\d+)\s*(d|day|days|w|week|weeks|m|month|months|y|yr|year|years|"
    r"يوم|أيام|يوما|يوماً|أسبوع|أسابيع|شهر|أشهر|شهور|سنة|سنوات|عام|أعوام)$",
    re.IGNORECASE,
)
_ISO_RETENTION = RETENTION_PATTERN
_UNIT = {"d": "D", "w": "W", "m": "M", "y": "Y"}
_ARABIC_UNIT = {
    "يوم": "D",
    "أيام": "D",
    "يوما": "D",
    "يوماً": "D",
    "أسبوع": "W",
    "أسابيع": "W",
    "شهر": "M",
    "أشهر": "M",
    "شهور": "M",
    "سنة": "Y",
    "سنوات": "Y",
    "عام": "Y",
    "أعوام": "Y",
}
Grounding = Literal["none", "lowering", "all"]


def _norm(text: str) -> str:
    return _WS.sub(" ", text).strip().casefold()


MAX_QUOTE_WORDS = 10
MAX_QUOTE_SHARE = 0.6


def grounded(quote: str, text: str) -> bool:
    """True when `quote` is specific evidence from `text`: it appears there verbatim (trimmed
    of edge punctuation; case and whitespace differences only) and is a phrase, not the whole
    description (at most 10 words and, in a longer description, at most 60% of it)."""
    needle = _norm(_PUNCT_EDGES.sub("", quote))
    haystack = _norm(text)
    if len(needle) < 3 or needle not in haystack:
        return False
    words, total = len(needle.split()), len(haystack.split())
    return words <= MAX_QUOTE_WORDS and (total < 10 or words <= MAX_QUOTE_SHARE * total)


def normalise_retention(value: str) -> str | None:
    """`P2Y` stays; `2 years`, `90 days`, `سنتان`-style words are not guessed: None."""
    raw = value.strip()
    lowered = raw.lower().replace("_", " ")
    if lowered in ("indefinite", "indefinitely", "no end date", "forever", "unlimited"):
        return "indefinite"
    if lowered in ("until purpose ends", "until the purpose ends"):
        return "until_purpose_ends"
    candidate = raw.upper() if raw.upper().startswith("P") else raw
    if _ISO_RETENTION.match(candidate):
        return candidate
    match = _DURATION.match(raw)
    if match:
        unit_word = match.group(2)
        unit = _ARABIC_UNIT.get(unit_word) or _UNIT[unit_word.lower()[0]]
        return f"P{int(match.group(1))}{unit}"
    return None


def _clean(path: str, value: Any) -> Any:
    """Normalise one value toward the facts schema; None means "not usable"."""
    if path == "retention_period":
        return normalise_retention(str(value))
    if path == "transfer_countries":
        return sorted({str(c).strip().upper() for c in value})
    if path == "recipients":
        out = []
        for item in value:
            country = (item.get("country") or "").strip().upper() or None
            out.append({"name": item["name"].strip(), "role": item["role"], "country": country})
        return out
    if isinstance(value, list):
        return list(dict.fromkeys(value))
    return value


def engine_input(
    facts: Mapping[str, Any], types: Sequence[str], taxonomy: Taxonomy
) -> dict[str, Any]:
    """Suggested facts as the engine reads them (data types with their taxonomy defaults)."""
    out: dict[str, Any] = {"activity_id": "suggestion", **facts}
    if types:
        out["data_categories"] = [
            {
                "type": t,
                "pdpl_category": taxonomy.types[t].pdpl,
                "flags": list(taxonomy.types[t].flags),
            }
            for t in types
        ]
    return out


def present_factors(
    facts: Mapping[str, Any], types: Sequence[str], rules: RiskRules, taxonomy: Taxonomy
) -> set[str]:
    """Severity floors and aggravations, likelihood factors and DPIA triggers present (true or
    unknown) for these facts. Levels are monotone in this set."""
    result = assess(engine_input(facts, types, taxonomy), [], rules, taxonomy)
    return {*result.severity_factors, *result.likelihood_factors, *result.dpia_triggers}


def _valid(path: str, value: Any) -> bool:
    try:
        FactsIn.model_validate({path: value})
    except ValidationError:
        return False
    return True


_NUMBER_WORDS = {"thousand": 1_000, "k": 1_000, "million": 1_000_000, "m": 1_000_000}
_NUMBER = re.compile(r"(\d[\d,.\s]*\d|\d)\s*(thousand|million|k|m)?\b", re.IGNORECASE)


def count_in_text(value: int, text: str) -> bool:
    """True when the description itself states `value` (digits, optionally with thousand
    separators or a "thousand"/"million" word). Checked by code, not by the model's quote."""
    for match in _NUMBER.finditer(text):
        digits = re.sub(r"[,\s]", "", match.group(1))
        try:
            number = float(digits)
        except ValueError:
            continue
        unit = (match.group(2) or "").lower()
        if int(number * _NUMBER_WORDS.get(unit, 1)) == value:
            return True
    return False


GENERIC_TYPE_FIELDS = frozenset({"data_types", "data_type", "data_categories"})
# More types than this in one answer reads as an enumeration of the taxonomy (a known failure
# of constrained decoding over a long enum), not as extraction: each type then needs its own
# quote.
MAX_PLAUSIBLE_TYPES = 12


def _data_types(
    keys: Sequence[str],
    quotes: Mapping[str, str],
    type_keys: Sequence[str],
    grounding: Grounding,
    dropped: list[DroppedSuggestion],
) -> list[SuggestedDataType]:
    """Known taxonomy types only (a data type can only raise risk, so it needs a quote only
    under the `all` policy, or when the list looks like an enumeration)."""
    known = set(type_keys)
    unique = list(dict.fromkeys(keys))
    enumeration = grounding != "none" and len(unique) > MAX_PLAUSIBLE_TYPES
    generic = (
        "" if enumeration else next((quotes[f] for f in GENERIC_TYPE_FIELDS if f in quotes), "")
    )
    out: list[SuggestedDataType] = []
    for key in unique:
        if key not in known:
            dropped.append(DroppedSuggestion(path=f"data_types.{key}", reason="unknown_type"))
            continue
        quote = quotes.get(key, "") or generic
        if not quote and (grounding == "all" or enumeration):
            dropped.append(DroppedSuggestion(path=f"data_types.{key}", reason="ungrounded"))
            continue
        out.append(
            SuggestedDataType(
                type=key,
                confidence=GROUNDED_CONFIDENCE if quote else UNGROUNDED_CONFIDENCE,
                evidence=quote,
            )
        )
    return out


def _ground(
    candidates: Sequence[tuple[str, Any, str]],
    types: Sequence[str],
    rules: RiskRules,
    taxonomy: Taxonomy,
    grounding: Grounding,
    dropped: list[DroppedSuggestion],
) -> set[str]:
    """Paths to keep. Quoted answers always; under `lowering`, an unquoted answer only if it
    lowers nothing in the contexts of `_lowers`: the suggested data types, the quoted answers and
    those kept so far, with everything else unknown, fully completed by the least risky answers,
    or completed one fact at a time (an answer can look harmless while other facts are unknown
    and lower the result once they are answered). A heuristic search, not a proof over every
    possible completion."""
    if grounding == "none":
        return {path for path, _, _ in candidates}
    facts = {path: value for path, value, quote in candidates if quote}
    kept = set(facts)
    if grounding == "all":
        dropped.extend(
            DroppedSuggestion(path=p, reason="ungrounded") for p, _, q in candidates if not q
        )
        return kept
    for path, value, quote in candidates:
        if quote:
            continue
        if _lowers(facts, path, value, types, rules, taxonomy):
            dropped.append(DroppedSuggestion(path=path, reason="ungrounded_lowering"))
            continue
        facts[path] = value
        kept.add(path)
    return kept


# The least risky answer to each fact: the completion against which an answer is checked.
LOW_RISK: dict[str, Any] = {
    "purpose_category": "service_delivery",
    "legal_basis": "previous_agreement",
    "controller_type": "private_entity",
    "data_subject_categories": ["customers"],
    "data_subjects_count": 0,
    "large_scale": False,
    "collection_sources": ["data_subject"],
    "recipients": [],
    "transfers_outside_ksa": False,
    "transfer_countries": [],
    "retention_period": "P1Y",
    "automated_decisions": "none",
    "profiling": False,
    "continuous_monitoring": False,
    "new_technology": False,
    "links_datasets_from_different_sources": False,
    "access_scope": "need_to_know",
    "serious_harm_likely": False,
}
LOW_RISK_TYPES = ("email",)


def _lowers(
    facts: Mapping[str, Any],
    path: str,
    value: Any,
    types: Sequence[str],
    rules: RiskRules,
    taxonomy: Taxonomy,
) -> bool:
    """Does `path = value` remove a present factor, compared with `path` unknown, in context
    (a) `facts` alone, (b) `facts` completed with the least risky answers, or (c) `facts` plus
    any one other least risky answer (one side of an "or" inside an "and")?"""
    completed = {k: v for k, v in LOW_RISK.items() if k not in facts and k != path}
    completion_types = list(types) or list(LOW_RISK_TYPES)
    contexts: list[tuple[dict[str, Any], Sequence[str]]] = [
        (dict(facts), types),
        ({**completed, **facts}, completion_types),
        (dict(facts), completion_types),
    ]
    contexts += [({**facts, name: answer}, types) for name, answer in completed.items()]
    for context, ctx_types in contexts:
        before = present_factors(context, ctx_types, rules, taxonomy)
        after = present_factors({**context, path: value}, ctx_types, rules, taxonomy)
        if not before <= after:
            return True
    return False


def parse(
    out: ExtractFactsLlm,
    text: str,
    *,
    required: Sequence[str],
    rules: RiskRules,
    taxonomy: Taxonomy,
    grounding: Grounding = "lowering",
) -> ExtractFactsOutput:
    """Turn the model's answer into checked suggestions (see the module docstring).

    `grounding` says which answers need a quote found verbatim in the description: `lowering`
    (the default: answers that would lower the provisional risk, checked with the engine),
    `all`, or `none` (only for the evaluation of the raw model output).
    """
    masked = redact_text(text)[:MAX_TEXT]
    quotes: dict[str, str] = {}
    for item in out.evidence:
        field = item.field.strip().casefold()
        if field not in quotes and grounded(item.quote, masked):
            quotes[field] = item.quote.strip()
    raw = out.model_dump(exclude={"data_types", "evidence"})
    dropped: list[DroppedSuggestion] = []
    data_types = _data_types(out.data_types, quotes, list(taxonomy.types), grounding, dropped)
    candidates: list[tuple[str, Any, str]] = []
    for path in FACT_FIELDS:
        value = raw.get(path)
        if value is None:
            continue
        if value == [] and path in ("data_subject_categories", "collection_sources"):
            dropped.append(DroppedSuggestion(path=path, reason="empty"))
            continue
        cleaned = _clean(path, value)
        if cleaned is None or not _valid(path, cleaned):
            dropped.append(DroppedSuggestion(path=path, reason="invalid"))
            continue
        quote = quotes.get(path, "")
        if not quote and path == "data_subjects_count" and count_in_text(cleaned, masked):
            quote = str(cleaned)
        candidates.append((path, cleaned, quote))
    kept = _ground(candidates, [d.type for d in data_types], rules, taxonomy, grounding, dropped)
    facts = [
        SuggestedFact(
            path=path,
            value=value,
            confidence=GROUNDED_CONFIDENCE if quote else UNGROUNDED_CONFIDENCE,
            evidence=quote,
        )
        for path, value, quote in candidates
        if path in kept
    ]
    found = {f.path for f in facts if not (f.path == "legal_basis" and f.value == "undetermined")}
    if data_types:
        found.add("data_categories")
    if text.strip():
        found.add("purpose")
    return ExtractFactsOutput(
        facts=facts,
        data_types=data_types,
        missing=[p for p in required if p not in found],
        engine="model",
        dropped=dropped,
    )
