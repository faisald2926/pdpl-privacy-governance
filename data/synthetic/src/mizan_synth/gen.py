"""Seeded Saudi-specific value generators.

Every generator takes its randomness from a ``random.Random`` instance owned by
``Gen``; nothing reads the clock or global state, so the same seed always
produces the same values.
"""

from __future__ import annotations

import hashlib
import itertools
import random
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from hijridate import Gregorian

from . import validators as v
from .reference import names as N
from .reference import places as P

AS_OF = date(2026, 10, 31)  # snapshot date of every synthetic database
AS_OF_TS = datetime(2026, 10, 31, 23, 59, 59)

MOBILE_PREFIXES = ("50", "53", "54", "55", "56", "57", "58", "59")
MOBILE_PREFIX_W = (30, 8, 14, 22, 10, 6, 5, 5)

# RFC 2606 reserved domains only: no address can belong to a real mailbox.
PERSONAL_EMAIL_DOMAINS = ("example.com", "example.net", "example.org", "mail.example", "inbox.example")
PERSONAL_EMAIL_W = (40, 20, 15, 15, 10)

# Published payment-network TEST card numbers (Luhn-valid, never issued to a person).
TEST_CARD_NUMBERS = (
    ("4242424242424242", "VISA"),
    ("4000056655665556", "VISA"),
    ("4111111111111111", "VISA"),
    ("4012888888881881", "VISA"),
    ("4222222222222", "VISA"),
    ("5555555555554444", "MASTERCARD"),
    ("5200828282828210", "MASTERCARD"),
    ("5105105105105100", "MASTERCARD"),
    ("2223003122003222", "MASTERCARD"),
    ("378282246310005", "AMEX"),
    ("371449635398431", "AMEX"),
    ("6011111111111117", "DISCOVER"),
    ("3566002020360505", "JCB"),
    ("30569309025904", "DINERS"),
)

NATIONALITIES = (
    # code, ar, en, group, weight in the general (customer) population
    ("SA", "سعودي", "Saudi", "saudi", 62),
    ("EG", "مصري", "Egyptian", "arab", 7),
    ("YE", "يمني", "Yemeni", "arab", 4),
    ("SD", "سوداني", "Sudanese", "arab", 3),
    ("JO", "أردني", "Jordanian", "arab", 3),
    ("SY", "سوري", "Syrian", "arab", 3),
    ("IN", "هندي", "Indian", "asian", 7),
    ("PK", "باكستاني", "Pakistani", "asian", 6),
    ("BD", "بنغلاديشي", "Bangladeshi", "asian", 3),
    ("PH", "فلبيني", "Filipino", "asian", 2),
)
NAT_BY_CODE = {n[0]: n for n in NATIONALITIES}

BANK_W = {"80": 30, "10": 22, "20": 10, "05": 10, "45": 7, "55": 6, "30": 5, "15": 4, "60": 3, "65": 3}


@dataclass
class Address:
    city: P.City
    district_ar: str
    district_en: str
    street_ar: str
    street_en: str
    building_no: str
    postal_code: str
    additional_no: str
    short_address: str
    lat: float
    lng: float

    @property
    def region_ar(self) -> str:
        return P.REGION_BY_CODE[self.city.region][0]

    @property
    def region_en(self) -> str:
        return P.REGION_BY_CODE[self.city.region][1]

    def full_en(self) -> str:
        return (
            f"{self.building_no} {self.street_en}, {self.district_en} Dist., "
            f"{self.city.en} {self.postal_code} - {self.additional_no}"
        )

    def full_ar(self) -> str:
        return (
            f"{self.building_no} {self.street_ar}، حي {self.district_ar}، "
            f"{self.city.ar} {self.postal_code} - {self.additional_no}"
        )


