"""The classification taxonomy (copy of data/taxonomy, kept equal by a test) and concept matching.

`concept_types("where do we keep national IDs?")` returns the taxonomy type keys a question
talks about, from the bilingual type names plus a few everyday synonyms.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.modules.assistant.text import fold_ar

TAXONOMY_PATH = Path(__file__).resolve().parent / "data" / "classification-taxonomy.json"

# Everyday words for taxonomy types (folded and lower-cased when matched).
SYNONYMS: dict[str, tuple[str, ...]] = {
    "national_id": (
        "national id",
        "national ids",
        "nid",
        "id number",
        "civil id",
        "رقم الهوية",
        "الهوية الوطنية",
        "هويات",
        "الهويات",
        "السجل المدني",
    ),
    "iqama_number": ("iqama", "resident id", "residence id", "إقامة", "الإقامة", "اقامات"),
    "passport_number": ("passport", "جواز", "جوازات"),
    "border_number": ("border number", "رقم الحدود"),
    "email": (
        "email",
        "e-mail",
        "emails",
        "email address",
        "email addresses",
        "e-mail addresses",
        "بريد",
        "البريد الإلكتروني",
        "عناوين البريد",
        "ايميل",
    ),
    "phone": ("phone", "mobile", "telephone", "phones", "جوال", "هاتف", "جوالات", "أرقام الجوال"),
    "iban": ("iban", "ibans", "bank account", "آيبان", "ايبان", "حساب بنكي", "الحسابات البنكية"),
    "card_number": ("card number", "credit card", "payment card", "بطاقة ائتمان", "بطاقات"),
    "date_of_birth": ("birth date", "date of birth", "dob", "birthday", "تاريخ الميلاد", "ميلاد"),
    "geolocation": (
        "gps",
        "geolocation",
        "geographic location",
        "coordinates",
        "location data",
        "إحداثيات",
        "الموقع",
        "جغرافي",
    ),
    "health_condition": ("health", "medical", "illness", "صحية", "صحي", "مرض", "الصحة"),
    "salary_income": ("salary", "salaries", "income", "pay", "راتب", "رواتب", "دخل"),
    "full_name": ("full name", "names", "customer names", "الاسم", "الأسماء", "اسم"),
    "national_address": ("national address", "العنوان الوطني"),
    "street_address": ("address", "addresses", "عنوان", "عناوين"),
    "ip_address": ("ip address", "ip addresses", "عنوان ip"),
    "device_id": ("device id", "device ids", "معرف الجهاز"),
    "credential_secret": ("password", "passwords", "credential", "كلمة المرور", "كلمات المرور"),
    "biometric": ("biometric", "fingerprint", "بصمة", "حيوية"),
    "photo": ("photo", "image", "صورة", "صور"),
}


@dataclass(frozen=True)
class TypeInfo:
    key: str
    en: str
    ar: str
    pdpl: str
    flags: tuple[str, ...]
    domain: str


@lru_cache(maxsize=1)
def taxonomy() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(TAXONOMY_PATH.read_text(encoding="utf-8"))
    return data


@lru_cache(maxsize=1)
def types() -> dict[str, TypeInfo]:
    return {
        t["key"]: TypeInfo(
            key=t["key"],
            en=t["en"],
            ar=t["ar"],
            pdpl=t["pdpl"],
            flags=tuple(t.get("flags", [])),
            domain=t.get("domain", ""),
        )
        for t in taxonomy()["types"]
    }


@lru_cache(maxsize=1)
def flag_names() -> dict[str, dict[str, str]]:
    return {f["key"]: {"en": f["en"], "ar": f["ar"]} for f in taxonomy()["special_flags"]}


def type_name(key: str | None, lang: str) -> str:
    if not key:
        return ""
    info = types().get(key)
    if info is None:
        return key
    return info.ar if lang == "ar" else info.en


@lru_cache(maxsize=1)
def _phrases() -> list[tuple[str, str]]:
    """(folded phrase, type key), longest phrases first."""
    pairs: list[tuple[str, str]] = []
    for info in types().values():
        if info.key in ("unknown", "timestamp", "public_info", "internal_reference"):
            continue
        for name in (info.en, info.ar):
            pairs.append((_plain(name), info.key))
    for key, words in SYNONYMS.items():
        pairs.extend((_plain(w), key) for w in words)
    pairs.sort(key=lambda p: -len(p[0]))
    return pairs


_ARTICLE = re.compile(r"(?<![\w؀-ۿ])(?:وال|بال|فال|كال|لل|ال)(?=[ء-ي]{2})")


def _plain(text: str) -> str:
    """Folded, lower-case, `._` as spaces, and the Arabic article dropped from every word, so
    "الموقع الجغرافي" and "موقع جغرافي" read the same."""
    return _ARTICLE.sub("", re.sub(r"[._]", " ", fold_ar(text).lower()))


# Everyday words for the special-category and other flags (a "health data" question is about
# every column flagged health, not only the health_condition type).
FLAG_SYNONYMS: dict[str, tuple[str, ...]] = {
    "health": ("health", "medical", "صحي", "صحية", "طبي", "طبية"),
    "genetic": ("genetic", "dna", "وراثي", "وراثية"),
    "biometric": ("biometric", "حيوي", "حيوية"),
    "credit": ("credit data", "credit score", "ائتماني", "ائتمانية"),
    "criminal": ("criminal", "جنائي", "جنائية"),
    "belief": ("religion", "religious", "belief", "ديني", "دينية", "المعتقد"),
    "ethnic": ("ethnic", "racial", "عرقي", "قبلي"),
    "children": ("minors", "children", "قاصر", "قاصرين", "أطفال"),
    "financial": ("financial", "مالي", "مالية"),
}


@lru_cache(maxsize=1)
def _flag_phrases() -> list[tuple[str, str]]:
    pairs = [(_plain(f[lang]), key) for key, f in flag_names().items() for lang in ("en", "ar")]
    for key, words in FLAG_SYNONYMS.items():
        pairs.extend((_plain(w), key) for w in words)
    pairs.sort(key=lambda p: -len(p[0]))
    return pairs


def concept_flags(text: str) -> list[str]:
    """Special flags a question talks about (e.g. "health data" -> health)."""
    folded = f" {_plain(text)} "
    found: list[str] = []
    for phrase, key in _flag_phrases():
        pattern = f" {phrase}" if phrase.isascii() else phrase
        if len(phrase) >= 3 and pattern in folded and key not in found:
            found.append(key)
    return found


def concept_types(text: str) -> list[str]:
    """Taxonomy type keys mentioned in `text` (longest phrase wins, no overlaps), in order."""
    folded = f" {_plain(text)} "
    found: list[str] = []
    for phrase, key in _phrases():
        if len(phrase) < 3:
            continue
        pattern = phrase if not phrase.isascii() else f" {phrase}"
        position = folded.find(pattern)
        if position < 0:
            continue
        if phrase.isascii():
            end = position + len(pattern)
            if end < len(folded) and folded[end].isalnum() and folded[end] != "s":
                continue
        if key not in found:
            found.append(key)
        folded = folded.replace(pattern, " " * len(pattern))
    return found
