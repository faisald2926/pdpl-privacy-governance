"""Bilingual text for stored reason keys (`[{key, params}]`), for consumers of `catalog.query`.

The UI translates reason keys itself; other modules (Risk, the assistant) receive the same
sentences as `LocalizedText`. The templates in `reason_texts.json` are a copy of the UI's
(`frontend/src/modules/discovery/i18n/{en,ar}.json`, groups `reasons`, `referee`, `origins`,
`checks`, `producers` and `ai_errors`); `tests/test_explore.py` keeps the copy equal. Parameters
are formatted the way the UI formats them (ratios as percentages, counts with separators,
taxonomy keys by their names). Reasons never carry sample values.
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

from app.core.i18n import LocalizedText
from app.modules.discovery.taxonomy import taxonomy

TEXTS_PATH = Path(__file__).parent / "reason_texts.json"
LANGS = ("en", "ar")
RATIO_PARAMS = frozenset({"share", "rate", "null_rate", "strength"})
COUNT_PARAMS = frozenset(
    {
        "checked",
        "passed",
        "failed",
        "matched",
        "documents",
        "count",
        "sample",
        "median_age",
        "median_length",
    }
)
_PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")
_LIST_SEPARATOR = {"en": ", ", "ar": "، "}


@cache
def texts() -> dict[str, dict[str, dict[str, str]]]:
    data: dict[str, dict[str, dict[str, str]]] = json.loads(TEXTS_PATH.read_text("utf-8"))
    return data


def _type_name(key: str, lang: str) -> str:
    tax = taxonomy()
    if key in tax.types:
        spec = tax.type(key)
        return spec.ar if lang == "ar" else spec.en
    return key


def _percent(value: float) -> str:
    digits = 1 if 0 < value < 0.1 else 0
    return f"{value * 100:.{digits}f}%"


def _format(key: str, raw: Any, lang: str) -> str:  # noqa: PLR0911 - flat rule list
    groups = texts()[lang]
    if isinstance(raw, bool):
        return str(raw).lower()
    if isinstance(raw, int | float) and key in RATIO_PARAMS:
        return _percent(float(raw))
    if isinstance(raw, int | float) and key in COUNT_PARAMS:
        return f"{int(raw):,}" if float(raw).is_integer() else f"{raw:,}"
    text = str(raw)
    if key in ("type", "target_type"):
        return _type_name(text, lang)
    if key == "origin":
        return groups["origins"].get(text, text)
    if key == "check":
        return groups["checks"].get(text, text)
    if key == "producer":
        return groups["producers"].get(text, text)
    if key == "error":
        return groups["ai_errors"].get(text, text)
    if key == "types":
        names = [_type_name(part.strip(), lang) for part in text.split(",") if part.strip()]
        return _LIST_SEPARATOR[lang].join(names)
    return text


def _template(key: str, lang: str) -> str | None:
    groups = texts()[lang]
    if key.startswith("referee."):
        return groups["referee"].get(key.removeprefix("referee."))
    return groups["reasons"].get(key)


def _fill(template: str, values: dict[str, str]) -> str:
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), ""), template)


def reason_text(reason: dict[str, Any]) -> LocalizedText:
    """One stored reason as a sentence in both languages (the key itself if it is unknown)."""
    key = str(reason.get("key", ""))
    params = dict(reason.get("params") or {})
    out: dict[str, str] = {}
    for lang in LANGS:
        template = _template(key, lang)
        if template is None:
            out[lang] = key.removeprefix("referee.").replace("_", " ")
            continue
        values = {k: _format(k, v, lang) for k, v in params.items() if v is not None}
        out[lang] = _fill(template, values)
    return LocalizedText(en=out["en"], ar=out["ar"])


def reasons_text(reasons: list[dict[str, Any]] | None) -> list[LocalizedText]:
    return [reason_text(r) for r in reasons or [] if isinstance(r, dict) and r.get("key")]
