"""`risk.extract_facts`, pipeline v2 (Phase 8): grouped extraction, an evidence pass, normalisation.

Pure functions and contracts only; `ai.ModelFactExtractor` runs the calls. The pipeline:

1. **Grouped extraction.** Five short, schema-guided prompts (purpose; people and sources;
   sharing, transfers and retention; processing features; data types), each with two examples
   drawn from the train split of the real descriptions. Every answer is a `{quote, value}` pair:
   the model copies the words first, then gives the value, so the evidence is tied to its field.
2. **Normalisation by code** (`normalise.py`): country names to ISO codes, retention words
   ("seven years", "سنتين") to ISO durations; a count is checked against the digits of the text.
3. **The shipped checks, unchanged.** The answers are turned into the v1 contract
   (`ExtractFactsLlm`: an evidence list and the values) and go through `extract_facts.parse`, so
   a value that would lower the risk is kept only with a specific verbatim quote, exactly as in
   v1 (same `grounded`, same engine-based `_lowers` test).
4. **Evidence pass.** For each answer that check drops as `ungrounded_lowering`, one more call
   asks for the exact words that state it (or `stated: false`); the new quotes go through the
   same `parse` again. The pass can only add quotes that `grounded` accepts; it never relaxes it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any

from pydantic import BaseModel, Field, WithJsonSchema, create_model

from app.modules.risk.ai_types import ExtractFactsOutput
from app.modules.risk.facts import (
    AccessScope,
    AutomatedDecisions,
    CollectionSource,
    ControllerType,
    LegalBasis,
    PurposeCategory,
    RecipientRole,
    SubjectCategory,
)
from app.modules.risk.llm import LlmOutput, Message, redact_text
from app.modules.risk.prompts.cues import supports, supports_type
from app.modules.risk.prompts.extract_facts import (
    MAX_TEXT,
    ExtractFactsLlm,
    LlmEvidence,
    LlmRecipient,
    grounded,
    parse,
)
from app.modules.risk.prompts.normalise import (
    country_code,
    country_named,
    counts_in_text,
    fold,
    retention_code,
)
from app.modules.risk.rules import RiskRules
from app.modules.risk.taxonomy import Taxonomy

QUOTE = Field(max_length=160, description="2 to 10 exact words copied from the description")

# Code-side checks of v2 (decided on dev, docs/evaluation-ai-tasks.md Phase 8). Each can only
# withhold answers. CUE_MODE: an answer whose quote lacks words of its kind (`cues.supports`) is
# dropped ("drop"), kept without its quote ("unquote": `parse` then withholds it only if it
# lowers the risk) or not checked ("off"). TYPES_NEED_QUOTE: a data type needs its own verbatim
# quote. COUNT_CHECK: a count must be stated in digits next to a word for people.
CUE_MODE = "drop"
TYPES_NEED_QUOTE = True
COUNT_CHECK = True


# ---------------------------------------------------------------------- answer contracts
class PurposeAnswer(LlmOutput):
    quote: str = QUOTE
    value: PurposeCategory


class BasisAnswer(LlmOutput):
    quote: str = QUOTE
    value: LegalBasis


class ControllerAnswer(LlmOutput):
    quote: str = QUOTE
    value: ControllerType


class SubjectAnswer(LlmOutput):
    quote: str = QUOTE
    value: SubjectCategory


class SourceAnswer(LlmOutput):
    quote: str = QUOTE
    value: CollectionSource


class CountAnswer(LlmOutput):
    quote: str = QUOTE
    value: int = Field(ge=0)


class FlagAnswer(LlmOutput):
    quote: str = QUOTE
    value: bool


class TextAnswer(LlmOutput):
    quote: str = QUOTE
    value: str = Field(max_length=60)


class RecipientAnswer(LlmOutput):
    quote: str = QUOTE
    name: str = Field(max_length=120)
    role: RecipientRole
    country: str | None = Field(default=None, max_length=40)


class DecisionAnswer(LlmOutput):
    quote: str = QUOTE
    value: AutomatedDecisions


class AccessAnswer(LlmOutput):
    quote: str = QUOTE
    value: AccessScope


class PurposeGroup(LlmOutput):
    purpose_category: PurposeAnswer | None = None
    legal_basis: BasisAnswer | None = None
    controller_type: ControllerAnswer | None = None


class PeopleGroup(LlmOutput):
    data_subject_categories: list[SubjectAnswer] = Field(default_factory=list, max_length=10)
    data_subjects_count: CountAnswer | None = None
    large_scale: FlagAnswer | None = None
    collection_sources: list[SourceAnswer] = Field(default_factory=list, max_length=5)


class SharingGroup(LlmOutput):
    recipients: list[RecipientAnswer] = Field(default_factory=list, max_length=10)
    no_recipients: FlagAnswer | None = Field(
        default=None, description="true only when the description says nobody receives the data"
    )
    transfers_outside_ksa: FlagAnswer | None = None
    transfer_countries: list[TextAnswer] = Field(default_factory=list, max_length=10)
    retention_period: TextAnswer | None = None
    access_scope: AccessAnswer | None = None


class ProcessingGroup(LlmOutput):
    automated_decisions: DecisionAnswer | None = None
    profiling: FlagAnswer | None = None
    continuous_monitoring: FlagAnswer | None = None
    new_technology: FlagAnswer | None = None
    links_datasets_from_different_sources: FlagAnswer | None = None
    serious_harm_likely: FlagAnswer | None = None


class TypeAnswer(LlmOutput):
    quote: str = QUOTE
    value: str


class TypesGroup(LlmOutput):
    data_types: list[TypeAnswer] = Field(default_factory=list, max_length=20)


def types_group_with(type_keys: Sequence[str]) -> type[TypesGroup]:
    """`TypesGroup` whose `value` is limited to the taxonomy keys in the schema."""
    key = Annotated[str, WithJsonSchema({"type": "string", "enum": list(type_keys)})]
    answer = create_model("TypeAnswer", __base__=TypeAnswer, value=(key, ...))
    return create_model(
        "TypesGroup",
        __base__=TypesGroup,
        data_types=(list[answer], Field(default_factory=list, max_length=20)),
    )


class EvidenceItem(LlmOutput):
    key: str
    stated: bool
    quote: str = QUOTE


class EvidencePass(LlmOutput):
    answers: list[EvidenceItem] = Field(default_factory=list, max_length=20)


def evidence_contract(keys: Sequence[str]) -> type[EvidencePass]:
    key = Annotated[str, WithJsonSchema({"type": "string", "enum": list(keys)})]
    item = create_model("EvidenceItem", __base__=EvidenceItem, key=(key, ...))
    return create_model(
        "EvidencePass",
        __base__=EvidencePass,
        answers=(list[item], Field(default_factory=list, max_length=20)),
    )


# ---------------------------------------------------------------------- prompts
HEADER = """You read a description of one way an organisation uses personal data (a processing \
activity) and fill in facts for a privacy risk assessment. The description may be in Arabic or \
English. Answer with one JSON object.

