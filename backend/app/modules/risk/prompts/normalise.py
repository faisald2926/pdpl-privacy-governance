"""Code-side normalisation of model answers for `risk.extract_facts` (Arabic and English).

Pure functions, no model call. They turn the words a model copies or writes ("two years",
"سبع سنوات", "United Arab Emirates", "الإمارات") into the codes of the facts schema, and return
None when a value cannot be read with certainty: nothing is guessed. Normalising a value never
loosens the grounding rule; a value that would lower the risk still needs its verbatim quote.
"""

from __future__ import annotations

import re
import unicodedata

from app.modules.risk.facts import RETENTION_PATTERN

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_DIACRITICS = re.compile(r"[ً-ْٰـ]")  # harakat, superscript alef, tatweel


def fold(text: str) -> str:
    """Lower case, Arabic digits to ASCII, diacritics and tatweel removed, alef/hamza/yaa/taa
    marbuta forms unified, whitespace collapsed (for matching words, never for quotes)."""
    out = unicodedata.normalize("NFKC", text).translate(_ARABIC_DIGITS).casefold()
    out = _DIACRITICS.sub("", out)
    out = re.sub("[إأآٱ]", "ا", out)
    out = out.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    return re.sub(r"\s+", " ", out).strip()


# ---------------------------------------------------------------------- countries
_COUNTRIES: dict[str, tuple[str, ...]] = {
    "SA": ("saudi arabia", "ksa", "the kingdom", "kingdom of saudi arabia", "السعودية", "المملكه"),
    "AE": (
        "united arab emirates",
        "uae",
        "the uae",
        "emirates",
        "dubai",
        "abu dhabi",
        "الامارات",
        "دبي",
        "ابوظبي",
    ),
    "BH": ("bahrain", "البحرين"),
    "KW": ("kuwait", "الكويت"),
    "QA": ("qatar", "قطر"),
    "OM": ("oman", "عمان", "سلطنه عمان"),
    "EG": ("egypt", "مصر"),
    "JO": ("jordan", "الاردن"),
    "LB": ("lebanon", "لبنان"),
    "TR": ("turkey", "turkiye", "تركيا"),
    "US": (
        "united states",
        "united states of america",
        "usa",
        "us",
        "u.s.",
        "the us",
        "america",
        "الولايات المتحده",
        "امريكا",
    ),
    "GB": ("united kingdom", "uk", "the uk", "great britain", "britain", "england", "بريطانيا"),
    "IE": ("ireland", "dublin", "ايرلندا", "إيرلندا"),
    "DE": ("germany", "frankfurt", "المانيا"),
    "FR": ("france", "paris", "فرنسا"),
    "NL": ("netherlands", "amsterdam", "هولندا"),
    "BE": ("belgium", "brussels", "بلجيكا"),
    "LU": ("luxembourg", "لوكسمبورغ"),
    "SE": ("sweden", "السويد"),
    "FI": ("finland", "فنلندا"),
    "ES": ("spain", "اسبانيا"),
    "IT": ("italy", "ايطاليا"),
    "CH": ("switzerland", "سويسرا"),
    "IN": ("india", "الهند"),
    "PK": ("pakistan", "باكستان"),
    "PH": ("philippines", "الفلبين"),
    "SG": ("singapore", "سنغافوره"),
    "CN": ("china", "الصين"),
    "JP": ("japan", "اليابان"),
    "KR": ("south korea", "korea", "كوريا الجنوبيه"),
    "MY": ("malaysia", "ماليزيا"),
    "ID": ("indonesia", "اندونيسيا"),
    "AU": ("australia", "استراليا"),
    "NZ": ("new zealand", "نيوزيلندا"),
    "CA": ("canada", "كندا"),
}
_COUNTRY_INDEX = {fold(name): code for code, names in _COUNTRIES.items() for name in names}


def country_named(code: str, text: str) -> bool:
    """True when `text` names the country `code` (one of its names, or the code as a word)."""
    body = fold(text)
    if re.search(rf"(?<![a-z]){code.lower()}(?![a-z])", body) and code not in ("US", "IN"):
        return True
    names = [fold(n) for n in _COUNTRIES.get(code, ())]
    return any(
        (re.search(rf"(?<![a-z]){re.escape(n)}(?![a-z])", body) if n.isascii() else n in body)
        for n in names
        if len(n) > 2 or not n.isascii()
    )


def country_code(value: str) -> str | None:
    """An ISO 3166-1 alpha-2 code for a code or a country name, else None (regions such as
    "the EU" or "abroad" have no code)."""
    raw = value.strip()
    if re.fullmatch(r"[A-Za-z]{2}", raw):
        code = raw.upper()
        return "GB" if code == "UK" else code
    key = fold(raw)
    return _COUNTRY_INDEX.get(key) or _COUNTRY_INDEX.get(key.removeprefix("ال"))


