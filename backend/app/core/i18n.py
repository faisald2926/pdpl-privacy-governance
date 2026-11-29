"""Bilingual text helpers.

The API returns message keys + params for UI text; bilingual content is `{"en", "ar"}`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

Locale = Literal["ar", "en"]

ParamValue = str | int | float | bool | None
MessageParams = dict[str, ParamValue]


class LocalizedText(BaseModel):
    """Text in both platform languages; stored as JSONB `{"en": ..., "ar": ...}`."""

    model_config = ConfigDict(frozen=True)

    en: str
    ar: str

    def get(self, locale: Locale) -> str:
        return self.ar if locale == "ar" else self.en


def l10n(en: str, ar: str) -> LocalizedText:
    """Shorthand constructor used in module declarations."""
    return LocalizedText(en=en, ar=ar)
