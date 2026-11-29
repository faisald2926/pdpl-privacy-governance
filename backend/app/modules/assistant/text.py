"""Small text helpers: language detection, Arabic folding, tokens and a bilingual glossary.

The glossary maps Arabic (and a few English) words people use for common business objects to
the English tokens that appear in table and column names, so "جدول العملاء" can find
`crm.customers`. It is used by the deterministic intent router and by the name resolvers of
the tools; nothing here sees data values.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

Lang = Literal["ar", "en"]

_ARABIC = re.compile(r"[؀-ۿ]")
_DIACRITICS = re.compile(r"[ً-ْٰـ]")  # harakat, superscript alef, tatweel
_TOKEN = re.compile(r"[A-Za-z0-9]+|[ء-ي]+")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")

_ARABIC_STOP_WORDS = (
    "في من على الى إلى عن ما ماذا هل كيف لماذا أين اين التي الذي التى هذا هذه ذلك تلك و او أو "
    "مع بين كل اي أي لدينا لدي نحن عندنا يتم هو هي قبل بعد ثم لا لم لن قد كان كانت"
)
_ENGLISH_STOP_WORDS = (
    "a an the of in on at to for from by with and or is are was were be been do does did "
    "we our us i you your it its this that these those which what where why how who whom "
    "can could would should will shall may might must have has had there their them they "
    "me my about into than then so if any all some data table tables column columns"
)
ARABIC_STOP = frozenset(_ARABIC_STOP_WORDS.split())
ENGLISH_STOP = frozenset(_ENGLISH_STOP_WORDS.split())

# Arabic word (folded) -> English name tokens it usually stands for.
GLOSSARY: dict[str, tuple[str, ...]] = {
    "عميل": ("customer", "customers", "client"),
    "عملاء": ("customer", "customers", "client"),
    "طلب": ("order", "orders"),
    "طلبات": ("order", "orders"),
    "منتج": ("product", "products"),
    "منتجات": ("product", "products"),
    "موظف": ("employee", "employees", "staff"),
    "موظفين": ("employee", "employees", "staff"),
    "موظفون": ("employee", "employees", "staff"),
    "رواتب": ("payroll", "salary", "salaries"),
    "راتب": ("payroll", "salary"),
    "مسير": ("payroll",),
    "ولاء": ("loyalty",),
    "اعضاء": ("member", "members"),
    "عضو": ("member", "members"),
    "تذاكر": ("ticket", "tickets", "support"),
    "تذكرة": ("ticket", "tickets", "support"),
    "دعم": ("support",),
    "توصيل": ("delivery", "shipment", "shipments"),
    "شحنات": ("shipment", "shipments", "delivery"),
    "شحنة": ("shipment", "shipments", "delivery"),
    "سائق": ("driver", "drivers"),
    "سائقين": ("driver", "drivers"),
    "موردين": ("supplier", "suppliers", "vendor"),
    "مورد": ("supplier", "suppliers", "vendor"),
    "فواتير": ("invoice", "invoices"),
    "فاتوره": ("invoice", "invoices"),
    "مدفوعات": ("payment", "payments"),
    "دفع": ("payment", "payments"),
    "مبيعات": ("sales", "sale"),
    "فروع": ("store", "stores", "branch", "branches"),
    "فرع": ("store", "stores", "branch"),
    "متاجر": ("store", "stores"),
    "تطبيق": ("app",),
    "اجهزه": ("device", "devices"),
    "جهاز": ("device", "devices"),
    "احداث": ("event", "events"),
    "حملات": ("campaign", "campaigns", "marketing"),
    "حمله": ("campaign", "campaigns", "marketing"),
    "تسويق": ("marketing",),
    "رسائل": ("sms", "message", "messages"),
    "نصيه": ("sms",),
    "موافقات": ("consent", "consents"),
    "عناوين": ("address", "addresses"),
    "عنوان": ("address", "addresses"),
    "مخزون": ("inventory", "stock"),
    "تقييمات": ("review", "reviews", "rating"),
    "كاميرات": ("cctv", "camera"),
    "مراقبه": ("cctv", "monitoring"),
    "تخصيص": ("personalisation", "personalization"),
    "تحليلات": ("analytics",),
    "جمهور": ("audience",),
    "شرائح": ("segment", "segments", "audience"),
    "مستخدمين": ("user", "users", "account"),
    "حسابات": ("account", "accounts"),
    "سله": ("cart", "basket"),
    "مرتجعات": ("return", "returns"),
    "تتبع": ("tracking",),
}


def detect_lang(text: str, fallback: Lang = "ar") -> Lang:
    """Arabic when the text has more Arabic letters than Latin ones."""
    arabic = len(_ARABIC.findall(text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if arabic == 0 and latin == 0:
        return fallback
    return "ar" if arabic >= latin else "en"


def fold_ar(text: str) -> str:
    """Arabic folding for matching: no diacritics, one alef, ta marbuta as ha, final ya."""
    text = unicodedata.normalize("NFKC", text)
    text = _DIACRITICS.sub("", text)
    text = re.sub("[إأآٱ]", "ا", text)
    return text.replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي")


def _strip_article(token: str) -> str:
    for prefix in ("وال", "بال", "لل", "فال", "كال", "ال"):
        if token.startswith(prefix) and len(token) - len(prefix) >= 2:
            return token[len(prefix) :]
    if token.startswith("و") and len(token) > 3:
        return token[1:]
    return token


def tokens(text: str) -> list[str]:
    """Lower-case word tokens; identifiers split on `_`, `.` and camelCase; Arabic folded."""
    text = _CAMEL.sub(" ", text)
    out: list[str] = []
    for raw in _TOKEN.findall(fold_ar(text)):
        token = raw.lower()
        if _ARABIC.match(token):
            token = _strip_article(token)
        out.append(token)
    return out


def content_tokens(text: str) -> list[str]:
    """`tokens` without stop words, with glossary expansions for Arabic words."""
    out: list[str] = []
    for token in tokens(text):
        if token in ARABIC_STOP or token in ENGLISH_STOP:
            continue
        out.append(token)
        out.extend(GLOSSARY.get(token, ()))
    return out


def singular(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def name_tokens(name: str) -> set[str]:
    """Tokens of an identifier such as `crm.customers` or `national_id`, with singulars."""
    found = set()
    for token in tokens(name):
        found.add(token)
        found.add(singular(token))
    return found


def contains_any(text: str, phrases: tuple[str, ...]) -> bool:
    folded = fold_ar(text).lower()
    return any(fold_ar(p).lower() in folded for p in phrases)


def shorten(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
