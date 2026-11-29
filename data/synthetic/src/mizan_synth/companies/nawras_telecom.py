"""Nawras Telecom (نورس للاتصالات): TRAINING-ONLY company, a mobile operator.

Legacy Oracle-style UPPER_CASE quoted identifiers in the billing schema,
terse abbreviations in the CDR schema. All data is fictional.
"""

from __future__ import annotations

from datetime import date, datetime

from ..database import Database, DbMeta
from ..gen import Person
from ..model import C, D, Table, fk
from ..text import TELECOM_COMPLAINTS, compose
from ._common import AS_OF, d, money, person_slots, recent_ts, ts

META = DbMeta(
    name="nawras_telecom",
    company_en="Nawras Telecom Co.",
    company_ar="شركة نورس للاتصالات",
    sector="telecom",
    split="train",
    description_en="Fictional mobile operator: subscribers, SIM cards, plans, invoices, call/data records with cell "
    "location, complaints, number-porting and staff qualifications. Training-only database.",
    description_ar="مشغل اتصالات وهمي: المشتركون وشرائح الاتصال والباقات والفواتير وسجلات المكالمات والبيانات مع موقع البرج "
    "والشكاوى ونقل الأرقام ومؤهلات الموظفين. قاعدة تدريب فقط.",
    schema_owners={
        "bss": ("Billing & Customer (BSS)", "الفوترة والعملاء"),
        "cdr": ("Network Operations", "عمليات الشبكة"),
        "care": ("Customer Care", "خدمة العملاء"),
        "hr": ("Human Resources", "الموارد البشرية"),
    },
)