How to answer:
- Give a field only when the description states it or clearly implies it. Leave every other \
field out: most descriptions state only some fields. Never guess from what is usual.
- Every answer is {"quote": ..., "value": ...}. First copy the quote: 2 to 10 words exactly as \
they appear in the description (same language, same spelling, no translation, no "..."). Then \
give the value. Codes stay in English even for an Arabic description.
- false, "none", empty and narrow answers need words that say so ("is not shared", "stays in \
the country", "only authorised staff").
- "The country" means the organisation's own country (Saudi Arabia for a Saudi organisation).

Fields:
{fields}

Examples:
{examples}"""

PURPOSE_FIELDS = """- purpose_category (the main purpose): service_delivery (providing a service, \
benefit, licence, permit, booking or payment people ask for) | account_management (user \
accounts, sign-in) | marketing | advertising_awareness (public information campaigns) | \
analytics | profiling_personalisation | research_statistics (statistics, census, surveys, \
research) | security_fraud_prevention (fraud, identity checks, security, CCTV, investigations) | \
legal_compliance (a legal duty: tax compliance, regulatory reporting, enforcement, audit) | \
employment_hr (staff, recruitment, payroll) | health_care (diagnosis, treatment, care, public \
health) | other
- legal_basis (only when named): consent ("with your consent", "موافقتك") | previous_agreement \
(a contract) | another_law (a law or regulation requires or authorises it: "under section 5 of \
the Act", "5 U.S.C. 301", "required by law", "بموجب نظام") | public_interest ("public task", \
"official authority", "public interest", "المصلحة العامة") | public_entity_security_judicial \
(national security, law enforcement, courts) | vital_interest | legitimate_interest | \
actual_interest | undetermined (the description says it is not decided)
- controller_type: public_entity (a ministry, department, agency, authority, government; \
"وزارة", "هيئة") | private_entity (a company) | natural_person. Only when the description names \
or describes the organisation; "we" alone is not enough."""

PEOPLE_FIELDS = """- data_subject_categories (a list, every group named): customers (people who \
use or apply for the service, benefit, licence, travel or programme: claimants, taxpayers, \
travellers, applicants, users, subscribers, donors, pilgrims; "المستفيدين", "العملاء") | \
employees (staff, officers, contractors working for the organisation, drivers, couriers) | \
job_applicants | patients | students (pupils, learners) | minors (children, under 18; add it \
next to students when they are children) | website_visitors | business_contacts | public \
(the population, census respondents, households, people passing a camera) | other \
(offenders, prisoners, relatives, witnesses...)
- data_subjects_count: the number of people when a number is stated (3,000 drivers -> 3000; \
2 million -> 2000000)
- large_scale: true when the description says large-scale, covers a whole population (every \
person or household, all taxpayers) or 100,000 people or more; false only when it says small
- collection_sources (a list): data_subject (people give it themselves: forms, applications, \
interviews, "you provide") | legal_guardian (parents give a child's data) | third_party \
(other organisations, agencies, employers, banks, courts) | publicly_available | \
other_internal_system (the organisation's own other systems or records)"""

SHARING_FIELDS = """- recipients (a list): each organisation, or kind of organisation, that \
receives or can access the data outside the organisation's own staff. name: short English \
name; role: processor (a contractor, vendor, cloud, hosting or service provider acting for the \
organisation) | sub_processor | independent_controller (a company or body using it for its \
own purposes: banks, insurers, employers, airlines) | public_entity (another government body, \
police, courts, regulators, foreign authorities) | other; country: the country name as \
written, only when stated
- no_recipients: true only when the description says the data is not shared with anyone
- transfers_outside_ksa: true when the data is sent, stored or accessed outside the \
organisation's country; false only when the description says it stays inside the country
- transfer_countries (a list): each named destination country outside the organisation's \
country, as written (e.g. "Ireland", "الإمارات"); not regions such as "the EU"
- retention_period: how long the main records are kept, copied as words ("7 years", "30 days", \
"سنتين", "عشر سنوات"), or "indefinitely", or "until the purpose ends" (as long as necessary)
- access_scope: need_to_know (only authorised staff who need it, role-based) | team (one named \
team or unit) | organisation_wide (everyone in the organisation)"""

PROCESSING_FIELDS = """- automated_decisions: solely_automated (decisions made by a system \
without a person) | assistive (a system scores, matches, flags or recommends and a person \
decides) | none (the description says no automated decisions are made)
- profiling: true when people are profiled, risk-scored, segmented or shown personalised \
content; false only when the description says so
- continuous_monitoring: true for ongoing tracking or monitoring of people (CCTV, location \
tracking, GPS, monitoring of staff systems use, continuous vetting); false only when stated
- new_technology: true for artificial intelligence, machine learning, facial recognition, \
fingerprints or other biometric matching, or a technology the description presents as new or \
a pilot; false only when stated
- links_datasets_from_different_sources: true when datasets from different sources are \
matched, linked, combined or cross-checked; false only when stated
- serious_harm_likely: only when the description says serious harm is likely (or unlikely)"""

TYPES_FIELDS = """- data_types (a list): every kind of personal data the description names, one \
item per kind with its own quote, using these codes (most specific first; leave out kinds that \
are not named):
{types}
Mapping notes: any national identifier (national ID, iqama, social security or national \
insurance number, tax number) -> national_id (iqama -> iqama_number); passport -> \
passport_number; photographs, face images, video -> photo; fingerprints, face templates, \
voiceprints -> biometric; health, medical, disability -> health_condition (disability when \
named); offences, convictions -> criminal_record; bank account -> iban; income, salary, \
benefits amounts -> salary_income; job, employer -> job_info; qualifications, school records -> \
education; family members, dependants, next of kin -> family_member; ethnicity, cultural \
background -> tribe_or_ethnicity; nationality, country of birth -> nationality; address -> \
street_address; cookies, browsing, usage -> online_behavior; call recordings, case notes, \
correspondence -> free_text_personal."""

# Examples: short verbatim fragments of the *train* split (ml/eval_tasks/risk_real), never dev
# or test, answered per the annotation guide.
PURPOSE_EXAMPLES = """Description: "Electronic submission of Individual Case Safety Reports \
(ICSRs) by NCAs and MAHs containing information on suspected adverse reactions related to \
medicines … Pseudonymised reports of suspected adverse reactions are maintained for as long as \
EV is in operation in accordance with Article 24(1) of Regulation No 726/2004."
Answer: {"purpose_category": {"quote": "suspected adverse reactions related to medicines", \
"value": "health_care"}, "legal_basis": {"quote": "in accordance with Article 24(1) of \
Regulation", "value": "another_law"}}

