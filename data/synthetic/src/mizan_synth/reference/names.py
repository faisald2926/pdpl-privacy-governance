"""Given names and family names (Arabic | English transliteration | relative weight).

Weights approximate a Zipf-like popularity curve (a few very common names,
long tail). They are illustrative, not census statistics.
"""

from __future__ import annotations

from . import parse_table

SAUDI_MALE = parse_table(
    """
محمد|Mohammed|100
عبدالله|Abdullah|70
عبدالرحمن|Abdulrahman|45
فهد|Fahad|40
خالد|Khalid|38
عبدالعزيز|Abdulaziz|35
أحمد|Ahmed|35
سعد|Saad|30
فيصل|Faisal|30
سلطان|Sultan|28
علي|Ali|25
ناصر|Nasser|24
تركي|Turki|22
عمر|Omar|22
سعود|Saud|20
يوسف|Yousef|20
بندر|Bandar|18
ماجد|Majed|18
نايف|Naif|18
إبراهيم|Ibrahim|18
صالح|Saleh|18
حمد|Hamad|16
بدر|Badr|14
سلمان|Salman|14
عبدالمجيد|Abdulmajeed|12
راشد|Rashed|12
مشعل|Meshal|12
وليد|Waleed|12
ياسر|Yasser|12
زياد|Ziyad|12
منصور|Mansour|12
حسن|Hassan|12
نواف|Nawaf|12
طلال|Talal|10
مازن|Mazen|10
حسين|Hussain|10
ريان|Rayan|9
عادل|Adel|9
هشام|Hisham|8
عبدالملك|Abdulmalik|8
ثامر|Thamer|8
عبدالإله|Abdulelah|8
مهند|Muhannad|8
عبدالكريم|Abdulkarim|8
أنس|Anas|7
حمزة|Hamza|7
مشاري|Mishari|7
متعب|Mutaib|6
مساعد|Musaed|6
عثمان|Othman|6
معاذ|Muath|6
سامي|Sami|6
مالك|Malek|6
إياد|Eyad|5
بسام|Bassam|5
جاسر|Jasser|5
وائل|Wael|5
هيثم|Haitham|5
غازي|Ghazi|4
عبدالرحيم|Abdulrahim|4
لؤي|Loay|4
تميم|Tamim|4
فارس|Fares|6
عبدالسلام|Abdulsalam|4
"""
)

SAUDI_FEMALE = parse_table(
    """
نورة|Noura|50
سارة|Sara|45
فاطمة|Fatimah|40
ريم|Reem|30
مها|Maha|25
نوف|Nouf|25
مريم|Maryam|25
عائشة|Aisha|22
هيا|Haya|20
شهد|Shahad|20
أمل|Amal|18
هند|Hind|18
رغد|Raghad|18
منيرة|Munira|15
عبير|Abeer|15
أسماء|Asma|15
لمى|Lama|16
دانة|Dana|14
لطيفة|Latifa|12
الجوهرة|Aljawhara|12
خلود|Kholoud|12
حصة|Hessa|12
العنود|Alanoud|12
ندى|Nada|12
رهف|Rahaf|12
جود|Joud|12
جواهر|Jawaher|10
غادة|Ghada|10
سلمى|Salma|10
وعد|Waad|10
لينا|Lina|10
لجين|Lujain|10
ليان|Layan|10
روان|Rawan|10
إيمان|Eman|10
بشاير|Bashayer|8
أريج|Areej|8
أفنان|Afnan|8
ديما|Dima|8
موضي|Modhi|8
نجلاء|Najla|8
سمر|Samar|8
منال|Manal|8
أروى|Arwa|7
وجدان|Wejdan|6
هالة|Hala|6
بدور|Bodour|5
تهاني|Tahani|5
سميرة|Samira|5
"""
)

SAUDI_FAMILY = parse_table(
    """
العتيبي|Al-Otaibi|40
القحطاني|Al-Qahtani|40
الغامدي|Al-Ghamdi|35
الزهراني|Al-Zahrani|32
الحربي|Al-Harbi|32
الشهري|Al-Shehri|30
الدوسري|Al-Dosari|30
المطيري|Al-Mutairi|30
العنزي|Al-Anazi|28
الشمري|Al-Shammari|26
المالكي|Al-Malki|18
العمري|Al-Omari|18
السبيعي|Al-Subaie|15
الجهني|Al-Juhani|15
الرشيدي|Al-Rashidi|15
العسيري|Al-Asiri|14
الحارثي|Al-Harthi|14
السهلي|Al-Sahli|12
القرني|Al-Qarni|12
الشهراني|Al-Shahrani|12
البلوي|Al-Balawi|10
اليامي|Al-Yami|10
الخالدي|Al-Khaldi|10
السلمي|Al-Sulami|10
التميمي|Al-Tamimi|10
الأحمدي|Al-Ahmadi|10
الحازمي|Al-Hazmi|8
الهاجري|Al-Hajri|8
الثبيتي|Al-Thubaiti|8
الشريف|Al-Sharif|8
الراشد|Al-Rashed|8
الصالح|Al-Saleh|8
الحمدان|Al-Hamdan|7
العثمان|Al-Othman|7
السالم|Al-Salem|7
الرويلي|Al-Ruwaili|7
العجمي|Al-Ajmi|7
البقمي|Al-Buqami|6
الصاعدي|Al-Saedi|6
المحمدي|Al-Mohammadi|6
المنصور|Al-Mansour|6
الأسمري|Al-Asmari|6
الشراري|Al-Sharari|6
الظفيري|Al-Dhafiri|6
المري|Al-Marri|6
العمودي|Al-Amoudi|6
الفيفي|Al-Faifi|5
النعيمي|Al-Nuaimi|5
البيشي|Al-Bishi|5
المدخلي|Al-Madkhali|5
العوفي|Al-Awfi|5
هوساوي|Hawsawi|5
بخاري|Bukhari|4
فلاتة|Fallatah|4
تركستاني|Turkistani|4
المغربي|Al-Maghrabi|4
الخطيب|Al-Khatib|4
النجار|Al-Najjar|4
باعشن|Baeshen|3
باناجة|Banaja|3
"""
)

