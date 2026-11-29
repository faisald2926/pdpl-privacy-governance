"""Saudi regions, cities, districts and streets (public geography).

Coordinates are approximate city centres. Postal-code ranges and the first
letter of the short address are illustrative approximations, good enough for
realistic-looking synthetic data; they are not an authoritative gazetteer.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import parse_table

REGIONS = parse_table(
    """
RYD|منطقة الرياض|Riyadh Region
MKH|منطقة مكة المكرمة|Makkah Region
EST|المنطقة الشرقية|Eastern Province
MDN|منطقة المدينة المنورة|Madinah Region
QSM|منطقة القصيم|Qassim Region
ASR|منطقة عسير|Asir Region
TBK|منطقة تبوك|Tabuk Region
HAL|منطقة حائل|Hail Region
JZN|منطقة جازان|Jazan Region
NJR|منطقة نجران|Najran Region
JOF|منطقة الجوف|Al Jouf Region
NBR|منطقة الحدود الشمالية|Northern Borders Region
BAH|منطقة الباحة|Al Bahah Region
""",
    3,
)
REGION_BY_CODE = {code: (ar, en) for code, ar, en in REGIONS}


@dataclass(frozen=True)
class City:
    code: str
    ar: str
    en: str
    region: str
    lat: float
    lng: float
    weight: float
    postal_lo: int
    postal_hi: int
    sa_letter: str
    districts: tuple[tuple[str, str], ...]


def _d(block: str) -> tuple[tuple[str, str], ...]:
    return tuple((ar, en) for ar, en in parse_table(block, 2))


CITIES: tuple[City, ...] = (
    City("RUH", "الرياض", "Riyadh", "RYD", 24.7136, 46.6753, 35, 11000, 14999, "R", _d("""
العليا|Al Olaya
الملز|Al Malaz
النخيل|Al Nakheel
الياسمين|Al Yasmin
النرجس|Al Narjis
السليمانية|Al Sulimaniyah
الروضة|Al Rawdah
النسيم|Al Naseem
الشفا|Al Shifa
العقيق|Al Aqiq
حطين|Hittin
الملقا|Al Malqa
قرطبة|Qurtubah
المروج|Al Muruj
الورود|Al Wurud
السويدي|Al Suwaidi
ظهرة لبن|Dhahrat Laban
الربوة|Al Rabwah
العريجاء|Al Uraija
الحمراء|Al Hamra
""")),
    City("KHJ", "الخرج", "Al Kharj", "RYD", 24.1556, 47.3120, 2, 16200, 16999, "R", _d("""
الخالدية|Al Khalidiyah
السلام|Al Salam
الأندلس|Al Andalus
النهضة|Al Nahdah
""")),
    City("JED", "جدة", "Jeddah", "MKH", 21.4858, 39.1925, 20, 21000, 23999, "J", _d("""
الروضة|Al Rawdah
الزهراء|Al Zahra
الصفا|Al Safa
الحمراء|Al Hamra
الشاطئ|Al Shati
السلامة|Al Salamah
النعيم|Al Naeem
الفيصلية|Al Faisaliyah
المروة|Al Marwah
أبحر الشمالية|Obhur Al Shamaliyah
الرحاب|Al Rehab
البغدادية|Al Baghdadiyah
النزهة|Al Nuzhah
""")),
    City("MAK", "مكة المكرمة", "Makkah", "MKH", 21.3891, 39.8579, 8, 24200, 24999, "M", _d("""
العزيزية|Al Aziziyah
العوالي|Al Awali
الشوقية|Al Shawqiyah
الزاهر|Al Zahir
النسيم|Al Naseem
""")),
    City("TIF", "الطائف", "Taif", "MKH", 21.2703, 40.4158, 3, 26500, 26999, "T", _d("""
الشهداء|Al Shuhada
الحوية|Al Hawiyah
القمرية|Al Qamariyah
نخب|Nakhb
""")),
    City("DMM", "الدمام", "Dammam", "EST", 26.4207, 50.0888, 7, 31400, 32999, "D", _d("""
الفيصلية|Al Faisaliyah
الشاطئ|Al Shati
المزروعية|Al Mazruiyah
النور|Al Noor
الجلوية|Al Jalawiyah
العدامة|Al Adamah
الفيحاء|Al Fayha
""")),
    City("KHB", "الخبر", "Al Khobar", "EST", 26.2172, 50.1971, 4, 34400, 34999, "K", _d("""
العقربية|Al Aqrabiyah
الثقبة|Al Thuqbah
الراكة|Al Rakah
العليا|Al Olaya
""")),
    City("HOF", "الأحساء", "Al Ahsa", "EST", 25.3833, 49.5864, 3, 36300, 36999, "H", _d("""
