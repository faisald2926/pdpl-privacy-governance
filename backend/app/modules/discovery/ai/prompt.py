"""The column-classification prompt contract (`discovery.classify_column`): single source of truth.

Pure and importable without the web stack: it needs only the standard library, the core
masking module (itself standard library only) and the taxonomy JSON next to this package.
The evaluation harness and the Phase-5 fine-tuning dataset builder use it as-is; with `backend/`
on `sys.path` they may even load it by path (`importlib.util.spec_from_file_location`,
registered in `sys.modules` before `exec_module`) without importing the Discovery module.

    messages = build_messages(table_ctx, columns)   # [system, user]
    schema = response_schema(columns)               # Ollama `format`
    labels = parse_response(text, columns)          # validated ColumnAiLabel list

What a model sees per column: the table name and its neighbouring columns, the column name,
data type and declared comment, profile statistics, value *shapes* and shape-masked samples
(core masking, no character kept), and, for free text only, a short excerpt in which every
detected identifier is replaced by a tag such as [PHONE] or [NATIONAL_ID] and every other
digit is masked. Raw values never leave this module.
"""

# ruff: noqa: E501 - prompt text is kept verbatim (line breaks would change the prompt)

from __future__ import annotations

import hashlib
import json
import re
import statistics
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.ai.masking import describe_shape, mask_value

PROMPT_VERSION = "discovery.classify_column/v1"
MAX_BATCH = 12
DEFAULT_BATCH = 10
MAX_NEIGHBOURS = 40
MAX_COMMENT = 160
MAX_SHAPES = 3
MAX_SAMPLES = 3
MAX_EXCERPTS = 2
EXCERPT_CHARS = 110
MEANING_CHARS = 80
RATIONALE_CHARS = 200

PDPL_VALUES = ("non_personal", "personal", "sensitive")
NDMO_VALUES = ("public", "confidential", "secret", "top_secret")
TAXONOMY_FILE = Path(__file__).resolve().parents[1] / "taxonomy.json"


@lru_cache(maxsize=1)
def _taxonomy() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(TAXONOMY_FILE.read_text(encoding="utf-8"))
    return data


def type_keys() -> tuple[str, ...]:
    return tuple(t["key"] for t in _taxonomy()["types"])


def flag_keys() -> tuple[str, ...]:
    return tuple(f["key"] for f in _taxonomy()["special_flags"])


# ------------------------------------------------------------------ inputs
@dataclass(frozen=True)
class TableContext:
    """The table a batch belongs to. Metadata only."""

    name: str
    schema: str | None = None
    columns: tuple[str, ...] = ()  # every column of the table (neighbours), in order
    comment: str | None = None
    row_count: int | None = None
    source: str = ""  # the data source's display name, e.g. "Rawabi Retail"

    @property
    def qualified(self) -> str:
        return f"{self.schema}.{self.name}" if self.schema else self.name


@dataclass(frozen=True)
class ColumnInput:
    """One column to classify. `values` are raw samples held in memory by the caller; this
    module turns them into shapes, masked samples or tagged excerpts and never emits them."""

    name: str
    data_type: str = ""
    comment: str | None = None
    is_primary_key: bool = False
    is_foreign_key: bool = False
    references: str | None = None
    null_rate: float | None = None
    distinct_ratio: float | None = None
    values: tuple[str, ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class ColumnAiLabel:
    """A validated model answer for one column."""

    column: str
    type_key: str
    pdpl: str
    flags: tuple[str, ...]
    ndmo: str
    meaning_en: str
    meaning_ar: str
    rationale: str


# ------------------------------------------------------------------ redaction
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_EMAIL = re.compile(r"[A-Za-z0-9._%+'\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_IBAN = re.compile(
    r"\b[A-Z]{2}\d{2}(?:[ ]?[0-9A-Z]{4}){3,7}(?:[ ]?[0-9A-Z]{1,4})?\b", re.IGNORECASE
)
_LONG_NUMBER = re.compile(r"(?<![\w])\+?\d[\d \-]{5,22}\d(?![\w])")
_DIGITS = re.compile(r"\d")
_PASSPORT = re.compile(r"\b[A-Z]{1,2}\d{6,8}\b")
_HONORIFIC = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Dr|Eng|Sheikh)\.?\s+[A-Z][\w'\-]+(?:\s+[A-Z][\w'\-]+){0,3}"
    r"|(?:السيد|السيدة|الأستاذ|الأستاذة|الدكتور|الدكتورة|المهندس|المريض|المريضة|العميل|العميلة)"
    r"\s+[ء-ي]+(?:\s+[ء-ي]+){0,2}"
)
_WORD = re.compile(r"[A-Za-zء-ي][\wء-ي'\-]*")

