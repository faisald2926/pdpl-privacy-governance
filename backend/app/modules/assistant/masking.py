"""Masks personal identifiers in free text before it reaches the model, the database or a log.

E-mail addresses, phone numbers, Saudi national ID / Iqama numbers, IBANs, payment card numbers
and other long digit runs are replaced by tags such as `[EMAIL]`. Arabic-Indic digits are read
as Latin digits first, so `٠٥٥...` is caught too. The function is pure and deterministic.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.UNICODE)
_IBAN = re.compile(r"\b[A-Za-z]{2}\d{2}(?:[ ]?[A-Za-z0-9]){11,30}\b")
_CARD = re.compile(r"(?<![\d-])(?:\d{4}[ -]?){3}\d{1,7}(?![\d-])")
_NATIONAL_ID = re.compile(r"(?<![\d])[12]\d{9}(?![\d])")
_PHONE = re.compile(
    r"(?<![\w+])(?:(?:\+|00)\s?966[\s-]?|0)?5\d(?:[\s-]?\d){7}(?![\d])"
    r"|(?<![\w])\+\d{1,3}(?:[\s-]?\d){7,12}(?![\d])"
)
_LONG_DIGITS = re.compile(r"(?<![\d-])\d{9,}(?![\d-])")


def _luhn_ok(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


@dataclass(frozen=True)
class MaskResult:
    text: str
    kinds: list[str] = field(default_factory=list)  # e.g. ["email", "phone"], first seen first

    @property
    def masked(self) -> bool:
        return bool(self.kinds)


def mask_text(text: str) -> MaskResult:
    """`text` with identifiers replaced by tags, and which kinds were found."""
    out = text.translate(_ARABIC_DIGITS)
    kinds: list[str] = []

    def note(kind: str) -> None:
        if kind not in kinds:
            kinds.append(kind)

    def sub(pattern: re.Pattern[str], tag: str, kind: str, value: str) -> str:
        def repl(match: re.Match[str]) -> str:
            note(kind)
            return tag

        return pattern.sub(repl, value)

    out = sub(_EMAIL, "[EMAIL]", "email", out)
    out = sub(_IBAN, "[IBAN]", "iban", out)

    def card(match: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", match.group(0))
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            note("card")
            return "[CARD]"
        return match.group(0)

    out = _CARD.sub(card, out)
    out = sub(_NATIONAL_ID, "[NATIONAL_ID]", "national_id", out)
    out = sub(_PHONE, "[PHONE]", "phone", out)
    out = sub(_LONG_DIGITS, "[NUMBER]", "number", out)
    return MaskResult(text=out, kinds=kinds)