# Arab expatriates (Egypt, Jordan, Syria, Yemen, Sudan, Palestine).
ARAB_EXPAT_MALE_EXTRA = parse_table(
    """
محمود|Mahmoud|20
مصطفى|Mostafa|18
طارق|Tarek|12
كريم|Karim|10
عمرو|Amr|10
شريف|Sherif|8
أسامة|Osama|8
هاني|Hani|6
رامي|Rami|6
باسل|Basel|5
"""
)

ARAB_EXPAT_FAMILY = parse_table(
    """
السيد|El-Sayed|12
حسن|Hassan|10
محمود|Mahmoud|10
مصطفى|Mostafa|8
عبدالعزيز|Abdelaziz|6
فتحي|Fathy|6
شلبي|Shalaby|5
جمال|Gamal|5
الحداد|Haddad|6
عودة|Odeh|5
قاسم|Qasem|5
المصري|Al-Masri|6
الحلبي|Al-Halabi|5
درويش|Darwish|5
الحموي|Al-Hamwi|4
الحضرمي|Al-Hadrami|6
باوزير|Bawazir|5
المقطري|Al-Maqtari|4
عثمان|Osman|6
بابكر|Babiker|5
الأمين|Elamin|5
عبدالقادر|Abdelgadir|4
"""
)

# South/South-East Asian expatriates: (Arabic transliteration | English | weight).
# (Arabic transliteration | English | weight | nationalities that use the name)
ASIAN_MALE = parse_table(
    """
محمد|Mohammed|20|IN PK BD
عبدالرشيد|Abdul Rasheed|6|IN
شمير|Shameer|5|IN
راهول|Rahul|6|IN
أرون|Arun|6|IN
فيجاي|Vijay|5|IN
سوريش|Suresh|5|IN
أنيل|Anil|5|IN
راجيش|Rajesh|5|IN
عمران|Imran|8|PK BD
آصف|Asif|6|PK
بلال|Bilal|6|PK BD
كاشف|Kashif|5|PK
عثمان|Usman|5|PK
رحيم|Rahim|6|BD
كريم|Karim|5|BD
جوزيه|Jose|5|PH
مارك|Mark|5|PH
جون بول|John Paul|4|PH
""",
    4,
)

ASIAN_FEMALE = parse_table(
    """
ماريا|Maria|8|PH
جوسلين|Jocelyn|5|PH
روينا|Rowena|5|PH
بريا|Priya|6|IN
أنجلي|Anjali|5|IN
فاطمة|Fatima|6|IN PK BD
عائشة|Ayesha|6|PK BD
سانيا|Sania|4|PK
نسرين|Nasreen|4|BD PK
""",
    4,
)

ASIAN_FAMILY = {
    "IN": parse_table(
        """
كومار|Kumar|10
ناير|Nair|6
بيلاي|Pillai|5
خان|Khan|6
شيخ|Sheikh|5
توماس|Thomas|4
فارغيز|Varghese|4
أنصاري|Ansari|4
"""
    ),
    "PK": parse_table(
        """
خان|Khan|10
أحمد|Ahmed|8
حسين|Hussain|7
إقبال|Iqbal|5
بت|Butt|4
مالك|Malik|5
شودري|Chaudhry|5
"""
    ),
    "BD": parse_table(
        """
حسين|Hossain|8
الإسلام|Islam|7
الدين|Uddin|6
ميا|Miah|5
رحمن|Rahman|6
"""
    ),
    "PH": parse_table(
        """
سانتوس|Santos|8
رييس|Reyes|7
كروز|Cruz|6
باوتيستا|Bautista|5
غارسيا|Garcia|5
ميندوزا|Mendoza|5
ديلا كروز|Dela Cruz|4
"""
    ),
}

# Tribal affiliation values (used only where a system records "tribe": sensitive).
TRIBES = parse_table(
    """
عتيبة|Otaibah
قحطان|Qahtan
غامد|Ghamid
زهران|Zahran
حرب|Harb
شمر|Shammar
عنزة|Anazah
مطير|Mutair
الدواسر|Dawasir
سبيع|Subai
"""
)
