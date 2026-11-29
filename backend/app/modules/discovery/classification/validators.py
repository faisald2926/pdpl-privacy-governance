"""Value validators: checksums (hard evidence) and shape patterns (soft evidence).

Pure functions over strings. Checksum-validated identifiers (Saudi ID/Iqama Luhn, IBAN
mod-97, card Luhn) are the only evidence the referee treats as `hard`.
"""

from __future__ import annotations

import ipaddress
import json
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_DIGITS = re.compile(r"^\d+$")

# SAMA bank codes (positions 5-6 of a Saudi IBAN).
SAUDI_BANK_CODES = frozenset(
    {"80", "10", "20", "05", "45", "55", "30", "15", "60", "65", "40", "50", "71", "76", "90"}
)


def ascii_digits(value: str) -> str:
    """Arabic-Indic digits to ASCII digits."""
    return value.translate(_ARABIC_DIGITS)


def compact(value: str) -> str:
    """Drop spaces, dashes and dots that people type inside identifiers."""
    return re.sub(r"[\s\-.]", "", ascii_digits(value.strip()))


def luhn_ok(number: str) -> bool:
    if not number or not _DIGITS.match(number):
        return False
    total = 0
    for index, char in enumerate(reversed(number)):
        digit = int(char)
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def saudi_id_ok(value: str) -> bool:
    """National ID (starts with 1) or Iqama (starts with 2): 10 digits with a Luhn check."""
    v = compact(value)
    return len(v) == 10 and v[0] in "12" and luhn_ok(v)


def saudi_id_shaped(value: str) -> bool:
    v = compact(value)
    return len(v) == 10 and v.isdigit() and v[0] in "12"


def _letters_to_digits(text: str) -> str:
    return "".join(str(ord(c) - 55) if c.isalpha() else c for c in text.upper())


def iban_ok(value: str) -> bool:
    """ISO 13616 mod-97 (any country)."""
    v = compact(value).upper()
    if not re.match(r"^[A-Z]{2}\d{2}[A-Z0-9]{10,30}$", v):
        return False
    return int(_letters_to_digits(v[4:] + v[:4])) % 97 == 1


def saudi_iban_shaped(value: str) -> bool:
    v = compact(value).upper()
    return len(v) == 24 and v.startswith("SA") and v[2:].isdigit()


def iban_shaped(value: str) -> bool:
    return bool(re.match(r"^[A-Z]{2}\d{2}[A-Z0-9]{10,30}$", compact(value).upper()))


_CARD_PREFIX = re.compile(r"^(4|5[1-5]|2[2-7]|3[47]|6(011|5|4[4-9])|35|30[0-5]|36|38)")


def card_ok(value: str) -> bool:
    """Payment card number (PAN): 13-19 digits, a known network prefix and a Luhn check."""
    v = compact(value)
    return 13 <= len(v) <= 19 and v.isdigit() and bool(_CARD_PREFIX.match(v)) and luhn_ok(v)


def card_shaped(value: str) -> bool:
    v = compact(value)
    return 13 <= len(v) <= 19 and v.isdigit() and bool(_CARD_PREFIX.match(v))


def vat_ok(value: str) -> bool:
    """Saudi VAT registration number: 15 digits, starts and ends with 3."""
    v = compact(value)
    return len(v) == 15 and v.isdigit() and v[0] == "3" and v[-1] == "3"


