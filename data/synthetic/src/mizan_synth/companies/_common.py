"""Helpers shared by the company builders."""

from __future__ import annotations

import base64
from datetime import date, datetime, timedelta

from ..gen import AS_OF, AS_OF_TS, Gen, Person, fmt_money, fmt_ts, to_hijri
from ..text import Slots

__all__ = [
    "AS_OF",
    "AS_OF_TS",
    "ts",
    "d",
    "money",
    "recent_ts",
    "after",
    "argon_hash",
    "person_slots",
    "to_hijri",
    "hijri_slash",
]


def ts(dt: datetime) -> str:
    return fmt_ts(dt)


def d(x: date | datetime) -> str:
    return (x.date() if isinstance(x, datetime) else x).isoformat()


def money(halalas: int) -> str:
    return fmt_money(halalas)


def recent_ts(g: Gen, start: datetime, end: datetime = AS_OF_TS, skew: float = 0.75) -> datetime:
    """Timestamp in [start, end] skewed towards ``end`` (business growth)."""
    span = (end - start).total_seconds()
    u = g.rng.random() ** skew
    t = start + timedelta(seconds=int(span * u))
    hour = g.rng.choices(range(24), weights=_HOURS, k=1)[0]
    return t.replace(hour=hour, minute=g.rng.randrange(60), second=g.rng.randrange(60))


_HOURS = (3, 2, 1, 1, 1, 1, 1, 2, 4, 5, 6, 6, 6, 5, 5, 6, 7, 8, 8, 9, 10, 11, 9, 6)


def after(g: Gen, t: datetime, min_minutes: int, max_minutes: int) -> datetime:
    return t + timedelta(minutes=g.rng.randint(min_minutes, max_minutes))


def argon_hash(g: Gen) -> str:
    salt = base64.b64encode(g.rng.randbytes(16)).decode().rstrip("=")
    digest = base64.b64encode(g.rng.randbytes(32)).decode().rstrip("=")
    return f"$argon2id$v=19$m=65536,t=3,p=4${salt}${digest}"


def hijri_slash(dt: date) -> str:
    h = to_hijri(dt)
    return f"{h[0:4]}/{h[5:7]}/{h[8:10]}"


def person_slots(g: Gen, p: Person, other: Person | None = None) -> Slots:
    """Typed slots describing a person, for free-text templates."""
    o = other
    return {
        "phone": (p.mobile, "phone"),
        "phone_intl": (p.mobile_intl, "phone"),
        "other_phone": lambda: ((o.mobile if o else g.mobile()), "phone"),
        "national_id": lambda: (p.id_number if p.is_saudi else g.national_id(), "national_id"),
        "iqama": lambda: (p.id_number if not p.is_saudi else g.iqama(), "iqama_number"),
        "email": (p.email, "email"),
        "iban": lambda: (g.iban(), "iban"),
        "full_name_ar": (p.full_ar, "full_name"),
        "full_name_en": (p.full_en, "full_name"),
        "short_address": (p.address.short_address, "national_address"),
        "full_address_en": (p.address.full_en(), "national_address"),
        "last4": lambda: (g.last4(), "card_token_or_last4"),
        "city_ar": p.address.city.ar,
        "city_en": p.address.city.en,
        "district_ar": p.address.district_ar,
        "building_no": (p.address.building_no, "street_address"),
        "door_code": lambda: g.digits(4),
    }
