"""JSON normalisation for JSONB values: what is hashed or stored is exactly what is read back."""

from __future__ import annotations

import json
from typing import Any


def to_json_object(value: dict[str, Any] | None) -> dict[str, Any]:
    """Round-trip through JSON so dates, UUIDs and enums become plain JSON types."""
    if not value:
        return {}
    normalized = json.loads(json.dumps(value, default=str, ensure_ascii=False))
    if not isinstance(normalized, dict):
        raise TypeError("expected a JSON object")
    return normalized


def canonical_json(value: Any) -> str:
    """Deterministic serialisation (sorted keys, no whitespace) used for hashing."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
