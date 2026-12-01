"""Labels and links for the legal citations of the Risk rules.

Every legal citation links to the authoritative text: the official Arabic text, whose page or
file is recorded in the official-source manifest (`data/sources.json`, a copy of
`data/legal/sources.json`): the Bureau of Experts page of the PDPL, SDAIA's PDF of the Implementing
Regulation. A citation that names an English translation links to the Arabic original it translates.

Labels follow the UI language. English keeps the article label as written in the rules
("PDPL Art. 31"); Arabic names the instrument and writes the article the Arabic way
("نظام حماية البيانات الشخصية، المادة 31"), with sub-paragraph letters in abjad order, as in the
Arabic texts: "IR Art. 25(2)(a)" -> "اللائحة التنفيذية، المادة 25 (2/أ)". No article text is
shown, only the reference.
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

from app.core.i18n import LocalizedText

SOURCES_PATH = Path(__file__).resolve().parent / "data" / "sources.json"

# Instrument names by citation prefix ("PDPL" in "PDPL Art. 31", or a source's `citation_prefix`).
INSTRUMENTS: dict[str, LocalizedText] = {
    "PDPL": LocalizedText(en="PDPL", ar="نظام حماية البيانات الشخصية"),
    "IR": LocalizedText(en="IR", ar="اللائحة التنفيذية"),
    "NDMO-DCP": LocalizedText(en="NDMO Data Classification Policy", ar="سياسة تصنيف البيانات"),
}

# Sub-paragraph letters of the Arabic texts, in abjad order: (a) = أ, (b) = ب, (c) = ج, (d) = د,
# (e) = هـ, (f) = و ... (the same mapping data/legal/tools/textnorm.py uses to verify citations).
ABJAD = (
    "أ", "ب", "ج", "د", "هـ", "و", "ز", "ح", "ط", "ي", "ك", "ل", "م", "ن",
    "س", "ع", "ف", "ص", "ق", "ر", "ش", "ت", "ث", "خ", "ذ", "ض", "ظ", "غ",
)  # fmt: skip

_ARTICLE = re.compile(
    r"^(?P<prefix>[A-Z][A-Z0-9-]*) Art\. (?P<num>\d+)(?P<subs>(?:\([0-9A-Za-z]+\))*)$"
)
_SUB = re.compile(r"\(([0-9A-Za-z]+)\)")
_SECTION = re.compile(r"^§\s+(?P<section>.+)$")


@cache
def sources() -> dict[str, dict[str, Any]]:
    """The official-source manifest, by source id."""
    document = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    return {s["id"]: s for s in document["sources"]}


def official_url(source_id: str) -> str | None:
    """Link to the authoritative text of a cited source: its own official page when it is
    authoritative, otherwise the page of the original it translates. None for an unknown source."""
    source = sources().get(source_id)
    if source is None:
        return None
    if not source["authoritative"] and source.get("translation_of") in sources():
        source = sources()[source["translation_of"]]
    url = source.get("official_url")
    return str(url) if url else None


def arabic_subparagraph(token: str) -> str:
    """'2' -> '2', 'a' -> 'أ', 'e' -> 'هـ'. A letter beyond the abjad list is kept as written."""
    if token.isdigit():
        return token
    index = ord(token.lower()) - ord("a")
    return ABJAD[index] if 0 <= index < len(ABJAD) else token


def citation_label(source_id: str, article: str) -> LocalizedText:
    """The citation as shown in each UI language (see the module docstring)."""
    m = _ARTICLE.match(article)
    if m and m["prefix"] in INSTRUMENTS:
        subs = [arabic_subparagraph(t) for t in _SUB.findall(m["subs"])]
        suffix = f" ({'/'.join(subs)})" if subs else ""
        return LocalizedText(
            en=article, ar=f"{INSTRUMENTS[m['prefix']].ar}، المادة {m['num']}{suffix}"
        )
    prefix = (sources().get(source_id) or {}).get("citation_prefix")
    section = _SECTION.match(article)
    if section and prefix in INSTRUMENTS:
        name = INSTRUMENTS[prefix]
        return LocalizedText(
            en=f"{name.en} § {section['section']}", ar=f"{name.ar}، {section['section']}"
        )
    return LocalizedText(en=article, ar=article)
