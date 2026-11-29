"""Shape-preserving masking: what a value looks like, never what it is.

Sample values pass through here before they reach a model, a log line or the database.
Every letter and digit is replaced by a class symbol, separators and punctuation are kept,
and the length is preserved (up to `max_length`):

    "Ahmed Al-Harbi"   -> "Aaaaa Aa-Aaaaa"
    "محمد"             -> "عععع"
    "+966 55 123 4567" -> "+999 99 999 9999"
    mask_identifier("1012345678") -> "9999999978"   (at most the last 2 characters kept)
"""

from __future__ import annotations

import unicodedata
from datetime import date, datetime, time
from decimal import Decimal

UPPER = "A"
LOWER = "a"
ARABIC_LETTER = "ع"
DIGIT = "9"
ARABIC_DIGIT = "٩"
OTHER = "*"
CLASS_SYMBOLS = frozenset({UPPER, LOWER, ARABIC_LETTER, DIGIT, ARABIC_DIGIT, OTHER})

MAX_KEEP_LAST = 2
DEFAULT_MAX_LENGTH = 64

Maskable = str | int | float | Decimal | date | datetime | time | bool

_ARABIC_RANGES = (
    (0x0600, 0x06FF),
    (0x0750, 0x077F),
    (0x08A0, 0x08FF),
    (0xFB50, 0xFDFF),
    (0xFE70, 0xFEFF),
)
_KEPT_SYMBOL_CATEGORIES = frozenset({"Sm", "Sc"})  # "+", "=", currency signs


def _is_arabic(char: str) -> bool:
    code = ord(char)
    return any(low <= code <= high for low, high in _ARABIC_RANGES)


def mask_char(char: str) -> str:
    """The class symbol for one character (separators and punctuation are returned as-is)."""
    category = unicodedata.category(char)
    if char.isspace() or category[0] in ("P", "Z") or category in _KEPT_SYMBOL_CATEGORIES:
        return char
    if category == "Nd":
        return ARABIC_DIGIT if _is_arabic(char) else DIGIT
    if category[0] == "L":
        if _is_arabic(char):
            return ARABIC_LETTER
        return UPPER if char.isupper() else LOWER
    return OTHER


def _as_text(value: Maskable) -> str:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return str(value)


def mask_value(
    value: Maskable | None, *, keep_last: int = 0, max_length: int = DEFAULT_MAX_LENGTH
) -> str | None:
    """Mask a sample value.

    `keep_last` keeps a raw tail, capped at 2 characters and at a quarter of the value.
    """
    if value is None:
        return None
    text = _as_text(value)
    keep = min(max(keep_last, 0), MAX_KEEP_LAST, len(text) // 4)
    head, tail = (text[:-keep], text[-keep:]) if keep else (text, "")
    masked = "".join(mask_char(char) for char in head) + tail
    if len(masked) > max_length:
        return f"{masked[:max_length]}…(+{len(masked) - max_length})"
    return masked


def mask_identifier(value: Maskable | None) -> str | None:
    """Mask an identifier (national ID, IBAN, phone) keeping at most its last 2 characters."""
    return mask_value(value, keep_last=MAX_KEEP_LAST)


def describe_shape(value: Maskable | None) -> str | None:
    """Run-length shape of a value, e.g. "0551234567" -> "9{10}", "Ahmed" -> "Aa{4}"."""
    masked = mask_value(value, max_length=10_000)
    if masked is None:
        return None
    runs: list[str] = []
    index = 0
    while index < len(masked):
        char = masked[index]
        end = index
        while end < len(masked) and masked[end] == char:
            end += 1
        count = end - index
        runs.append(char if count == 1 else f"{char}{{{count}}}")
        index = end
    return "".join(runs)