المبرز|Al Mubarraz
الهفوف|Al Hofuf
المحمدية|Al Mohammadiyah
""")),
    City("JUB", "الجبيل", "Jubail", "EST", 27.0046, 49.6460, 1.5, 35500, 35999, "J", _d("""
الفناتير|Al Fanateer
الدفي|Al Deffi
الحويلات|Al Huwaylat
""")),
    City("MED", "المدينة المنورة", "Madinah", "MDN", 24.5247, 39.5692, 5, 42300, 42999, "N", _d("""
قباء|Quba
العزيزية|Al Aziziyah
الإسكان|Al Iskan
العوالي|Al Awali
""")),
    City("YNB", "ينبع", "Yanbu", "MDN", 24.0889, 38.0618, 1, 46400, 46999, "Y", _d("""
الصناعية|Al Sinaiyah
البحر|Al Bahr
""")),
    City("BUR", "بريدة", "Buraidah", "QSM", 26.3592, 43.9818, 3, 51400, 52999, "Q", _d("""
الصفراء|Al Safra
الريان|Al Rayyan
الفايزية|Al Fayziyah
""")),
    City("UNZ", "عنيزة", "Unaizah", "QSM", 26.0840, 43.9940, 1, 56400, 56999, "Q", _d("""
الريان|Al Rayyan
الملك عبدالعزيز|King Abdulaziz
""")),
    City("AHB", "أبها", "Abha", "ASR", 18.2164, 42.5053, 2, 62500, 62999, "A", _d("""
المنسك|Al Mansak
الخالدية|Al Khalidiyah
المحالة|Al Mahalah
""")),
    City("KMX", "خميس مشيط", "Khamis Mushait", "ASR", 18.3000, 42.7333, 2, 61900, 62499, "A", _d("""
الضيافة|Al Diyafah
الموسى|Al Musa
""")),
    City("TUU", "تبوك", "Tabuk", "TBK", 28.3835, 36.5662, 2, 47900, 47999, "B", _d("""
المروج|Al Muruj
السليمانية|Al Sulimaniyah
""")),
    City("HAS", "حائل", "Hail", "HAL", 27.5114, 41.7208, 1.5, 55400, 55499, "L", _d("""
المنتزه|Al Muntazah
النقرة|Al Nuqrah
""")),
    City("GIZ", "جازان", "Jazan", "JZN", 16.8892, 42.5511, 1.5, 45100, 45199, "Z", _d("""
الروضة|Al Rawdah
الشاطئ|Al Shati
""")),
    City("EAM", "نجران", "Najran", "NJR", 17.5656, 44.2289, 1, 66200, 66299, "E", _d("""
الفيصلية|Al Faisaliyah
الأمير مشعل|Prince Meshal
""")),
    City("SKK", "سكاكا", "Sakaka", "JOF", 29.9697, 40.2064, 0.8, 72300, 72399, "S", _d("""
الشلهوب|Al Shalhoub
""")),
    City("RAE", "عرعر", "Arar", "NBR", 30.9753, 41.0381, 0.6, 73200, 73299, "W", _d("""
المساعدية|Al Musaidiyah
""")),
    City("ABT", "الباحة", "Al Bahah", "BAH", 20.0129, 41.4677, 0.6, 65500, 65599, "G", _d("""
الحمراء|Al Hamra
""")),
)

CITY_BY_CODE = {c.code: c for c in CITIES}

STREETS = parse_table(
    """
طريق الملك فهد|King Fahd Rd
طريق الملك عبدالعزيز|King Abdulaziz Rd
طريق الملك عبدالله|King Abdullah Rd
شارع الأمير سلطان|Prince Sultan St
شارع العليا|Olaya St
شارع التخصصي|Takhassusi St
طريق الإمام سعود|Imam Saud Rd
شارع ابن خلدون|Ibn Khaldun St
شارع الأمير محمد بن عبدالعزيز|Prince Mohammed bin Abdulaziz St
شارع الستين|Al Sitteen St
شارع فلسطين|Palestine St
شارع التحلية|Tahlia St
شارع الأمير ماجد|Prince Majid St
طريق المدينة|Madinah Rd
شارع الخليج|Al Khaleej St
شارع الظهران|Dhahran St
شارع عثمان بن عفان|Othman bin Affan St
شارع أبو بكر الصديق|Abu Bakr Al Siddiq St
شارع عمر بن الخطاب|Omar bin Al Khattab St
شارع علي بن أبي طالب|Ali bin Abi Talib St
شارع الإمام الشافعي|Imam Al Shafii St
شارع الخزامى|Al Khuzama St
شارع الياسمين|Al Yasmin St
شارع النخيل|Al Nakheel St
شارع الورد|Al Ward St
شارع الأندلس|Al Andalus St
شارع قرطبة|Qurtubah St
شارع المعذر|Al Mathar St
شارع الجامعة|University St
شارع السلام|Al Salam St
""",
    2,
)