Description: "تقوم وزارة التعليم بجمع الحد الأدنى من البيانات الشخصية للمستفيدين الذي يُحقق \
الأغراض التي جُمعت من أجلها"
Answer: {"purpose_category": {"quote": "البيانات الشخصية للمستفيدين", "value": \
"service_delivery"}, "controller_type": {"quote": "تقوم وزارة التعليم بجمع", "value": \
"public_entity"}}"""

PEOPLE_EXAMPLES = """Description: "The following organisations may give us information about \
you: the courts tell us when a driver has been convicted of a driving offence … When you notify \
us online, about a medical condition that could affect your fitness to drive"
Answer: {"data_subject_categories": [{"quote": "when a driver has been convicted", "value": \
"customers"}], "collection_sources": [{"quote": "the courts tell us", "value": "third_party"}, \
{"quote": "When you notify us online", "value": "data_subject"}]}

Description: "كل خمس سنوات، يقوم مكتب الإحصاءات الأسترالي بإحصاء كل فرد وكل ساكني المنزل في \
أستراليا. … يتضمّن التعداد السكاني أسئلة حول العديد من الأمور"
Answer: {"data_subject_categories": [{"quote": "بإحصاء كل فرد وكل ساكني المنزل", "value": \
"public"}], "large_scale": {"quote": "بإحصاء كل فرد وكل ساكني المنزل", "value": true}, \
"collection_sources": [{"quote": "يتضمّن التعداد السكاني أسئلة حول", "value": \
"data_subject"}]}"""

SHARING_EXAMPLES = """Description: "We collect pupil-level attendance data daily using the \
services of a private contractor called Wonde. … All personal information is stored within New \
Zealand. No information will be transferred to or stored in another country. … Salesforce, \
which is cloud based software overseas in Australia"
Answer: {"recipients": [{"quote": "a private contractor called Wonde", "name": "Wonde", \
"role": "processor", "country": null}, {"quote": "Salesforce, which is cloud based software", \
"name": "Salesforce", "role": "processor", "country": "Australia"}], "transfers_outside_ksa": \
{"quote": "software overseas in Australia", "value": true}, "transfer_countries": [{"quote": \
"overseas in Australia", "value": "Australia"}]}