@dataclass
class Person:
    gender: str  # "M" / "F"
    nationality: str  # ISO code
    first_ar: str
    first_en: str
    father_ar: str | None
    father_en: str | None
    grandfather_ar: str | None
    grandfather_en: str | None
    family_ar: str
    family_en: str
    dob: date
    id_number: str  # national ID (citizens) or iqama (residents)
    mobile: str  # 05XXXXXXXX
    email: str
    address: Address
    marital: str
    extra: dict = field(default_factory=dict)

    @property
    def is_saudi(self) -> bool:
        return self.nationality == "SA"

    @property
    def full_ar(self) -> str:
        parts = [self.first_ar, self.father_ar, self.grandfather_ar, self.family_ar]
        return " ".join(p for p in parts if p)

    @property
    def full_en(self) -> str:
        parts = [self.first_en, self.father_en, self.family_en]
        return " ".join(p for p in parts if p)

    @property
    def short_ar(self) -> str:
        return f"{self.first_ar} {self.family_ar}"

    @property
    def short_en(self) -> str:
        return f"{self.first_en} {self.family_en}"

    def age(self, at: date = AS_OF) -> int:
        return at.year - self.dob.year - ((at.month, at.day) < (self.dob.month, self.dob.day))

    @property
    def mobile_intl(self) -> str:
        return "+966" + self.mobile[1:]


@dataclass
class Contact:
    gender: str
    nationality: str
    first_ar: str
    first_en: str
    full_ar: str
    full_en: str
    mobile: str

    @property
    def mobile_intl(self) -> str:
        return "+966" + self.mobile[1:]


class _Weighted:
    __slots__ = ("items", "cum")

    def __init__(self, items, weights):
        self.items = list(items)
        self.cum = list(itertools.accumulate(float(w) for w in weights))


def weighted(rows, weight_index: int = -1) -> _Weighted:
    return _Weighted(rows, [float(r[weight_index]) for r in rows])


_MALE = weighted(N.SAUDI_MALE)
_FEMALE = weighted(N.SAUDI_FEMALE)
_FAMILY = weighted(N.SAUDI_FAMILY)
_ARAB_MALE = weighted(N.SAUDI_MALE + N.ARAB_EXPAT_MALE_EXTRA)
_ARAB_FAMILY = weighted(N.ARAB_EXPAT_FAMILY)
_ASIAN_MALE = {c: _Weighted([r[:2] for r in N.ASIAN_MALE if c in r[3].split()], [float(r[2]) for r in N.ASIAN_MALE if c in r[3].split()])
               for c in N.ASIAN_FAMILY}
_ASIAN_FEMALE = {c: _Weighted([r[:2] for r in N.ASIAN_FEMALE if c in r[3].split()], [float(r[2]) for r in N.ASIAN_FEMALE if c in r[3].split()])
                 for c in N.ASIAN_FAMILY}
_ASIAN_FAMILY = {k: weighted(rows) for k, rows in N.ASIAN_FAMILY.items()}
_CITIES = _Weighted(P.CITIES, [c.weight for c in P.CITIES])
_NATS = weighted(NATIONALITIES)