# ---------------------------------------------------------------------- retention
_NUMBER_WORDS = {
    "one": 1,
    "a": 1,
    "an": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fifteen": 15,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "seventy-five": 75,
    "ninety": 90,
    "hundred": 100,
    "واحد": 1,
    "واحده": 1,
    "اثنين": 2,
    "اثنان": 2,
    "ثلاث": 3,
    "ثلاثه": 3,
    "اربع": 4,
    "اربعه": 4,
    "خمس": 5,
    "خمسه": 5,
    "ست": 6,
    "سته": 6,
    "سبع": 7,
    "سبعه": 7,
    "ثماني": 8,
    "ثمان": 8,
    "ثمانيه": 8,
    "تسع": 9,
    "تسعه": 9,
    "عشر": 10,
    "عشره": 10,
    "عشرين": 20,
    "عشرون": 20,
    "ثلاثين": 30,
    "ثلاثون": 30,
    "ستين": 60,
    "ستون": 60,
    "تسعين": 90,
    "تسعون": 90,
}
_UNITS = {
    "day": "D",
    "days": "D",
    "week": "W",
    "weeks": "W",
    "month": "M",
    "months": "M",
    "year": "Y",
    "years": "Y",
    "yr": "Y",
    "yrs": "Y",
    "يوم": "D",
    "ايام": "D",
    "يوما": "D",
    "اسبوع": "W",
    "اسابيع": "W",
    "شهر": "M",
    "اشهر": "M",
    "شهور": "M",
    "سنه": "Y",
    "سنوات": "Y",
    "سنين": "Y",
    "عام": "Y",
    "اعوام": "Y",
    "عاما": "Y",
}
# Arabic dual forms carry their number: "سنتان" = two years.
_DUALS = {
    "سنتان": "P2Y",
    "سنتين": "P2Y",
    "عامان": "P2Y",
    "عامين": "P2Y",
    "شهران": "P2M",
    "شهرين": "P2M",
    "يومان": "P2D",
    "يومين": "P2D",
    "اسبوعان": "P2W",
    "اسبوعين": "P2W",
}
_INDEFINITE = (
    "indefinite",
    "indefinitely",
    "permanently",
    "permanent",
    "forever",
    "no end date",
    "unlimited",
    "بشكل دائم",
    "دائم",
    "الي اجل غير مسمي",
    "اجل غير مسمي",
    "بصفه دائمه",
)
_UNTIL_PURPOSE = (
    "until_purpose_ends",
    "until purpose ends",
    "until the purpose ends",
    "as long as necessary",
    "as long as needed",
    "for as long as necessary",
    "until no longer needed",
    "حتي انتهاء الغرض",
    "طالما كان ذلك ضروريا",
    "ما دامت الحاجه قائمه",
)
_DURATION = re.compile(r"(\d+|[a-z؀-ۿ-]+)\s+([a-z؀-ۿ]+)")
# Whole phrases with a fixed code (folded).
_WORDS: dict[str, str] = {
    **{fold(w): "indefinite" for w in _INDEFINITE},
    **{fold(w).replace("_", " "): "until_purpose_ends" for w in _UNTIL_PURPOSE},
    **_DUALS,
    **dict.fromkeys(("سنه واحده", "سنه", "عام واحد", "عام", "one year", "a year"), "P1Y"),
}


def retention_code(value: str) -> str | None:
    """`P7Y`, `7 years`, `seven years`, `سبع سنوات`, `سنتين`, `indefinitely`, `as long as
    necessary` -> the schema's code; None when not certain (ranges, conditions, several periods
    are not guessed)."""
    raw = value.strip()
    candidate = raw.upper() if raw.upper().startswith("P") else raw
    if RETENTION_PATTERN.match(candidate):
        return candidate
    text = fold(raw).replace("_", " ")
    text = re.sub(_LEAD, "", text).removesuffix(".")
    if text in _WORDS:
        return _WORDS[text]
    if not re.search(r"\d", text):
        if any(hint in text for hint in _INDEFINITE_HINTS):
            return "indefinite"
        if any(hint in text for hint in _PURPOSE_HINTS):
            return "until_purpose_ends"
    return _duration(text)


# Leading words before a period ("held for up to 7 years ...", "لمدة ...").
_LEAD = (
    r"^((held|kept|retained|stored|deleted|destroyed)\s+)?((for|after)\s+)?"
    r"((up to|a maximum of|no more than|no longer than)\s+)?((لمده|مده|لفتره|للمده|حتي)\s+)?"
)
_INDEFINITE_HINTS = ("indefinite", "permanent", "forever", "دائم", "غير مسمي")
_PURPOSE_HINTS = (
    "necessary",
    "as long as",
    "no longer needed",
    "until the end of",
    "purpose",
    "اللازم",
    "الحاجه",
    "انتهاء",
    "الغرض",
    "الاغراض",
)


def _duration(text: str) -> str | None:
    """`<number or number word> <unit>`, optionally followed by words ("six years after the
    case closes") -> `P<n><unit>`."""
    match = _DURATION.match(text)
    if not match or (match.end() < len(text) and text[match.end()] != " "):
        return None
    number_word, unit_word = match.groups()
    unit = _UNITS.get(unit_word)
    amount = _NUMBER_WORDS.get(number_word, 0)
    if number_word.isdigit():
        amount = int(number_word)
    if not unit or amount <= 0:
        return None
    return f"P{amount}{unit}"


# ---------------------------------------------------------------------- counts
_SCALE = {"thousand": 1_000, "k": 1_000, "million": 1_000_000, "m": 1_000_000}
_ARABIC_SCALE = {"الف": 1_000, "الاف": 1_000, "مليون": 1_000_000, "ملايين": 1_000_000}
_COUNT = re.compile(r"(\d[\d,.\s]*\d|\d)\s*([a-z؀-ۿ]+)?")


def counts_in_text(text: str) -> set[int]:
    """Every count the text states with digits, optionally scaled by a word ("2 million",
    "300 ألف", "1.5 مليون"); used to check a model's `data_subjects_count` by code."""
    out: set[int] = set()
    for match in _COUNT.finditer(fold(text)):
        digits = re.sub(r"[,\s]", "", match.group(1))
        try:
            number = float(digits)
        except ValueError:
            continue
        word = (match.group(2) or "").lower()
        scale = _SCALE.get(word) or _ARABIC_SCALE.get(word) or 1
        out.add(int(number * scale))
        out.add(int(number))
    return out
