"""Column profiles: from a connector snapshot to classifier input and to stored, masked stats.

Raw sample values stay in memory (they feed the validators); what is stored is a profile
(null rate, distinct ratio, lengths, value-shape histogram) and a few masked samples.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from typing import Any

from app.core.ai.masking import describe_shape, mask_identifier, mask_value
from app.modules.discovery.classification import ColumnProfile
from app.modules.discovery.classification.text import name_tokens
from app.modules.discovery.connectors.base import Snapshot, TableSnapshot

MASKED_SAMPLES = 6
SHAPES = 6
# Types whose masked samples keep the last two characters (the referee's identifiers).
IDENTIFIER_TYPES = frozenset(
    {
        "national_id",
        "iqama_number",
        "passport_number",
        "border_number",
        "iban",
        "card_number",
        "phone",
        "medical_record_number",
        "employee_id",
        "username_or_account",
        "insurance_policy",
        "card_token_or_last4",
        "device_id",
    }
)
# Never show even a masked tail for secrets.
SECRET_TYPES = frozenset({"credential_secret", "biometric"})


def type_family(data_type: str) -> str:  # noqa: PLR0911 - flat rule list
    base = data_type.lower().split("(")[0].strip()
    if any(k in base for k in ("int", "serial")):
        return "integer"
    if any(k in base for k in ("numeric", "decimal", "real", "double", "float", "money")):
        return "number"
    if any(k in base for k in ("timestamp", "date", "time")):
        return "temporal"
    if "bool" in base or base == "bit":
        return "boolean"
    if "json" in base:
        return "json"
    if base.endswith("[]"):
        return "array"
    return "text"


def fingerprint(schema: str | None, table: str, column: str, data_type: str) -> str:
    """Structural identity of a column, shared across sources (a dev and a prod copy of one
    database share it), so a specialist's correction is remembered on rescans."""
    parts = [
        "_".join(name_tokens(schema or "")),
        "_".join(name_tokens(table)),
        "_".join(name_tokens(column)),
        type_family(data_type),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]


def column_key(schema: str | None, table: str, column: str) -> str:
    return f"{schema}.{table}.{column}" if schema else f"{table}.{column}"


def build_profiles(snapshot: Snapshot) -> list[ColumnProfile]:
    """Classifier input for every column of a snapshot (declared FKs resolved)."""
    profiles: list[ColumnProfile] = []
    for table in snapshot.tables:
        references: dict[str, str] = {}
        for fk in table.foreign_keys:
            if len(fk.columns) == 1 and len(fk.ref_columns) == 1:
                references[fk.columns[0]] = column_key(
                    fk.ref_schema, fk.ref_table, fk.ref_columns[0]
                )
        for col in table.columns:
            stats = table.stats.get(col.name)
            values = tuple(str(x) for x in table.samples.get(col.name, []) if x is not None)
            null_rate = None
            distinct_ratio = None
            if stats and stats.rows:
                null_rate = round(1 - stats.non_null / stats.rows, 4)
                distinct_ratio = (
                    round(stats.distinct / stats.non_null, 4) if stats.non_null else 0.0
                )
            profiles.append(
                ColumnProfile(
                    key=column_key(table.schema, table.name, col.name),
                    schema=table.schema,
                    table=table.name,
                    column=col.name,
                    data_type=col.data_type,
                    nullable=col.nullable,
                    is_primary_key=col.name in table.primary_key and len(table.primary_key) == 1,
                    is_foreign_key=col.name in references,
                    references=references.get(col.name),
                    comment=col.comment,
                    row_count=stats.rows if stats else None,
                    null_rate=null_rate,
                    distinct_ratio=distinct_ratio,
                    values=values,
                    fingerprint=fingerprint(table.schema, table.name, col.name, col.data_type),
                )
            )
    return profiles


def stored_profile(table: TableSnapshot, column: str) -> dict[str, Any]:
    """Statistics safe to store: counts, ratios, lengths and value shapes (no values)."""
    stats = table.stats.get(column)
    values = [str(x) for x in table.samples.get(column, []) if x is not None]
    shapes = Counter(describe_shape(v[:64]) or "" for v in values)
    total = sum(shapes.values()) or 1
    out: dict[str, Any] = {
        "rows": stats.rows if stats else None,
        "non_null": stats.non_null if stats else None,
        "distinct": stats.distinct if stats else None,
        "null_rate": round(1 - stats.non_null / stats.rows, 4) if stats and stats.rows else None,
        "distinct_ratio": round(stats.distinct / stats.non_null, 4)
        if stats and stats.non_null
        else None,
        "min_length": stats.min_length if stats else None,
        "max_length": stats.max_length if stats else None,
        "avg_length": round(stats.avg_length, 1)
        if stats and stats.avg_length is not None
        else None,
        "sample_size": len(values),
        "exact": table.exact_stats,
        "shapes": [
            {"shape": shape[:48], "share": round(count / total, 3)}
            for shape, count in shapes.most_common(SHAPES)
        ],
    }
    return out


def masked_samples(table: TableSnapshot, column: str, type_key: str) -> list[str]:
    """A few distinct sample values, masked by `core.ai.masking` before storage."""
    if type_key in SECRET_TYPES:
        return []
    seen: list[str] = []
    for raw in table.samples.get(column, []):
        if raw is None:
            continue
        masked = (
            mask_identifier(raw) if type_key in IDENTIFIER_TYPES else mask_value(raw, max_length=48)
        )
        if masked and masked not in seen:
            seen.append(masked)
        if len(seen) >= MASKED_SAMPLES:
            break
    return seen