def build(db: Database) -> None:
    g = db.gen("main")
    plan = db.add(Table(
        "bss", "PLAN", "Tariff plans (published)", "الباقات (منشورة)", "Marketing",
        [
            C("PLAN_ID", "integer", "product_catalog", "abbreviated", "Plan ID", "رقم الباقة", nn=True),
            C("PLAN_NM_EN", "varchar(60)", "product_catalog", "abbreviated", "Plan name (EN)", "اسم الباقة بالإنجليزية"),
            C("PLAN_NM_AR", "varchar(60)", "product_catalog", "abbreviated", "Plan name (AR)", "اسم الباقة بالعربية"),
            C("MONTHLY_FEE", "numeric(8,2)", "product_catalog", "abbreviated", "Monthly fee (SAR)", "الرسوم الشهرية"),
            C("DATA_GB", "smallint", "product_catalog", "abbreviated", "Data allowance (GB)", "سعة البيانات"),
        ],
        pk=("PLAN_ID",),
    ))
    plans = [(1, "Nawras Go 50", "نورس جو ٥٠", 5000, 10), (2, "Nawras Go 100", "نورس جو ١٠٠", 10000, 40),
             (3, "Nawras Unlimited", "نورس بلا حدود", 30000, 0), (4, "Prepaid Visitor", "مسبق الدفع للزوار", 3000, 5),
             (5, "Business Pro", "أعمال برو", 25000, 100), (6, "Data SIM 200", "شريحة بيانات ٢٠٠", 15000, 200)]
    db.emit(plan, [[p[0], p[1], p[2], money(p[3]), p[4]] for p in plans])

    n = db.n(5000, 50)
    sub = db.add(Table(
        "bss", "SUBSCRIBER", "Subscriber master", "السجل الرئيسي للمشتركين", "Billing & Customer (BSS)",
        [
            C("SUB_ID", "integer", "username_or_account", "abbreviated", "Subscriber ID", "رقم المشترك", nn=True),
            C("SUB_NAME_AR", "varchar(120)", "full_name", "abbreviated", "Subscriber name (AR)", "اسم المشترك"),
            C("SUB_NAME_EN", "varchar(120)", "full_name", "abbreviated", "Subscriber name (EN)", "اسم المشترك بالإنجليزية"),
            C("ID_TYPE", "varchar(6)", "internal_reference", "abbreviated", "ID type (NID / IQAMA / PASS)", "نوع الهوية"),
            C("ID_NO", "varchar(12)", "national_id", "abbreviated", "ID number (national ID, iqama or passport)",
              "رقم الهوية أو الإقامة أو الجواز", contains=("iqama_number", "passport_number")),
            C("BIRTH_DT", "date", "date_of_birth", "abbreviated", "Date of birth", "تاريخ الميلاد"),
            C("GENDER_CD", "char(1)", "gender", "abbreviated", "Gender", "الجنس"),
            C("NATIONALITY_CD", "char(2)", "nationality", "abbreviated", "Nationality", "الجنسية"),
            C("CONTACT_NO", "varchar(20)", "phone", "abbreviated", "Alternative contact number", "رقم تواصل بديل"),
            C("EMAIL_ADDR", "varchar(120)", "email", "abbreviated", "E-mail", "البريد الإلكتروني"),
            C("NATL_ADDR", "varchar(8)", "national_address", "abbreviated", "Short national address", "العنوان المختصر"),
            C("CITY_NM", "varchar(40)", "city_region", "abbreviated", "City", "المدينة"),
            C("FP_VERIFIED_FLG", "char(1)", "internal_reference", "abbreviated", "Fingerprint verification done (Y/N)",
              "تم التحقق بالبصمة"),
            C("SEGMENT_CD", "varchar(6)", "internal_reference", "abbreviated", "Segment", "الشريحة"),
            C("DISAB_DISC_CD", "varchar(6)", "disability", "abbreviated",
              "Disability discount category (VIS/HEAR/MOB/INT)", "فئة خصم ذوي الإعاقة"),
            C("ACTV_DT", "timestamp", "timestamp", "abbreviated", "Activation date", "تاريخ التفعيل"),
        ],
        pk=("SUB_ID",),
        defects=[D("invalid_checksum", "ID_NO", 0.01), D("inconsistent_format", "CONTACT_NO", 0.1, fmt="phone"),
                 D("null", "BIRTH_DT", 0.03)],
    ))
    people: list[Person] = []
    rows = []
    for i in range(1, n + 1):
        p = g.person(saudi_share=0.6, min_age=18, max_age=80)
        people.append(p)
        visitor = not p.is_saudi and g.chance(0.08)
        rows.append([i, p.full_ar, p.full_en, "NID" if p.is_saudi else ("PASS" if visitor else "IQAMA"),
                     g.passport(p.nationality) if visitor else p.id_number, d(p.dob), p.gender, p.nationality,
                     g.mobile() if g.chance(0.4) else None, p.email if g.chance(0.5) else None,
                     p.address.short_address if g.chance(0.5) else None, p.address.city.en.upper(), "Y", g.choice(("CONS", "YOUTH", "BIZ", "VIP")),
                     g.choice(("VIS", "HEAR", "MOB", "INT")) if g.chance(0.03) else None,
                     recent_ts(g, datetime(2012, 1, 1)).isoformat(" ")])
    db.emit(sub, rows)

    sim = db.add(Table(
        "bss", "SIM_CARD", "SIM cards and numbers", "شرائح الاتصال والأرقام", "Billing & Customer (BSS)",
        [
            C("ICCID", "varchar(20)", "device_id", "abbreviated", "SIM serial (ICCID)", "الرقم التسلسلي للشريحة", nn=True),
            C("IMSI", "varchar(15)", "device_id", "abbreviated", "IMSI", "معرّف المشترك الدولي"),
            C("MSISDN", "varchar(12)", "phone", "abbreviated", "Mobile number (MSISDN, 9665...)", "رقم الجوال", nn=True),
            C("SUB_ID", "integer", "username_or_account", "abbreviated", "Subscriber", "المشترك", nn=True),
            C("PLAN_ID", "integer", "internal_reference", "abbreviated", "Plan", "الباقة"),
            C("PUK_CD", "varchar(8)", "credential_secret", "abbreviated", "PUK code", "رمز PUK"),
            C("STATUS_CD", "varchar(6)", "internal_reference", "abbreviated", "Status", "الحالة"),
        ],
        pk=("ICCID",),
        fks=[fk("SUB_ID", "bss.SUBSCRIBER", "SUB_ID"), fk("PLAN_ID", "bss.PLAN", "PLAN_ID")],
    ))
    srow = []
    msisdns: list[tuple[str, int]] = []
    for i, p in enumerate(people, start=1):
        for k in range(g.rng.choices((1, 2), weights=(85, 15), k=1)[0]):
            m = p.mobile if k == 0 else g.mobile()
            msisdn = "966" + m[1:]
            msisdns.append((msisdn, i))
            srow.append(["89966" + g.digits(14), "42099" + g.digits(10), msisdn, i, g.rng.randint(1, len(plans)), g.digits(8),
                         g.choice(("ACT", "ACT", "ACT", "SUSP", "TERM"))])
    db.emit(sim, srow)

    inv = db.add(Table(
        "bss", "INVOICE", "Monthly bills", "الفواتير الشهرية", "Billing & Customer (BSS)",
        [
            C("INV_NO", "integer", "internal_reference", "abbreviated", "Invoice number", "رقم الفاتورة", nn=True),
            C("SUB_ID", "integer", "username_or_account", "abbreviated", "Subscriber", "المشترك", nn=True),
            C("BILL_PERIOD", "char(6)", "timestamp", "abbreviated", "Bill period YYYYMM", "فترة الفاتورة"),
            C("AMT_DUE", "numeric(10,2)", "transaction_amount", "abbreviated", "Amount due", "المبلغ المستحق"),
            C("AMT_PAID", "numeric(10,2)", "transaction_amount", "abbreviated", "Amount paid", "المبلغ المدفوع"),
            C("PAY_CHANNEL", "varchar(10)", "internal_reference", "abbreviated", "Payment channel", "قناة الدفع"),
            C("DD_IBAN", "varchar(34)", "iban", "abbreviated", "Direct-debit IBAN", "آيبان الخصم المباشر"),
            C("REMARKS", "varchar(40)", "phone", "misleading", "Alternate number to call about the bill (in 'remarks')",
              "رقم بديل للتواصل بشأن الفاتورة (في حقل الملاحظات)"),
        ],
        pk=("INV_NO",),
        fks=[fk("SUB_ID", "bss.SUBSCRIBER", "SUB_ID")],
        defects=[D("inconsistent_format", "DD_IBAN", 0.1, fmt="iban_spaces")],
    ))
    irow = []
    dd_iban = {i: g.iban() for i in range(1, n + 1) if g.chance(0.2)}
    for i in range(1, n + 1):
        for m in range(g.rng.randint(1, 6)):
            y, mo = (AS_OF.year, AS_OF.month - m) if AS_OF.month - m > 0 else (AS_OF.year - 1, AS_OF.month - m + 12)
            due = g.rng.randrange(3000, 60000)
            ch = "DIRECT" if i in dd_iban else g.choice(("SADAD", "APP", "CARD"))
            irow.append([len(irow) + 1, i, f"{y}{mo:02d}", money(due), money(due if g.chance(0.9) else 0), ch, dd_iban.get(i),
                         g.mobile() if g.chance(0.05) else None])
    db.emit(inv, irow)

    vc = db.add(Table(
        "cdr", "voice_cdr", "Voice call detail records with serving cell", "سجلات المكالمات مع البرج المخدم", "Network Operations",
        [
            C("cdr_id", "bigint", "internal_reference", "abbreviated", "CDR ID", "رقم السجل", nn=True),
            C("a_num", "varchar(15)", "phone", "cryptic", "Calling number", "الرقم المتصل", nn=True),
            C("b_num", "varchar(15)", "phone", "cryptic", "Called number", "الرقم المستقبل"),
            C("call_start", "timestamp", "timestamp", "abbreviated", "Call start", "بداية المكالمة", nn=True),
            C("dur_sec", "integer", "online_behavior", "abbreviated", "Duration (s)", "المدة بالثواني"),
            C("cell_id", "varchar(12)", "internal_reference", "abbreviated", "Serving cell ID", "معرّف البرج"),
            C("cell_lat", "numeric(9,6)", "geolocation", "abbreviated", "Cell latitude", "خط عرض البرج"),
            C("cell_lng", "numeric(9,6)", "geolocation", "abbreviated", "Cell longitude", "خط طول البرج"),
            C("imei", "varchar(15)", "device_id", "abbreviated", "Handset IMEI", "الرقم التسلسلي للجهاز"),
        ],
        pk=("cdr_id",),
    ))
    vrow = []
    for i in range(1, db.n(60000, 200) + 1):
        ms, sid = g.choice(msisdns)
        p = people[sid - 1]
        la, ln = g.latlng(p.address.city, 0.08)
        t = recent_ts(g, datetime(2026, 7, 1))
        vrow.append([i, ms, "966" + g.mobile()[1:] if g.chance(0.9) else "9661" + g.choice("1234567") + g.digits(7), t.isoformat(" "),
                     int(g.rng.expovariate(1 / 150)), f"{p.address.city.code}{g.digits(5)}", f"{la:.6f}", f"{ln:.6f}",
                     g.imei() if g.chance(0.9) else None])
    db.emit(vc, vrow)
    db.restrict(vc, "purpose_limited", len(vrow),
                "Traffic and location data: billing and lawful-intercept only; analytics require aggregation.",
                "بيانات الحركة والموقع: للفوترة والمتطلبات النظامية فقط؛ التحليلات تتطلب التجميع.",
                "Telecom sector rules; PDPL purpose limitation")

    ds = db.add(Table(
        "cdr", "data_sess", "Mobile-data sessions (top domain)", "جلسات البيانات (أكثر نطاق)", "Network Operations",
        [
            C("sess_id", "bigint", "internal_reference", "abbreviated", "Session ID", "رقم الجلسة", nn=True),
            C("msisdn", "varchar(12)", "phone", "abbreviated", "Mobile number", "رقم الجوال", nn=True),
            C("apn", "varchar(20)", "internal_reference", "abbreviated", "APN", "نقطة الوصول"),
            C("bytes_dn", "bigint", "online_behavior", "abbreviated", "Bytes downloaded", "البيانات المنزلة"),
            C("bytes_up", "bigint", "online_behavior", "abbreviated", "Bytes uploaded", "البيانات المرفوعة"),
            C("top_dom", "varchar(40)", "online_behavior", "abbreviated", "Most visited domain", "أكثر نطاق زيارة"),
            C("started_at", "timestamp", "timestamp", "clear", "Start", "البداية"),
        ],
        pk=("sess_id",),
    ))
    domains = ("video.example", "social.example", "maps.example", "news.example", "bank.example", "quran.example",
               "games.example", "health-portal.example")
    drow = []
    for i in range(1, db.n(30000, 100) + 1):
        ms, _ = g.choice(msisdns)
        drow.append([i, ms, g.choice(("internet", "internet", "ims", "biz.apn")), g.rng.randrange(10**4, 10**9),
                     g.rng.randrange(10**3, 10**8), g.choice(domains), recent_ts(g, datetime(2026, 8, 1)).isoformat(" ")])
    db.emit(ds, drow)

    cmp_ = db.add(Table(
        "care", "complaints", "Customer complaints", "شكاوى العملاء", "Customer Care",
        [
            C("cmp_id", "integer", "internal_reference", "abbreviated", "Complaint ID", "رقم الشكوى", nn=True),
            C("sub_id", "integer", "username_or_account", "abbreviated", "Subscriber", "المشترك"),
            C("cmp_txt", "text", "free_text_personal", "free_text", "Complaint text", "نص الشكوى",
              contains=("phone", "email", "full_name")),
            C("opened_at", "timestamptz", "timestamp", "clear", "Opened", "تاريخ الفتح"),
            C("sts", "varchar(8)", "internal_reference", "cryptic", "Status", "الحالة"),
        ],
        pk=("cmp_id",),
        fks=[fk("sub_id", "bss.SUBSCRIBER", "SUB_ID", declared=False)],
        defects=[D("orphan_fk", "sub_id", 0.02, start=n + 1000)],
    ))
    crow = []
    for i in range(1, db.n(2500, 20) + 1):
        sid = g.rng.randint(1, n)
        p = people[sid - 1]
        lang, tpl = g.choice(TELECOM_COMPLAINTS)
        txt, ents = compose(tpl, person_slots(g, p))
        crow.append([i, sid, txt, ts(recent_ts(g, datetime(2024, 1, 1))), g.choice(("OPEN", "CLSD", "ESC"))])
        db.annotate(cmp_, "cmp_txt", i, ents)
    db.emit(cmp_, crow)

    port = db.add(Table(
        "care", "port_req", "Number-porting requests", "طلبات نقل الأرقام", "Customer Care",
        [
            C("req_id", "integer", "internal_reference", "abbreviated", "Request ID", "رقم الطلب", nn=True),
            C("msisdn", "varchar(12)", "phone", "abbreviated", "Number to port", "الرقم المنقول"),
            C("req_nid", "varchar(10)", "national_id", "abbreviated", "Requester national ID", "هوية مقدم الطلب"),
            C("donor_op", "varchar(10)", "internal_reference", "abbreviated", "Donor operator", "المشغل السابق"),
            C("req_dt", "varchar(20)", "timestamp", "abbreviated", "Request date (text)", "تاريخ الطلب (نص)"),
            C("sts", "varchar(8)", "internal_reference", "cryptic", "Status", "الحالة"),
        ],
        pk=("req_id",),
        defects=[D("mixed_date_format", "req_dt", 0.2)],
    ))
    prow = []
    for i in range(1, db.n(1200, 10) + 1):
        ms, sid = g.choice(msisdns)
        p = people[sid - 1]
        prow.append([i, ms, p.id_number if p.is_saudi else g.national_id(), g.choice(("OP-A", "OP-B", "OP-C")),
                     d(g.date_between(date(2024, 1, 1), AS_OF)), g.choice(("DONE", "REJ", "PEND"))])
    db.emit(port, prow)

    st = db.add(Table(
        "hr", "staff", "Employees with qualifications", "الموظفون ومؤهلاتهم", "Human Resources",
        [
            C("emp_no", "integer", "employee_id", "abbreviated", "Employee number", "الرقم الوظيفي", nn=True),
            C("emp_nm", "varchar(120)", "full_name", "abbreviated", "Employee name", "اسم الموظف"),
            C("emp_nid", "varchar(10)", "national_id", "abbreviated", "National ID", "رقم الهوية"),
            C("qual", "varchar(40)", "education", "abbreviated", "Highest qualification", "أعلى مؤهل"),
            C("univ", "varchar(60)", "education", "abbreviated", "University", "الجامعة"),
            C("grad_yr", "smallint", "education", "abbreviated", "Graduation year", "سنة التخرج"),
            C("job_cd", "varchar(10)", "job_info", "abbreviated", "Job code", "رمز الوظيفة"),
            C("sal_amt", "numeric(10,2)", "salary_income", "abbreviated", "Salary", "الراتب"),
        ],
        pk=("emp_no",),
    ))
    unis = ("جامعة الملك سعود", "جامعة الملك عبدالعزيز", "جامعة الإمام محمد بن سعود الإسلامية", "جامعة الملك فهد للبترول والمعادن",
            "Qassim University", "Taibah University")
    quals = ("بكالوريوس هندسة اتصالات", "BSc Computer Science", "دبلوم تقني", "ماجستير إدارة أعمال", "Diploma IT", "ثانوية عامة")
    strow = []
    for i in range(1, db.n(400, 10) + 1):
        p = g.person(saudi_share=1.0, min_age=22, max_age=58)
        strow.append([1000 + i, p.full_ar, p.id_number, g.choice(quals), g.choice(unis), p.dob.year + g.rng.randint(21, 26),
                      g.choice(("NOC-ENG", "CARE-AG", "SALES", "IT-DEV", "FIN-ACC")), money(g.rng.randrange(6000, 40000, 250) * 100)])
    db.emit(st, strow)