_EMAIL = re.compile(r"^[A-Za-z0-9._%+'\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
EMAIL_IN_TEXT = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def email_ok(value: str) -> bool:
    return bool(_EMAIL.match(value.strip()))


def normalize_saudi_mobile(value: str) -> str | None:
    digits = re.sub(r"\D", "", ascii_digits(value))
    if digits.startswith("00966"):
        digits = digits[5:]
    elif digits.startswith("966"):
        digits = digits[3:]
    if digits.startswith("05"):
        digits = digits[1:]
    if len(digits) == 9 and digits.startswith("5"):
        return "0" + digits
    return None


_LANDLINE = re.compile(r"^(?:\+?966|00966|0)1[1-7]\d{7}$")
_INTL_PHONE = re.compile(r"^\+?[1-9]\d{7,14}$")
_PHONE_CHARS = re.compile(r"^[\d\s+()\-.]{8,22}$")


def saudi_phone_ok(value: str) -> bool:
    if normalize_saudi_mobile(value) is not None:
        return True
    return bool(_LANDLINE.match(re.sub(r"[\s\-()]", "", ascii_digits(value))))


def phone_shaped(value: str) -> bool:
    """Any plausible phone number (Saudi or international)."""
    if saudi_phone_ok(value):
        return True
    text = ascii_digits(value.strip())
    if not _PHONE_CHARS.match(text):
        return False
    digits = re.sub(r"\D", "", text)
    return text.startswith(("+", "00", "0")) and 8 <= len(digits) <= 15


def is_standard_mobile(value: str) -> bool:
    """The platform's canonical formats: 05XXXXXXXX or +9665XXXXXXXX."""
    v = value.strip()
    return bool(re.match(r"^05\d{8}$", v) or re.match(r"^\+9665\d{8}$", v))


def ip_ok(value: str) -> bool:
    text = value.strip().split("/")[0]
    if not re.match(r"^[0-9a-fA-F:.]{3,45}$", text) or ("." not in text and ":" not in text):
        return False
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


_UUID = re.compile(
    r"^[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}$"
)


def uuid_shaped(value: str) -> bool:
    return bool(_UUID.match(value.strip()))


_SHORT_ADDRESS = re.compile(r"^[A-Z]{4}\d{4}$")


def short_address_ok(value: str) -> bool:
    """Saudi national short address: 4 letters + 4 digits (e.g. RRRD2929)."""
    return bool(_SHORT_ADDRESS.match(value.strip().upper()))


_PASSPORT = re.compile(r"^[A-Z]{1,2}\d{6,8}$")


def passport_shaped(value: str) -> bool:
    return bool(_PASSPORT.match(value.strip().upper()))


_HASH_PREFIXES = (
    "$2a$",
    "$2b$",
    "$2y$",
    "$argon2",
    "pbkdf2",
    "$pbkdf2",
    "$6$",
    "$5$",
    "$1$",
    "sha1$",
)
_HEX_DIGEST = re.compile(r"^[0-9a-fA-F]{32,128}$")
_BASE32_SECRET = re.compile(r"^[A-Z2-7]{16,64}=*$")


def secret_shaped(value: str) -> bool:
    """A password hash or stored secret (bcrypt/argon2/pbkdf2, hex digests)."""
    v = value.strip()
    return v.startswith(_HASH_PREFIXES) or bool(
        _HEX_DIGEST.match(v) and len(v) in (32, 40, 64, 128)
    )


def base32_secret_shaped(value: str) -> bool:
    return bool(_BASE32_SECRET.match(value.strip()))


_ISO_DATE = re.compile(
    r"^\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)
_DMY_DATE = re.compile(r"^\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?$")
_YMD_SLASH = re.compile(r"^\d{4}/\d{1,2}/\d{1,2}$")
_HIJRI_HINT = re.compile(r"^14\d{2}[/\-]\d{1,2}[/\-]\d{1,2}$|^\d{1,2}[/\-]\d{1,2}[/\-]14\d{2}")


def date_shaped(value: str) -> bool:
    v = ascii_digits(value.strip())
    return bool(_ISO_DATE.match(v) or _DMY_DATE.match(v) or _YMD_SLASH.match(v))


def hijri_shaped(value: str) -> bool:
    return bool(_HIJRI_HINT.match(ascii_digits(value.strip())))


def year_of(value: str) -> int | None:
    """The 4-digit year in a date-like value (Gregorian only), else None."""
    match = re.search(r"(19|20)\d{2}", ascii_digits(value))
    return int(match.group(0)) if match else None


def number_of(value: str) -> float | None:
    try:
        return float(value.strip().replace(",", ""))
    except ValueError:
        return None


_ICD10 = re.compile(r"^[A-TV-Z]\d{2}(?:\.\d{1,4})?$")


def icd10_shaped(value: str) -> bool:
    return bool(_ICD10.match(value.strip().upper()))


def parse_json_object(value: str) -> Any:
    text = value.strip()
    if not text or text[0] not in "{[":
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def iter_json(value: Any, key: str = "") -> Iterator[tuple[str, Any]]:
    """(key, leaf) pairs of a parsed JSON value, keys of nested objects included."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield str(k), v
            yield from iter_json(v, str(k))
    elif isinstance(value, list):
        for item in value:
            yield from iter_json(item, key)


@dataclass(frozen=True)
class RateResult:
    checked: int
    matched: int

    @property
    def rate(self) -> float:
        return self.matched / self.checked if self.checked else 0.0


def rate(values: Sequence[str], predicate: Callable[[str], bool]) -> RateResult:
    checked = [v for v in values if v.strip()]
    return RateResult(checked=len(checked), matched=sum(1 for v in checked if predicate(v)))
