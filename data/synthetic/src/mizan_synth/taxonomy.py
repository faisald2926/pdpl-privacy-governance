"""Access to the canonical classification taxonomy (packaged copy).

The canonical file lives at ``data/taxonomy/classification-taxonomy.json`` in the
repository; this package ships a byte-identical copy (a test checks it) so the
generator also works inside the Docker build context.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

SENSITIVE_FLAGS = ("health", "genetic", "biometric", "criminal", "belief", "ethnic", "parent_unknown")


@dataclass(frozen=True)
class TypeDef:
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
    types: dict[str, TypeDef]
    pdpl_rank: dict[str, int]
    ndmo_rank: dict[str, int]
    flags: tuple[str, ...]
    domains: tuple[str, ...]
    identifier_strength: tuple[str, ...]

    def ndmo_by_rank(self, rank: int) -> str:
        return next(k for k, r in self.ndmo_rank.items() if r == rank)

    def pdpl_by_rank(self, rank: int) -> str:
        return next(k for k, r in self.pdpl_rank.items() if r == rank)


def taxonomy_bytes() -> bytes:
    return resources.files("mizan_synth").joinpath("taxonomy/classification-taxonomy.json").read_bytes()


@lru_cache(maxsize=1)
def load() -> Taxonomy:
    raw = json.loads(taxonomy_bytes().decode("utf-8"))
    types = {
        t["key"]: TypeDef(
            key=t["key"],
            domain=t["domain"],
            en=t["en"],
            ar=t["ar"],
            pdpl=t["pdpl"],
            flags=tuple(t["flags"]),
            ndmo=t["ndmo"],
            identifier=t["identifier"],
        )
        for t in raw["types"]
    }
    return Taxonomy(
        version=raw["version"],
        types=types,
        pdpl_rank={c["key"]: c["rank"] for c in raw["pdpl_categories"]},
        ndmo_rank={c["key"]: c["rank"] for c in raw["ndmo_levels"]},
        flags=tuple(f["key"] for f in raw["special_flags"]),
        domains=tuple(d["key"] for d in raw["domains"]),
        identifier_strength=tuple(raw["identifier_strength"]),
    )


_ID_RANK = {"none": 0, "indirect": 1, "direct": 2}


def build_label(
    type_key: str,
    *,
    contains: tuple[str, ...] = (),
    override: dict | None = None,
) -> dict:
    """Derive pdpl/flags/ndmo/identifier/domain for a column.

    Starts from the type's defaults, merges every contained type with the
    taxonomy's "highest wins" rule, applies an explicit override (used for
    context, e.g. a company bank account is not personal data), then enforces
    the "sensitive floor" rule.
    """
    tax = load()
    base = tax.types[type_key]
    pdpl_r = tax.pdpl_rank[base.pdpl]
    ndmo_r = tax.ndmo_rank[base.ndmo]
    flags = list(base.flags)
    ident = _ID_RANK[base.identifier]
    for c in contains:
        t = tax.types[c]
        pdpl_r = max(pdpl_r, tax.pdpl_rank[t.pdpl])
        ndmo_r = max(ndmo_r, tax.ndmo_rank[t.ndmo])
        ident = max(ident, _ID_RANK[t.identifier])
        for f in t.flags:
            if f not in flags:
                flags.append(f)
    label = {
        "pdpl": tax.pdpl_by_rank(pdpl_r),
        "flags": flags,
        "ndmo": tax.ndmo_by_rank(ndmo_r),
        "identifier": next(k for k, v in _ID_RANK.items() if v == ident),
        "domain": base.domain,
    }
    if override:
        for k, v in override.items():
            if k == "reason":
                continue
            label[k] = list(v) if k == "flags" else v
    if any(f in SENSITIVE_FLAGS for f in label["flags"]):
        label["pdpl"] = "sensitive"
        if tax.ndmo_rank[label["ndmo"]] < tax.ndmo_rank["secret"]:
            label["ndmo"] = "secret"
    # stable flag order = taxonomy order
    label["flags"] = [f for f in tax.flags if f in label["flags"]]
    return label
