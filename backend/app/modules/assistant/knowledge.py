"""The curated bilingual knowledge base on how Mizan works (data/platform_help.json)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from app.core.i18n import LocalizedText
from app.modules.assistant.text import content_tokens, fold_ar

HELP_PATH = Path(__file__).resolve().parent / "data" / "platform_help.json"


class HelpKeywords(BaseModel):
    model_config = ConfigDict(frozen=True)

    en: list[str]
    ar: list[str]


class HelpTopic(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    title: LocalizedText
    keywords: HelpKeywords
    body: LocalizedText


@lru_cache(maxsize=1)
def topics() -> dict[str, HelpTopic]:
    raw = json.loads(HELP_PATH.read_text(encoding="utf-8"))
    return {t["key"]: HelpTopic.model_validate(t) for t in raw["topics"]}


def _score(topic: HelpTopic, query: str) -> float:
    folded = fold_ar(query).lower()
    asked = set(content_tokens(query))
    score = 0.0
    for phrase in [*topic.keywords.en, *topic.keywords.ar]:
        if fold_ar(phrase).lower() in folded:
            score += 2.0 + 0.1 * len(phrase.split())
        else:
            # Every word of the keyword present, in any order or form of the article.
            words = set(content_tokens(phrase))
            if words and len(words) > 1 and words <= asked:
                score += 1.5
    title_tokens = set(content_tokens(f"{topic.title.en} {topic.title.ar}"))
    score += 0.5 * len(title_tokens & asked)
    return score


def search(query: str, *, limit: int = 2) -> list[HelpTopic]:
    """Best-matching topics for a question (empty when nothing matches)."""
    scored = [(t, _score(t, query)) for t in topics().values()]
    scored = [(t, s) for t, s in scored if s >= 1.5]
    scored.sort(key=lambda pair: -pair[1])
    return [t for t, _ in scored[:limit]]