Description: "يتم الاحتفاظ بها للفترة اللازمة لتحقيق الأغراض النظامية … سيتم تخزين بياناتك \
الشخصية ومعالجتها بطريقة آمنة داخل الحدود الجغرافية للمملكة العربية السعودية … يتم تشفير هذه \
الرموز وحذفها بعد 14 يومًا"
Answer: {"retention_period": {"quote": "وحذفها بعد 14 يومًا", "value": "14 يومًا"}, \
"transfers_outside_ksa": {"quote": "داخل الحدود الجغرافية للمملكة العربية السعودية", \
"value": false}}"""

PROCESSING_EXAMPLES = """Description: "a summary of the telephone call will be generated \
securely using artificial intelligence technology. The telephone advisor will carefully review \
the summary … Any final decisions will be made by appropriately trained staff."
Answer: {"new_technology": {"quote": "using artificial intelligence technology", "value": \
true}, "automated_decisions": {"quote": "Any final decisions will be made by appropriately \
trained staff", "value": "assistive"}}

Description: "لا يمكن للتطبيق تتبع مكانك أو مراقبتك إذا كنت في عزل ذاتي"
Answer: {"continuous_monitoring": {"quote": "لا يمكن للتطبيق تتبع مكانك أو مراقبتك", "value": \
false}}"""

TYPES_EXAMPLES = """Description: "This may include; addresses, email addresses, national \
insurance numbers, nationality and ethnicity, financial information, sexual orientation, \
information about offences or alleged offences, next of kin details."
Answer: {"data_types": [{"quote": "addresses", "value": "street_address"}, {"quote": "email \
addresses", "value": "email"}, {"quote": "national insurance numbers", "value": \
"national_id"}, {"quote": "nationality and ethnicity", "value": "nationality"}, {"quote": \
"nationality and ethnicity", "value": "tribe_or_ethnicity"}, {"quote": "information about \
offences", "value": "criminal_record"}, {"quote": "next of kin details", "value": \
"family_member"}]}

