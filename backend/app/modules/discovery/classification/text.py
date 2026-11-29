"""Name normalisation: Arabic orthography folding, identifier tokenisation, plural stripping.

`norm_ar` is v1's `_norm_ar`, extended with Arabic-Indic digits, tatweel and the
definite article, so two spellings of one Arabic word compare equal.
"""

from __future__ import annotations

import re
from functools import lru_cache

_TASHKEEL = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")
_ARABIC_FOLD = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ة": "ه",
        "ى": "ي",
        "ؤ": "و",
        "ئ": "ي",
        "ک": "ك",
        "ی": "ي",
    }
)
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_ARABIC_CHAR = re.compile(r"[؀-ۿ]")
_CAMEL_1 = re.compile(r"([a-z0-9])([A-Z])")
_CAMEL_2 = re.compile(r"([A-Z]+)([A-Z][a-z])")
_SPLIT = re.compile(r"[^0-9a-z؀-ۿ]+")
_ALPHA_DIGIT = re.compile(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])")


def norm_ar(text: str) -> str:
    """Fold Arabic orthography so two spellings of a word compare equal."""
    folded = _TASHKEEL.sub("", text).translate(_ARABIC_FOLD).translate(_DIGITS)
    return re.sub(r"\s+", " ", folded).strip().lower()


def has_arabic(text: str) -> bool:
    return bool(_ARABIC_CHAR.search(text))


def strip_article(token: str) -> str:
    """Drop the Arabic definite article (script or transliterated): الجوال -> جوال,
    alhawiya -> hawiya. Short words are left alone."""
    if token.startswith("ال") and len(token) > 4:
        return token[2:]
    if token.startswith("لل") and len(token) > 4:
        return token[2:]
    if token.startswith("al") and len(token) > 5 and token[2] not in "aeiou":
        return token[2:]
    return token


@lru_cache(maxsize=8192)
def tokens(name: str) -> tuple[str, ...]:
    """Identifier -> lowercase tokens. `customerEmailAddr` -> (customer, email, addr),
    `PT_NM_AR` -> (pt, nm, ar), `رقم_الهوية` -> (رقم, الهويه), `col_01` -> (col, 01)."""
    text = norm_ar(_CAMEL_2.sub(r"\1_\2", _CAMEL_1.sub(r"\1_\2", name)))
    parts = [p for p in _SPLIT.split(text) if p]
    out: list[str] = []
    for part in parts:
        out.extend(p for p in _ALPHA_DIGIT.split(part) if p)
    return tuple(out)


ARTICLES = frozenset({"al", "el", "ال"})


@lru_cache(maxsize=8192)
def name_tokens(name: str) -> tuple[str, ...]:
    """Tokens without standalone articles (`al_qabila` -> (qabila,))."""
    return tuple(t for t in tokens(name) if t not in ARTICLES)


@lru_cache(maxsize=16384)
def alternatives(token: str) -> frozenset[str]:
    """Spellings a lexicon entry may match: as written, without the article, singular."""
    stripped = strip_article(token)
    return frozenset({token, stripped, singular(token), singular(stripped)})


def singular(word: str) -> str:
    """Crude English singular for table names: customers -> customer, categories -> category."""
    if len(word) <= 3:
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("sses", "shes", "ches", "xes")):
        return word[:-2]
    if word.endswith("ss") or word.endswith("us") or word.endswith("is"):
        return word
    if word.endswith("s"):
        return word[:-1]
    return word


def compact_name(name: str) -> str:
    return "".join(name_tokens(name))
