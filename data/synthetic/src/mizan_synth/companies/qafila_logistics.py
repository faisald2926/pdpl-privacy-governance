"""Qafila Logistics (قافلة للخدمات اللوجستية): TRAINING-ONLY company, last-mile and freight.

A legacy-flavoured schema: tbl_ prefixes, very short column names, misleading
columns (``ref1`` holds national IDs, ``memo`` holds IBANs), a cryptic EDI feed
with JSON, driver biometrics and background checks. All data is fictional.
"""

from __future__ import annotations

import base64
from datetime import date, datetime, timedelta

from ..database import Database, DbMeta
from ..gen import Person
from ..model import C, D, Table, fk
from ..text import LOGISTICS_NOTES, compose
from ._common import AS_OF, after, d, money, person_slots, recent_ts

META = DbMeta(
    name="qafila_logistics",
    company_en="Qafila Logistics Co.",
    company_ar="شركة قافلة للخدمات اللوجستية",
    sector="logistics",
    split="train",
    description_en="Fictional logistics company: B2B shippers, consignees, drivers (with biometric attendance and background "
    "checks), vehicles, GPS pings, proof of delivery, an EDI feed and HR. Legacy cryptic naming. Training-only database.",
    description_ar="شركة خدمات لوجستية وهمية: الشاحنون من الشركات والمستلمون والسائقون (مع حضور بالبصمة وفحص السوابق) "
    "والمركبات ونقاط GPS وإثبات التسليم وتغذية EDI والموارد البشرية. تسميات قديمة مبهمة. قاعدة تدريب فقط.",
    schema_owners={
        "ops": ("Operations", "العمليات"),
        "edi": ("Integration", "التكامل"),
        "hr": ("Human Resources", "الموارد البشرية"),
    },
)