Description: "البيانات الشخصية الأساسية وتشمل بيانات كالاسم، الجنس، الحالة الاجتماعية، الصور \
الشخصية، بصمة الوجه"
Answer: {"data_types": [{"quote": "كالاسم", "value": "full_name"}, {"quote": "الجنس", "value": \
"gender"}, {"quote": "الحالة الاجتماعية", "value": "marital_status"}, {"quote": "الصور \
الشخصية", "value": "photo"}, {"quote": "بصمة الوجه", "value": "biometric"}]}"""


@dataclass(frozen=True)
class Group:
    key: str
    fields: str
    examples: str


GROUPS: tuple[Group, ...] = (
    Group("purpose", PURPOSE_FIELDS, PURPOSE_EXAMPLES),
    Group("people", PEOPLE_FIELDS, PEOPLE_EXAMPLES),
    Group("sharing", SHARING_FIELDS, SHARING_EXAMPLES),
    Group("processing", PROCESSING_FIELDS, PROCESSING_EXAMPLES),
    Group("types", TYPES_FIELDS, TYPES_EXAMPLES),
)
GROUP_CONTRACTS: dict[str, type[LlmOutput]] = {
    "purpose": PurposeGroup,
    "people": PeopleGroup,
    "sharing": SharingGroup,
    "processing": ProcessingGroup,
}


def masked(text: str) -> str:
    return redact_text(text)[:MAX_TEXT]


def group_messages(group: Group, text: str, *, type_labels: Mapping[str, str]) -> list[Message]:
    fields = group.fields.replace(
        "{types}", "; ".join(f"{k} ({v})" for k, v in type_labels.items())
    )
    system = HEADER.replace("{fields}", fields).replace("{examples}", group.examples)
    user = f"Description:\n<<<\n{masked(text)}\n>>>\nReturn the JSON object."
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


# ---------------------------------------------------------------------- merging into v1
@dataclass
class Merged:
    """The grouped answers as v1 values plus an evidence list (field -> quotes in order)."""

    values: dict[str, Any]
    evidence: list[tuple[str, str]]
    types: list[str]


def _add(evidence: list[tuple[str, str]], field: str, quote: str) -> None:
    if quote.strip():
        evidence.append((field, quote.strip()))


def _keep(path: str, value: Any, quote: str) -> tuple[bool, str]:
    """(keep the answer?, the quote to pass on) under `CUE_MODE`."""
    if CUE_MODE == "off" or supports(path, value, quote):
        return True, quote
    return CUE_MODE == "unquote", ""


def merge(answers: Mapping[str, BaseModel], text: str) -> Merged:
    """Grouped answers -> v1 values (normalised by code) and their quotes."""
    values: dict[str, Any] = {}
    evidence: list[tuple[str, str]] = []
    for key in ("purpose", "people", "processing"):
        group = answers.get(key)
        if group is not None:
            _merge_plain(group, values, evidence)
    sharing = answers.get("sharing")
    if isinstance(sharing, SharingGroup):
        _merge_sharing(sharing, values, evidence, masked(text))
    types: list[str] = []
    kinds = answers.get("types")
    body = masked(text)
    if isinstance(kinds, TypesGroup):
        for item in kinds.data_types:
            if TYPES_NEED_QUOTE and not grounded(item.quote, body):
                continue
            if CUE_MODE != "off" and not supports_type(item.value, item.quote):
                continue
            if item.value not in types:
                types.append(item.value)
            _add(evidence, item.value, item.quote)
    _count_quote(values, evidence, text)
    return Merged(values=values, evidence=evidence, types=types)


def _merge_plain(group: BaseModel, values: dict[str, Any], evidence: list[tuple[str, str]]) -> None:
    """Fields whose answers map one to one onto facts: `{quote, value}` or a list of them."""
    for name in type(group).model_fields:
        answer = getattr(group, name)
        if isinstance(answer, list):
            kept = []
            for item in answer:
                keep, quote = _keep(name, item.value, item.quote)
                if keep:
                    kept.append(item.value)
                    _add(evidence, name, quote)
            if kept:
                values[name] = list(dict.fromkeys(kept))
        elif answer is not None:
            keep, quote = _keep(name, answer.value, answer.quote)
            if keep:
                values[name] = answer.value
                _add(evidence, name, quote)


def _merge_recipients(
    sharing: SharingGroup, values: dict[str, Any], evidence: list[tuple[str, str]], body: str
) -> None:
    if sharing.recipients:
        recipients = []
        for item in sharing.recipients:
            country = country_code(item.country) if item.country else None
            if country and not country_named(country, body):
                country = None  # a country the text does not name is not an answer
            recipients.append(
                LlmRecipient.model_construct(name=item.name, role=item.role, country=country)
            )
            _add(evidence, "recipients", item.quote)
        values["recipients"] = recipients
    elif sharing.no_recipients is not None and sharing.no_recipients.value:
        keep, quote = _keep("recipients", [], sharing.no_recipients.quote)
        if keep:
            values["recipients"] = []
            _add(evidence, "recipients", quote)


def _merge_sharing(
    sharing: SharingGroup, values: dict[str, Any], evidence: list[tuple[str, str]], body: str
) -> None:
    _merge_recipients(sharing, values, evidence, body)
    transfer = sharing.transfers_outside_ksa
    if transfer is not None:
        keep, quote = _keep("transfers_outside_ksa", transfer.value, transfer.quote)
        if keep:
            values["transfers_outside_ksa"] = transfer.value
            _add(evidence, "transfers_outside_ksa", quote)
    codes = []
    for place in sharing.transfer_countries:
        code = country_code(place.value)
        if code and code != "SA" and code not in codes and country_named(code, body):
            codes.append(code)
            _add(evidence, "transfer_countries", place.quote)
    if codes:
        values["transfer_countries"] = codes
    if sharing.retention_period is not None:
        code = retention_code(sharing.retention_period.value) or retention_code(
            sharing.retention_period.quote
        )
        # An unreadable period is passed on as written: parse drops it as invalid.
        values["retention_period"] = code or sharing.retention_period.value
        _add(evidence, "retention_period", sharing.retention_period.quote)
    scope = sharing.access_scope
    if scope is not None:
        keep, quote = _keep("access_scope", scope.value, scope.quote)
        if keep:
            values["access_scope"] = scope.value
            _add(evidence, "access_scope", quote)


_DIGITS = re.compile(r"\d[\d,.]*\d|\d")
_PEOPLE = tuple(
    fold(w)
    for w in (
        "people",
        "person",
        "individual",
        "user",
        "customer",
        "client",
        "employee",
        "staff",
        "worker",
        "student",
        "pupil",
        "patient",
        "applicant",
        "member",
        "household",
        "resident",
        "citizen",
        "visitor",
        "driver",
        "child",
        "famil",
        "beneficiar",
        "claimant",
        "taxpayer",
        "traveller",
        "traveler",
        "passenger",
        "subscriber",
        "respondent",
        "participant",
        "pilgrim",
        "شخص",
        "اشخاص",
        "مستخدم",
        "عميل",
        "عملاء",
        "موظف",
        "طالب",
        "طلاب",
        "مريض",
        "مرضى",
        "مستفيد",
        "فرد",
        "افراد",
        "أسرة",
        "اسر",
        "زائر",
        "سائق",
        "طفل",
        "اطفال",
        "متقدم",
        "حاج",
        "حجاج",
        "معتمر",
        "مواطن",
        "مقيم",
        "مشترك",
        "مندوب",
        "مشارك",
    )
)


def _count_quote(values: dict[str, Any], evidence: list[tuple[str, str]], text: str) -> None:
    """A count the text states in digits ("3,000 drivers", "300 ألف") gets those words as its
    quote, found and checked by code (v1 does the same for plain digits)."""
    count = values.get("data_subjects_count")
    if not isinstance(count, int):
        return
    body = masked(text)
    for match in _DIGITS.finditer(body):
        tail = body[match.end() :].split(maxsplit=3)
        phrase = match.group(0) + (f" {tail[0]}" if tail else "")
        near = fold(" ".join(tail[:3]))
        people = any(word in near for word in _PEOPLE)
        if count > 0 and count in counts_in_text(phrase) and grounded(phrase, body):
            if COUNT_CHECK and not people:
                continue
            evidence.insert(0, ("data_subjects_count", phrase))
            return
    if COUNT_CHECK:
        del values["data_subjects_count"]


def to_v1(merged: Merged) -> ExtractFactsLlm:
    """The v1 contract the shipped `parse` reads (constructed without re-validation: `parse`
    validates every value against the facts schema itself)."""
    evidence = [LlmEvidence.model_construct(quote=q, field=f) for f, q in merged.evidence]
    fields = {k: v for k, v in merged.values.items() if k in ExtractFactsLlm.model_fields}
    return ExtractFactsLlm.model_construct(evidence=evidence, data_types=merged.types, **fields)


# ---------------------------------------------------------------------- evidence pass
_CLAIMS: dict[str, str] = {
    "purpose_category": "The main purpose of the processing is: {value}.",
    "legal_basis": "The legal basis or legal authority is: {value}.",
    "controller_type": "The organisation is a {value}.",
    "data_subject_categories": "The people whose data is processed are: {value}.",
    "data_subjects_count": "The number of people is {value}.",
    "large_scale": "The processing is {value}.",
    "collection_sources": "The data comes from: {value}.",
    "recipients": "{value}",
    "transfers_outside_ksa": "{value}",
    "transfer_countries": "The data goes to: {value}.",
    "retention_period": "The data is kept for: {value}.",
    "automated_decisions": "{value}",
    "access_scope": "{value}",
}
_PLAIN: dict[str, dict[Any, str]] = {
    "large_scale": {True: "large-scale", False: "not large-scale (small)"},
    "transfers_outside_ksa": {
        True: "The data is sent, stored or accessed outside the organisation's country.",
        False: "The data stays inside the organisation's country (not sent or stored abroad).",
    },
    "automated_decisions": {
        "none": "No automated decisions are made about people.",
        "assistive": "A system scores, matches or flags people and a person makes the decision.",
        "solely_automated": "Decisions about people are made by a system without a person.",
    },
    "access_scope": {
        "need_to_know": "Access is limited to authorised staff who need it.",
        "team": "Only one team or unit can access the data.",
        "organisation_wide": "Everyone in the organisation can access the data.",
    },
    "controller_type": {
        "public_entity": "government body",
        "private_entity": "private company",
        "natural_person": "private individual",
    },
}
_BOOLEAN_CLAIMS: dict[str, tuple[str, str]] = {
    "profiling": ("People are profiled or scored.", "People are not profiled or scored."),
    "continuous_monitoring": (
        "People are continuously monitored or tracked.",
        "People are not continuously monitored or tracked.",
    ),
    "new_technology": (
        "New technology (AI, biometrics) is used.",
        "No new technology (AI, biometrics) is used.",
    ),
    "links_datasets_from_different_sources": (
        "Datasets from different sources are linked or matched.",
        "Datasets from different sources are not linked.",
    ),
    "serious_harm_likely": ("Serious harm is likely.", "Serious harm is not likely."),
}


def claim(path: str, value: Any) -> str:
    """A plain-English statement of one answer, for the evidence pass."""
    if path in _BOOLEAN_CLAIMS:
        yes, no = _BOOLEAN_CLAIMS[path]
        return yes if value else no
    if path == "recipients":
        if not value:
            return "The data is not shared with anyone outside the organisation."
        names = ", ".join(str(getattr(r, "name", None) or r.get("name")) for r in value)
        return f"The data is shared with: {names}."
    if path == "retention_period":
        return _CLAIMS[path].format(value=_retention_words(str(value)))
    plain = _PLAIN.get(path, {})
    if isinstance(value, list):
        text = ", ".join(str(v).replace("_", " ") for v in value)
    else:
        text = plain.get(value, str(value).replace("_", " "))
    return _CLAIMS.get(path, "{value}").format(value=text)


def _retention_words(code: str) -> str:
    match = re.fullmatch(r"P(\d+)([YMWD])", code)
    if not match:
        return code.replace("_", " ")
    unit = {"Y": "years", "M": "months", "W": "weeks", "D": "days"}[match.group(2)]
    return f"{match.group(1)} {unit}"


EVIDENCE_SYSTEM = """You check answers of a privacy risk assessment against a description of a \
processing activity (Arabic or English). For each claim, decide whether the description itself \
states it. If it does, copy 2 to 10 words exactly as they appear in the description that state \
it (same language and spelling, no translation, no "..."), and set stated to true. If the \
description does not say it, set stated to false and quote to "". Do not infer from what is \
usual. Answer with one JSON object."""


def evidence_messages(text: str, claims: Mapping[str, str]) -> list[Message]:
    lines = "\n".join(f"- {key}: {statement}" for key, statement in claims.items())
    user = (
        f"Description:\n<<<\n{masked(text)}\n>>>\n\nClaims:\n{lines}\n\n"
        "Return the JSON object with one answer per claim."
    )
    return [{"role": "system", "content": EVIDENCE_SYSTEM}, {"role": "user", "content": user}]


def needs_evidence(out: ExtractFactsOutput) -> list[str]:
    """Paths `parse` dropped because they would lower the risk without a quote."""
    return [d.path for d in out.dropped if d.reason == "ungrounded_lowering"]


def add_evidence(merged: Merged, answers: EvidencePass, text: str) -> int:
    """Quotes from the evidence pass that `grounded` accepts, added in front of the evidence
    list (`parse` keeps the first grounded quote per field). Returns how many were added."""
    body = masked(text)
    added = 0
    for item in answers.answers:
        value = merged.values.get(item.key)
        fits = CUE_MODE == "off" or isinstance(value, list) or supports(item.key, value, item.quote)
        if item.stated and grounded(item.quote, body) and fits:
            merged.evidence.insert(0, (item.key, item.quote.strip()))
            added += 1
    return added


def finish(
    merged: Merged,
    text: str,
    *,
    required: Sequence[str],
    rules: RiskRules,
    taxonomy: Taxonomy,
    grounding: Any = "lowering",
) -> ExtractFactsOutput:
    return parse(
        to_v1(merged), text, required=required, rules=rules, taxonomy=taxonomy, grounding=grounding
    )
