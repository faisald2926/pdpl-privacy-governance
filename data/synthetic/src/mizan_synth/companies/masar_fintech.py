"""Masar Pay (مسار باي): held-out TEST company, a digital wallet + BNPL provider.

Naming convention differs from the training companies: an ORM-style
camelCase schema (quoted identifiers), a cryptic credit-bureau feed, raw KYC
JSON payloads and biometric face templates. All data is fictional.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from ..database import Database, DbMeta
from ..gen import NAT_BY_CODE, Person
from ..model import C, D, Table, fk
from ..reference import catalog as K
from ..text import AML_NOTES, FINTECH_TICKETS, compose
from ._common import AS_OF, AS_OF_TS, after, argon_hash, d, money, person_slots, recent_ts, ts

META = DbMeta(
    name="masar_fintech",
    company_en="Masar Pay Co.",
    company_ar="شركة مسار باي",
    sector="fintech",
    split="test",
    description_en="Fictional digital wallet and buy-now-pay-later provider: KYC (incl. biometrics), wallets, cards, "
    "transactions with location, devices, credit checks, instalments, AML alerts and support. Held-out TEST database.",
    description_ar="مزود وهمي لمحفظة رقمية وخدمة اشتر الآن وادفع لاحقاً: اعرف عميلك (مع القياسات الحيوية) والمحافظ والبطاقات "
    "والعمليات مع الموقع والأجهزة والاستعلام الائتماني والأقساط وتنبيهات مكافحة غسل الأموال والدعم. قاعدة اختبار محجوزة.",
    schema_owners={
        "kyc": ("Compliance - Onboarding", "الالتزام - التسجيل"),
        "wallet": ("Payments", "المدفوعات"),
        "lending": ("Credit", "الائتمان"),
        "risk": ("Fraud & AML", "الاحتيال ومكافحة غسل الأموال"),
        "ops": ("Customer Operations", "عمليات العملاء"),
    },
)


def build(db: Database) -> None:
    g = db.gen("main")
    n = db.n(6000, 60)
    cust = db.add(Table(
        "kyc", "customers", "Wallet customers (KYC master)", "عملاء المحفظة (السجل الرئيسي لاعرف عميلك)", "Compliance - Onboarding",
        [
            C("customerId", "integer", "username_or_account", "clear", "Customer ID", "رقم العميل", nn=True),
            C("walletNo", "varchar(12)", "username_or_account", "clear", "Wallet number", "رقم المحفظة", nn=True),
            C("fullNameAr", "varchar(120)", "full_name", "clear", "Full name (Arabic)", "الاسم الكامل", nn=True),
            C("fullNameEn", "varchar(120)", "full_name", "clear", "Full name (English)", "الاسم بالإنجليزية"),
            C("nationalId", "varchar(10)", "national_id", "clear", "National ID (citizens)", "رقم الهوية الوطنية"),
            C("iqamaNo", "varchar(10)", "iqama_number", "clear", "Iqama number (residents)", "رقم الإقامة"),
            C("dateOfBirth", "date", "date_of_birth", "clear", "Date of birth", "تاريخ الميلاد"),
            C("gender", "varchar(6)", "gender", "clear", "Gender", "الجنس"),
            C("nationality", "varchar(2)", "nationality", "clear", "Nationality", "الجنسية"),
            C("mobile", "varchar(20)", "phone", "clear", "Registered mobile", "الجوال المسجل", nn=True),
            C("email", "varchar(120)", "email", "clear", "E-mail", "البريد الإلكتروني"),
            C("occupation", "varchar(60)", "job_info", "clear", "Occupation", "المهنة"),
            C("employerName", "varchar(120)", "job_info", "clear", "Employer", "جهة العمل"),
            C("referralCode", "varchar(20)", "phone", "misleading", "Referrer's mobile number (used as the referral code)",
              "جوال المُحيل (يستخدم كرمز الإحالة)"),
            C("monthlyIncome", "numeric(10,2)", "salary_income", "clear", "Declared monthly income (SAR)", "الدخل الشهري المعلن"),
            C("kycStatus", "varchar(12)", "internal_reference", "clear", "KYC status", "حالة التحقق", nn=True),
            C("createdAt", "timestamptz", "timestamp", "clear", "Created", "تاريخ الإنشاء", nn=True),
            C("updatedAt", "timestamptz", "timestamp", "clear", "Updated", "تاريخ التحديث"),
        ],
        pk=("customerId",),
        defects=[
            D("duplicate", None, 0.015, mutate={"fullNameEn": "upper", "mobile": "phone"}),
            D("invalid_checksum", "nationalId", 0.01),
            D("inconsistent_format", "mobile", 0.05, fmt="phone_local"),
            D("stale_record", "updatedAt", 0.03, years=(6, 8), also=("createdAt",)),
        ],
    ))
    people: list[Person] = []
    created: list[datetime] = []
    rows = []
    jobs = (("موظف حكومي", "Government employee"), ("موظف قطاع خاص", "Private-sector employee"), ("طالب", "Student"),
            ("أعمال حرة", "Self-employed"), ("متقاعد", "Retired"), ("Engineer", "Engineer"), ("Driver", "Driver"))
    employers = ("وزارة التعليم", "Al Ofuq Trading", "شركة النخبة", "Najd Contracting", "Self", "University", "Al Waha Group")
    for i in range(1, n + 1):
        p = g.person(saudi_share=0.66, min_age=18, max_age=65)
        people.append(p)
        c = recent_ts(g, datetime(2020, 6, 1), skew=0.8)
        created.append(c)
        job = g.choice(jobs)
        rows.append([
            i, "MW" + g.digits(10), p.full_ar, p.full_en, p.id_number if p.is_saudi else None,
            None if p.is_saudi else p.id_number, d(p.dob), "male" if p.gender == "M" else "female", p.nationality,
            p.mobile_intl, p.email if g.chance(0.8) else None, job[g.rng.randrange(2)], g.choice(employers),
            g.mobile() if g.chance(0.2) else None,
            money(g.rng.randrange(3000, 45000, 250) * 100), g.rng.choices(("verified", "pending", "rejected"), weights=(88, 8, 4), k=1)[0],
            ts(c), ts(recent_ts(g, c, skew=0.5)),
        ])
    rows = db.emit(cust, rows)

    docs = db.add(Table(
        "kyc", "documents", "Identity documents, selfies and face templates", "وثائق الهوية والصور الذاتية وقوالب الوجه",
        "Compliance - Onboarding",
        [
            C("docId", "integer", "internal_reference", "clear", "Document ID", "رقم الوثيقة", nn=True),
            C("customerId", "integer", "username_or_account", "clear", "Customer", "العميل", nn=True),
            C("docType", "varchar(10)", "internal_reference", "clear", "Document type (NID/IQAMA/PASSPORT)", "نوع الوثيقة", nn=True),
            C("docNumber", "varchar(12)", "national_id", "clear", "Document number (national ID, iqama or passport)",
              "رقم الوثيقة (هوية أو إقامة أو جواز)", contains=("iqama_number", "passport_number")),
            C("expiryDate", "date", "timestamp", "clear", "Expiry date", "تاريخ الانتهاء"),
            C("frontImageUrl", "varchar(200)", "photo", "clear", "Scanned ID image URL", "رابط صورة الهوية", contains=("national_id",)),
            C("selfieUrl", "varchar(200)", "photo", "clear", "Selfie image URL", "رابط الصورة الذاتية"),
            C("faceTemplate", "bytea", "biometric", "clear", "Face-match template (binary)", "قالب مطابقة الوجه"),
            C("nafathRef", "varchar(36)", "internal_reference", "clear", "National SSO verification reference", "مرجع التحقق الوطني"),
            C("verifiedAt", "timestamptz", "timestamp", "clear", "Verified at", "وقت التحقق"),
        ],
        pk=("docId",),
        fks=[fk("customerId", "kyc.customers", "customerId")],
    ))
    drow = []
    bucket = "https://kyc-store.masar-pay.example"
    for cid, p in enumerate(people, start=1):
        kinds = ["NID" if p.is_saudi else "IQAMA"] + (["PASSPORT"] if (not p.is_saudi and g.chance(0.3)) else [])
        for k in kinds:
            num = p.id_number if k != "PASSPORT" else g.passport(p.nationality)
            drow.append([len(drow) + 1, cid, k, num, d(g.date_between(AS_OF - timedelta(days=60), AS_OF + timedelta(days=3650))),
                         f"{bucket}/id/{g.uuid()}.jpg", f"{bucket}/selfie/{g.uuid()}.jpg" if k != "PASSPORT" else None,
                         g.rng.randbytes(64) if k != "PASSPORT" else None, g.uuid(), ts(after(g, created[cid - 1], 1, 30))])
    db.emit(docs, drow)
    db.restrict(docs, "retention_exceeded", sum(1 for r in drow if r[7] is not None),
                "Face templates kept after onboarding is complete: biometric data should be deleted once verification ends.",
                "الاحتفاظ بقوالب الوجه بعد اكتمال التسجيل: يجب حذف البيانات الحيوية بعد انتهاء التحقق.",
                "PDPL data minimisation / retention; biometric = sensitive", column="faceTemplate")

    addr = db.add(Table(
        "kyc", "addresses", "Customer national addresses", "العناوين الوطنية للعملاء", "Compliance - Onboarding",
        [
            C("addressId", "integer", "internal_reference", "clear", "Address ID", "رقم العنوان", nn=True),
            C("customerId", "integer", "username_or_account", "clear", "Customer", "العميل", nn=True),
            C("shortAddress", "varchar(8)", "national_address", "clear", "Short address", "العنوان المختصر"),
            C("buildingNo", "varchar(4)", "street_address", "clear", "Building number", "رقم المبنى"),
            C("street", "varchar(80)", "street_address", "clear", "Street", "الشارع"),
            C("district", "varchar(40)", "city_region", "clear", "District", "الحي"),
            C("city", "varchar(40)", "city_region", "clear", "City", "المدينة"),
            C("postalCode", "varchar(5)", "postal_code", "clear", "Postal code", "الرمز البريدي"),
            C("geo", "jsonb", "geolocation", "json", "Home pin {lat, lng}", "موقع المنزل"),
        ],
        pk=("addressId",),
        fks=[fk("customerId", "kyc.customers", "customerId")],
        defects=[D("null", "postalCode", 0.04)],
    ))
    arow = []
    for cid, p in enumerate(people, start=1):
        a = p.address
        arow.append([cid, cid, a.short_address, a.building_no, a.street_en, a.district_en, a.city.en, a.postal_code,
                     {"lat": a.lat, "lng": a.lng}])
    db.emit(addr, arow)

    pay = db.add(Table(
        "kyc", "provider_payloads", "Raw JSON responses from the identity-verification provider",
        "ردود JSON الخام من مزود التحقق من الهوية", "Compliance - Onboarding",
        [
            C("payloadId", "integer", "internal_reference", "clear", "Payload ID", "رقم الرد", nn=True),
            C("customerId", "integer", "username_or_account", "clear", "Customer", "العميل"),
            C("provider", "varchar(20)", "internal_reference", "clear", "Provider", "المزود"),
            C("payload", "jsonb", "national_id", "json", "Full verification response (identity, address, employer, salary)",
              "رد التحقق الكامل (الهوية، العنوان، جهة العمل، الراتب)",
              contains=("full_name", "date_of_birth", "nationality", "national_address", "job_info", "salary_income",
                        "iqama_number")),
            C("receivedAt", "timestamptz", "timestamp", "clear", "Received", "وقت الاستلام"),
        ],
        pk=("payloadId",),
        fks=[fk("customerId", "kyc.customers", "customerId", declared=False)],
    ))
    prow = []
    for cid, p in enumerate(people, start=1):
        if not g.chance(0.8):
            continue
        body = {
            "person": {"idNumber": p.id_number, "nameAr": p.full_ar, "nameEn": p.full_en, "dob": d(p.dob),
                       "nationality": NAT_BY_CODE[p.nationality][2]},
            "address": {"shortAddress": p.address.short_address, "city": p.address.city.en,
                        "district": p.address.district_en, "buildingNo": p.address.building_no},
            "employment": {"employer": rows[cid - 1][12], "salary": float(rows[cid - 1][14]), "gosiRegistered": g.chance(0.7)},
            "match": {"score": round(g.rng.uniform(0.7, 1.0), 3), "status": "MATCH"},
        }
        prow.append([len(prow) + 1, cid, g.choice(("idv-alpha", "idv-beta")), body, ts(after(g, created[cid - 1], 0, 5))])
    db.emit(pay, prow)

    # ---------------- wallet
    acc = db.add(Table(
        "wallet", "accounts", "Wallet accounts with virtual IBANs", "حسابات المحفظة مع آيبانات افتراضية", "Payments",
        [
            C("accountId", "integer", "internal_reference", "clear", "Account ID", "رقم الحساب", nn=True),
            C("customerId", "integer", "username_or_account", "clear", "Customer", "العميل", nn=True),
            C("virtualIban", "varchar(24)", "iban", "clear", "Virtual IBAN", "الآيبان الافتراضي", nn=True),
            C("balance", "numeric(12,2)", "transaction_amount", "clear", "Current balance (SAR)", "الرصيد الحالي"),
            C("status", "varchar(10)", "internal_reference", "clear", "Status", "الحالة"),
            C("limitTier", "varchar(8)", "internal_reference", "clear", "Limit tier", "فئة الحد"),
            C("openedAt", "timestamptz", "timestamp", "clear", "Opened", "تاريخ الفتح"),
        ],
        pk=("accountId",),
        fks=[fk("customerId", "kyc.customers", "customerId")],
        defects=[D("invalid_checksum", "virtualIban", 0.005, validator="iban")],
    ))
    acrow = []
    for cid in range(1, n + 1):
        acrow.append([cid, cid, g.iban("05"), money(g.rng.randrange(0, 2_500_000)), g.choice(("active", "active", "frozen")),
                      g.choice(("T1", "T2", "T3")), ts(after(g, created[cid - 1], 5, 600))])
    db.emit(acc, acrow)

    cards = db.add(Table(
        "wallet", "cards", "Issued prepaid cards (tokenised)", "البطاقات المسبقة الدفع (مرمّزة)", "Payments",
        [
            C("cardId", "integer", "internal_reference", "clear", "Card ID", "رقم البطاقة الداخلي", nn=True),
            C("accountId", "integer", "internal_reference", "clear", "Account", "الحساب", nn=True),
            C("panToken", "varchar(40)", "card_token_or_last4", "clear", "Card token", "رمز البطاقة"),
            C("last4", "char(4)", "card_token_or_last4", "clear", "Last 4 digits", "آخر ٤ أرقام"),
            C("brand", "varchar(10)", "internal_reference", "clear", "Scheme", "الشبكة"),
            C("expiryMonth", "smallint", "card_token_or_last4", "clear", "Expiry month", "شهر الانتهاء"),
            C("expiryYear", "smallint", "card_token_or_last4", "clear", "Expiry year", "سنة الانتهاء"),
            C("status", "varchar(10)", "internal_reference", "clear", "Status", "الحالة"),
        ],
        pk=("cardId",),
        fks=[fk("accountId", "wallet.accounts", "accountId")],
    ))
    carow = []
    for aid in range(1, n + 1):
        for _ in range(g.rng.choices((0, 1, 2), weights=(30, 60, 10), k=1)[0]):
            carow.append([len(carow) + 1, aid, g.card_token(), g.last4(), g.choice(("MADA", "VISA")), g.rng.randint(1, 12),
                          g.rng.randint(2026, 2031), g.choice(("active", "active", "blocked"))])
    db.emit(cards, carow)

    dev = db.add(Table(
        "wallet", "devices", "Devices bound to wallets (fingerprinting)", "الأجهزة المرتبطة بالمحافظ (البصمة الرقمية)", "Fraud & AML",
        [
            C("deviceRowId", "integer", "internal_reference", "clear", "Device row", "رقم السجل", nn=True),
            C("customerId", "integer", "username_or_account", "clear", "Customer", "العميل", nn=True),
            C("deviceFingerprint", "varchar(64)", "device_id", "clear", "Device fingerprint hash", "بصمة الجهاز"),
            C("imei", "varchar(15)", "device_id", "abbreviated", "IMEI", "الرقم التسلسلي للجهاز"),
            C("model", "varchar(30)", "internal_reference", "clear", "Device model", "طراز الجهاز"),
            C("ipAddress", "inet", "ip_address", "clear", "Last IP", "آخر عنوان IP"),
            C("signals", "jsonb", "device_id", "json", "Raw device signals (carrier, timezone, rooted, ip)",
              "إشارات الجهاز الخام", contains=("ip_address",)),
            C("firstSeen", "timestamptz", "timestamp", "clear", "First seen", "أول ظهور"),
        ],
        pk=("deviceRowId",),
        fks=[fk("customerId", "kyc.customers", "customerId")],
    ))
    dvrow = []
    models = ("iPhone 15", "iPhone 16 Pro", "Galaxy S24", "Galaxy A55", "Redmi Note 13", "Pixel 9", "HUAWEI nova 12")
    dev_of: dict[int, list[int]] = {}
    for cid in range(1, n + 1):
        for _ in range(g.rng.choices((1, 2, 3), weights=(70, 25, 5), k=1)[0]):
            rid = len(dvrow) + 1
            dev_of.setdefault(cid, []).append(rid)
            ip = g.ipv4()
            dvrow.append([rid, cid, g.hexs(64), g.imei() if g.chance(0.6) else None, g.choice(models), ip,
                          {"carrier": g.choice(("Carrier-A", "Carrier-B", "Carrier-C")), "tz": "Asia/Riyadh",
                           "rooted": g.chance(0.02), "ip": ip, "lang": g.choice(("ar-SA", "en-US"))},
                          ts(after(g, created[cid - 1], 0, 60 * 24 * 300))])
    db.emit(dev, dvrow)

    tx = db.add(Table(
        "wallet", "transactions", "Wallet transactions with location", "عمليات المحفظة مع الموقع", "Payments",
        [
            C("txnId", "uuid", "internal_reference", "clear", "Transaction ID", "رقم العملية", nn=True),
            C("accountId", "integer", "internal_reference", "clear", "Account", "الحساب", nn=True),
            C("txnType", "varchar(12)", "internal_reference", "clear", "Type", "النوع", nn=True),
            C("amount", "numeric(12,2)", "transaction_amount", "clear", "Amount (SAR)", "المبلغ", nn=True),
            C("fee", "numeric(8,2)", "transaction_amount", "clear", "Fee (SAR)", "الرسوم"),
            C("merchantName", "varchar(80)", "purchase_history", "clear", "Merchant", "التاجر"),
            C("mcc", "char(4)", "purchase_history", "abbreviated", "Merchant category code", "رمز فئة التاجر"),
            C("counterpartyName", "varchar(120)", "full_name", "clear", "Transfer counterparty name", "اسم الطرف الآخر"),
            C("counterpartyIban", "varchar(34)", "iban", "clear", "Counterparty IBAN", "آيبان الطرف الآخر"),
            C("counterpartyMobile", "varchar(20)", "phone", "clear", "Counterparty mobile (P2P)", "جوال الطرف الآخر"),
            C("deviceRowId", "integer", "internal_reference", "clear", "Device used", "الجهاز المستخدم"),
            C("lat", "numeric(9,6)", "geolocation", "abbreviated", "Latitude at payment", "خط العرض"),
            C("lng", "numeric(9,6)", "geolocation", "abbreviated", "Longitude at payment", "خط الطول"),
            C("memo", "varchar(120)", "free_text_personal", "free_text", "Payer's note", "ملاحظة الدافع", contains=("health_condition", "family_member")),
            C("status", "varchar(10)", "internal_reference", "clear", "Status", "الحالة", nn=True),
            C("createdAt", "timestamptz", "timestamp", "clear", "Time", "الوقت", nn=True),
        ],
        pk=("txnId",),
        fks=[fk("accountId", "wallet.accounts", "accountId"), fk("deviceRowId", "wallet.devices", "deviceRowId", declared=False)],
        defects=[D("orphan_fk", "deviceRowId", 0.01, start=len(dvrow) + 1000),
                 D("out_of_range", None, 0.002, columns=["lat", "lng"], values=[["0.000000", "0.000000"]])],
    ))
    memos = (("إيجار الشهر", None), ("سلف لأخوي", "family_member"), ("علاج الوالدة في المستشفى", "health_condition"),
             ("مصروف البيت", None), ("rent", None), ("for mom's dialysis", "health_condition"), ("قسط المدرسة لولدي", "family_member"),
             ("dinner split", None), ("هدية زواج", None))
    trow = []
    for _ in range(db.n(80000, 400)):
        aid = g.rng.randint(1, n)
        p = people[aid - 1]
        typ = g.rng.choices(("purchase", "p2p", "topup", "transfer_out", "bill"), weights=(55, 20, 12, 8, 5), k=1)[0]
        t = recent_ts(g, max(created[aid - 1], datetime(2024, 1, 1)), skew=0.8)
        mu, sigma = {"purchase": (3.8, 1.0), "p2p": (5.5, 1.0), "transfer_out": (7.0, 0.9), "bill": (5.6, 0.6),
                     "topup": (6.2, 0.8)}[typ]
        amt = int(min(50_000, max(5, g.rng.lognormvariate(mu, sigma))) * 100)
        if typ == "topup":
            amt = max(1000, amt // 5000 * 5000)
        mcc = mname = cpn = cpi = cpm = memo = mt = None
        if typ in ("purchase", "bill"):
            m = g.choice(K.MERCHANTS)
            mcc, mname = m[0], (m[2] if g.chance(0.5) else m[1])
        elif typ == "p2p":
            other = g.contact()
            cpn, cpm = other.full_ar, other.mobile
            if g.chance(0.4):
                memo, mt = g.choice(memos)
        elif typ == "transfer_out":
            other = g.contact()
            cpn, cpi = other.full_en, g.iban()
        lat = lng = None
        if typ == "purchase" and g.chance(0.7):
            la, ln = g.latlng(p.address.city, 0.04)
            lat, lng = f"{la:.6f}", f"{ln:.6f}"
        dv = g.choice(dev_of[aid])
        tid = g.uuid()
        trow.append([tid, aid, typ, money(amt), money(g.choice((0, 0, 100, 250))), mname, mcc, cpn, cpi, cpm, dv, lat, lng, memo,
                     g.rng.choices(("completed", "failed", "reversed"), weights=(95, 4, 1), k=1)[0], ts(t)])
        if memo and mt:
            db.annotate(tx, "memo", tid, [{"type": mt, "start": 0, "end": len(memo)}])
    db.emit(tx, trow)
    db.restrict(tx, "consent_required", sum(1 for r in trow if r[11] is not None),
                "Payment-time location stored for fraud scoring; reuse for marketing needs separate consent.",
                "الموقع وقت الدفع مخزن لتقييم الاحتيال؛ إعادة استخدامه للتسويق تتطلب موافقة مستقلة.",
                "PDPL purpose limitation", column="lat")

    logins = db.add(Table(
        "wallet", "login_events", "Login attempts", "محاولات تسجيل الدخول", "Fraud & AML",
        [
            C("eventId", "bigint", "internal_reference", "clear", "Event ID", "رقم الحدث", nn=True),
            C("customerId", "integer", "username_or_account", "clear", "Customer", "العميل"),
            C("deviceRowId", "integer", "internal_reference", "clear", "Device", "الجهاز"),
            C("ip", "inet", "ip_address", "clear", "IP address", "عنوان IP"),
            C("geo", "jsonb", "geolocation", "json", "IP / GPS location {lat, lng, src}", "الموقع"),
            C("result", "varchar(10)", "internal_reference", "clear", "Result", "النتيجة"),
            C("at", "timestamptz", "timestamp", "clear", "Time", "الوقت", nn=True),
        ],
        pk=("eventId",),
        fks=[fk("customerId", "kyc.customers", "customerId"), fk("deviceRowId", "wallet.devices", "deviceRowId", declared=False)],
    ))
    lrow = []
    for i in range(1, db.n(30000, 100) + 1):
        cid = g.rng.randint(1, n)
        p = people[cid - 1]
        la, ln = g.latlng(p.address.city, 0.05)
        lrow.append([i, cid, g.choice(dev_of[cid]), g.ipv4(), {"lat": la, "lng": ln, "src": g.choice(("gps", "ip"))},
                     g.rng.choices(("success", "bad_pin", "otp_fail", "locked"), weights=(90, 6, 3, 1), k=1)[0],
                     ts(recent_ts(g, max(created[cid - 1], datetime(2025, 1, 1))))])
    db.emit(logins, lrow)

    # ---------------- lending
    plans = db.add(Table(
        "lending", "bnpl_plans", "Buy-now-pay-later plans", "خطط اشتر الآن وادفع لاحقاً", "Credit",
        [
            C("planId", "integer", "internal_reference", "clear", "Plan ID", "رقم الخطة", nn=True),
            C("customerId", "integer", "username_or_account", "clear", "Customer", "العميل", nn=True),
            C("merchantName", "varchar(80)", "purchase_history", "clear", "Merchant", "التاجر"),
            C("principal", "numeric(10,2)", "credit_info", "clear", "Financed amount (SAR)", "المبلغ الممول", nn=True),
            C("installmentsCount", "smallint", "credit_info", "clear", "Number of instalments", "عدد الأقساط"),
            C("status", "varchar(10)", "credit_info", "clear", "active / paid / overdue / default", "حالة الخطة"),
            C("createdAt", "timestamptz", "timestamp", "clear", "Created", "تاريخ الإنشاء"),
        ],
        pk=("planId",),
        fks=[fk("customerId", "kyc.customers", "customerId")],
    ))
    inst = db.add(Table(
        "lending", "installments", "Instalment schedule and repayments", "جدول الأقساط والسداد", "Credit",
        [
            C("instId", "integer", "internal_reference", "clear", "Instalment ID", "رقم القسط", nn=True),
            C("planId", "integer", "internal_reference", "clear", "Plan", "الخطة", nn=True),
            C("dueDate", "date", "timestamp", "clear", "Due date", "تاريخ الاستحقاق", nn=True),
            C("amount", "numeric(10,2)", "credit_info", "clear", "Instalment amount", "مبلغ القسط", nn=True),
            C("paidAt", "timestamptz", "timestamp", "clear", "Paid at", "وقت السداد"),
            C("daysPastDue", "smallint", "credit_info", "clear", "Days past due", "أيام التأخير"),
        ],
        pk=("instId",),
        fks=[fk("planId", "lending.bnpl_plans", "planId")],
        defects=[D("out_of_range", "daysPastDue", 0.004, values=[-5, -30, 9999])],
    ))
    plrow, inrow = [], []
    for _ in range(db.n(9000, 50)):
        cid = g.rng.randint(1, n)
        t = recent_ts(g, max(created[cid - 1], datetime(2023, 1, 1)), AS_OF_TS - timedelta(days=5))
        principal = g.rng.randrange(200_00, 8_000_00, 100)
        k = g.choice((3, 4, 4, 6, 12))
        stt = "active"
        pid = len(plrow) + 1
        late_profile = g.rng.choices((0, 1, 2), weights=(80, 15, 5), k=1)[0]
        for j in range(1, k + 1):
            due = t.date() + timedelta(days=30 * j)
            dpd = 0 if late_profile == 0 else (g.rng.randint(1, 20) if late_profile == 1 else g.rng.randint(30, 200))
            paid = None
            if due <= AS_OF:
                paid_dt = datetime.combine(due, datetime.min.time()) + timedelta(days=dpd, hours=g.rng.randint(8, 22))
                paid = ts(paid_dt) if paid_dt <= AS_OF_TS and late_profile < 2 else None
                if paid is None:
                    dpd = (AS_OF - due).days
            else:
                dpd = 0
            inrow.append([len(inrow) + 1, pid, d(due), money(principal // k), paid, dpd])
        if late_profile == 2:
            stt = "default" if g.chance(0.4) else "overdue"
        elif t.date() + timedelta(days=30 * k) <= AS_OF:
            stt = "paid"
        m = g.choice(K.MERCHANTS)
        plrow.append([pid, cid, m[2], money(principal), k, stt, ts(t)])
    db.emit(plans, plrow)
    db.emit(inst, inrow)

    cc = db.add(Table(
        "lending", "credit_checks", "Credit-bureau checks before financing", "الاستعلامات الائتمانية قبل التمويل", "Credit",
        [
            C("checkId", "integer", "internal_reference", "clear", "Check ID", "رقم الاستعلام", nn=True),
            C("customerId", "integer", "username_or_account", "clear", "Customer", "العميل", nn=True),
            C("bureau", "varchar(16)", "internal_reference", "clear", "Bureau", "جهة الاستعلام"),
            C("score", "smallint", "credit_info", "clear", "Credit score", "الدرجة الائتمانية"),
            C("totalDebt", "numeric(12,2)", "credit_info", "clear", "Total outstanding debt (SAR)", "إجمالي المديونية"),
            C("activeLoans", "smallint", "credit_info", "clear", "Active loans", "القروض القائمة"),
            C("defaultsCount", "smallint", "credit_info", "clear", "Defaults on record", "حالات التعثر"),
            C("rawReport", "jsonb", "credit_info", "json", "Bureau report (JSON)", "تقرير الجهة الائتمانية",
              contains=("national_id", "full_name", "job_info")),
            C("consentRef", "varchar(36)", "consent_or_preference", "clear", "Customer consent reference for the inquiry",
              "مرجع موافقة العميل على الاستعلام"),
            C("checkedAt", "timestamptz", "timestamp", "clear", "Checked at", "وقت الاستعلام"),
        ],
        pk=("checkId",),
        fks=[fk("customerId", "kyc.customers", "customerId")],
        defects=[D("null", "consentRef", 0.06)],
    ))
    ccrow = []
    for cid, p in enumerate(people, start=1):
        if not g.chance(0.75):
            continue
        score = g.gauss_int(640, 80, 300, 900)
        debt = g.rng.randrange(0, 600_000_00, 100) if g.chance(0.6) else 0
        loans = g.rng.randint(0, 4) if debt else 0
        dflt = g.rng.choices((0, 1, 2), weights=(88, 9, 3), k=1)[0]
        rep = {"subject": {"id": p.id_number, "name": p.full_en, "employer": rows[cid - 1][12]},
               "accounts": [{"type": g.choice(("personal_loan", "credit_card", "auto_lease", "mortgage")),
                             "balance": round(g.rng.uniform(1000, 200000), 2), "status": g.choice(("current", "current", "late_30"))}
                            for _ in range(loans)],
               "enquiries_12m": g.rng.randint(0, 6)}
        ccrow.append([len(ccrow) + 1, cid, g.choice(("bureau-1", "bureau-2")), score, money(debt), loans, dflt, rep, g.uuid(),
                      ts(after(g, created[cid - 1], 10, 60 * 24 * 200))])
    db.emit(cc, ccrow)
    db.restrict(cc, "special_category", len(ccrow),
                "Credit data: PDPL special rules; use only for the credit decision it was collected for.",
                "بيانات ائتمانية: لها أحكام خاصة في النظام؛ تستخدم فقط لقرار الائتمان الذي جمعت لأجله.",
                "PDPL Art. 1 credit data; credit-information rules")

    # ---------------- risk
    aml = db.add(Table(
        "risk", "aml_alerts", "AML / sanctions screening alerts", "تنبيهات مكافحة غسل الأموال والعقوبات", "Fraud & AML",
        [
            C("alertId", "integer", "internal_reference", "clear", "Alert ID", "رقم التنبيه", nn=True),
            C("customerId", "integer", "username_or_account", "clear", "Customer", "العميل", nn=True),
            C("ruleCode", "varchar(12)", "internal_reference", "clear", "Rule", "القاعدة"),
            C("watchlistHit", "boolean", "criminal_record", "clear", "Watch-list / sanctions match", "تطابق مع قوائم المراقبة"),
            C("analystNotes", "text", "free_text_personal", "free_text", "Analyst notes", "ملاحظات المحلل", contains=("criminal_record",)),
            C("status", "varchar(10)", "internal_reference", "clear", "Status", "الحالة"),
            C("createdAt", "timestamptz", "timestamp", "clear", "Created", "التاريخ"),
        ],
        pk=("alertId",),
        fks=[fk("customerId", "kyc.customers", "customerId")],
    ))
    amrow = []
    for i in range(1, db.n(600, 10) + 1):
        lang, tpl = g.choice(AML_NOTES)
        note, ents = compose(tpl, {})
        cid = g.rng.randint(1, n)
        amrow.append([i, cid, g.choice(("AML-STRUCT", "AML-VEL", "SANCT-NAME", "PEP-CHK")), "watchlist" in note or "عقوبات" in note,
                      note, g.choice(("open", "closed", "escalated")), ts(recent_ts(g, max(created[cid - 1], datetime(2024, 1, 1))))])
        db.annotate(aml, "analystNotes", i, ents)
    db.emit(aml, amrow)

    bur = db.add(Table(
        "risk", "bureau_feed_raw", "Nightly bureau file, loaded as-is (cryptic columns)", "ملف الجهة الائتمانية الليلي كما هو (أعمدة مبهمة)",
        "Credit",
        [
            C("rec_no", "integer", "internal_reference", "abbreviated", "Record number", "رقم السجل", nn=True),
            C("f01", "varchar(10)", "national_id", "cryptic", "Subject national ID / iqama", "رقم الهوية", contains=("iqama_number",)),
            C("f02", "varchar(120)", "full_name", "cryptic", "Subject name (upper case)", "الاسم"),
            C("f03", "varchar(16)", "date_of_birth", "cryptic", "Date of birth (text)", "تاريخ الميلاد (نص)"),
            C("f04", "varchar(4)", "credit_info", "cryptic", "Score", "الدرجة"),
            C("f05", "varchar(4)", "credit_info", "cryptic", "Delinquency code", "رمز التعثر"),
            C("f06", "varchar(20)", "phone", "cryptic", "Phone on file", "الهاتف المسجل"),
            C("f07", "varchar(120)", "job_info", "cryptic", "Employer", "جهة العمل"),
            C("f08", "varchar(12)", "salary_income", "cryptic", "Salary", "الراتب"),
            C("f09", "varchar(20)", "timestamp", "cryptic", "File date", "تاريخ الملف"),
        ],
        pk=("rec_no",),
        defects=[D("mixed_date_format", "f03", 0.25), D("invalid_checksum", "f01", 0.02),
                 D("inconsistent_format", "f06", 0.3, fmt="phone")],
    ))
    brow = []
    for i in range(1, db.n(5000, 30) + 1):
        cid = g.rng.randint(1, n)
        p = people[cid - 1]
        brow.append([i, p.id_number, p.full_en.upper(), d(p.dob), str(g.gauss_int(640, 80, 300, 900)),
                     g.choice(("0", "0", "0", "30", "60", "90", "WO")), p.mobile, rows[cid - 1][12], rows[cid - 1][14],
                     d(AS_OF - timedelta(days=g.rng.randint(0, 30)))])
    db.emit(bur, brow)

    # ---------------- manual operations sheet imported from a spreadsheet (transliterated / Arabic headers)
    man = db.add(Table(
        "ops", "tahwilat_yadawiya", "Manual refunds keyed in by operations (spreadsheet import)",
        "مبالغ مستردة يدوياً أدخلها فريق العمليات (استيراد من جدول بيانات)", "Customer Operations",
        [
            C("raqam_altalab", "integer", "internal_reference", "transliterated", "Request number", "رقم الطلب", nn=True),
            C("ism_almustafid", "varchar(120)", "full_name", "transliterated", "Beneficiary name", "اسم المستفيد"),
            C("aybaan", "varchar(34)", "iban", "transliterated", "Beneficiary IBAN", "آيبان المستفيد"),
            C("almablagh", "numeric(10,2)", "transaction_amount", "transliterated", "Amount (SAR)", "المبلغ"),
            C("رقم_الهوية", "varchar(10)", "national_id", "arabic", "Beneficiary ID number", "رقم هوية المستفيد",
              contains=("iqama_number",)),
            C("السبب", "varchar(120)", "free_text_personal", "arabic", "Reason", "السبب", contains=("health_condition",)),
            C("tarikh", "varchar(20)", "timestamp", "transliterated", "Date (text)", "التاريخ (نص)"),
        ],
        pk=("raqam_altalab",),
        defects=[D("mixed_date_format", "tarikh", 0.3), D("inconsistent_format", "aybaan", 0.2, fmt="iban_spaces"),
                 D("invalid_checksum", "aybaan", 0.03, validator="iban")],
    ))
    mrow = []
    why = (("خصم مكرر", None), ("عملية احتيالية", None), ("استرداد رسوم", None),
           ("ظروف صحية - العميل منوم", "health_condition"), ("خطأ في التحويل", None))
    for i in range(1, db.n(700, 10) + 1):
        cid = g.rng.randint(1, n)
        p = people[cid - 1]
        reason, rt = g.choice(why)
        mrow.append([i, p.full_ar, g.iban(), money(g.rng.randrange(1000, 500000)), p.id_number, reason,
                     d(g.date_between(date(2024, 1, 1), AS_OF))])
        if rt:
            db.annotate(man, "السبب", i, [{"type": rt, "start": 0, "end": len(reason)}])
    db.emit(man, mrow)

    # ---------------- ops
    staff = db.add(Table(
        "ops", "staff_users", "Back-office users", "مستخدمو النظام الداخلي", "Customer Operations",
        [
            C("staffId", "integer", "employee_id", "clear", "Staff ID", "رقم الموظف", nn=True),
            C("fullName", "varchar(120)", "full_name", "clear", "Name", "الاسم"),
            C("workEmail", "varchar(120)", "email", "clear", "Work e-mail", "البريد الإلكتروني للعمل"),
            C("role", "varchar(20)", "job_info", "clear", "Role", "الدور"),
            C("passwordHash", "varchar(160)", "credential_secret", "clear", "Password hash", "كلمة المرور المشفرة"),
            C("lastLoginIp", "inet", "ip_address", "clear", "Last login IP", "آخر عنوان IP"),
        ],
        pk=("staffId",),
    ))
    strow = []
    for i in range(1, 121):
        p = g.person(saudi_share=0.7, min_age=22, max_age=55, email_domain="masar-pay.example")
        strow.append([i, p.full_en, p.email, g.choice(("support_agent", "kyc_analyst", "aml_analyst", "credit_officer", "admin")),
                      argon_hash(g), g.ipv4()])
    db.emit(staff, strow)

    tk = db.add(Table(
        "ops", "support_tickets", "Customer support tickets", "تذاكر دعم العملاء", "Customer Operations",
        [
            C("ticketId", "integer", "internal_reference", "clear", "Ticket ID", "رقم التذكرة", nn=True),
            C("customerId", "integer", "username_or_account", "clear", "Customer", "العميل"),
            C("channel", "varchar(10)", "internal_reference", "clear", "Channel", "القناة"),
            C("body", "text", "free_text_personal", "free_text", "Customer message", "رسالة العميل",
              contains=("national_id", "iqama_number", "phone", "iban", "full_name", "health_condition", "card_token_or_last4",
                        "device_id")),
            C("status", "varchar(10)", "internal_reference", "clear", "Status", "الحالة"),
            C("assignee", "integer", "employee_id", "clear", "Assigned staff", "الموظف المسؤول"),
            C("createdAt", "timestamptz", "timestamp", "clear", "Created", "التاريخ"),
        ],
        pk=("ticketId",),
        fks=[fk("customerId", "kyc.customers", "customerId"), fk("assignee", "ops.staff_users", "staffId", declared=False)],
    ))
    tkrow = []
    for i in range(1, db.n(3000, 20) + 1):
        cid = g.rng.randint(1, n)
        p = people[cid - 1]
        lang, tpl = g.choice(FINTECH_TICKETS)
        s = person_slots(g, p)
        s.update({"amount": str(g.rng.randint(20, 5000)), "merchant": g.choice(K.MERCHANTS)[2],
                  "device": (dvrow[g.choice(dev_of[cid]) - 1][2][:16], "device_id"), "wallet_no": rows[cid - 1][1],
                  "txn_ref": g.hexs(10).upper()})
        body, ents = compose(tpl, s)
        tkrow.append([i, cid, g.choice(("app", "phone", "email", "x")), body, g.choice(("open", "closed", "closed")),
                      g.rng.randint(1, 120), ts(recent_ts(g, max(created[cid - 1], datetime(2024, 1, 1))))])
        db.annotate(tk, "body", i, ents)
    db.emit(tk, tkrow)
