"""Column label set (copy of `data/taxonomy/classification-taxonomy.json`, kept equal by a test).

The Risk engine raises every declared data category to at least the taxonomy defaults of its
type ("highest wins"), so a category declared as merely personal can never hide a sensitive type.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from typing import Any

from app.core.i18n import LocalizedText
from app.modules.risk.rules import TAXONOMY_PATH

PDPL_RANK: Mapping[str, int] = {"non_personal": 0, "personal": 1, "sensitive": 2}
NDMO_RANK: Mapping[str, int] = {"public": 0, "confidential": 1, "secret": 2, "top_secret": 3}
# PDPL Art. 1(11) flags: any of them makes the data sensitive by law.
SENSITIVE_FLAGS = frozenset(
    {"health", "genetic", "biometric", "criminal", "belief", "ethnic", "parent_unknown"}
)


@dataclass(frozen=True)
class TaxonomyType:
    key: str
    pdpl: str
    flags: tuple[str, ...]
    ndmo: str
    domain: str
    label: LocalizedText


@dataclass(frozen=True)
class Taxonomy:
    version: str
    types: Mapping[str, TaxonomyType]
    flags: Mapping[str, LocalizedText]
    domains: Mapping[str, LocalizedText]

    def resolve(self, category: Mapping[str, Any]) -> dict[str, Any]:
        """A data category raised to at least its type's defaults (highest wins)."""
        known = self.types.get(str(category.get("type", "")))
        default_pdpl = known.pdpl if known else "personal"
        default_flags = known.flags if known else ()
        flags = set(category.get("flags") or []) | set(default_flags)
        declared = category.get("pdpl_category") or "non_personal"
        pdpl = max(declared, default_pdpl, key=lambda k: PDPL_RANK.get(k, 1))
        if flags & SENSITIVE_FLAGS:
            pdpl = "sensitive"
        return {**category, "pdpl_category": pdpl, "flags": sorted(flags)}


def load_taxonomy(raw: Mapping[str, Any]) -> Taxonomy:
    types = {
        t["key"]: TaxonomyType(
            key=t["key"],
            pdpl=t["pdpl"],
            flags=tuple(t.get("flags", [])),
            ndmo=t.get("ndmo", "confidential"),
            domain=t.get("domain", "technical"),
            label=LocalizedText(en=t["en"], ar=t["ar"]),
        )
        for t in raw["types"]
    }
    flags = {f["key"]: LocalizedText(en=f["en"], ar=f["ar"]) for f in raw["special_flags"]}
    domains = {d["key"]: LocalizedText(en=d["en"], ar=d["ar"]) for d in raw["domains"]}
    return Taxonomy(version=str(raw["version"]), types=types, flags=flags, domains=domains)


@cache
def taxonomy() -> Taxonomy:
    return load_taxonomy(json.loads(TAXONOMY_PATH.read_text(encoding="utf-8")))
