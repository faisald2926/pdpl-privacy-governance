"""Value and quality: a value score whose statement explains what reduces it.

Quality dimensions per column and table (completeness, validity, uniqueness, consistency,
timeliness), usage restrictions, and a value statement that says *why* value is reduced,
e.g. "Value reduced: 1.5% of national IDs fail the checksum; marketing use has no consent
basis." Pure functions over a table snapshot and its classification decisions.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.modules.discovery.classification import ColumnDecision
from app.modules.discovery.classification import validators as v
from app.modules.discovery.classification.text import name_tokens
from app.modules.discovery.connectors.base import TableSnapshot
from app.modules.discovery.taxonomy import taxonomy

DIMENSIONS = ("completeness", "validity", "uniqueness", "consistency", "timeliness")
COMPLETENESS_DEFECT_MAX = 0.08
STALE_YEARS = 3
RETENTION_YEARS = 5
CHECKSUM_TYPES = {
    "national_id": v.saudi_id_ok,
    "iqama_number": v.saudi_id_ok,
    "iban": v.iban_ok,
    "card_number": v.card_ok,
}
UNIQUE_TYPES = frozenset(
    {"national_id", "iqama_number", "passport_number", "border_number", "email"}
)
ACTIVITY_WORDS = frozenset(
    {"last", "updated", "modified", "activity", "seen", "login", "visit", "اخر", "زيارة"}
)
TEMP_WORDS = frozenset(
    {
        "tmp",
        "temp",
        "import",
        "backup",
        "bak",
        "old",
        "legacy",
        "copy",
        "archive",
        "staging",
        "test",
    }
)
MARKETING_WORDS = frozenset(
    {"marketing", "campaign", "campaigns", "audience", "newsletter", "promo", "promotion", "leads"}
)


@dataclass(frozen=True)
class Finding:
    key: str
    dimension: str
    column: str
    rate: float
    count: int
    sample: int
    params: dict[str, Any]


def _values(table: TableSnapshot, column: str) -> list[str]:
    return [
        str(x).strip() for x in table.samples.get(column, []) if x is not None and str(x).strip()
    ]


def _years(values: Sequence[str]) -> list[int]:
    return [y for y in (v.year_of(x) for x in values) if y is not None]


def column_quality(  # noqa: PLR0912, PLR0915 - flat rule list
    table: TableSnapshot,
    column: str,
    decision: ColumnDecision,
    *,
    orphan_rate: float | None = None,
    master: bool = False,
    person_table: bool = False,
    consent_table: bool = False,
    today: date | None = None,
) -> dict[str, Any]:
    """Scores in [0, 1] (None = not assessed) and the findings behind them."""
    today = today or date.today()
    stats = table.stats.get(column)
    values = _values(table, column)
    n = len(values)
    type_key = decision.type_key
    scores: dict[str, float | None] = dict.fromkeys(DIMENSIONS)
    findings: list[Finding] = []

    def find(key: str, dimension: str, bad: int, total: int, **params: Any) -> None:
        if total and bad:
            findings.append(
                Finding(key, dimension, column, round(bad / total, 4), bad, total, params)
            )

    if stats and stats.rows:
        null_rate = 1 - stats.non_null / stats.rows
        scores["completeness"] = round(1 - null_rate, 4)
        # Gaps in a mostly-filled column are likely defects; widely empty columns are optional.
        # Empty event times usually mean "not yet" (closed_at), except consent proof.
        event_time = type_key == "timestamp" and not consent_table
        if 0 < null_rate <= COMPLETENESS_DEFECT_MAX and not event_time:
            find("completeness_nulls", "completeness", stats.rows - stats.non_null, stats.rows)

    checks: list[tuple[str, int]] = []
    if type_key in CHECKSUM_TYPES and n:
        shaped = [x for x in values if any(ch.isdigit() for ch in x)]
        bad = sum(1 for x in shaped if not CHECKSUM_TYPES[type_key](x))
        checks.append(("checksum", bad))
        find("validity_checksum", "validity", bad, len(shaped), check=type_key)
        scores["validity"] = round(1 - bad / len(shaped), 4) if shaped else None
    elif type_key == "email" and n:
        bad = sum(1 for x in values if not v.email_ok(x))
        find("validity_format", "validity", bad, n, check="email")
        scores["validity"] = round(1 - bad / n, 4)
    elif type_key == "phone" and n:
        bad = sum(1 for x in values if not v.phone_shaped(x))
        find("validity_format", "validity", bad, n, check="phone")
        scores["validity"] = round(1 - bad / n, 4)
    elif type_key in ("date_of_birth", "age") and n:
        years = _years(values) if type_key == "date_of_birth" else []
        if type_key == "date_of_birth" and years:
            bad = sum(1 for y in years if not 0 <= today.year - y <= 110)
            total = len(years)
        else:
            ages = [a for a in (v.number_of(x) for x in values) if a is not None]
            bad, total = sum(1 for a in ages if not 0 <= a <= 120), len(ages)
        find("validity_range", "validity", bad, total, check=type_key)
        scores["validity"] = round(1 - bad / total, 4) if total else None
    elif (
        type_key in ("transaction_amount", "salary_income", "business_metric", "purchase_history")
        and n
    ):
        nums = sorted(x for x in (v.number_of(x) for x in values) if x is not None)
        if len(nums) >= 10:
            median = nums[len(nums) // 2]
            bad = sum(1 for x in nums if x < 0 or (median > 0 and x > median * 50))
            find("validity_range", "validity", bad, len(nums), check="amount")
            scores["validity"] = round(1 - bad / len(nums), 4)

    if master and person_table and stats and stats.non_null and type_key in UNIQUE_TYPES:
        dupes = stats.non_null - stats.distinct
        scores["uniqueness"] = round(stats.distinct / stats.non_null, 4)
        if dupes > 0:
            find("uniqueness_duplicates", "uniqueness", dupes, stats.non_null)

    consistency = _format_consistency(type_key, values)
    if consistency is not None:
        share, bad = consistency
        scores["consistency"] = round(share, 4)
        find("consistency_format", "consistency", bad, n, check=type_key)
    if orphan_rate is not None:
        current = scores["consistency"]
        scores["consistency"] = round(
            min(current if current is not None else 1.0, 1 - orphan_rate), 4
        )
        if orphan_rate > 0:
            find("consistency_orphans", "consistency", round(orphan_rate * 100), 100)

    stale_5y = 0.0
    words = set(name_tokens(column))
    if type_key == "timestamp" and words & ACTIVITY_WORDS:
        years = _years(values)
        if years:
            stale = sum(1 for y in years if today.year - y > STALE_YEARS)
            stale_5y = sum(1 for y in years if today.year - y > RETENTION_YEARS) / len(years)
            scores["timeliness"] = round(1 - stale / len(years), 4)
            find("timeliness_stale", "timeliness", stale, len(years), years=STALE_YEARS)
    return {
        "scores": scores,
        "issues": [f.__dict__ for f in findings],
        "stale_5y": round(stale_5y, 4),
        "sample": n,
    }


_DATE_SHAPES = (
    re.compile(r"^\d{4}-\d{2}-\d{2}"),
    re.compile(r"^\d{1,2}/\d{1,2}/\d{4}"),
    re.compile(r"^\d{4}/\d{1,2}/\d{1,2}"),
    re.compile(r"^\d{1,2}-\d{1,2}-\d{4}"),
)


def _format_consistency(type_key: str, values: Sequence[str]) -> tuple[float, int] | None:
    """(share in the canonical/dominant format, values outside it)."""
    if len(values) < 5 or values[0].lstrip().startswith(
        ("{", "[")
    ):  # JSON documents: no single format
        return None
    if type_key == "phone":
        values = [x for x in values if v.phone_shaped(x)]
        if len(values) < 5:
            return None
        good = sum(1 for x in values if v.is_standard_mobile(x))
    elif type_key in ("national_id", "iqama_number"):
        values = [x for x in values if v.saudi_id_shaped(x)]
        if len(values) < 5:
            return None
        good = sum(1 for x in values if re.fullmatch(r"\d{10}", x))
    elif type_key == "iban":
        values = [x for x in values if v.iban_shaped(x)]
        if len(values) < 5:
            return None
        good = sum(1 for x in values if re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]+", x))
    elif type_key == "email":
        good = sum(1 for x in values if x == x.strip().lower())
    elif type_key in ("timestamp", "date_of_birth") and any(
        not x[:1].isdigit() or "/" in x for x in values[:50]
    ):
        shapes = Counter(
            next((i for i, p in enumerate(_DATE_SHAPES) if p.match(x)), -1) for x in values
        )
        good = shapes.most_common(1)[0][1]
    else:
        return None
    return good / len(values), len(values) - good


def table_quality(columns: Mapping[str, dict[str, Any]]) -> dict[str, Any]:
    scores: dict[str, float | None] = {}
    for dimension in DIMENSIONS:
        assessed = [
            q["scores"][dimension]
            for q in columns.values()
            if q["scores"].get(dimension) is not None
        ]
        scores[dimension] = round(sum(assessed) / len(assessed), 4) if assessed else None
    available = [s for s in scores.values() if s is not None]
    scores["overall"] = round(sum(available) / len(available), 4) if available else None
    issues = sorted(
        (issue for q in columns.values() for issue in q["issues"]), key=lambda i: -float(i["rate"])
    )
    return {
        "scores": scores,
        "issues": issues,
        "sample_size": max((q.get("sample", 0) for q in columns.values()), default=0),
    }


def restrictions(  # noqa: PLR0912 - flat rule list
    table: TableSnapshot,
    decisions: Mapping[str, ColumnDecision],
    qualities: Mapping[str, dict[str, Any]],
    *,
    has_owner: bool,
) -> list[dict[str, Any]]:
    """Why data must not (or may only narrowly) be used."""
    out: list[dict[str, Any]] = []
    types = {c: d.type_key for c, d in decisions.items()}
    table_words = set(name_tokens(table.name)) | set(name_tokens(table.schema or ""))

    def add(kind: str, severity: str, column: str | None = None, **params: Any) -> None:
        out.append({"kind": kind, "column": column, "severity": severity, "params": params})

    pans = [
        c
        for c, t in types.items()
        if t == "card_number" and decisions[c].pdpl_category != "non_personal"
    ]
    if pans:
        add("prohibited_storage", "high", pans[0], columns=len(pans))
    sensitive = [c for c, d in decisions.items() if d.pdpl_category == "sensitive"]
    if sensitive:
        flags = sorted({f for c in sensitive for f in decisions[c].special_flags})
        add(
            "special_category", "high", sensitive[0], columns=len(sensitive), types=", ".join(flags)
        )
    has_contact = any(t in ("email", "phone") for t in types.values())
    consent_cols = [c for c, t in types.items() if t == "consent_or_preference"]
    if table_words & MARKETING_WORDS and has_contact and not consent_cols:
        add("marketing_without_consent", "high")
    for column in consent_cols:
        stats = table.stats.get(column)
        if stats and stats.rows and stats.non_null < stats.rows:
            missing = stats.rows - stats.non_null
            add(
                "consent_unknown",
                "medium",
                column,
                rate=round(missing / stats.rows, 4),
                count=missing,
            )
    for column, quality in qualities.items():
        if quality.get("stale_5y", 0) > 0 and any(
            d.pdpl_category != "non_personal" for d in decisions.values()
        ):
            add(
                "retention_exceeded",
                "medium",
                column,
                rate=quality["stale_5y"],
                years=RETENTION_YEARS,
            )
            break
    personal = any(d.pdpl_category != "non_personal" for d in decisions.values())
    if personal and (table_words & TEMP_WORDS or not has_owner):
        add("unknown_purpose", "high" if table_words & TEMP_WORDS else "medium")
    for column, decision in decisions.items():
        if decision.type_key == "free_text_personal" and decision.contains:
            add("unstructured_personal_data", "medium", column, types=", ".join(decision.contains))
    if "geolocation" in types.values():
        if "employee_id" in types.values():
            add(
                "employee_monitoring",
                "medium",
                next(c for c, t in types.items() if t == "geolocation"),
            )
        else:
            add("precise_location", "low", next(c for c, t in types.items() if t == "geolocation"))
    if any(
        "children" in d.special_flags or d.type_key == "minor_indicator" for d in decisions.values()
    ):
        add("minors_data", "medium")
    return out


QUALITY_IMPACT_FACTOR = 100
QUALITY_IMPACT_CAP = 35  # quality defects alone never take more than 35 points
RESTRICTION_IMPACT = {
    "prohibited_storage": 40,
    "unknown_purpose": 25,
    "marketing_without_consent": 25,
    "retention_exceeded": 15,
    "consent_unknown": 12,
    "special_category": 10,
    "unstructured_personal_data": 10,
    "employee_monitoring": 8,
    "minors_data": 8,
    "precise_location": 5,
}


_PROPER_FIRST_WORDS = {"Saudi"}


def _type_label(type_key: str, lang: str) -> str:
    """The type's name inside an English sentence: only a leading common word is lowered, so
    acronyms and proper nouns keep their case ("Saudi national ID", "payment card number (PAN)")."""
    spec = taxonomy().type(type_key)
    if lang == "ar":
        return spec.ar
    first, _, rest = spec.en.partition(" ")
    if first.isupper() or first in _PROPER_FIRST_WORDS:
        return spec.en
    return f"{first[:1].lower()}{first[1:]}" + (f" {rest}" if rest else "")


def _pct(rate: float) -> str:
    pct = rate * 100
    return f"{pct:.1f}%" if pct < 10 else f"{pct:.0f}%"


def _phrase(reason: dict[str, Any], lang: str) -> str:  # noqa: PLR0911, PLR0912
    key, p = reason["key"], reason["params"]
    col = p.get("column") or ""
    rate = _pct(float(p.get("rate", 0)))
    check = p.get("check") or ""
    label = _type_label(check, lang) if check in taxonomy().types else col
    ar = lang == "ar"
    match key:
        case "validity_checksum":
            return (
                f"{rate} من قيم {label} لا تجتاز رقم التحقق"
                if ar
                else f"{rate} of {label} values fail the checksum"
            )
        case "validity_format":
            return (
                f"{rate} من قيم {col} بصيغة غير صحيحة"
                if ar
                else f"{rate} of {col} values are malformed"
            )
        case "validity_range":
            return (
                f"{rate} من قيم {col} خارج النطاق المعقول"
                if ar
                else f"{rate} of {col} values are out of range"
            )
        case "completeness_nulls":
            return f"{rate} من {col} فارغة" if ar else f"{rate} of {col} is empty"
        case "uniqueness_duplicates":
            return f"{rate} من قيم {col} مكررة" if ar else f"{rate} of {col} values are duplicated"
        case "consistency_format":
            return (
                f"{rate} من {col} بصيغة غير موحدة"
                if ar
                else f"{rate} of {col} is in a non-standard format"
            )
        case "consistency_orphans":
            return (
                f"{rate} من {col} تشير إلى سجلات غير موجودة"
                if ar
                else f"{rate} of {col} point to missing records"
            )
        case "timeliness_stale":
            return (
                f"{rate} من السجلات لم تُحدّث منذ أكثر من 3 سنوات"
                if ar
                else f"{rate} of records not updated for 3+ years"
            )
        case "prohibited_storage":
            return (
                "أرقام بطاقات كاملة مخزنة (محظور)"
                if ar
                else "full card numbers are stored (prohibited)"
            )
        case "unknown_purpose":
            return "لا يوجد غرض أو مالك موثق" if ar else "no documented purpose or owner"
        case "marketing_without_consent":
            return (
                "الاستخدام التسويقي بلا أساس موافقة" if ar else "marketing use has no consent basis"
            )
        case "consent_unknown":
            return f"{rate} بلا موافقة مسجلة" if ar else f"{rate} have no recorded consent"
        case "retention_exceeded":
            return (
                f"{rate} تجاوزت مدة الاحتفاظ (5 سنوات)"
                if ar
                else f"{rate} past the 5-year retention period"
            )
        case "special_category":
            return (
                "بيانات حساسة: استخدام مقيد بالغرض"
                if ar
                else "sensitive data: purpose-limited use only"
            )
        case "unstructured_personal_data":
            return (
                "نص حر يحتوي بيانات شخصية: يُخفى قبل التحليل"
                if ar
                else "free text holds personal data: mask before analytics"
            )
        case "employee_monitoring":
            return (
                "تتبع موقع الموظفين: لأغراض التشغيل فقط"
                if ar
                else "employee location tracking: operational use only"
            )
        case "minors_data":
            return "بيانات قاصرين" if ar else "data about minors"
        case "precise_location":
            return "موقع دقيق يتطلب موافقة" if ar else "precise location requires consent"
    return str(key)


def value(quality: dict[str, Any], restrictions_list: Sequence[dict[str, Any]]) -> dict[str, Any]:
    reasons: list[dict[str, Any]] = []
    budget = QUALITY_IMPACT_CAP
    for issue in sorted(quality.get("issues", []), key=lambda i: -float(i["rate"])):
        impact = min(budget, max(1, min(12, round(float(issue["rate"]) * QUALITY_IMPACT_FACTOR))))
        budget -= impact
        if impact <= 0:
            continue
        params = {
            **issue.get("params", {}),
            "column": issue["column"],
            "rate": issue["rate"],
            "count": issue["count"],
            "sample": issue["sample"],
        }
        reasons.append({"key": issue["key"], "params": params, "impact": impact})
    for item in restrictions_list:
        impact = RESTRICTION_IMPACT.get(item["kind"], 5)
        reasons.append(
            {
                "key": item["kind"],
                "params": {**item["params"], "column": item.get("column")},
                "impact": impact,
            }
        )
    reasons.sort(key=lambda r: -int(r["impact"]))
    score = max(0, 100 - sum(int(r["impact"]) for r in reasons))
    level = (
        "high" if score >= 85 else "medium" if score >= 65 else "reduced" if score >= 40 else "low"
    )
    top = reasons[:4]
    if top:
        en = "Value reduced: " + "; ".join(_phrase(r, "en") for r in top) + "."
        ar = "القيمة منخفضة: " + "؛ ".join(_phrase(r, "ar") for r in top) + "."
    else:
        en = "Value high: no material quality defects or usage restrictions found."
        ar = "القيمة عالية: لم تُرصد عيوب جودة أو قيود استخدام جوهرية."
    return {"score": score, "level": level, "statement": {"en": en, "ar": ar}, "reasons": reasons}
