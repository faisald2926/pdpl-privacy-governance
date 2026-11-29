"""Bilingual name lexicon: English, Arabic script, Arabic transliteration and abbreviations.

Phrases are written naturally and normalised with the same tokeniser as column names, so
`رقم الهوية`, `hawiyat`, `NATL_ID` and `nid` all reach `national_id`. Matching works on
token sequences (`date of birth` matches `PT_DATE_OF_BIRTH`) and on compact forms for
single-token names (`dateofbirth`, `EMAILADDRESS`).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from app.modules.discovery.classification.text import alternatives, name_tokens, tokens

# type key -> [(strength, "phrase | phrase | ...")]
_SPEC: dict[str, list[tuple[float, str]]] = {
    "national_id": [
        (
            0.92,
            "national id | nationalid | nid | natl id | nat id | national number | national no"
            " | civil id | civil registry | civil record | citizen id | identity number"
            " | identity no | ssn | social security | social security number | hawiya | hawiyah"
            " | hawiyat | huwiya | huwiyya | hawiyya | هوية | هوية وطنية | رقم الهوية"
            " | السجل المدني | رقم السجل المدني | سجل مدني | sijil madani | national id no",
        ),
        (0.72, "id no | id number | id num | identity | id card | gov id | government id | idno"),
    ],
    "iqama_number": [
        (
            0.92,
            "iqama | iqamah | iqm | eqama | iqamat | residence id | resident id | residency id"
            " | residence permit | residency number | iqama no | اقامة | رقم الاقامة | muqeem",
        ),
    ],
    "passport_number": [
        (0.9, "passport | passport no | passport number | jawaz | jawaz safar | جواز | رقم الجواز"),
        (0.7, "pp no | pp"),
    ],
    "border_number": [(0.88, "border no | border number | bdr | border | رقم الحدود | hudud")],
    "full_name": [
        (
            0.85,
            "full name | fullname | person name | contact name | contact person | cntct"
            " | recipient name | holder name | cardholder | card holder | beneficiary name"
            " | owner name | customer name | patient name | employee name | الاسم الكامل"
            " | الاسم الرباعي | اسم المريض | اسم العميل | اسم الموظف | author | artist",
        ),
    ],
    "name_part": [
        (
            0.86,
            "first name | firstname | fname | given name | forename | last name | lastname"
            " | lname | surname | family name | familyname | middle name | mname | father name"
            " | fathers name | grandfather name | maiden name | maiden | nickname"
            " | الاسم الاول | اسم الاب | اسم العائلة | اسم الجد | ism alab | ism alaila"
            " | ism aljad | laqab | اللقب",
        ),
    ],
    "date_of_birth": [
        (
            0.92,
            "dob | date of birth | birth date | birthdate | birth dt | birthday | bday | bdate"
            " | born | born on | birth date hijri | dob h | تاريخ الميلاد | تاريخ ميلاد | الميلاد"
            " | milad | meelad | tareekh milad | tarikh milad | tarikh almilad | birth year | yob",
        ),
    ],
    "age": [(0.82, "age | umr | العمر | عمر | age years | age group | pt age")],
    "gender": [(0.88, "gender | sex | jins | الجنس | جنس | gndr | gender cd")],
    "nationality": [
        (
            0.86,
            "nationality | citizenship | jinsiya | jinsiyya | الجنسية | nationality cd | natl",
        ),
        (0.6, "nat | country of citizenship"),
    ],
    "marital_status": [
        (
            0.88,
            "marital status | marital | mar sts | civil status | maritalstatus"
            " | الحالة الاجتماعية | halat ijtimaiya | married",
        ),
    ],
    "family_member": [
        (
            0.78,
            "dependant | dependent | spouse | wife | husband | child name | children names"
            " | next of kin | emergency contact | relative | relation | relationship | kinship"
            " | guardian name | guardian nm | father | mother | parent name | dep cnt"
            " | dependants count | family size | tabi | ism tabi | silat qaraba | qaraba"
            " | صلة القرابة | التابع | ولي الامر | family members | household",
        ),
    ],
    "parent_unknown_indicator": [
        (
            0.9,
            "parents unknown | unknown parents | majhool | majhul | wad usra | foundling"
            " | laqit | مجهول الابوين | مجهول النسب | وضع الاسرة",
        ),
    ],
    "tribe_or_ethnicity": [
        (0.9, "tribe | qabila | qabeela | القبيلة | قبيلة | ethnicity | ethnic | ethnic group"),
        (0.75, "race | nasab | النسب"),
    ],
    "religion_or_belief": [
        (
            0.9,
            "religion | faith | belief | sect | madhhab | diyana | الديانة | الدين | المذهب"
            " | religious",
        ),
    ],
    "political_opinion": [
        (0.85, "political | political party | party affiliation | political view | حزب"),
        (0.6, "vote | voting | ballot | president vote"),
    ],
    "criminal_record": [
        (
            0.9,
            "criminal | criminal record | conviction | convictions | offence | offense | arrest"
            " | police record | sabiqa | sawabiq | سوابق | سابقة | jail | prison | inmate | felony"
            " | security record",
        ),
    ],
    "biometric": [
        (
            0.92,
            "fingerprint | finger print | fp template | biometric | biometrics | bio tmpl"
            " | bio template | face template | face embedding | iris | retina | voiceprint"
            " | palm print | بصمة | basma | faceid | face id",
        ),
    ],
    "photo": [
        (0.82, "photo | picture | selfie | portrait | avatar | profile image | profile picture"),
        (0.7, "pic | sura | صورة | image url | photo url | img"),
    ],
    "genetic": [
        (
            0.9,
            "genetic | gene | genotype | dna | allele | hb electro | electrophoresis | sickle"
            " | sickle cell | thalassemia | thalassaemia | thal | carrier status | وراثي"
            " | chromosome | mutation",
        ),
    ],
    "health_condition": [
        (
            0.86,
            "diagnosis | dx | dx code | dx desc | icd | icd10 | medical condition | disease"
            " | illness | symptom | symptoms | chief complaint | allergy | allergies | allergen"
            " | vitals | vital signs | blood pressure | heart rate | pulse | bmi | lab result"
            " | test result | glucose | cholesterol | hba1c | pregnant | pregnancy"
            " | medical history | clinical | clinical notes | treatment | surgery | immunization"
            " | vaccine | vaccination | visit reason | encounter reason | tashkhis | التشخيص"
            " | تشخيص | المرض | مرض | حساسية | hassasiya | الحالة الصحية | health status"
            " | health | infection | inf panel | hiv | hepatitis | psychiatric | mental health"
            " | smoker | smoking status | medical",
        ),
        (
            0.6,
            "condition | conditions | procedure | procedures | test cd | lab test | observation"
            " | weight | height | body mass",
        ),
    ],
    "medical_record_number": [
        (
            0.88,
            "mrn | medical record | medical record number | mrn no | chart no | health id"
            " | patient no | patient number | رقم الملف الطبي | milaf tibbi",
        ),
        (0.62, "file no | milaf | raqam milaf"),
    ],
    "medication": [
        (
            0.86,
            "medication | medications | medicine | drug | drugs | rx | rx drug | prescription"
            " | dosage | dose | rx freq | rx days | dawa | الدواء | دواء | الوصفة | علاج",
        ),
    ],
    "blood_type": [
        (
            0.92,
            "blood type | blood group | blood grp | bloodtype | bloodgroup | abo | rh factor"
            " | فصيلة الدم | fasila | fasilat dam",
        ),
    ],
    "disability": [
        (
            0.9,
            "disability | disabled | handicap | special needs | ihtiyajat khassa | اعاقة"
            " | ذوي الاحتياجات | disab | wheelchair | impairment",
        ),
    ],
    "sick_leave": [
        (0.9, "sick leave | sick leaves | medical leave | medical report | sick note"),
        (0.9, "اجازة مرضية | تقرير طبي | medical report no"),
    ],
    "insurance_policy": [
        (
            0.8,
            "insurance | insurance no | insurance number | policy no | policy number"
            " | insurance class | ins class | tamin | fiat tamin | التامين | وثيقة التامين"
            " | insurance id",
        ),
    ],
    "email": [
        (
            0.92,
            "email | e mail | email address | emailaddress | eml | barid | البريد"
            " | البريد الالكتروني | بريد | ايميل | اميل",
        ),
        (0.65, "mail"),
    ],
    "phone": [
        (
            0.9,
            "phone | mobile | mob | tel | telephone | cellphone | msisdn | contact no"
            " | contact number | phone no | mobile no | jawal | jawwal | jwal | جوال | الجوال"
            " | هاتف | الهاتف | رقم الجوال | fax | whatsapp | cell no | calling number"
            " | called number",
        ),
        (0.65, "ph | cell | a num | b num | caller | callee"),
    ],
    "national_address": [
        (
            0.88,
            "national address | short address | natl addr | short addr | addr short"
            " | additional no | additional number | العنوان الوطني | العنوان المختصر"
            " | unwan mukhtasar | unwan watani",
        ),
    ],
    "street_address": [
        (
            0.8,
            "address | addr | street | street address | address line | building no"
            " | building number | bldg | house no | apartment | unwan | العنوان | عنوان"
            " | الشارع | home address | billing address | shipping address",
        ),
    ],
    "city_region": [
        (
            0.72,
            "city | town | district | neighborhood | neighbourhood | region | province | county"
            " | hay | madina | mantiqa | المدينة | الحي | المنطقة | city nm | birthplace",
        ),
        (0.5, "country | area | state"),
    ],
    "postal_code": [
        (0.82, "postal code | postcode | zip | zip code | zipcode | postal | الرمز البريدي"),
    ],
    "geolocation": [
        (
            0.86,
            "latitude | longitude | lat | lng | lon | geolocation | coordinates | coords | gps"
            " | geo | drop geo | geo point | khat ard | khat tool | خط العرض | خط الطول",
        ),
        (0.55, "location | lt | lg"),
    ],
    "ip_address": [
        (0.9, "ip | ip address | ipaddr | ip addr | remote addr | client ip | src ip"),
    ],
    "device_id": [
        (
            0.86,
            "device id | udid | imei | imsi | iccid | idfa | gaid | advertising id | ad id"
            " | push token | fcm token | apns token | mac address | device fingerprint",
        ),
        (0.6, "device | sim | serial no"),
    ],
    "online_behavior": [
        (
            0.72,
            "event name | screen name | page url | referrer | user agent | search query"
            " | search term | browsing | visited | top dom | dur sec | event props"
            " | bytes dn | bytes up | clicks | app usage",
        ),
        (0.5, "screen | page | session | props | duration"),
    ],
    "username_or_account": [
        (
            0.82,
            "username | user name | login | login name | user login | account no"
            " | account number | customer no | customer number | member no | membership no"
            " | loyalty card | handle | ext id | user handle",
        ),
    ],
    "credential_secret": [
        (
            0.95,
            "password | passwd | pwd | password hash | pass hash | pwd hash | secret | api key"
            " | access token | refresh token | auth token | session token | otp | otp seed"
            " | otp secret | mfa secret | totp | pin | pin code | puk | puk cd | cvv | cvc"
            " | cvv2 | security code | salt | private key | كلمة المرور | كلمة السر"
            " | الرقم السري",
        ),
        (0.6, "token | hash"),
    ],
    "iban": [
        (
            0.95,
            "iban | bank account | account iban | iban no | bank acct | ايبان | الايبان"
            " | الحساب البنكي | رقم الحساب البنكي | iban istirdad | refund iban | payout iban"
            " | dd iban",
        ),
    ],
    "card_number": [
        (0.9, "card number | pan | credit card | cc number | ccnum | card num | debit card"),
        (0.9, "رقم البطاقة | cc no"),
    ],
    "card_token_or_last4": [
        (
            0.86,
            "card last4 | last4 | last 4 | last four | card l4 | l4 | card token | masked pan"
            " | card mask | card suffix | card expiry | card exp",
        ),
    ],
    "salary_income": [
        (
            0.9,
            "salary | sal | wage | wages | income | gross pay | net pay | basic salary"
            " | allowance | housing allowance | bonus | compensation | earnings | gosi"
            " | gosi deduction | ratib | الراتب | راتب | dakhl | dakhl usra | الدخل"
            " | monthly sal | sal amt | income bracket | other deductions | deduction",
        ),
        (0.6, "pay | payroll"),
    ],
    "credit_info": [
        (
            0.85,
            "credit score | credit limit | loan | loan amount | debt | installment | instalment"
            " | bnpl | financing | simah | arrears | overdue | delinquent | outstanding balance"
            " | repayment | emi | تمويل | قرض | ديون | مديونية",
        ),
        (0.6, "credit | balance | default"),
    ],
    "transaction_amount": [
        (
            0.7,
            "amount | amt | unit price | price | total | subtotal | total amount | paid"
            " | refund amount | discount"
            " | discount amount | vat amount | cod amt | claim amt | approved amt | line total"
            " | mablagh | المبلغ | khasm | الخصم | discount pct | fare | charge",
        ),
    ],
    "purchase_history": [
        (0.65, "basket | cart | purchased | purchase | purchases | order items | quantity | qty"),
    ],
    "loyalty_points": [
        (0.8, "points | points balance | loyalty points | tier | loyalty tier | rewards | nuqat"),
    ],
    "employee_id": [
        (
            0.86,
            "employee id | emp id | emp no | employee no | employee number | staff id | staff no"
            " | badge no | payroll no | الرقم الوظيفي | raqam muwazzaf | scfhs",
        ),
    ],
    "job_info": [
        (
            0.76,
            "job | job title | designation | department | dept | occupation | profession"
            " | mihna | mihnat | المسمى الوظيفي | الوظيفة | المهنة | takhassus | employer"
            " | employer name | employer nm | job cd | job code"
            " | job grade",
        ),
        (0.55, "role | title | position | grade | rank | speciality | specialty"),
    ],
    "performance_or_discipline": [
        (
            0.86,
            "performance | appraisal | review score | evaluation | disciplinary"
            " | disciplinary action | warning | penalty | sanction | misconduct | جزاء"
            " | تقييم الاداء",
        ),
        (0.55, "rating | score"),
    ],
    "education": [
        (
            0.78,
            "education | qualification | qual | degree | university | univ | school | major"
            " | gpa | grad yr | graduation | certificate | muahhal | المؤهل | saf | madda"
            " | daraja | taqdir | fasl dirasi | semester | ghiyab | naw ghiyab",
        ),
    ],
    "minor_indicator": [
        (0.82, "minor | is minor | qasir | قاصر | under 18 | underage | juvenile | has children"),
    ],
    "consent_or_preference": [
        (
            0.8,
            "consent | opt in | optin | opt out | optout | subscribed | unsubscribe"
            " | marketing consent | newsletter | preferred language | preference | preferences"
            " | do not call | dnc | sms reminder | marketing opt in | موافقة | muwafaqa"
            " | sms opt in | email opt in",
        ),
    ],
    "free_text_personal": [
        (
            0.7,
            "notes | note | remarks | remark | comment | comments | memo | message"
            " | message text | body | content | details | narrative | instructions"
            " | delivery instructions | feedback | review text | complaint text | cmp txt"
            " | mulahazat | mulahaza | ملاحظات | ملاحظة | nass | النص | تعليق | gift message"
            " | free text",
        ),
        (0.5, "text | summary | reason | sabab | السبب | complaint | description | desc"),
    ],
    "company_identifier": [
        (
            0.86,
            "cr number | cr no | commercial registration | commercial reg | vat no | vat number"
            " | vat reg | tax id | tin | trn | unified number | supplier code | vendor code"
            " | السجل التجاري | الرقم الضريبي | supplier vat | c cr | c vat",
        ),
        (0.7, "cr | vat"),
    ],
    "product_catalog": [
        (
            0.72,
            "sku | barcode | ean | upc | product name | brand | model | mdl | specs | spec"
            " | catalog | list price | msrp | monthly fee | data gb | vat rate",
        ),
    ],
    "business_metric": [
        (
            0.72,
            "revenue | gross sales | net sales | sales total | orders count | avg basket"
            " | budget | kpi | metric | total sales | turnover | profit | margin | per capita"
            " | budget sar",
        ),
        # Phase 8 (from the train/dev errors of real public tables): words of statistics
        # tables. They only decide a column that has no personal reading (a personal phrase
        # in the same name wins, and any personal signal wins in the referee).
        (
            0.62,
            "total | totals | sum | percentage | percent | pct | proportion | share | counts"
            " | number of | no of | num of | العدد | عدد | المجموع | مجموع | الاجمالي | اجمالي"
            " | الإجمالي | إجمالي | النسبة | نسبة | النسبة المئوية | نسبه",
        ),
    ],
    "internal_reference": [
        (
            0.62,
            "status | sts | type | code | cd | flag | flg | is active | active | enabled"
            " | deleted | version | ver | channel | source | src | method | priority | level"
            " | seq | sequence | order no | invoice no | reference | reference no | ref"
            " | ticket no | tracking no | batch | row id | uuid | guid | checksum | platform"
            " | os version | app version | cost center | payment terms | currency | sort order"
            " | label | tag | legal basis | notice version | plate no | vehicle plate | cell id"
            " | apn | speed | spd | speed kmh | wt kg | auth code | coupon code | entry type"
            " | action | dispensed | is default | default | segment | segment cd | ws name"
            " | workstation | category | card brand | failed login | failed logins"
            " | login attempts",
        ),
        # Phase 8: Arabic headers of statistics tables (item, category, classification,
        # sector, unit, type, indicator).
        (0.62, "البيان | الفئة | التصنيف | القطاع | البند | الوحدة | النوع | المؤشر | البيانات"),
    ],
    "timestamp": [
        (
            0.76,
            "created at | updated at | modified | created | updated | timestamp | ts | date"
            " | dt | time | datetime | period | year | yr | month | start date | end date"
            " | expiry | expires | valid to | valid from | tarikh | التاريخ | تاريخ | waqt"
            " | الوقت | last login | last seen | first seen | sent at | opened at | closed at"
            " | posted date | due date | start | stop | end",
        ),
        (0.76, "السنة | سنة | العام | الشهر | شهر | الربع | الفترة | fiscal year | fy"),
    ],
    "public_info": [(0.6, "public | published | website | opening hours | store code")],
}


@dataclass(frozen=True)
class Phrase:
    type_key: str
    strength: float
    words: tuple[str, ...]
    text: str

    @property
    def compact(self) -> str:
        return "".join(self.words)


@lru_cache(maxsize=1)
def phrases() -> tuple[Phrase, ...]:
    out: list[Phrase] = []
    for type_key, groups in _SPEC.items():
        for strength, spec in groups:
            for raw in spec.split("|"):
                words = tuple(t for t in tokens(raw.strip()) if t not in ("al", "ال"))
                if words:
                    out.append(Phrase(type_key, strength, words, raw.strip()))
    return tuple(out)


@dataclass(frozen=True)
class NameMatch:
    phrase: Phrase
    start: int
    end: int  # exclusive token index

    @property
    def span(self) -> int:
        return self.end - self.start


def _matches_at(words: tuple[str, ...], column: tuple[str, ...], index: int) -> bool:
    if index + len(words) > len(column):
        return False
    return all(word in alternatives(column[index + j]) for j, word in enumerate(words))


@lru_cache(maxsize=8192)
def match_name(name: str) -> tuple[NameMatch, ...]:
    """Every lexicon phrase found in a column (or table) name."""
    column = name_tokens(name)
    if not column:
        return ()
    found: list[NameMatch] = []
    joined = "".join(column)
    # Adjacent pairs glued together: AdmFName -> (adm, f, name) also reads "fname".
    glued = {"".join(column[i : i + 2]): i for i in range(len(column) - 1)}
    for phrase in phrases():
        for index in range(len(column)):
            if _matches_at(phrase.words, column, index):
                found.append(NameMatch(phrase, index, index + len(phrase.words)))
                break
        else:
            # Single-token names such as EMAILADDRESS or dateofbirth.
            if (
                len(column) == 1
                and len(phrase.words) > 1
                and len(phrase.compact) >= 5
                and (joined == phrase.compact or joined.startswith(phrase.compact))
            ):
                found.append(NameMatch(phrase, 0, 1))
            elif len(phrase.words) == 1 and len(phrase.compact) >= 4 and phrase.compact in glued:
                start = glued[phrase.compact]
                found.append(NameMatch(phrase, start, start + 2))
    return tuple(found)


# ------------------------------------------------------------------ entities
# Whose data a key or name points to. Person entities map to the type of their identifier.
PERSON_ENTITIES: dict[str, str] = {
    **dict.fromkeys(
        [
            "customer",
            "cust",
            "client",
            "clnt",
            "member",
            "mbr",
            "user",
            "usr",
            "subscriber",
            "subscr",
            "account",
            "acct",
            "buyer",
            "shopper",
            "guest",
            "passenger",
            "pax",
            "traveler",
            "traveller",
            "visitor",
            "applicant",
            "beneficiary",
            "citizen",
            "resident",
            "voter",
            "person",
            "individual",
            "recipient",
            "consignee",
            "cnee",
            "receiver",
            "rcv",
            "sender",
            "payer",
            "payee",
            "borrower",
            "holder",
            "cardholder",
            "author",
            "tutor",
            "student",
            "stu",
            "stud",
            "pupil",
            "talib",
            "tullab",
            "parent",
            "guardian",
            "wali",
            "awliya",
            "learner",
            "trainee",
            "candidate",
            "profile",
            "player",
            "عميل",
            "مستخدم",
            "طالب",
            "ولي",
            "مشترك",
            "عضو",
            "مستفيد",
        ],
        "username_or_account",
    ),
    **dict.fromkeys(
        [
            "employee",
            "emp",
            "staff",
            "worker",
            "driver",
            "drv",
            "agent",
            "courier",
            "rider",
            "doctor",
            "dr",
            "physician",
            "practitioner",
            "nurse",
            "clinician",
            "teacher",
            "muallim",
            "instructor",
            "lecturer",
            "manager",
            "mgr",
            "supervisor",
            "cashier",
            "technician",
            "prescriber",
            "rep",
            "salesman",
            "officer",
            "approver",
            "reviewer",
            "advisor",
            "mentor",
            "coach",
            "katib",
            "muwazzaf",
            "موظف",
            "سائق",
            "معلم",
            "طبيب",
        ],
        "employee_id",
    ),
    **dict.fromkeys(["patient", "pt", "pat", "mareed", "marid", "مريض"], "medical_record_number"),
    **dict.fromkeys(
        ["dependant", "dependent", "spouse", "child", "kid", "tabi", "relative", "kin"],
        "family_member",
    ),
}
ORG_ENTITIES = frozenset(
    [
        "supplier",
        "vendor",
        "company",
        "comp",
        "org",
        "organization",
        "organisation",
        "merchant",
        "partner",
        "insurer",
        "employer",
        "bank",
        "school",
        "clinic",
        "hospital",
        "facility",
        "branch",
        "store",
        "shop",
        "carrier",
        "operator",
        "op",
        "provider",
        "manufacturer",
        "agency",
        "institution",
        "university",
        "team",
        "club",
        "constructor",
        "shipper",
        "شركة",
        "مورد",
        "عيادة",
        "مدرسة",
        "فرع",
        "متجر",
    ]
)
CATALOG_ENTITIES = frozenset(
    [
        "product",
        "prod",
        "sku",
        "category",
        "categories",
        "plan",
        "brand",
        "service",
        "catalog",
        "course",
        "package",
        "offer",
        "tariff",
        "menu",
    ]
)
REFERENCE_ENTITIES = frozenset(
    [
        "department",
        "dept",
        "campaign",
        "region",
        "city",
        "country",
        "currency",
        "lookup",
        "type",
        "status",
        "code",
        "cost",
        "center",
        "unit",
        "warehouse",
        "wh",
        "route",
        "zone",
        "segment",
        "channel",
        "speciality",
        "district",
        "area",
        "province",
        "county",
        "municipality",
        "neighborhood",
        "neighbourhood",
    ]
)
THING_ENTITIES = frozenset(
    [
        "order",
        "ord",
        "line",
        "invoice",
        "inv",
        "bill",
        "payment",
        "txn",
        "trx",
        "transaction",
        "shipment",
        "shp",
        "ship",
        "delivery",
        "parcel",
        "ticket",
        "case",
        "audience",
        "claim",
        "appointment",
        "appt",
        "encounter",
        "enc",
        "visit",
        "diagnosis",
        "dx",
        "prescription",
        "rx",
        "lab",
        "test",
        "vehicle",
        "veh",
        "device",
        "session",
        "sess",
        "event",
        "log",
        "entry",
        "ledger",
        "point",
        "coupon",
        "promo",
        "voucher",
        "cdr",
        "call",
        "message",
        "msg",
        "notification",
        "class",
        "lesson",
        "exam",
        "room",
        "bed",
        "schedule",
        "trip",
        "booking",
        "reservation",
        "request",
        "req",
        "task",
        "project",
        "document",
        "doc",
        "file",
        "report",
        "batch",
        "import",
        "record",
        "row",
        "plate",
        "cell",
        "fld",
        "col",
        "field",
        "attr",
        "feed",
        "result",
        "sim",
        "card",
        "policy",
        "leave",
        "payroll",
        "circuit",
        "station",
        "venue",
        "track",
        "stadium",
        "post",
        "tag",
        "badge",
        "page",
        "article",
        "form",
        "building",
        "apartment",
        "property",
        "listing",
        "asset",
    ]
)
ID_MARKERS = frozenset(
    [
        "id",
        "no",
        "nbr",
        "num",
        "number",
        "code",
        "cd",
        "key",
        "pk",
        "ref",
        "raqam",
        "rqm",
        "رقم",
        "uid",
        "guid",
        "uuid",
        "sn",
        "link",
        "fk",
    ]
)
BY_MARKERS = frozenset(["by", "katib"])
FLAG_MARKERS = frozenset(
    [
        "is",
        "has",
        "flag",
        "flg",
        "yn",
        "ind",
        "verified",
        "valid",
        "validated",
        "confirmed",
        "enabled",
        "exists",
        "present",
        "masked",
    ]
)
CONSENT_MARKERS = frozenset(
    [
        "opt",
        "optin",
        "subscribed",
        "consent",
        "consented",
        "allowed",
        "reminder",
        "reminders",
        "notify",
        "notification",
        "notifications",
        "marketing",
        "pref",
        "preference",
    ]
)
CATEGORY_MARKERS = frozenset(
    ["type", "kind", "method", "channel", "category", "source", "src", "provider", "format"]
)
COUNT_MARKERS = frozenset(["count", "cnt", "total", "qty", "number_of"])
PERSON_MODIFIERS = frozenset(
    [
        "contact",
        "manager",
        "owner",
        "rep",
        "person",
        "agent",
        "recipient",
        "sender",
        "holder",
        "emergency",
        "guardian",
        "parent",
        "spouse",
        "cnee",
        "consignee",
        "rcv",
        "receiver",
        "customer",
        "cust",
        "patient",
        "pt",
        "employee",
        "emp",
        "driver",
        "drv",
        "student",
        "wali",
        "talib",
        "subscriber",
        "sub",
        "member",
        "user",
    ]
)

# Types that identify or reach a person directly (contact data, identifiers).
CONTACT_ID_TYPES = frozenset(
    {
        "national_id",
        "iqama_number",
        "passport_number",
        "border_number",
        "email",
        "phone",
        "iban",
        "card_number",
        "username_or_account",
        "device_id",
        "ip_address",
        "national_address",
        "street_address",
    }
)
# Types whose meaning depends on whose record it is (a person's or an organisation's).
LOCATION_CONTACT_TYPES = frozenset(
    {
        "phone",
        "email",
        "street_address",
        "city_region",
        "geolocation",
        "postal_code",
        "national_address",
    }
)


def entity_of(token: str) -> tuple[str, str] | None:
    """(kind, detail) of an entity word: ("person", id type) | ("org"|"catalog"|...)."""
    for alt in alternatives(token):
        if alt in PERSON_ENTITIES:
            return "person", PERSON_ENTITIES[alt]
    for alt in alternatives(token):
        if alt in ORG_ENTITIES:
            return "org", alt
        if alt in CATALOG_ENTITIES:
            return "catalog", alt
        if alt in REFERENCE_ENTITIES:
            return "reference", alt
        if alt in THING_ENTITIES:
            return "thing", alt
    return None


@lru_cache(maxsize=4096)
def table_subject(table: str, schema: str | None = None) -> tuple[str, str | None]:  # noqa: PLR0911 - flat rule list
    """What a table's rows are: person | org | catalog | reference | thing | unknown, with the
    person identifier type when rows are people (customers -> username_or_account)."""
    words = name_tokens(table)
    person: str | None = None
    kinds: list[str] = []
    for word in words:
        entity = entity_of(word)
        if entity is None:
            continue
        kind, detail = entity
        if kind == "person" and person is None:
            person = detail
        kinds.append(kind)
    if person is not None:
        return "person", person
    hint = SCHEMA_SUBJECTS.get((schema or "").lower())
    for kind in ("org", "catalog"):
        if kind in kinds:
            return kind, None
    if "reference" in kinds and "thing" not in kinds:  # hr.departments
        return "reference", None
    # hr.payroll, emr.encounters: records of the schema's people, even if named after a thing.
    if hint is not None and hint[0] == "person":
        return hint
    # campaign_audience: the audience (a thing with people in it), not the campaign (a reference).
    for kind in ("thing", "reference"):
        if kind in kinds:
            return kind, None
    if hint is not None:
        return hint
    return "unknown", None


# Conventional schema names that say whose rows a table holds when its own name does not.
SCHEMA_SUBJECTS: dict[str, tuple[str, str | None]] = {
    "hr": ("person", "employee_id"),
    "crm": ("person", "username_or_account"),
    "emr": ("person", "medical_record_number"),
    "ehr": ("person", "medical_record_number"),
    "catalog": ("catalog", None),
}