NameDetector = Callable[[str], bool]


def _number_tag(token: str) -> str:
    digits = re.sub(r"\D", "", token)
    if len(digits) == 10 and digits[0] == "1":
        return "[NATIONAL_ID]"
    if len(digits) == 10 and digits[0] == "2":
        return "[IQAMA]"
    if digits.startswith(("05", "9665", "009665")) or (token.strip().startswith("+")):
        return "[PHONE]"
    if 13 <= len(digits) <= 19:
        return "[CARD]"
    if 8 <= len(digits) <= 12 and digits.startswith(("01", "011", "012", "013", "014")):
        return "[PHONE]"
    return "[NUMBER]"


def redact_text(text: str, *, is_name: NameDetector | None = None) -> str:
    """Replace identifiers inside free text with tags and mask every remaining digit.

    E-mails, URLs, IBANs, passport-like codes and long numbers (IDs, phones, cards) become
    tags; honorific + name and known given names (`is_name`) become [NAME]; any digit left
    becomes 9. The result keeps the words, which is what a reader needs to judge the topic.
    """
    out = text.translate(_ARABIC_DIGITS)
    out = _EMAIL.sub("[EMAIL]", out)
    out = _URL.sub("[URL]", out)
    out = _IBAN.sub("[IBAN]", out)
    out = _PASSPORT.sub("[PASSPORT]", out)
    out = _LONG_NUMBER.sub(lambda m: _number_tag(m.group(0)), out)
    out = _HONORIFIC.sub("[NAME]", out)
    if is_name is not None:
        out = _WORD.sub(lambda m: "[NAME]" if is_name(m.group(0)) else m.group(0), out)
    return _DIGITS.sub("9", out)


def excerpt(text: str, *, is_name: NameDetector | None = None, limit: int = EXCERPT_CHARS) -> str:
    """A short, redacted excerpt of one free-text value."""
    flat = " ".join(text.split())
    redacted = redact_text(flat[: limit * 2], is_name=is_name)
    return redacted if len(redacted) <= limit else redacted[: limit - 1].rstrip() + "…"


