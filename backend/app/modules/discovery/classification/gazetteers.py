"""Value vocabularies (bilingual) for categorical detection and the free-text content scan.

Written from general knowledge of Saudi data, not copied from any generator, so held-out
synthetic databases measure generalisation rather than vocabulary overlap.
"""

from __future__ import annotations

import re

from app.modules.discovery.classification.text import norm_ar


def _set(text: str) -> frozenset[str]:
    return frozenset(norm_ar(w) for w in text.split() if w)


FIRST_NAMES = _set(
    # Arabic script
    "محمد احمد عبدالله عبد الله عبدالرحمن عبدالعزيز خالد فهد سعد سعود سلطان فيصل عمر علي يوسف"
    " ابراهيم صالح ناصر تركي بندر ماجد نواف سلمان عبدالمجيد مشعل متعب راشد حمد حمود حسن حسين"
    " منصور مساعد طلال وليد ياسر زياد هشام عادل سامي طارق مازن أنس انس بدر ثامر جابر حامد"
    " زكريا سليمان عثمان مصطفى محمود مالك نايف هاني وائل يزيد ريان عبدالاله عبداللطيف"
    " سارة ساره نورة نوره فاطمة فاطمه مريم عائشة عايشه هند ريم لطيفة منيرة الجوهرة لمى دانة"
    " شهد جواهر امل هيا العنود رغد رهف غادة غاده اسماء أسماء خديجة زينب حصة حصه نوف لولوة"
    " مها منى هدى سلمى ليلى بشرى رنا روان عبير وفاء نجلاء ابتسام افنان شوق جود ديما"
    # Latin transliterations and common expatriate names
    " mohammed muhammad mohammad mohamed ahmed ahmad abdullah abdulrahman abdulaziz khalid"
    " khaled fahad fahd saad saud sultan faisal omar umar ali yousef yousif youssef ibrahim"
    " saleh nasser naser turki bandar majed majid nawaf salman mishal meshal rashid rashed"
    " hamad hassan hasan hussein husain mansour mansoor talal waleed walid yasser yasir ziyad"
    " ziad hisham adel sami tariq tarek mazen anas badr thamer jaber hamed sulaiman suleiman"
    " othman osman mustafa mahmoud malik nayef hani wael yazeed yazid rayan abdulelah"
    " sara sarah noura nora fatimah fatima maryam mariam aisha ayesha hind reem latifa munira"
    " lama dana shahad jawaher amal haya alanoud raghad rahaf ghada asma khadija zainab hessa"
    " nouf maha mona huda salma laila layla bushra rana rawan abeer wafa najla afnan"
    " john james michael david robert joseph thomas daniel mark paul peter george william"
    " mary maria anna elizabeth jennifer linda susan sarah emily jessica"
    " rajesh ramesh suresh mahesh ravi anil sunil vijay arjun rahul amit priya anjali deepak"
    " sanjay manoj imran asif tariq bilal usman irfan kamran naveem jose juan carlos luis"
    " maria rosa joel mark reynaldo romeo jun rodel ali hamza kareem karim samir nabil"
)
NAME_PARTICLES = _set("بن بنت ابو أبو ال آل bin bint abu al el ibn")

SAUDI_CITIES = _set(
    "الرياض جدة جده مكة مكه المكرمة المدينة المنورة الدمام الخبر الظهران الطائف تبوك بريدة"
    " بريده ابها أبها خميس مشيط حائل نجران جازان جيزان ينبع الاحساء الأحساء الهفوف القطيف"
    " الجبيل عرعر سكاكا الباحة الباحه عنيزة عنيزه الخرج حفر الباطن القريات الرس الدوادمي"
    " riyadh jeddah jiddah mecca makkah makka medina madinah dammam khobar alkhobar dhahran"
    " taif tabuk buraydah buraidah abha khamis mushait hail haeil najran jazan jizan yanbu"
    " hofuf ahsa alahsa qatif jubail arar sakaka baha unaizah unayzah kharj hafar batin qurayyat"
    " cairo dubai doha manama kuwait muscat amman beirut karachi lahore mumbai delhi dhaka"
    " manila london paris"
)
SAUDI_REGIONS = _set(
    "الرياض مكة المنطقة الشرقية الشرقية القصيم عسير تبوك حائل الحدود الشمالية جازان نجران"
    " الباحة الجوف المدينة riyadh makkah eastern qassim asir tabuk hail northern borders"
    " jazan najran baha jouf madinah"
)
NATIONALITY_WORDS = _set(
    "سعودي سعودية سعوديه مصري مصرية هندي هندية باكستاني فلبيني بنغلاديشي يمني سوري اردني"
    " سوداني لبناني فلسطيني اندونيسي نيبالي سريلانكي اماراتي كويتي بحريني عماني قطري"
    " saudi egyptian indian pakistani filipino filipina bangladeshi yemeni syrian jordanian"
    " sudanese lebanese palestinian indonesian nepali nepalese sri lankan emirati kuwaiti"
    " bahraini omani qatari american british french"
)
ISO_COUNTRIES = frozenset(
    [
        "SA",
        "EG",
        "IN",
        "PK",
        "PH",
        "BD",
        "YE",
        "SY",
        "JO",
        "SD",
        "LB",
        "PS",
        "ID",
        "NP",
        "LK",
        "AE",
        "KW",
        "BH",
        "OM",
        "QA",
        "US",
        "GB",
        "FR",
        "DE",
        "IT",
        "ES",
        "TR",
        "IR",
        "IQ",
        "MA",
        "DZ",
        "TN",
        "LY",
        "ET",
        "ER",
        "SO",
        "KE",
        "NG",
        "CN",
        "JP",
        "KR",
        "MY",
        "TH",
        "VN",
        "AF",
        "CA",
        "AU",
        "NZ",
        "BR",
        "MX",
        "RU",
        "UA",
    ]
)
LANGUAGE_CODES = frozenset(["ar", "en", "fr", "ur", "hi", "bn", "tl", "id", "es", "de"])
GENDER_VALUES = _set("m f male female ذكر انثى أنثى ذ ا man woman")
MARITAL_VALUES = _set(
    "single married divorced widowed widow separated أعزب اعزب متزوج متزوجة مطلق مطلقة ارمل"
    " أرمل ارملة أرملة عزباء"
)
BLOOD_VALUES = frozenset({"a+", "a-", "b+", "b-", "ab+", "ab-", "o+", "o-"})
RELIGION_VALUES = _set(
    "muslim christian hindu buddhist jewish sikh islam christianity hinduism buddhism"
    " مسلم مسلمة مسيحي مسيحية هندوسي بوذي يهودي"
)
RELATION_VALUES = _set(
    "father mother son daughter wife husband brother sister spouse child uncle aunt"
    " ابن ابنة بنت زوجة زوج اخ أخ اخت أخت اب أب ام أم والد والدة"
)
CARD_BRANDS = _set("visa mastercard mada amex americanexpress discover unionpay jcb")

