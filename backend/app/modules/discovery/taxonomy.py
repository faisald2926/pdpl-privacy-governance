"""The classification taxonomy (a copy of data/taxonomy/classification-taxonomy.json).

A test asserts this copy equals the canonical file. Everything here is pure data access:
no database, no web stack, so the evaluation harness can use it offline.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

TAXONOMY_FILE = Path(__file__).with_name("taxonomy.json")

PDPL_ORDER: tuple[str, ...] = ("non_personal", "personal", "sensitive")
NDMO_ORDER: tuple[str, ...] = ("public", "confidential", "secret", "top_secret")
# PDPL Art. 1(11) flags: any of them forces pdpl=sensitive and ndmo>=secret.
SENSITIVE_FLAGS: frozenset[str] = frozenset(
    {"health", "genetic", "biometric", "criminal", "belief", "ethnic", "parent_unknown"}
)
SAFE_DEFAULT_TYPE = "unknown"
SAFE_DEFAULT_PDPL = "personal"
SAFE_DEFAULT_NDMO = "confidential"


@dataclass(frozen=True)
class TypeSpec:
    key: str
    domain: str
    en: str
    ar: str
    pdpl: str
    flags: tuple[str, ...]
    ndmo: str
    identifier: str


@dataclass(frozen=True)
class Taxonomy:
    version: str
    types: dict[str, TypeSpec]
    flags: dict[str, dict[str, str]]
    domains: dict[str, dict[str, str]]
    pdpl: dict[str, dict[str, Any]]
    ndmo: dict[str, dict[str, Any]]
    raw: dict[str, Any]

    def type(self, key: str) -> TypeSpec:
        return self.types.get(key) or self.types[SAFE_DEFAULT_TYPE]


def pdpl_rank(category: str) -> int:
    return PDPL_ORDER.index(category)


def ndmo_rank(level: str) -> int:
    return NDMO_ORDER.index(level)


def max_pdpl(*categories: str) -> str:
    return max(categories, key=pdpl_rank)


def max_ndmo(*levels: str) -> str:
    return max(levels, key=ndmo_rank)


def _load(raw: dict[str, Any]) -> Taxonomy:
    types = {
        item["key"]: TypeSpec(
            key=item["key"],
            domain=item["domain"],
            en=item["en"],
            ar=item["ar"],
            pdpl=item["pdpl"],
            flags=tuple(item.get("flags", [])),
            ndmo=item["ndmo"],
            identifier=item["identifier"],
        )
        for item in raw["types"]
    }
    return Taxonomy(
        version=str(raw.get("version", "")),
        types=types,
        flags={f["key"]: f for f in raw["special_flags"]},
        domains={d["key"]: d for d in raw["domains"]},
        pdpl={p["key"]: p for p in raw["pdpl_categories"]},
        ndmo={n["key"]: n for n in raw["ndmo_levels"]},
        raw=raw,
    )


@lru_cache(maxsize=1)
def taxonomy() -> Taxonomy:
    """The module's taxonomy copy (loaded once)."""
    return _load(json.loads(TAXONOMY_FILE.read_text(encoding="utf-8")))


def derive_labels(
    type_key: str, extra_flags: tuple[str, ...] = (), contains: tuple[str, ...] = ()
) -> tuple[str, tuple[str, ...], str]:
    """pdpl, flags, ndmo for a type, merged with what it contains (highest wins) and the
    sensitive floor (taxonomy rules `highest_wins` and `sensitive_floor`)."""
    tax = taxonomy()
    spec = tax.type(type_key)
    pdpl, ndmo = spec.pdpl, spec.ndmo
    flags = set(spec.flags) | set(extra_flags)
    for inner in contains:
        inner_spec = tax.types.get(inner)
        if inner_spec is None:
            continue
        pdpl = max_pdpl(pdpl, inner_spec.pdpl)
        ndmo = max_ndmo(ndmo, inner_spec.ndmo)
        flags |= set(inner_spec.flags)
    if flags & SENSITIVE_FLAGS:
        pdpl = "sensitive"
        ndmo = max_ndmo(ndmo, "secret")
    if pdpl == "personal":
        ndmo = max_ndmo(ndmo, "confidential")
    return pdpl, tuple(sorted(flags)), ndmo
