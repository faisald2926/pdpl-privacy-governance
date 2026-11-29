"""Business vocabulary: product catalogue, departments, job titles, insurers, merchants.

Brand, insurer and merchant names are invented for the synthetic companies.
"""

from __future__ import annotations

from . import parse_table

BRANDS = parse_table(
    """
راقي|Raqi
نجد هوم|Najd Home
سديم|Sadeem
بيان|Bayan
واحات|Wahat
ثريا تك|Thuraya Tech
فنار|Fanar
غيث|Ghaith
نسمة|Nasma
دار العود|Dar Al Oud
لؤلؤة الصحراء|Desert Pearl
مدار|Madar
""",
    2,
)

# category code | ar | en | items as "ar~en~min~max" separated by ;
CATEGORIES = [
    ("ELEC", "إلكترونيات", "Electronics", [
        ("هاتف ذكي", "Smartphone", 699, 4999),
        ("سماعات لاسلكية", "Wireless earbuds", 99, 899),
        ("شاحن سريع", "Fast charger", 39, 149),
        ("ساعة ذكية", "Smartwatch", 299, 1999),
        ("جهاز لوحي", "Tablet", 799, 3999),
        ("حاسب محمول", "Laptop", 1999, 7999),
    ]),
    ("HOME", "أجهزة منزلية", "Home appliances", [
        ("قلاية هوائية", "Air fryer", 199, 699),
        ("مكنسة كهربائية", "Vacuum cleaner", 299, 1999),
        ("غسالة ملابس", "Washing machine", 1299, 3999),
        ("ثلاجة", "Refrigerator", 1999, 6999),
        ("مكيف سبليت", "Split air conditioner", 1599, 4499),
        ("محضرة قهوة", "Coffee maker", 149, 1499),
        ("ترمس قهوة عربية", "Arabic coffee flask", 49, 199),
    ]),
    ("FASH", "أزياء", "Fashion", [
        ("ثوب رجالي", "Men's thobe", 89, 399),
        ("شماغ", "Shemagh", 59, 299),
        ("عباية", "Abaya", 149, 899),
        ("حذاء رياضي", "Sneakers", 149, 699),
        ("حقيبة يد", "Handbag", 199, 1499),
    ]),
    ("BEAU", "عطور وتجميل", "Perfume & beauty", [
        ("دهن عود", "Oud oil", 199, 1999),
        ("عطر", "Eau de parfum", 149, 899),
        ("بخور", "Bakhoor", 49, 399),
        ("كريم مرطب", "Moisturizer", 29, 199),
    ]),
    ("KIDS", "أطفال", "Kids", [
        ("لعبة تعليمية", "Educational toy", 49, 299),
        ("عربة أطفال", "Baby stroller", 399, 1999),
        ("حفاضات", "Diapers", 49, 129),
        ("كرسي سيارة للأطفال", "Child car seat", 299, 1299),
    ]),
    ("HLTH", "صحة وعناية", "Health & care", [
        ("جهاز قياس السكر", "Blood glucose meter", 89, 349),
        ("جهاز قياس الضغط", "Blood pressure monitor", 129, 449),
        ("فيتامين د", "Vitamin D supplement", 29, 99),
        ("حليب أطفال", "Infant formula", 59, 149),
    ]),
    ("GROC", "مواد غذائية", "Grocery", [
        ("تمر سكري", "Sukkari dates", 29, 79),
        ("قهوة عربية", "Arabic coffee", 25, 69),
        ("زيت زيتون", "Olive oil", 25, 69),
        ("أرز بسمتي", "Basmati rice", 39, 89),
    ]),
]

VARIANTS = ("", " Pro", " Plus", " Lite", " Max", " 2", " X", " Mini", " Classic", " Gold")
COLORS = parse_table(
    """
أسود|Black
أبيض|White
فضي|Silver
ذهبي|Gold
أزرق|Blue
بيج|Beige
""",
    2,
)

DEPARTMENTS = parse_table(
    """
SAL|المبيعات|Sales
CSV|خدمة العملاء|Customer Service
HRM|الموارد البشرية|Human Resources
FIN|المالية|Finance
ITD|تقنية المعلومات|Information Technology
MKT|التسويق|Marketing
SCM|سلاسل الإمداد|Supply Chain
DLV|عمليات التوصيل|Delivery Operations
STR|عمليات المتاجر|Store Operations
LEG|الشؤون القانونية|Legal Affairs
RSK|المخاطر والالتزام|Risk & Compliance
SEC|الأمن السيبراني|Cybersecurity
""",
    3,
)

# dept code | ar | en | grade lo | grade hi | salary lo | salary hi | weight
JOB_TITLES = parse_table(
    """
STR|مدير متجر|Store Manager|8|10|14000|22000|4
STR|مساعد مبيعات|Sales Associate|3|5|4500|7500|30
STR|كاشير|Cashier|2|4|4000|6000|20
SCM|أمين مستودع|Storekeeper|3|5|4500|7000|8
DLV|مشرف توصيل|Delivery Supervisor|5|7|7000|11000|3
FIN|محاسب|Accountant|5|8|8000|15000|5
ITD|مهندس برمجيات|Software Engineer|7|10|14000|28000|5
ITD|محلل بيانات|Data Analyst|6|9|11000|20000|3
HRM|أخصائي موارد بشرية|HR Specialist|5|8|8000|15000|3
MKT|مسوق رقمي|Digital Marketer|5|8|9000|16000|3
CSV|ممثل خدمة عملاء|Customer Service Agent|3|5|5000|8000|12
SAL|مدير مبيعات إقليمي|Regional Sales Manager|10|12|25000|38000|1
LEG|مستشار قانوني|Legal Counsel|9|11|20000|32000|1
RSK|مسؤول حماية البيانات|Data Protection Officer|9|11|20000|30000|1
SEC|محلل أمن سيبراني|Cybersecurity Analyst|7|9|14000|24000|1
""",
    8,
)

INSURERS = parse_table(
    """
سند للتكافل الصحي|Sanad Health Takaful
رفاه للتأمين التعاوني|Rafah Cooperative Insurance
وقاية الطبية|Wiqaya Medical
حياة للتكافل|Hayat Takaful
أمانة الصحية|Amana Health
""",
    2,
)

MERCHANTS = parse_table(
    """
5411|سوبرماركت الديرة|Al Deera Supermarket
5812|مطعم شواء نجد|Najd Grill Restaurant
5814|كافيه الهيل|Al Hail Cafe
5541|محطة وقود الطريق|Al Tareeq Fuel
5912|صيدلية الشفاء الأولى|First Care Pharmacy
5311|متجر بيت التسوق|Shopping House Store
4121|توصيل مشاوير|Mishwar Rides
5732|متجر رقمي للإلكترونيات|Raqmi Electronics
5999|منصة سوق إلكتروني|Souq Online Marketplace
4900|فاتورة الكهرباء|Electricity bill
7011|فندق واحة المدينة|Madinah Oasis Hotel
8299|معهد مهارات للتدريب|Maharat Training Institute
""",
    3,
)