# Health terms (EN/AR, "|"-separated phrases): any of them inside free text about a person
# makes it health data.
HEALTH_TERMS_EN = (
    "diabetes|diabetic|insulin|hypertension|blood pressure|asthma|allergy|allergic|allergies"
    "|pregnant|pregnancy|cancer|chemotherapy|tumor|tumour|surgery|hospitalized|hospitalised"
    "|wheelchair|disabled|disability|epilepsy|seizure|heart attack|cardiac|stroke|dialysis"
    "|kidney failure|hepatitis|hiv|depression|anxiety disorder|psychiatric|medication"
    "|prescription|antibiotic|antibiotics|fever|covid|infection|fracture|injury|injured"
    "|migraine|illness|diagnosed|diagnosis|physiotherapy|autism|adhd|celiac"
    "|lactose intolerant|lactose intolerance|gluten intolerance|cholesterol|thyroid|anemia"
    "|anaemia|sickle cell|thalassemia|sick leave|medical report|my doctor|the doctor"
)
HEALTH_TERMS_AR = (
    "سكري|السكر|ضغط الدم|الربو|ربو|حساسية|حامل|الحمل|سرطان|كيماوي|ورم|عملية جراحية|منوم"
    "|كرسي متحرك|اعاقة|إعاقة|صرع|نوبة قلبية|جلطة|غسيل كلى|فشل كلوي|التهاب الكبد|اكتئاب"
    "|نفسي|دواء|أدوية|ادوية|مضاد حيوي|حمى|كورونا|عدوى|كسر|إصابة|اصابة|صداع|مريض|مرض"
    "|تشخيص|علاج طبيعي|كفيف|أصم|توحد|فقر الدم|أنيميا|الغدة|تحاليل|إجازة مرضية|اجازة مرضية"
    "|تقرير طبي|المستشفى|مستشفى|الطبيب"
)
CRIMINAL_TERMS_EN = (
    "arrest|arrested|prison|jail|convicted|conviction|criminal record|police case|sentenced"
)
CRIMINAL_TERMS_AR = "سجن|سجين|موقوف|سوابق|قضية جنائية|محكوم"
DISABILITY_TERMS = (
    "wheelchair|disabled|disability|blind|deaf|special needs|كرسي متحرك|اعاقة|إعاقة|كفيف|أصم"
    "|ذوي الاحتياجات"
)
LAB_TESTS = _set("cbc hba1c lipid tsh fbs rbs lft rft cmp bmp esr crp urinalysis")


def _terms_regex(terms: str, *, word_bounded: bool) -> re.Pattern[str]:
    """Whole words only. Arabic terms also match with an attached article or conjunction
    (والسكري, بالربو), but never inside another word (معسكر does not contain كسر)."""
    parts = {norm_ar(t) for t in terms.split("|") if t.strip()}
    if word_bounded:
        body = "|".join(re.escape(p) for p in sorted(parts, key=len, reverse=True))
        return re.compile(rf"\b(?:{body})\b", re.IGNORECASE)
    stems = sorted(
        {p.removeprefix("ال") if len(p) > 4 else p for p in parts}, key=len, reverse=True
    )
    body = "|".join(re.escape(p) for p in stems)
    return re.compile(rf"(?<!\w)(?:[وبلفك])?(?:ال)?(?:{body})(?!\w)", re.IGNORECASE)


HEALTH_EN_RE = _terms_regex(HEALTH_TERMS_EN, word_bounded=True)
HEALTH_AR_RE = _terms_regex(HEALTH_TERMS_AR, word_bounded=False)
CRIMINAL_EN_RE = _terms_regex(CRIMINAL_TERMS_EN, word_bounded=True)
CRIMINAL_AR_RE = _terms_regex(CRIMINAL_TERMS_AR, word_bounded=False)
DISABILITY_RE = _terms_regex(DISABILITY_TERMS, word_bounded=False)
