"""Data-category resolution shared by the reference engines: a declared category is raised to at
least the defaults of its type in data/taxonomy/classification-taxonomy.json (highest wins)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

LEGAL_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = LEGAL_DIR.parent.parent
TAXONOMY_PATH = REPO_ROOT / "data" / "taxonomy" / "classification-taxonomy.json"

SENSITIVE_FLAGS = frozenset({"health", "genetic", "biometric", "criminal", "belief", "ethnic", "parent_unknown"})
PDPL_RANK = {"non_personal": 0, "personal": 1, "sensitive": 2}


def load_taxonomy(path: Path = TAXONOMY_PATH) -> dict[str, dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {t["key"]: {"pdpl": t["pdpl"], "flags": list(t.get("flags", []))} for t in data["types"]}


_TAXONOMY: dict[str, dict[str, Any]] | None = None


def taxonomy() -> dict[str, dict[str, Any]]:
    global _TAXONOMY
    if _TAXONOMY is None:
        _TAXONOMY = load_taxonomy()
    return _TAXONOMY


def resolve_category(cat: dict[str, Any]) -> dict[str, Any]:
    """Raise a declared category to at least the taxonomy defaults (highest wins)."""
    default = taxonomy().get(cat.get("type", ""), {"pdpl": "personal", "flags": []})
    flags = set(cat.get("flags") or []) | set(default["flags"])
    pdpl = max(cat.get("pdpl_category") or "non_personal", default["pdpl"], key=PDPL_RANK.__getitem__)
    if flags & SENSITIVE_FLAGS:
        pdpl = "sensitive"
    return {**cat, "pdpl_category": pdpl, "flags": sorted(flags)}