# ------------------------------------------------------------------ column digest
_TEXT_TYPES = (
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


def _textual(data_type: str) -> bool:
    return data_type.lower().split("(")[0].strip() in _TEXT_TYPES


def is_free_text(column: ColumnInput) -> bool:
    """Textual values that read like sentences (the same test the content scan uses)."""
    values = [v for v in column.values if v and v.strip()][:250]
    if len(values) < 3 or not _textual(column.data_type):
        return False
    return (
        statistics.median(len(v) for v in values) >= 18
        and statistics.median(len(v.split()) for v in values) >= 3
    )


def _pct(value: float | None) -> str:
    return "?" if value is None else f"{round(100 * value)}%"


def _clip(text: str | None, limit: int) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def column_digest(column: ColumnInput, *, is_name: NameDetector | None = None) -> dict[str, Any]:
    """Everything the prompt says about one column; values appear only masked or tagged."""
    values = [v for v in column.values if v is not None and str(v).strip()]
    digest: dict[str, Any] = {"name": column.name, "type": column.data_type or "?"}
    if column.comment:
        digest["comment"] = _clip(column.comment, MAX_COMMENT)
    keys = []
    if column.is_primary_key:
        keys.append("PK")
    if column.is_foreign_key or column.references:
        keys.append(f"FK->{column.references}" if column.references else "FK")
    if keys:
        digest["keys"] = " ".join(keys)
    digest["nulls"] = _pct(column.null_rate)
    digest["distinct"] = _pct(column.distinct_ratio)
    if not values:
        digest["values"] = "none sampled"
        return digest
    lengths = [len(v) for v in values]
    digest["len"] = f"{min(lengths)}-{max(lengths)}"
    if is_free_text(column):
        seen: list[str] = []
        for value in values:
            text = excerpt(value, is_name=is_name)
            if text not in seen:
                seen.append(text)
            if len(seen) >= MAX_EXCERPTS:
                break
        digest["excerpts"] = seen
        return digest
    shapes = Counter((describe_shape(v[:48]) or "")[:40] for v in values[:250])
    total = sum(shapes.values()) or 1
    digest["shapes"] = [
        f"{shape} ({round(100 * count / total)}%)"
        for shape, count in shapes.most_common(MAX_SHAPES)
    ]
    samples: list[str] = []
    for value in values:
        masked = mask_value(value, max_length=24)
        if masked and masked not in samples:
            samples.append(masked)
        if len(samples) >= MAX_SAMPLES:
            break
    digest["masked"] = samples
    return digest


def _line(index: int, digest: Mapping[str, Any]) -> str:
    parts = [f"{index}. {digest['name']}", f"type={digest['type']}"]
    for key in ("comment", "keys", "nulls", "distinct", "len", "values"):
        if key in digest:
            parts.append(f"{key}={digest[key]}")
    if "shapes" in digest:
        parts.append("shapes=" + ", ".join(digest["shapes"]))
    if "masked" in digest:
        parts.append("masked=" + ", ".join(digest["masked"]))
    if "excerpts" in digest:
        parts.append("excerpts=" + " | ".join(f'"{e}"' for e in digest["excerpts"]))
    return " | ".join(parts)


# ------------------------------------------------------------------ prompt
_TYPE_GROUPS = (
    (
        "identity",
        "national_id, iqama_number, passport_number, border_number, full_name, name_part, "
        "date_of_birth, age, gender, nationality, photo",
    ),
    ("family", "marital_status, family_member, minor_indicator, parent_unknown_indicator*"),
    (
        "special*",
        "tribe_or_ethnicity, religion_or_belief, political_opinion, criminal_record, biometric",
    ),
    (
        "health*",
        "health_condition, medical_record_number, medication, blood_type, disability, "
        "sick_leave, genetic",
    ),
    ("insurance (personal, not sensitive)", "insurance_policy"),
    ("contact", "email, phone"),
    ("location", "national_address, street_address, city_region, postal_code, geolocation"),
    (
        "online",
        "ip_address, device_id, online_behavior, username_or_account, consent_or_preference",
    ),
    ("secrets", "credential_secret"),
    ("financial", "iban, card_number, card_token_or_last4, salary_income, credit_info"),
    ("commerce", "transaction_amount, purchase_history, loyalty_points"),
    ("employment", "employee_id, job_info, performance_or_discipline"),
    ("education", "education"),
    ("free text about people", "free_text_personal"),
    (
        "NON-PERSONAL",
        "company_identifier, product_catalog, business_metric, internal_reference, timestamp, "
        "public_info",
    ),
    ("cannot tell", "unknown"),
)

_SYSTEM_EN = """Classify database columns for a privacy catalog under the Saudi Personal Data Protection Law (PDPL).
Evidence: names (English, Arabic or transliterated), types, comments, statistics and masked value shapes (A/a Latin letter, ع Arabic letter, 9 digit, {n} repeated n times). In text excerpts, tags like [PHONE] [NATIONAL_ID] [NAME] replace identifiers.
Per column:
- type: a key from the list below.
- pdpl: personal = about an identifiable person (customer, patient, employee, student). sensitive = health, genetic, biometric, criminal, belief, tribal/ethnic origin, unknown parentage. non_personal = products, prices, aggregates, codes, statuses, technical keys and timestamps that identify nobody.
- flags: from [health, genetic, biometric, criminal, belief, ethnic, parent_unknown, children, location, financial, credit, official_id], or [].
- ndmo: public, confidential, secret or top_secret (IDs, health, bank/card data, precise location: secret or higher).
- meaning_en, meaning_ar: at most 6 words. rationale: one short sentence.
A key pointing to a person (customer_id, patient_no) is personal; a patient key in a clinical table is health data. If two labels fit, choose the more protective. Answer JSON only, one item per column, in order."""

_SYSTEM_AR = """صنّف كل عمود: شخصي إن تعلّق بفرد يمكن تحديده، وحساس إن كشف الصحة أو الوراثة أو البيانات الحيوية أو السوابق الجنائية أو المعتقد أو الأصل القبلي أو العرقي. عند الشك اختر الأكثر حماية، واكتب meaning_ar بالعربية."""

_EXAMPLE_USER = """Source: Example Retail
Table: crm.cust_mst (12000 rows)
Neighbouring columns: c_id, c_nm, hwyh, jawal, sts_cd, mlahzat
Classify these 4 columns:
1. c_nm | type=varchar(80) | nulls=0% | distinct=97% | len=9-31 | shapes=Aa{4} Aa-Aa{5} (61%), Aa{5} Aa{6} (30%)
2. hwyh | type=varchar(10) | nulls=4% | distinct=100% | len=10-10 | shapes=9{10} (100%)
3. sts_cd | type=char(3) | nulls=0% | distinct=0% | len=3-3 | shapes=A{3} (100%)
4. mlahzat | type=text | nulls=60% | distinct=99% | len=21-240 | excerpts="العميل [NAME] مريض سكري ويطلب التوصيل للمنزل" | "call [PHONE] after 9pm\""""

_EXAMPLE_ANSWER = {
    "columns": [
        {
            "column": "c_nm",
            "meaning_en": "Customer full name",
            "type": "full_name",
            "flags": [],
            "pdpl": "personal",
            "ndmo": "confidential",
            "meaning_ar": "اسم العميل الكامل",
            "rationale": "c_nm = customer name; two capitalised words.",
        },
        {
            "column": "hwyh",
            "meaning_en": "Customer national ID",
            "type": "national_id",
            "flags": ["official_id"],
            "pdpl": "personal",
            "ndmo": "secret",
            "meaning_ar": "رقم هوية العميل",
            "rationale": "hwyh = hawiya (identity); unique 10 digits.",
        },
        {
            "column": "sts_cd",
            "meaning_en": "Record status code",
            "type": "internal_reference",
            "flags": [],
            "pdpl": "non_personal",
            "ndmo": "confidential",
            "meaning_ar": "رمز حالة السجل",
            "rationale": "Three-letter code with few distinct values.",
        },
        {
            "column": "mlahzat",
            "meaning_en": "Notes about the customer",
            "type": "free_text_personal",
            "flags": ["health"],
            "pdpl": "sensitive",
            "ndmo": "secret",
            "meaning_ar": "ملاحظات عن العميل",
            "rationale": "Free text naming customers and a disease.",
        },
    ]
}


@lru_cache(maxsize=1)
def system_prompt() -> str:
    """The bilingual system prompt with the label set and one worked example."""
    groups = "\n".join(f"{name}: {keys}" for name, keys in _TYPE_GROUPS)
    answer = json.dumps(_EXAMPLE_ANSWER, ensure_ascii=False, separators=(",", ":"))
    return (
        f"{_SYSTEM_EN}\n{_SYSTEM_AR}\n\n"
        "Types (personal unless marked * = sensitive, or NON-PERSONAL):\n"
        f"{groups}\n\nExample input:\n{_EXAMPLE_USER}\nExample output:\n{answer}"
    )


def user_prompt(
    table: TableContext, columns: Sequence[ColumnInput], *, is_name: NameDetector | None = None
) -> str:
    rows = f" ({table.row_count} rows)" if table.row_count is not None else ""
    lines = []
    if table.source:
        lines.append(f"Source: {_clip(table.source, 80)}")
    lines.append(f"Table: {table.qualified}{rows}")
    if table.comment:
        lines.append(f"Table comment: {_clip(table.comment, MAX_COMMENT)}")
    neighbours = list(table.columns[:MAX_NEIGHBOURS])
    if len(table.columns) > MAX_NEIGHBOURS:
        neighbours.append(f"… (+{len(table.columns) - MAX_NEIGHBOURS})")
    if neighbours:
        lines.append("Neighbouring columns: " + ", ".join(neighbours))
    lines.append(f"Classify these {len(columns)} columns:")
    lines.extend(
        _line(i, column_digest(c, is_name=is_name)) for i, c in enumerate(columns, start=1)
    )
    return "\n".join(lines)


def build_messages(
    table_ctx: TableContext,
    columns: Sequence[ColumnInput],
    *,
    is_name: NameDetector | None = None,
) -> list[dict[str, str]]:
    """Chat messages for one batch (at most MAX_BATCH columns of one table)."""
    if not columns:
        raise ValueError("a batch needs at least one column")
    if len(columns) > MAX_BATCH:
        raise ValueError(f"a batch holds at most {MAX_BATCH} columns")
    return [
        {"role": "system", "content": system_prompt()},
        {"role": "user", "content": user_prompt(table_ctx, columns, is_name=is_name)},
    ]


def item_schema(column_names: Sequence[str] | None = None) -> dict[str, Any]:
    column: dict[str, Any] = {"type": "string"}
    if column_names:
        column = {"type": "string", "enum": list(dict.fromkeys(column_names))}
    return {
        "type": "object",
        "properties": {
            "column": column,
            "meaning_en": {"type": "string", "maxLength": MEANING_CHARS},
            "type": {"type": "string", "enum": list(type_keys())},
            "flags": {"type": "array", "items": {"type": "string", "enum": list(flag_keys())}},
            "pdpl": {"type": "string", "enum": list(PDPL_VALUES)},
            "ndmo": {"type": "string", "enum": list(NDMO_VALUES)},
            "meaning_ar": {"type": "string", "maxLength": MEANING_CHARS},
            "rationale": {"type": "string", "maxLength": RATIONALE_CHARS},
        },
        "required": [
            "column",
            "meaning_en",
            "type",
            "flags",
            "pdpl",
            "ndmo",
            "meaning_ar",
            "rationale",
        ],
    }


def response_schema(columns: Sequence[ColumnInput] | None = None) -> dict[str, Any]:
    """JSON schema of the answer (Ollama `format`); with `columns`, names and count are fixed."""
    array: dict[str, Any] = {"type": "array", "items": item_schema(None)}
    if columns:
        array = {
            "type": "array",
            "items": item_schema([c.name for c in columns]),
            "minItems": len(columns),
            "maxItems": len(columns),
        }
    return {"type": "object", "properties": {"columns": array}, "required": ["columns"]}


def prompt_hash(messages: Sequence[Mapping[str, str]], schema: Mapping[str, Any]) -> str:
    """Stable hash of a request (messages + schema + contract version), used as a cache key."""
    payload = json.dumps(
        {"v": PROMPT_VERSION, "messages": list(messages), "schema": schema},
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ output
def _text(value: object, limit: int) -> str:
    return _clip(value if isinstance(value, str) else "", limit)


def _label(item: object, wanted: Mapping[str, str]) -> ColumnAiLabel | None:
    if not isinstance(item, dict):
        return None
    name = item.get("column")
    type_key = item.get("type")
    pdpl = item.get("pdpl")
    ndmo = item.get("ndmo")
    if not isinstance(name, str) or name.strip().lower() not in wanted:
        return None
    if type_key not in type_keys() or pdpl not in PDPL_VALUES or ndmo not in NDMO_VALUES:
        return None
    raw_flags = item.get("flags", [])
    if not isinstance(raw_flags, list):
        return None
    known = set(flag_keys())
    flags = tuple(sorted({f for f in raw_flags if isinstance(f, str) and f in known}))
    return ColumnAiLabel(
        column=wanted[name.strip().lower()],
        type_key=str(type_key),
        pdpl=str(pdpl),
        flags=flags,
        ndmo=str(ndmo),
        meaning_en=_text(item.get("meaning_en"), MEANING_CHARS),
        meaning_ar=_text(item.get("meaning_ar"), MEANING_CHARS),
        rationale=_text(item.get("rationale"), RATIONALE_CHARS),
    )


def parse_response(text: str, columns: Sequence[ColumnInput]) -> list[ColumnAiLabel]:
    """Validate a model answer. Anything malformed is dropped, never repaired into a label:
    bad JSON gives [], an item for an unknown column, with an unknown type key or category is
    skipped, and only the first answer per column counts."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return []
    items = data.get("columns") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    wanted = {c.name.strip().lower(): c.name for c in columns}
    labels: dict[str, ColumnAiLabel] = {}
    for item in items:
        label = _label(item, wanted)
        if label is not None and label.column not in labels:
            labels[label.column] = label
    return [labels[c.name] for c in columns if c.name in labels]


def render_answer(labels: Sequence[ColumnAiLabel]) -> str:
    """The answer text a model should produce for `labels`, in the contract's key order
    (`parse_response(render_answer(x), columns) == x`). Used for fine-tuning targets."""
    items = [
        {
            "column": label.column,
            "meaning_en": label.meaning_en,
            "type": label.type_key,
            "flags": list(label.flags),
            "pdpl": label.pdpl,
            "ndmo": label.ndmo,
            "meaning_ar": label.meaning_ar,
            "rationale": label.rationale,
        }
        for label in labels
    ]
    return json.dumps({"columns": items}, ensure_ascii=False, separators=(",", ":"))


def chunk(columns: Sequence[ColumnInput], size: int = DEFAULT_BATCH) -> list[list[ColumnInput]]:
    """Split one table's columns into batches of at most `size` (capped at MAX_BATCH)."""
    step = max(1, min(size, MAX_BATCH))
    return [list(columns[i : i + step]) for i in range(0, len(columns), step)]


# A 7B model served with a 4096-token window must fit the prompt and the answer. Arabic-heavy
# text costs about one token per 2.4 characters; an answer item costs about 90 tokens.
TOKEN_BUDGET = 3800
CHARS_PER_TOKEN = 2.4
ANSWER_TOKENS_PER_COLUMN = 90


def estimated_tokens(table: TableContext, columns: Sequence[ColumnInput]) -> int:
    text = len(system_prompt()) + len(user_prompt(table, columns))
    return int(text / CHARS_PER_TOKEN) + ANSWER_TOKENS_PER_COLUMN * len(columns)


def plan_batches(
    table: TableContext,
    columns: Sequence[ColumnInput],
    size: int = DEFAULT_BATCH,
    budget: int = TOKEN_BUDGET,
) -> list[list[ColumnInput]]:
    """`chunk`, then halve any batch whose estimated prompt + answer exceeds the budget."""
    out: list[list[ColumnInput]] = []
    pending = chunk(columns, size)
    while pending:
        batch = pending.pop(0)
        if len(batch) > 1 and estimated_tokens(table, batch) > budget:
            half = len(batch) // 2
            pending[:0] = [batch[:half], batch[half:]]
        else:
            out.append(batch)
    return out


__all__ = [
    "DEFAULT_BATCH",
    "MAX_BATCH",
    "PROMPT_VERSION",
    "ColumnAiLabel",
    "ColumnInput",
    "TableContext",
    "build_messages",
    "chunk",
    "column_digest",
    "excerpt",
    "parse_response",
    "plan_batches",
    "prompt_hash",
    "redact_text",
    "render_answer",
    "response_schema",
    "system_prompt",
    "user_prompt",
]
