"""Shape-preserving masking: lengths, separators and character classes survive; values do not."""

from __future__ import annotations

import random
import string
from datetime import date
from decimal import Decimal

import pytest

from app.core.ai.masking import (
    CLASS_SYMBOLS,
    describe_shape,
    mask_char,
    mask_identifier,
    mask_value,
)


@pytest.mark.parametrize(
    ("raw", "masked"),
    [
        ("Ahmed Al-Harbi", "Aaaaa Aa-Aaaaa"),
        ("محمد العتيبي", "عععع ععععععع"),
        ("0551234567", "9999999999"),
        ("+966 55 123 4567", "+999 99 999 9999"),
        ("٠٥٥١٢٣", "٩٩٩٩٩٩"),
        ("user.name@example.com", "aaaa.aaaa@aaaaaaa.aaa"),
        ("SA03 8000 0000 6080 1016 7519", "AA99 9999 9999 9999 9999 9999"),
        ("Riyadh, 12345", "Aaaaaa, 99999"),
        ("", ""),
    ],
)
def test_shape_is_preserved(raw: str, masked: str) -> None:
    assert mask_value(raw) == masked
    assert len(mask_value(raw) or "") == len(raw)


def test_non_string_values() -> None:
    assert mask_value(None) is None
    assert mask_value(12345) == "99999"
    assert mask_value(Decimal("12.50")) == "99.99"
    assert mask_value(date(2024, 1, 5)) == "9999-99-99"
    assert mask_value(True) == "Aaaa"


def test_identifier_keeps_at_most_two_trailing_characters() -> None:
    assert mask_identifier("1012345678") == "9999999978"
    assert mask_identifier("SA0380000000608010167519") == "AA9999999999999999999919"
    assert mask_value("1012345678", keep_last=9) == "9999999978"  # capped at 2


def test_short_values_keep_nothing() -> None:
    # Keeping a tail of a short value would reveal most of it.
    assert mask_identifier("123") == "999"
    assert mask_identifier("1234567") == "9999997"  # 7 chars: at most a quarter (1) is kept
    assert mask_value("ab", keep_last=2) == "aa"


def test_long_values_are_truncated_with_their_length() -> None:
    masked = mask_value("x" * 100, max_length=10)
    assert masked == "aaaaaaaaaa…(+90)"


def test_masking_is_idempotent() -> None:
    for raw in ["Ahmed Al-Harbi", "محمد", "0551234567", "a.b@c.d", "Ünïcödé 42"]:
        once = mask_value(raw)
        assert mask_value(once) == once


def test_no_letter_or_digit_survives() -> None:
    rng = random.Random(7)  # noqa: S311 - deterministic fuzzing, not security
    alphabet = string.ascii_letters + string.digits + "محمدعلي٠١٢٣" + " -_.@/+()"
    for _ in range(300):
        raw = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 40)))
        masked = mask_value(raw) or ""
        for original, out in zip(raw, masked, strict=True):
            if original.isalnum():
                assert out in CLASS_SYMBOLS
            else:
                assert out == original


def test_other_characters() -> None:
    assert mask_char("😀") == "*"
    assert mask_char("Ж") == "A"
    assert mask_char("é") == "a"
    assert mask_char("$") == "$"


def test_describe_shape() -> None:
    assert describe_shape("0551234567") == "9{10}"
    assert describe_shape("Ahmed") == "Aa{4}"
    assert describe_shape("محمد علي") == "ع{4} ع{3}"
    assert describe_shape(None) is None
