"""Train-only augmentation for the fine-tuning set: renaming styles, shuffles, sample counts.

Every function is deterministic given the `random.Random` it receives. Nothing here invents a
label: an augmented column keeps the ground truth of the column it was derived from, and only
its *presentation* changes (name, comment, order, how many sampled values the profile holds).
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, replace

from app.modules.discovery.classification import ColumnProfile

# ------------------------------------------------------------------ word tools
_SPLIT = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+|[؀-ۿ]+")

# Generic database abbreviations (English). Not derived from any held-out database.
ABBR: dict[str, tuple[str, ...]] = {
    "account": ("acct", "acc"),
    "address": ("addr", "adr"),
    "amount": ("amt",),
    "applicant": ("appl",),
    "application": ("app",),
    "balance": ("bal",),
    "birth": ("brth", "bth"),
    "category": ("cat", "ctg"),
    "certificate": ("cert",),
    "city": ("cty",),
    "code": ("cd",),
    "comment": ("cmt",),
    "comments": ("cmts",),
    "company": ("co", "cmp"),
    "count": ("cnt",),
    "created": ("crt", "cre"),
    "customer": ("cust", "cst"),
    "date": ("dt",),
    "department": ("dept", "dep"),
    "description": ("desc", "dscr"),
    "device": ("dev",),
    "diagnosis": ("diag",),
    "document": ("doc",),
    "driver": ("drv",),
    "email": ("eml", "mail"),
    "employee": ("emp",),
    "expiry": ("exp",),
    "family": ("fam",),
    "father": ("fthr",),
    "first": ("fst", "frst"),
    "gender": ("gndr", "sex"),
    "grade": ("grd",),
    "identifier": ("id",),
    "identity": ("idn",),
    "income": ("inc",),
    "information": ("info",),
    "invoice": ("inv",),
    "last": ("lst",),
    "latitude": ("lat",),
    "longitude": ("lng", "lon"),
    "manager": ("mgr",),
    "marital": ("mar",),
    "medical": ("med",),
    "member": ("mbr",),
    "message": ("msg",),
    "middle": ("mid",),
    "mobile": ("mob", "mbl"),
    "month": ("mon",),
    "name": ("nm",),
    "national": ("natl", "nat"),
    "nationality": ("natlty", "nat"),
    "number": ("no", "num", "nbr"),
    "order": ("ord",),
    "organisation": ("org",),
    "organization": ("org",),
    "password": ("pwd", "pass"),
    "payment": ("pmt", "pay"),
    "percent": ("pct",),
    "phone": ("ph", "tel"),
    "postal": ("pst",),
    "price": ("prc",),
    "product": ("prod", "prd"),
    "quantity": ("qty",),
    "reference": ("ref",),
    "registration": ("reg",),
    "salary": ("sal",),
    "score": ("scr",),
    "status": ("sts", "stat"),
    "street": ("st", "str"),
    "student": ("stu", "std"),
    "subscriber": ("sub", "subs"),
    "supplier": ("supp", "sup"),
    "telephone": ("tel",),
    "timestamp": ("ts",),
    "total": ("tot",),
    "transaction": ("txn", "trx"),
    "type": ("typ", "tp"),
    "updated": ("upd",),
    "user": ("usr",),
    "value": ("val",),
    "vehicle": ("veh",),
}
_DOB = re.compile(r"\bdate[ _-]*of[ _-]*birth\b", re.IGNORECASE)
_STOP = {"of", "the", "a", "an", "and", "or", "in", "for", "to", "by", "on", "at", "with"}


def words(text: str) -> list[str]:
    return [w for w in _SPLIT.findall(text or "") if w]


def _abbr_word(word: str, rng: random.Random) -> str:
    low = word.lower()
    if low in ABBR and rng.random() < 0.85:
        return rng.choice(ABBR[low])
    if len(low) <= 4 or low.isdigit():
        return low
    if rng.random() < 0.5:
        return low[: rng.choice((3, 4))]
    consonants = low[0] + re.sub(r"[aeiou]", "", low[1:])
    return consonants[: rng.choice((3, 4, 5))]


def abbreviate(source: str, rng: random.Random) -> str:
    text = _DOB.sub("dob", source)
    parts = [w for w in words(text) if w.lower() not in _STOP]
    if not parts:
        return source
    out = [w.lower() if w.lower() == "dob" else _abbr_word(w, rng) for w in parts[:4]]
    return "_".join(out)


# Common words in column meanings, with a vowelled transliteration (fallback: a letter map).
TRANSLIT_WORDS: dict[str, str] = {
    "رقم": "raqam",
    "اسم": "ism",
    "الاسم": "alism",
    "هوية": "hawiya",
    "الهوية": "alhawiya",
    "الوطنية": "alwataniya",
    "تاريخ": "tarikh",
    "الميلاد": "almilad",
    "جوال": "jawal",
    "الجوال": "aljawal",
    "هاتف": "hatif",
    "الهاتف": "alhatif",
    "البريد": "albarid",
    "الإلكتروني": "alelektroni",
    "عنوان": "unwan",
    "العنوان": "alunwan",
    "المدينة": "almadina",
    "مدينة": "madina",
    "الحي": "alhay",
    "الرمز": "alramz",
    "رمز": "ramz",
    "البريدي": "albaridi",
    "الجنس": "aljins",
    "الجنسية": "aljinsiya",
    "الحالة": "alhala",
    "حالة": "halat",
    "الاجتماعية": "alijtimaiya",
    "الراتب": "alratib",
    "راتب": "ratib",
    "الدخل": "aldakhl",
    "الإقامة": "aliqama",
    "إقامة": "iqama",
    "الجواز": "aljawaz",
    "جواز": "jawaz",
    "السفر": "alsafar",
    "العميل": "alamil",
    "عميل": "amil",
    "الموظف": "almuwazzaf",
    "موظف": "muwazzaf",
    "الطالب": "altalib",
    "طالب": "talib",
    "المشترك": "almushtarik",
    "مشترك": "mushtarik",
    "ولي": "wali",
    "الأمر": "alamr",
    "الأب": "alab",
    "الأم": "alum",
    "الأسرة": "alusra",
    "العائلة": "alaila",
    "القبيلة": "alqabila",
    "الديانة": "aldiyana",
    "فصيلة": "fasilat",
    "الدم": "aldam",
    "التشخيص": "altashkhis",
    "الدواء": "aldawa",
    "إجازة": "ijaza",
    "الإجازة": "alijaza",
    "المرضية": "almaradiya",
    "مرضية": "maradiya",
    "سبب": "sabab",
    "ملاحظات": "mulahazat",
    "ملاحظة": "mulahaza",
    "المبلغ": "almablagh",
    "مبلغ": "mablagh",
    "الطلب": "altalab",
    "طلب": "talab",
    "المنتج": "almuntaj",
    "منتج": "muntaj",
    "السعر": "alsir",
    "سعر": "sir",
    "الكمية": "alkamiya",
    "الوصف": "alwasf",
    "وصف": "wasf",
    "الإنشاء": "alinsha",
    "التحديث": "altahdith",
    "الإدارة": "alidara",
    "إدارة": "idara",
    "القسم": "alqism",
    "المسمى": "almusamma",
    "الوظيفي": "alwazifi",
    "الوظيفة": "alwazifa",
    "الآيبان": "alayban",
    "آيبان": "ayban",
    "الحساب": "alhisab",
    "حساب": "hisab",
    "البنكي": "albanki",
    "البطاقة": "albitaqa",
    "بطاقة": "bitaqa",
    "النقاط": "alnuqat",
    "نقاط": "nuqat",
    "الولاء": "alwala",
    "الموقع": "almawqi",
    "موقع": "mawqi",
    "خط": "khat",
    "العرض": "alard",
    "الطول": "altul",
    "الجهاز": "aljihaz",
    "جهاز": "jihaz",
    "معرف": "muarrif",
    "معرّف": "muarrif",
    "كلمة": "kalimat",
    "المرور": "almurur",
    "الشركة": "alsharika",
    "شركة": "sharika",
    "المورد": "almawrid",
    "مورد": "mawrid",
    "السجل": "alsijil",
    "سجل": "sijil",
    "التجاري": "altijari",
    "الضريبي": "aldaribi",
    "الكامل": "alkamil",
    "الأول": "alawwal",
    "الأخير": "alakhir",
    "نوع": "naw",
    "النوع": "alnaw",
    "الفاتورة": "alfatura",
    "فاتورة": "fatura",
    "الشحنة": "alshahna",
    "شحنة": "shahna",
    "السائق": "alsaiq",
    "سائق": "saiq",
    "المدرسة": "almadrasa",
    "الصف": "alsaff",
    "الدرجة": "aldaraja",
    "درجة": "daraja",
    "الغياب": "alghiyab",
    "الحضور": "alhudur",
    "العمر": "alumr",
    "عمر": "umr",
    "التقييم": "altaqyim",
    "الأداء": "aladaa",
    "الدفع": "aldaf",
    "طريقة": "tariqat",
    "المستخدم": "almustakhdim",
    "مستخدم": "mustakhdim",
    "الحالي": "alhali",
    "الشهري": "alshahri",
    "عدد": "adad",
    "قيمة": "qimat",
    "القيمة": "alqima",
    "مجموع": "majmu",
    "الإجمالي": "alijmali",
    "تفاصيل": "tafasil",
    "بيانات": "bayanat",
    "معلومات": "malumat",
    "نص": "nass",
    "الرسالة": "alrisala",
    "رسالة": "risala",
    "المنطقة": "almintaqa",
    "الشارع": "alshari",
    "المبنى": "almabna",
    "الوحدة": "alwahda",
}
_LETTERS = {
    "ا": "a", "أ": "a", "إ": "i", "آ": "a", "ب": "b", "ت": "t", "ث": "th", "ج": "j", "ح": "h",
    "خ": "kh", "د": "d", "ذ": "dh", "ر": "r", "ز": "z", "س": "s", "ش": "sh", "ص": "s", "ض": "d",
    "ط": "t", "ظ": "z", "ع": "a", "غ": "gh", "ف": "f", "ق": "q", "ك": "k", "ل": "l", "م": "m",
    "ن": "n", "ه": "h", "و": "w", "ي": "y", "ى": "a", "ة": "a", "ء": "", "ؤ": "u", "ئ": "i",
}  # fmt: skip
_ARABIC_WORD = re.compile(r"[؀-ۿ]+")


def transliterate(arabic: str) -> str:
    out = []
    for raw in _ARABIC_WORD.findall(arabic or ""):
        word = raw.replace("ّ", "").replace("ـ", "")
        if word in TRANSLIT_WORDS:
            out.append(TRANSLIT_WORDS[word])
        elif word.startswith("ال") and word[2:] in TRANSLIT_WORDS:
            out.append("al" + TRANSLIT_WORDS[word[2:]])
        else:
            out.append("".join(_LETTERS.get(ch, "") for ch in word))
    return "_".join(w for w in out[:4] if w)


def arabic_name(arabic: str) -> str:
    parts = _ARABIC_WORD.findall(arabic or "")
    return "_".join(parts[:4])


def recase(name: str, case: str) -> str:
    parts = [w.lower() for w in words(name)]
    if not parts:
        return name
    if case == "camel":
        return parts[0] + "".join(p.capitalize() for p in parts[1:])
    if case == "pascal":
        return "".join(p.capitalize() for p in parts)
    if case == "upper":
        return "_".join(p.upper() for p in parts)
    if case == "spaced":
        return " ".join(p.capitalize() for p in parts)
    return "_".join(parts)


# Generic names that say nothing (or the wrong thing) about the content.
MISLEADING = (
    "notes", "ref_code", "memo", "misc", "extra_info", "remarks", "attr1", "data_field",
    "info", "legacy_ref", "tmp_col", "value_txt", "code2", "field_x", "old_ref", "desc2",
    "license_no", "contact_ref", "ملاحظات", "مرجع", "بيانات_اضافية",
)  # fmt: skip


def cryptic(index: int, rng: random.Random) -> str:
    pattern = rng.choice(("col_{:02d}", "f{:02d}", "fld_{}", "c{}", "attr{}", "x{:02d}", "COL{}"))
    if pattern == "fld_{}":
        return f"fld_{rng.choice('abcdefgh')}{index}"
    return pattern.format(index)


# Types whose sampled values reveal them without a helpful name (shape, checksum, format).
VALUE_REVEALING = frozenset(
    {
        "national_id", "iqama_number", "passport_number", "phone", "email", "iban",
        "card_number", "geolocation", "ip_address", "date_of_birth", "full_name",
        "free_text_personal", "postal_code", "national_address", "device_id",
        "card_token_or_last4", "credential_secret", "blood_type", "gender",
    }
)  # fmt: skip


# ------------------------------------------------------------------ table views
@dataclass(frozen=True)
class Meaning:
    en: str
    ar: str


@dataclass
class TableView:
    """One table as the prompt sees it: every column (neighbours) and the labelled ones."""

    dataset: str
    table_key: str
    columns: list[ColumnProfile]
    labelled: dict[str, str]  # column key -> original label key (ground truth lookup)
    meanings: dict[str, Meaning]  # original label key -> meaning
    gold_types: dict[str, str]  # original label key -> taxonomy type
    styles: dict[str, str]  # column key -> naming style used
    table_comment: str | None = None
    table_comment_ar: str | None = None
    source_name: str = ""
    kind: str = "synthetic"


def _rekey(profile: ColumnProfile, name: str, table: str) -> ColumnProfile:
    key = f"{profile.schema}.{table}.{name}" if profile.schema else f"{table}.{name}"
    return replace(profile, column=name, table=table, key=key)


def _subsample(profile: ColumnProfile, rng: random.Random) -> ColumnProfile:
    if not profile.values:
        return profile
    k = rng.choice((3, 5, 12, 40, 120, 0, 0))  # 0 = keep all sampled values
    if k == 0 or k >= len(profile.values):
        return profile
    start = rng.randrange(0, max(1, len(profile.values) - k))
    return replace(profile, values=profile.values[start : start + k])


def augment(  # noqa: PLR0912, PLR0915 - one branch per naming style
    view: TableView, rng: random.Random
) -> tuple[TableView, str]:
    """A renamed, reordered, resampled copy of a table. Returns the view and the style used."""
    synthetic = view.kind == "synthetic"
    styles = ["case", "abbreviated", "cryptic_comment", "drop_comment"]
    weights = [2, 3, 2, 1]
    if synthetic:
        styles += ["transliterated", "arabic", "misleading", "cryptic_values"]
        weights += [3, 2, 3, 1]
    style = rng.choices(styles, weights)[0]
    case = rng.choice(("snake", "camel", "upper", "pascal", "snake"))
    used: set[str] = set()
    out: list[ColumnProfile] = []
    labelled: dict[str, str] = {}
    col_styles: dict[str, str] = {}
    misleading_budget = rng.choice((1, 1, 2))
    table = view.columns[0].table
    if rng.random() < 0.25:
        table = recase(abbreviate(table, rng), "snake") or table
    order = list(view.columns)
    if rng.random() < 0.6:
        rng.shuffle(order)
    for index, profile in enumerate(order, start=1):
        label_key = view.labelled.get(profile.key)
        meaning = view.meanings.get(label_key) if label_key else None
        name, comment = profile.column, profile.comment
        applied = view.styles.get(profile.key, "clear")
        if style == "case":
            name = recase(name, case)
            applied = "case"
        elif style == "abbreviated":
            base = meaning.en if (meaning and synthetic and rng.random() < 0.6) else name
            name = recase(abbreviate(base, rng), case if case != "spaced" else "snake")
            applied = "abbreviated"
        elif style == "transliterated" and meaning and meaning.ar:
            name = transliterate(meaning.ar) or name
            applied = "transliterated"
        elif style == "arabic" and meaning and meaning.ar:
            name = arabic_name(meaning.ar) or name
            applied = "arabic"
        elif style in ("cryptic_comment", "cryptic_values"):
            hint = comment or (meaning.en if meaning else " ".join(words(name)))
            if synthetic and meaning and rng.random() < 0.4:
                hint = meaning.ar
            if not synthetic and comment and comment.strip().lower() != name.strip().lower():
                hint = f"{name}: {comment}" if rng.random() < 0.5 else comment
            elif not synthetic:
                hint = " ".join(words(name)) or name
            keep_comment = style == "cryptic_comment" or not profile.values
            name = cryptic(index, rng)
            comment = hint if keep_comment else None
            applied = "cryptic+comment" if keep_comment else "cryptic"
        elif style == "drop_comment":
            comment = None
            applied = view.styles.get(profile.key, "clear")
        elif (
            style == "misleading"
            and label_key
            and misleading_budget > 0
            and view.gold_types.get(label_key) in VALUE_REVEALING
            and profile.values
        ):
            name = rng.choice(MISLEADING)
            misleading_budget -= 1
            applied = "misleading"
        if style not in ("cryptic_comment",) and comment and rng.random() < 0.25:
            comment = None
        name = name.strip() or f"col_{index}"
        while name in used:  # names stay unique within a table
            name = f"{name}_{index}"
        used.add(name)
        new = _subsample(_rekey(replace(profile, comment=comment), name, table), rng)
        out.append(new)
        if label_key:
            labelled[new.key] = label_key
        col_styles[new.key] = applied
    return (
        TableView(
            dataset=view.dataset,
            table_key=view.table_key,
            columns=out,
            labelled=labelled,
            meanings=view.meanings,
            gold_types=view.gold_types,
            styles=col_styles,
            table_comment=view.table_comment,
            table_comment_ar=view.table_comment_ar,
            source_name=view.source_name,
            kind=view.kind,
        ),
        style,
    )
