"""Validators for Saudi identifiers and other structured values.

Pure functions, no dependencies. The generator uses them to self-check what it
produces and the test-suite exercises them with known-good and known-bad
values. They mirror the checks the platform's Discovery rules perform.
"""

from __future__ import annotations

import re

# SAMA bank codes used in Saudi IBANs (positions 5-6). Real codes, fictional accounts.
SAUDI_BANK_CODES: dict[str, tuple[str, str]] = {
    "80": ("Al Rajhi Bank", "مصرف الراجحي"),
    "10": ("Saudi National Bank", "البنك الأهلي السعودي"),
    "20": ("Riyad Bank", "بنك الرياض"),
    "05": ("Alinma Bank", "مصرف الإنماء"),
    "45": ("Saudi Awwal Bank", "البنك السعودي الأول"),
    "55": ("Banque Saudi Fransi", "البنك السعودي الفرنسي"),
    "30": ("Arab National Bank", "البنك العربي الوطني"),
    "15": ("Bank AlBilad", "بنك البلاد"),
    "60": ("Bank AlJazira", "بنك الجزيرة"),
    "65": ("Saudi Investment Bank", "البنك السعودي للاستثمار"),
}

_DIGITS = re.compile(r"^\d+$")
_MOBILE_LOCAL = re.compile(r"^05\d{8}$")
_MOBILE_INTL = re.compile(r"^\+9665\d{8}$")
_SHORT_ADDRESS = re.compile(r"^[A-Z]{4}\d{4}$")


def luhn_checksum_ok(number: str) -> bool:
    """Standard Luhn (mod 10) check over a string of digits."""
    if not number or not _DIGITS.match(number):
        return False
    total = 0
    for i, ch in enumerate(reversed(number)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def luhn_check_digit(partial: str) -> str:
    """Return the digit that makes ``partial + digit`` Luhn-valid."""
    total = 0
    for i, ch in enumerate(reversed(partial)):
        d = int(ch)
        if i % 2 == 0:  # these positions are doubled once the check digit is appended
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return str((10 - total % 10) % 10)


def saudi_id_ok(value: str) -> bool:
    """National ID (starts with 1) or Iqama (starts with 2): 10 digits + Luhn check digit."""
    return (
        isinstance(value, str)
        and len(value) == 10
        and value[0] in "12"
        and luhn_checksum_ok(value)
    )


def is_national_id(value: str) -> bool:
    return saudi_id_ok(value) and value[0] == "1"


def is_iqama(value: str) -> bool:
    return saudi_id_ok(value) and value[0] == "2"


def iban_check_digits(country: str, bban: str) -> str:
    rearranged = bban + _letters_to_digits(country) + "00"
    return f"{98 - int(rearranged) % 97:02d}"


def _letters_to_digits(s: str) -> str:
    return "".join(str(ord(c) - 55) if c.isalpha() else c for c in s.upper())


def iban_mod97_ok(value: str) -> bool:
    """Generic ISO 13616 mod-97 check."""
    if not isinstance(value, str) or len(value) < 5:
        return False
    v = value.replace(" ", "").upper()
    if not re.match(r"^[A-Z]{2}\d{2}[A-Z0-9]+$", v):
        return False
    return int(_letters_to_digits(v[4:] + v[:4])) % 97 == 1


def saudi_iban_ok(value: str, *, require_known_bank: bool = True) -> bool:
    """SA + 22 digits, valid mod-97, bank code in the SAMA list."""
    if not isinstance(value, str):
        return False
    v = value.replace(" ", "")
    if not (len(v) == 24 and v.startswith("SA") and v[2:].isdigit()):
        return False
    if require_known_bank and v[4:6] not in SAUDI_BANK_CODES:
        return False
    return iban_mod97_ok(v)


def saudi_mobile_ok(value: str) -> bool:
    """05XXXXXXXX or +9665XXXXXXXX."""
    return isinstance(value, str) and bool(_MOBILE_LOCAL.match(value) or _MOBILE_INTL.match(value))


def normalize_saudi_mobile(value: str) -> str | None:
    """Map common variants (00966..., 966..., 5XXXXXXXX, spaced) to 05XXXXXXXX."""
    digits = re.sub(r"\D", "", value or "")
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


def saudi_phone_ok(value: str) -> bool:
    """Any Saudi phone number: a mobile in any common notation, or a landline (01X XXXXXXX)."""
    if not isinstance(value, str):
        return False
    if normalize_saudi_mobile(value) is not None:
        return True
    return bool(_LANDLINE.match(re.sub(r"[\s-]", "", value)))


def vat_ok(value: str) -> bool:
    """Saudi VAT registration number: 15 digits, starts and ends with 3."""
    return (
        isinstance(value, str)
        and len(value) == 15
        and value.isdigit()
        and value[0] == "3"
        and value[-1] == "3"
    )


def cr_ok(value: str) -> bool:
    """Commercial registration: 10 digits, first digit 1-7 (city office prefix)."""
    return isinstance(value, str) and len(value) == 10 and value.isdigit() and value[0] in "1234567"


def short_address_ok(value: str) -> bool:
    """National short address: 4 capital letters + 4 digits (e.g. RRRA1234)."""
    return isinstance(value, str) and bool(_SHORT_ADDRESS.match(value))


def card_number_ok(value: str) -> bool:
    """Payment card PAN: 13-19 digits, Luhn-valid."""
    return isinstance(value, str) and 13 <= len(value) <= 19 and luhn_checksum_ok(value)


def hijri_date_ok(value: str) -> bool:
    """YYYY-MM-DD with a plausible Umm al-Qura year/month/day."""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", value or "")
    if not m:
        return False
    y, mo, d = (int(x) for x in m.groups())
    return 1300 <= y <= 1500 and 1 <= mo <= 12 and 1 <= d <= 30