def stable_seed(*parts: object) -> int:
    h = hashlib.sha256(":".join(str(p) for p in parts).encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big")


def to_hijri(d: date) -> str:
    h = Gregorian(d.year, d.month, d.day).to_hijri()
    return f"{h.year:04d}-{h.month:02d}-{h.day:02d}"


def fmt_ts(dt: datetime) -> str:
    # isoformat is much faster than strftime; datetimes here never carry microseconds
    return dt.isoformat(" ") + "+03"


def fmt_money(halalas: int) -> str:
    sign = "-" if halalas < 0 else ""
    h = abs(halalas)
    return f"{sign}{h // 100}.{h % 100:02d}"


class Gen:
    """All randomness for one (database, stream) pair."""

    def __init__(self, seed: int, *stream: object) -> None:
        self.rng = random.Random(stable_seed(seed, *stream))
        self._used_ids: set[str] = set()
        self._used_emails: set[str] = set()
        self._used_mobiles: set[str] = set()

    # ---------- primitives ----------
    def pick(self, w: _Weighted):
        return self.rng.choices(w.items, cum_weights=w.cum, k=1)[0]

    def choice(self, seq):
        return seq[self.rng.randrange(len(seq))]

    def chance(self, p: float) -> bool:
        return self.rng.random() < p

    def digits(self, n: int) -> str:
        return f"{self.rng.randrange(10**n):0{n}d}"

    def hexs(self, n: int) -> str:
        return f"{self.rng.getrandbits(4 * n):0{n}x}"

    def uuid(self) -> str:
        return str(uuid.UUID(int=self.rng.getrandbits(128), version=4))

    def date_between(self, start: date, end: date) -> date:
        if end <= start:
            return end
        return start + timedelta(days=self.rng.randrange((end - start).days + 1))

    def ts_between(self, start: datetime, end: datetime, *, business_hours: bool = True) -> datetime:
        span = int((end - start).total_seconds())
        t = start + timedelta(seconds=self.rng.randrange(max(span, 1)))
        if business_hours:
            # Saudi retail/app activity peaks in the evening
            hour = self.rng.choices(range(24), weights=HOUR_W, k=1)[0]
            t = t.replace(hour=hour)
        return t

    def gauss_int(self, mu: float, sigma: float, lo: int, hi: int) -> int:
        return int(min(hi, max(lo, round(self.rng.gauss(mu, sigma)))))

    # ---------- identifiers ----------
    def saudi_id(self, first: str) -> str:
        while True:
            partial = first + self.digits(8)
            value = partial + v.luhn_check_digit(partial)
            if value not in self._used_ids:
                self._used_ids.add(value)
                return value

    def national_id(self) -> str:
        return self.saudi_id("1")

    def iqama(self) -> str:
        return self.saudi_id("2")

    def bank_code(self) -> str:
        return self.rng.choices(list(BANK_W), weights=list(BANK_W.values()), k=1)[0]

    def iban(self, bank: str | None = None) -> str:
        bank = bank or self.bank_code()
        bban = bank + self.digits(18)
        return "SA" + v.iban_check_digits("SA", bban) + bban

    def mobile(self) -> str:
        while True:
            pre = self.rng.choices(MOBILE_PREFIXES, weights=MOBILE_PREFIX_W, k=1)[0]
            m = "0" + pre + self.digits(7)
            if m not in self._used_mobiles:
                self._used_mobiles.add(m)
                return m

    def landline(self, city: P.City) -> str:
        area = {"RYD": "11", "MKH": "12", "EST": "13", "MDN": "14", "QSM": "16"}.get(city.region, "17")
        return f"0{area}" + self.digits(7)

    def vat(self) -> str:
        if self.chance(0.7):
            return "3" + self.digits(9) + "00003"
        return "3" + self.digits(13) + "3"

    def cr(self, city: P.City | None = None) -> str:
        prefixes = {"RUH": "1010", "JED": "4030", "MAK": "4031", "DMM": "2050", "KHB": "2051", "MED": "4650"}
        pre = prefixes.get(city.code if city else "", self.choice(("1010", "4030", "2050", "1131", "5855")))
        return pre + self.digits(6)

    def test_card(self) -> tuple[str, str]:
        return self.choice(TEST_CARD_NUMBERS)

    def card_token(self) -> str:
        return "tok_" + self.hexs(24)

    def last4(self) -> str:
        return self.digits(4)

    def passport(self, nationality: str) -> str:
        letters = "ABCDEFGHJKLMNPRSTUVWXYZ"
        return self.choice(letters) + self.choice(letters) + self.digits(7)

    def ipv4(self) -> str:
        # public-looking ranges typical of Saudi mobile/broadband carriers' blocks are not
        # needed; any non-reserved address works for the classifier.
        a = self.choice((37, 46, 51, 77, 82, 85, 86, 87, 88, 91, 93, 94, 95, 109, 151, 176, 178, 188, 212, 213))
        return f"{a}.{self.rng.randrange(256)}.{self.rng.randrange(256)}.{self.rng.randrange(1, 255)}"

    def ipv6(self) -> str:
        return "2a02:" + ":".join(f"{self.rng.getrandbits(16):x}" for _ in range(7))

    def device_ad_id(self) -> str:
        return self.uuid().upper() if self.chance(0.45) else self.uuid()

    def imei(self) -> str:
        partial = self.choice(("35", "86", "01", "99")) + self.digits(12)
        return partial + v.luhn_check_digit(partial)

    # ---------- places ----------
    def city(self) -> P.City:
        return self.pick(_CITIES)

    def latlng(self, city: P.City, spread: float = 0.06) -> tuple[float, float]:
        return (
            round(city.lat + self.rng.gauss(0, spread), 6),
            round(city.lng + self.rng.gauss(0, spread), 6),
        )

    def address(self, city: P.City | None = None) -> Address:
        city = city or self.city()
        d_ar, d_en = self.choice(city.districts)
        s_ar, s_en = self.choice(P.STREETS)
        lat, lng = self.latlng(city)
        letters = "ABCDEFGHJKLMNPRSTWXYZ"
        short = city.sa_letter + "".join(self.choice(letters) for _ in range(3)) + self.digits(4)
        return Address(
            city=city,
            district_ar=d_ar,
            district_en=d_en,
            street_ar=s_ar,
            street_en=s_en,
            building_no=str(self.rng.randrange(1000, 9999)),
            postal_code=str(self.rng.randrange(city.postal_lo, city.postal_hi + 1)),
            additional_no=str(self.rng.randrange(1000, 9999)),
            short_address=short,
            lat=lat,
            lng=lng,
        )

    # ---------- people ----------
    def nationality(self, saudi_share: float | None = None) -> str:
        if saudi_share is not None:
            if self.chance(saudi_share):
                return "SA"
            while True:
                code = self.pick(_NATS)[0]
                if code != "SA":
                    return code
        return self.pick(_NATS)[0]

    def email_for(self, first_en: str, family_en: str, dob: date, domain: str | None = None) -> str:
        f = first_en.lower().replace(" ", "")
        l = family_en.lower().replace("al-", "").replace(" ", "").replace("-", "")
        style = self.rng.randrange(6)
        if style == 0:
            local = f"{f}.{l}"
        elif style == 1:
            local = f"{f}{dob.year % 100:02d}"
        elif style == 2:
            local = f"{f[0]}.{l}{self.rng.randrange(1, 999)}"
        elif style == 3:
            local = f"{f}_{l}{self.rng.randrange(10, 99)}"
        elif style == 4:
            local = f"{l}.{f}{dob.year}"
        else:
            local = f"{f}{self.rng.randrange(100, 9999)}"
        dom = domain or self.rng.choices(PERSONAL_EMAIL_DOMAINS, weights=PERSONAL_EMAIL_W, k=1)[0]
        email = f"{local}@{dom}"
        while email in self._used_emails:
            email = f"{local}{self.rng.randrange(10, 99)}@{dom}"
        self._used_emails.add(email)
        return email

    def person(
        self,
        *,
        gender: str | None = None,
        nationality: str | None = None,
        saudi_share: float = 0.62,
        min_age: int = 18,
        max_age: int = 75,
        city: P.City | None = None,
        email_domain: str | None = None,
        family: tuple[str, str] | None = None,
    ) -> Person:
        gender = gender or ("M" if self.chance(0.52) else "F")
        nat = nationality or self.nationality(saudi_share)
        first, father, grandfather, fam = self._names(gender, nat, family)
        # age distribution skewed young (Saudi population median age ~ 30)
        age = self.gauss_int(33, 11, min_age, max_age)
        dob = AS_OF - timedelta(days=age * 365 + self.rng.randrange(365))
        addr = self.address(city)
        id_number = self.national_id() if nat == "SA" else self.iqama()
        marital = self.rng.choices(
            ("single", "married", "divorced", "widowed"),
            weights=(45 if age < 30 else 15, 50 if age < 30 else 75, 4, 1 if age < 50 else 6),
            k=1,
        )[0]
        return Person(
            gender=gender,
            nationality=nat,
            first_ar=first[0],
            first_en=first[1],
            father_ar=father[0],
            father_en=father[1],
            grandfather_ar=grandfather[0],
            grandfather_en=grandfather[1],
            family_ar=fam[0],
            family_en=fam[1],
            dob=dob,
            id_number=id_number,
            mobile=self.mobile(),
            email=self.email_for(first[1], fam[1], dob, email_domain),
            address=addr,
            marital=marital,
        )

    def _names(self, gender: str, nat: str, family: tuple[str, str] | None):
        group = NAT_BY_CODE[nat][3]
        father = grandfather = (None, None)
        if group == "saudi":
            first = self.pick(_MALE if gender == "M" else _FEMALE)
            father = self.pick(_MALE)
            grandfather = self.pick(_MALE)
            fam = family or self.pick(_FAMILY)[:2]
        elif group == "arab":
            first = self.pick(_ARAB_MALE if gender == "M" else _FEMALE)
            father = self.pick(_ARAB_MALE)
            if self.chance(0.6):
                grandfather = self.pick(_ARAB_MALE)
            fam = family or self.pick(_ARAB_FAMILY)[:2]
        else:
            first = self.pick((_ASIAN_MALE if gender == "M" else _ASIAN_FEMALE)[nat])
            if self.chance(0.35):
                father = self.pick(_ASIAN_MALE[nat])
            fam = family or self.pick(_ASIAN_FAMILY[nat])[:2]
        return first, father, grandfather, fam

    def contact(
        self,
        *,
        gender: str | None = None,
        nationality: str | None = None,
        saudi_share: float = 0.62,
        family: tuple[str, str] | None = None,
    ) -> Contact:
        """A cheap third party (name + mobile), e.g. a transfer counterparty or relative."""
        gender = gender or ("M" if self.chance(0.52) else "F")
        nat = nationality or self.nationality(saudi_share)
        first, father, _, fam = self._names(gender, nat, family)
        ar = " ".join(x for x in (first[0], father[0], fam[0]) if x)
        en = " ".join(x for x in (first[1], father[1], fam[1]) if x)
        return Contact(gender, nat, first[0], first[1], ar, en, self.mobile())

    def child_of(self, parent: Person, *, max_age: int = 17, min_age: int = 0) -> Person:
        """A minor sharing the parent's family name, nationality and city."""
        c = self.person(
            nationality=parent.nationality,
            min_age=min_age,
            max_age=max_age,
            city=parent.address.city,
            family=(parent.family_ar, parent.family_en),
        )
        if parent.gender == "M":
            c.father_ar, c.father_en = parent.first_ar, parent.first_en
            c.grandfather_ar, c.grandfather_en = parent.father_ar, parent.father_en
        age = self.rng.randint(min_age, max_age)
        c.dob = AS_OF - timedelta(days=age * 365 + self.rng.randrange(365))
        c.address = parent.address
        c.marital = "single"
        return c


# Hour-of-day weights (Asia/Riyadh): quiet at dawn, peaks after Isha.
HOUR_W = (3, 2, 1, 1, 1, 1, 1, 2, 4, 5, 6, 6, 6, 5, 5, 6, 7, 8, 8, 9, 10, 11, 9, 6)


MOBILE_VARIANTS = (
    lambda m: "+966" + m[1:],
    lambda m: "966" + m[1:],
    lambda m: f"00966 {m[1:3]} {m[3:6]} {m[6:]}",
    lambda m: m[1:],
    lambda m: f"{m[:3]}-{m[3:6]}-{m[6:]}",
    lambda m: f"{m[:3]} {m[3:6]} {m[6:]}",
)

AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