def build(db: Database) -> None:
    g = db.gen("main")
    cu = db.add(Table(
        "ops", "tbl_cust", "Shipper accounts (companies)", "حسابات الشاحنين (شركات)", "Sales",
        [
            C("c_id", "integer", "company_identifier", "cryptic", "Shipper ID", "رقم الشاحن", nn=True),
            C("c_nm", "varchar(120)", "public_info", "cryptic", "Company name", "اسم الشركة"),
            C("c_cr", "varchar(10)", "company_identifier", "abbreviated", "Commercial registration", "السجل التجاري"),
            C("c_vat", "varchar(15)", "company_identifier", "abbreviated", "VAT number", "الرقم الضريبي"),
            C("c_city", "varchar(40)", "public_info", "abbreviated", "City", "المدينة"),
            C("c_cntct", "varchar(120)", "full_name", "abbreviated", "Contact person", "مسؤول التواصل"),
            C("c_ph", "varchar(20)", "phone", "cryptic", "Contact phone", "هاتف التواصل"),
            C("c_eml", "varchar(120)", "email", "abbreviated", "Contact e-mail", "بريد التواصل"),
        ],
        pk=("c_id",),
        defects=[D("null", "c_vat", 0.05)],
    ))
    names = ("متجر الأناقة", "Desert Bloom Store", "عالم الإلكترونيات", "Oud House", "بيت التمور", "Smart Home KSA", "صيدلية النهدي الجديدة",
             "Fit Life Supplements", "مكتبة المعرفة", "Baby World")
    crow = []
    for i in range(1, db.n(120, 10) + 1):
        city = g.city()
        p = g.person(city=city, email_domain="shipper.example")
        crow.append([i, f"{g.choice(names)} {i}", g.cr(city), g.vat(), city.en, p.full_ar, p.mobile, p.email])
    db.emit(cu, crow)

    dr = db.add(Table(
        "ops", "tbl_drv", "Drivers (biometric attendance, background check)", "السائقون (حضور بالبصمة، فحص السوابق)", "Operations",
        [
            C("drv_id", "integer", "employee_id", "abbreviated", "Driver ID", "رقم السائق", nn=True),
            C("drv_nm", "varchar(120)", "full_name", "abbreviated", "Driver name", "اسم السائق"),
            C("drv_iqm", "varchar(10)", "iqama_number", "abbreviated", "Iqama", "الإقامة"),
            C("drv_bdr", "varchar(10)", "border_number", "abbreviated", "Border number (newly arrived)", "رقم الحدود"),
            C("drv_pp", "varchar(12)", "passport_number", "abbreviated", "Passport", "الجواز"),
            C("drv_mob", "varchar(20)", "phone", "abbreviated", "Mobile", "الجوال"),
            C("bio_tmpl", "text", "biometric", "cryptic", "Fingerprint template (base64) from attendance device", "قالب البصمة"),
            C("sabiqa", "varchar(30)", "criminal_record", "transliterated", "Background check result", "نتيجة فحص السوابق"),
            C("drv_photo", "varchar(200)", "photo", "abbreviated", "Photo URL", "رابط الصورة"),
            C("sal", "numeric(8,2)", "salary_income", "cryptic", "Monthly salary", "الراتب الشهري"),
            C("lic_exp", "date", "timestamp", "abbreviated", "Licence expiry", "انتهاء الرخصة"),
        ],
        pk=("drv_id",),
        defects=[D("invalid_checksum", "drv_iqm", 0.02), D("stale_record", "lic_exp", 0.05, years=(3, 6))],
    ))
    drow = []
    drivers: list[Person] = []
    for i in range(1, db.n(300, 10) + 1):
        nat = g.rng.choices(("IN", "PK", "BD", "EG", "YE", "SD"), weights=(28, 30, 18, 10, 9, 5), k=1)[0]
        p = g.person(gender="M", nationality=nat, min_age=22, max_age=55)
        drivers.append(p)
        new = g.chance(0.06)
        drow.append([i, p.full_ar if g.chance(0.5) else p.full_en, None if new else p.id_number,
                     (g.choice("34") + g.digits(9)) if new else None, g.passport(nat),
                     p.mobile, base64.b64encode(g.rng.randbytes(96)).decode() if g.chance(0.9) else None,
                     g.rng.choices(("لا يوجد", "سابقة مرورية", "سابقة جنائية", "قيد التحقق"), weights=(85, 9, 2, 4), k=1)[0],
                     f"https://hr.qafila.example/drv/{g.uuid()}.png" if g.chance(0.7) else None,
                     money(g.rng.randrange(2500, 6500, 50) * 100),
                     d(g.date_between(AS_OF - timedelta(days=200), AS_OF + timedelta(days=1500)))])
    db.emit(dr, drow)
    db.restrict(dr, "special_category", sum(1 for r in drow if r[6]),
                "Fingerprint templates and criminal-background results: sensitive data, strictly HR/security use.",
                "قوالب البصمة ونتائج فحص السوابق: بيانات حساسة للاستخدام الأمني والموارد البشرية فقط.",
                "PDPL Art. 1(11) biometric and criminal data", column="bio_tmpl")

    vh = db.add(Table(
        "ops", "tbl_veh", "Fleet vehicles", "مركبات الأسطول", "Operations",
        [
            C("veh_id", "integer", "internal_reference", "abbreviated", "Vehicle ID", "رقم المركبة", nn=True),
            C("plate_no", "varchar(16)", "internal_reference", "abbreviated", "Plate (company fleet)", "اللوحة"),
            C("mdl", "varchar(30)", "internal_reference", "cryptic", "Model", "الطراز"),
            C("yr", "smallint", "internal_reference", "cryptic", "Model year", "سنة الصنع"),
            C("drv_id", "integer", "employee_id", "abbreviated", "Assigned driver", "السائق"),
        ],
        pk=("veh_id",),
        fks=[fk("drv_id", "ops.tbl_drv", "drv_id", declared=False)],
        defects=[D("orphan_fk", "drv_id", 0.03, start=len(drow) + 500)],
    ))
    vrow = []
    for i in range(1, db.n(220, 8) + 1):
        vrow.append([i, f"{g.choice('ABDEGHJKLNRSTUVXZ')}{g.choice('ABDEGHJKLNRSTUVXZ')}{g.choice('ABDEGHJKLNRSTUVXZ')} {g.digits(4)}",
                     g.choice(("Isuzu NPR", "Hyundai H100", "Toyota Hiace", "Mitsubishi Canter")), g.rng.randint(2016, 2026),
                     g.rng.randint(1, len(drow))])
    veh_drv = {r[0]: r[4] for r in vrow}  # clean copy: the orphan defect rewrites tbl_veh.drv_id
    db.emit(vh, vrow)

    gp = db.add(Table(
        "ops", "gps_ping", "Vehicle GPS pings", "نقاط GPS للمركبات", "Operations",
        [
            C("ping_id", "bigint", "internal_reference", "abbreviated", "Ping ID", "رقم النقطة", nn=True),
            C("veh_id", "integer", "internal_reference", "abbreviated", "Vehicle", "المركبة", nn=True),
            C("drv_id", "integer", "employee_id", "abbreviated", "Driver", "السائق"),
            C("lt", "numeric(9,6)", "geolocation", "cryptic", "Latitude", "خط العرض"),
            C("lg", "numeric(9,6)", "geolocation", "cryptic", "Longitude", "خط الطول"),
            C("spd", "smallint", "internal_reference", "cryptic", "Speed", "السرعة"),
            C("ts", "timestamp", "timestamp", "cryptic", "Time", "الوقت"),
        ],
        pk=("ping_id",),
        fks=[fk("veh_id", "ops.tbl_veh", "veh_id")],
        defects=[D("out_of_range", None, 0.003, columns=["lt", "lg"], values=[["0.000000", "0.000000"]])],
    ))
    prow = []
    for i in range(1, db.n(40000, 100) + 1):
        vid = g.rng.randint(1, len(vrow))
        drv = veh_drv[vid]
        city = drivers[drv - 1].address.city
        la, ln = g.latlng(city, 0.1)
        prow.append([i, vid, drv, f"{la:.6f}", f"{ln:.6f}", g.rng.randint(0, 120),
                     recent_ts(g, datetime(2026, 9, 1)).isoformat(" ")])
    db.emit(gp, prow)

    sh = db.add(Table(
        "ops", "tbl_ship", "Shipments with consignee details", "الشحنات مع بيانات المستلم", "Operations",
        [
            C("shp_no", "integer", "internal_reference", "abbreviated", "Shipment number", "رقم الشحنة", nn=True),
            C("c_id", "integer", "company_identifier", "cryptic", "Shipper", "الشاحن", nn=True),
            C("cnee_nm", "varchar(120)", "full_name", "abbreviated", "Consignee name", "اسم المستلم"),
            C("cnee_ph", "varchar(20)", "phone", "abbreviated", "Consignee phone", "جوال المستلم"),
            C("cnee_addr", "text", "national_address", "abbreviated", "Consignee national address", "العنوان الوطني للمستلم"),
            C("cnee_sa", "varchar(8)", "national_address", "abbreviated", "Consignee short address", "العنوان المختصر"),
            C("ref1", "varchar(12)", "national_id", "misleading", "Consignee national ID (high-value COD)", "هوية المستلم (شحنات الدفع عند الاستلام)"),
            C("cod_amt", "numeric(10,2)", "transaction_amount", "abbreviated", "Cash on delivery amount", "مبلغ الدفع عند الاستلام"),
            C("wt_kg", "numeric(6,2)", "internal_reference", "abbreviated", "Weight kg", "الوزن"),
            C("note", "varchar(200)", "free_text_personal", "free_text", "Delivery note", "ملاحظة التوصيل",
              contains=("full_name", "phone", "national_id", "national_address")),
            C("memo", "varchar(40)", "iban", "misleading", "Shipper payout IBAN for COD remittance (stored in 'memo')",
              "آيبان تحويل مبالغ الدفع عند الاستلام (مخزن في حقل مذكرة)",
              override={"pdpl": "non_personal", "flags": [], "ndmo": "confidential", "identifier": "none",
                        "reason": "Account of the (company) shipper, not of a natural person"}),
            C("crt_dt", "timestamp", "timestamp", "abbreviated", "Created", "تاريخ الإنشاء"),
            C("sts", "varchar(6)", "internal_reference", "cryptic", "Status", "الحالة"),
        ],
        pk=("shp_no",),
        fks=[fk("c_id", "ops.tbl_cust", "c_id")],
        defects=[D("inconsistent_format", "cnee_ph", 0.15, fmt="phone"), D("null", "cnee_ph", 0.02),
                 D("invalid_checksum", "ref1", 0.02)],
    ))
    shrow = []
    ship_meta = []
    payout = {c[0]: g.iban() for c in crow}
    for i in range(1, db.n(25000, 100) + 1):
        c = g.choice(crow)
        p = g.person(saudi_share=0.7)
        cod = g.chance(0.35)
        hi = cod and g.chance(0.3)
        t = recent_ts(g, datetime(2024, 1, 1))
        note = None
        if g.chance(0.3):
            note, ents = compose(g.choice(LOGISTICS_NOTES)[1], person_slots(g, p))
            db.annotate(sh, "note", 100000 + i, ents)
        shrow.append([100000 + i, c[0], p.full_ar if g.chance(0.6) else p.full_en, p.mobile, p.address.full_ar(),
                      p.address.short_address, p.id_number if (hi and p.is_saudi) else None,
                      money(g.rng.randrange(50_00, 5000_00)) if cod else None, f"{g.rng.uniform(0.2, 30):.2f}", note,
                      payout[c[0]] if cod else None, t.isoformat(" "),
                      g.choice(("DLV", "DLV", "DLV", "RTO", "OFD", "NEW"))])
        ship_meta.append((100000 + i, p, t))
    db.emit(sh, shrow)

    pod = db.add(Table(
        "ops", "pod", "Proof of delivery", "إثبات التسليم", "Operations",
        [
            C("pod_id", "integer", "internal_reference", "abbreviated", "POD ID", "رقم الإثبات", nn=True),
            C("shp_no", "integer", "internal_reference", "abbreviated", "Shipment", "الشحنة", nn=True),
            C("rcv_nm", "varchar(120)", "full_name", "abbreviated", "Received by", "اسم المستلم"),
            C("rcv_id", "varchar(10)", "national_id", "abbreviated", "Receiver ID number", "رقم هوية المستلم", contains=("iqama_number",)),
            C("pod_photo", "varchar(200)", "photo", "abbreviated", "Photo of receiver with parcel", "صورة المستلم مع الشحنة"),
            C("dlv_ts", "timestamp", "timestamp", "abbreviated", "Delivered at", "وقت التسليم"),
            C("lat", "numeric(9,6)", "geolocation", "clear", "Delivery latitude", "خط العرض"),
            C("lng", "numeric(9,6)", "geolocation", "clear", "Delivery longitude", "خط الطول"),
        ],
        pk=("pod_id",),
        fks=[fk("shp_no", "ops.tbl_ship", "shp_no")],
    ))
    porow = []
    for (sno, p, t) in ship_meta:
        if not g.chance(0.6):
            continue
        porow.append([len(porow) + 1, sno, p.full_ar, p.id_number if g.chance(0.3) else None,
                      f"https://pod.qafila.example/{g.uuid()}.jpg" if g.chance(0.5) else None,
                      after(g, t, 60 * 6, 60 * 72).isoformat(" "),
                      f"{p.address.lat:.6f}", f"{p.address.lng:.6f}"])
    db.emit(pod, porow)

    edi = db.add(Table(
        "edi", "inbound_raw", "Inbound EDI manifest lines from marketplaces (as received)", "سطور بيانات الشحن الواردة من المنصات كما هي",
        "Integration",
        [
            C("f01", "bigint", "internal_reference", "cryptic", "Message ID", "رقم الرسالة", nn=True),
            C("f02", "varchar(10)", "company_identifier", "cryptic", "Shipper CR", "السجل التجاري للشاحن"),
            C("f03", "varchar(120)", "full_name", "cryptic", "Consignee name", "اسم المستلم"),
            C("f04", "varchar(20)", "phone", "cryptic", "Consignee phone", "جوال المستلم"),
            C("f05", "varchar(200)", "national_address", "cryptic", "Consignee address", "عنوان المستلم"),
            C("f06", "varchar(10)", "national_id", "cryptic", "Consignee ID", "هوية المستلم", contains=("iqama_number",)),
            C("f07", "varchar(12)", "transaction_amount", "cryptic", "Declared value", "القيمة المصرح بها"),
            C("f08", "varchar(20)", "timestamp", "cryptic", "Order date (text)", "تاريخ الطلب (نص)"),
            C("f09", "jsonb", "purchase_history", "json", "Order lines + buyer block (JSON)", "بنود الطلب وبيانات المشتري",
              contains=("full_name", "email", "phone")),
            C("f10", "varchar(120)", "email", "cryptic", "Consignee e-mail", "بريد المستلم"),
        ],
        pk=("f01",),
        defects=[D("mixed_date_format", "f08", 0.3), D("inconsistent_format", "f04", 0.2, fmt="phone")],
    ))
    erow = []
    items = ("Phone case", "عطر", "Running shoes", "قهوة مختصة", "Vitamin C", "Baby bottle", "كتاب", "Blood pressure monitor")
    for i in range(1, db.n(8000, 30) + 1):
        c = g.choice(crow)
        p = g.person(saudi_share=0.7)
        lines = [{"sku": f"SKU-{g.digits(6)}", "name": g.choice(items), "qty": g.rng.randint(1, 3)} for _ in range(g.rng.randint(1, 3))]
        erow.append([9_000_000 + i, c[2], p.full_en, p.mobile, p.address.full_en(), p.id_number if g.chance(0.4) else None,
                     money(g.rng.randrange(20_00, 3000_00)), d(g.date_between(date(2025, 1, 1), AS_OF)),
                     {"lines": lines, "buyer": {"name": p.full_en, "email": p.email, "phone": p.mobile_intl}}, p.email])
    db.emit(edi, erow)

    hr = db.add(Table(
        "hr", "emp", "Office staff", "موظفو المكاتب", "Human Resources",
        [
            C("emp_no", "integer", "employee_id", "abbreviated", "Employee number", "الرقم الوظيفي", nn=True),
            C("nm_ar", "varchar(120)", "full_name", "abbreviated", "Name (Arabic)", "الاسم"),
            C("nid", "varchar(10)", "national_id", "abbreviated", "National ID", "الهوية"),
            C("iqm", "varchar(10)", "iqama_number", "abbreviated", "Iqama", "الإقامة"),
            C("mob", "varchar(20)", "phone", "abbreviated", "Mobile", "الجوال"),
            C("iban", "varchar(34)", "iban", "clear", "Salary IBAN", "آيبان الراتب"),
            C("sal", "numeric(10,2)", "salary_income", "cryptic", "Salary", "الراتب"),
            C("grd", "varchar(4)", "job_info", "cryptic", "Grade", "المرتبة"),
            C("dob", "date", "date_of_birth", "abbreviated", "Date of birth", "تاريخ الميلاد"),
            C("mar_sts", "varchar(10)", "marital_status", "abbreviated", "Marital status", "الحالة الاجتماعية"),
            C("dep_cnt", "smallint", "family_member", "abbreviated", "Number of dependants", "عدد التابعين"),
        ],
        pk=("emp_no",),
        defects=[D("invalid_checksum", "iban", 0.02, validator="iban")],
    ))
    hrow = []
    for i in range(1, db.n(250, 10) + 1):
        p = g.person(saudi_share=0.55, min_age=22, max_age=60)
        hrow.append([500 + i, p.full_ar, p.id_number if p.is_saudi else None, None if p.is_saudi else p.id_number, p.mobile,
                     g.iban(), money(g.rng.randrange(4000, 30000, 250) * 100), f"G{g.rng.randint(1, 12)}", d(p.dob), p.marital,
                     g.rng.randint(0, 6) if p.marital == "married" else 0])
    db.emit(hr, hrow)
