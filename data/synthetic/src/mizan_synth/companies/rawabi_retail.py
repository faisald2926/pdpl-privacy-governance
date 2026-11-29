"""Rawabi Retail (روابي للتجزئة): the live demo company, an omnichannel retailer.

Everything here is fictional. The schema mixes clean modern tables with the
mess a real retailer accumulates: abbreviations, misleading column names, an
Arabic-named legacy import, a "bad practice" card log, JSON blobs and free text.
"""

from __future__ import annotations

import itertools
from collections import defaultdict
from datetime import date, datetime, timedelta

from ..database import Database, DbMeta
from ..gen import NAT_BY_CODE, Person
from ..model import C, D, Table, fk
from ..reference import catalog as K
from ..reference import places as P
from ..text import (
    DELIVERY_INSTRUCTIONS,
    PERFORMANCE_COMMENTS,
    RETAIL_TICKETS,
    RETURN_REASONS,
    SICK_LEAVE_REASONS,
    compose,
)
from ._common import AS_OF, AS_OF_TS, after, argon_hash, d, money, person_slots, recent_ts, to_hijri, ts

META = DbMeta(
    name="rawabi_retail",
    company_en="Rawabi Retail Co.",
    company_ar="شركة روابي للتجزئة",
    sector="retail",
    split="train",
    description_en=(
        "Fictional omnichannel retailer (stores, web, mobile app, home delivery) with loyalty, marketing, "
        "customer support, HR and finance systems. The platform's live demo database."
    ),
    description_ar=(
        "شركة تجزئة وهمية متعددة القنوات (فروع، موقع، تطبيق، توصيل) لديها أنظمة ولاء وتسويق ودعم عملاء "
        "وموارد بشرية ومالية. قاعدة البيانات التجريبية الحية للمنصة."
    ),
    schema_owners={
        "catalog": ("E-commerce", "التجارة الإلكترونية"),
        "crm": ("Customer Experience", "تجربة العملاء"),
        "sales": ("Sales Operations", "عمليات المبيعات"),
        "loyalty": ("Loyalty Programme", "برنامج الولاء"),
        "app": ("Digital Channels", "القنوات الرقمية"),
        "delivery": ("Delivery Operations", "عمليات التوصيل"),
        "support": ("Customer Care", "خدمة العملاء"),
        "marketing": ("Marketing", "التسويق"),
        "hr": ("Human Resources", "الموارد البشرية"),
        "finance": ("Finance", "المالية"),
        "legacy": ("IT (unowned legacy)", "تقنية المعلومات (بيانات قديمة بلا مالك)"),
    },
)

WORK_DOMAIN = "rawabi-retail.example"
CDN = "https://cdn.rawabi-retail.example"

STORE_HOSPITALS = (
    "مستشفى الحياة الأهلي",
    "مجمع النخبة الطبي",
    "Al Noor Specialist Hospital",
    "مستشفى المدينة العام",
    "Care Plus Medical Center",
    "مركز الرعاية الأولية - حي الروضة",
)

RELIGIONS = {"muslim": ("مسلم", "Islam"), "christian": ("مسيحي", "Christianity"), "hindu": ("هندوسي", "Hinduism")}


def build(db: Database) -> None:
    st: dict = {}
    _hr(db, st)
    _catalog(db, st)
    _crm(db, st)
    _sales(db, st)
    _loyalty(db, st)
    _app(db, st)
    _delivery(db, st)
    _support(db, st)
    _marketing(db, st)
    _finance(db, st)
    _legacy(db, st)


# ---------------------------------------------------------------- HR
def _hr(db: Database, st: dict) -> None:
    g = db.gen("hr")
    deps = db.add(Table(
        "hr", "departments", "Organisation departments", "إدارات الشركة", "Human Resources",
        [
            C("dept_id", "integer", "internal_reference", "clear", "Department ID", "رقم الإدارة", nn=True),
            C("dept_code", "varchar(4)", "internal_reference", "clear", "Department code", "رمز الإدارة", nn=True),
            C("name_en", "varchar(60)", "public_info", "clear", "Department name (English)", "اسم الإدارة بالإنجليزية", nn=True),
            C("name_ar", "varchar(60)", "public_info", "clear", "Department name (Arabic)", "اسم الإدارة بالعربية", nn=True),
            C("cost_center", "varchar(10)", "internal_reference", "clear", "Cost centre", "مركز التكلفة"),
            C("head_emp_id", "integer", "employee_id", "clear", "Department head (employee)", "رئيس الإدارة (موظف)"),
        ],
        pk=("dept_id",),
        fks=[fk("head_emp_id", "hr.employees", "emp_id", declared=False)],
    ))
    n_emp = db.n(650, 40)
    titles = K.JOB_TITLES
    title_w = [float(t[7]) for t in titles]
    dept_index = {code: i + 1 for i, (code, _, _) in enumerate(K.DEPARTMENTS)}

    emps = db.add(Table(
        "hr", "employees", "Employee master record", "السجل الرئيسي للموظفين", "Human Resources",
        [
            C("emp_id", "integer", "employee_id", "clear", "Employee internal ID", "المعرّف الداخلي للموظف", nn=True),
            C("employee_no", "varchar(10)", "employee_id", "clear", "Employee number", "الرقم الوظيفي", nn=True),
            C("first_name_ar", "varchar(40)", "name_part", "clear", "First name (Arabic)", "الاسم الأول", nn=True),
            C("father_name_ar", "varchar(40)", "name_part", "clear", "Father's name (Arabic)", "اسم الأب"),
            C("family_name_ar", "varchar(40)", "name_part", "clear", "Family name (Arabic)", "اسم العائلة", nn=True),
            C("full_name_en", "varchar(120)", "full_name", "clear", "Full name (English)", "الاسم الكامل بالإنجليزية", nn=True),
            C("gender", "char(1)", "gender", "clear", "Gender (M/F)", "الجنس", nn=True),
            C("date_of_birth", "date", "date_of_birth", "clear", "Date of birth", "تاريخ الميلاد"),
            C("nationality", "varchar(2)", "nationality", "clear", "Nationality (ISO code)", "الجنسية", nn=True),
            C("national_id", "varchar(10)", "national_id", "clear", "Saudi national ID (citizens)", "رقم الهوية الوطنية (للمواطنين)"),
            C("emp_iqm", "varchar(10)", "iqama_number", "abbreviated", "Iqama number (residents)", "رقم الإقامة (للمقيمين)"),
            C("passport_no", "varchar(12)", "passport_number", "clear", "Passport number (residents)", "رقم الجواز"),
            C("border_no", "varchar(10)", "border_number", "clear", "Border number (new arrivals)", "رقم الحدود (للقادمين الجدد)"),
            C("hire_date", "date", "timestamp", "clear", "Hire date", "تاريخ التعيين", nn=True),
            C("job_title", "varchar(60)", "job_info", "clear", "Job title", "المسمى الوظيفي", nn=True),
            C("grade", "smallint", "job_info", "clear", "Job grade", "المرتبة الوظيفية"),
            C("dept_id", "integer", "job_info", "clear", "Department", "الإدارة", nn=True),
            C("manager_emp_id", "integer", "employee_id", "clear", "Line manager (employee)", "المدير المباشر"),
            C("basic_salary", "numeric(10,2)", "salary_income", "clear", "Monthly basic salary (SAR)", "الراتب الأساسي الشهري", nn=True),
            C("housing_allowance", "numeric(10,2)", "salary_income", "clear", "Monthly housing allowance (SAR)", "بدل السكن الشهري"),
            C("iban", "varchar(34)", "iban", "clear", "Salary IBAN", "آيبان الراتب"),
            C("mobile", "varchar(20)", "phone", "clear", "Mobile number", "رقم الجوال"),
            C("work_email", "varchar(120)", "email", "clear", "Work e-mail", "البريد الإلكتروني للعمل"),
            C("personal_email", "varchar(120)", "email", "clear", "Personal e-mail", "البريد الإلكتروني الشخصي"),
            C("marital_status", "varchar(10)", "marital_status", "clear", "Marital status", "الحالة الاجتماعية"),
            C("blood_group", "varchar(3)", "blood_type", "clear", "Blood group", "فصيلة الدم"),
            C("religion", "varchar(20)", "religion_or_belief", "clear", "Religion", "الديانة"),
            C("status", "varchar(12)", "internal_reference", "clear", "Employment status", "حالة التوظيف", nn=True),
            C("termination_date", "date", "timestamp", "clear", "Termination date", "تاريخ انتهاء الخدمة"),
            C("emergency_contact", "jsonb", "family_member", "json", "Emergency contact (name, relation, phone)",
              "جهة اتصال الطوارئ (الاسم، القرابة، الجوال)", contains=("full_name", "phone")),
        ],
        pk=("emp_id",),
        fks=[fk("dept_id", "hr.departments", "dept_id"), fk("manager_emp_id", "hr.employees", "emp_id")],
        defects=[
            D("null", "iban", 0.015),
            D("invalid_checksum", "iban", 0.01, validator="iban"),
            D("invalid_checksum", "national_id", 0.01),
            D("out_of_range", "date_of_birth", 0.006, values=["1899-01-01", "2026-12-01", "2031-01-15"]),
            D("inconsistent_format", "mobile", 0.08, fmt="phone_local"),
        ],
        csv_export="rawabi_hr_employees.csv",
    ))
    from ..reference.health import BLOOD_TYPES, BLOOD_W

    rows = []
    people: list[Person] = []
    by_dept: dict[int, list[int]] = defaultdict(list)
    grade_of: dict[int, int] = {}
    for i in range(1, n_emp + 1):
        t = g.rng.choices(titles, weights=title_w, k=1)[0]
        dept_code, t_ar, t_en, glo, ghi, slo, shi, _ = t
        gender = "F" if g.chance(0.33 if dept_code != "DLV" else 0.05) else "M"
        p = g.person(gender=gender, saudi_share=0.45 if dept_code in ("STR", "SCM", "CSV") else 0.6, min_age=21, max_age=60,
                     email_domain=None)
        people.append(p)
        dept_id = dept_index[dept_code]
        grade = g.rng.randint(int(glo), int(ghi))
        grade_of[i] = grade
        by_dept[dept_id].append(i)
        hire = g.date_between(max(date(2008, 1, 1), p.dob + timedelta(days=21 * 365)), AS_OF - timedelta(days=20))
        basic = g.rng.randrange(int(slo), int(shi) + 1, 250) * 100
        status = "terminated" if g.chance(0.1) else "active"
        term = d(g.date_between(hire + timedelta(days=60), AS_OF)) if status == "terminated" and hire < AS_OF - timedelta(days=90) else None
        if term is None:
            status = "active"
        NAT_BY_CODE[p.nationality][3]
        religion = "muslim"
        if p.nationality == "PH":
            religion = "christian" if g.chance(0.85) else "muslim"
        elif p.nationality == "IN":
            religion = g.rng.choices(("hindu", "muslim", "christian"), weights=(45, 40, 15), k=1)[0]
        rel_ar, rel_en = RELIGIONS[religion]
        recent = (AS_OF - hire).days < 90
        ec = g.contact(nationality=p.nationality)
        relation = g.choice((("زوجة", "wife"), ("أخ", "brother"), ("أب", "father"), ("أم", "mother")))
        rows.append([
            i,
            f"E{10000 + i}",
            p.first_ar,
            p.father_ar,
            p.family_ar,
            p.full_en,
            p.gender,
            d(p.dob),
            p.nationality,
            p.id_number if p.is_saudi else None,
            None if p.is_saudi else p.id_number,
            None if p.is_saudi else g.passport(p.nationality),
            (g.choice("34") + g.digits(9)) if (recent and not p.is_saudi and g.chance(0.6)) else None,
            d(hire),
            t_en if g.chance(0.6) else t_ar,
            grade,
            dept_id,
            None,  # manager filled below
            money(basic),
            money(basic // 4) if g.chance(0.9) else None,
            g.iban(),
            p.mobile_intl,
            f"{p.first_en.lower().replace(' ', '')}.{p.family_en.lower().replace('al-', '').replace(' ', '')}{i}@{WORK_DOMAIN}",
            p.email if g.chance(0.55) else None,
            p.marital,
            g.rng.choices(BLOOD_TYPES, weights=BLOOD_W, k=1)[0] if g.chance(0.7) else None,
            (rel_ar if g.chance(0.5) else rel_en) if g.chance(0.8) else None,
            status,
            term,
            {"name": ec.full_ar, "relation": relation[g.rng.randrange(2)], "phone": ec.mobile} if g.chance(0.75) else None,
        ])
    # managers: highest grade in each department heads it; others report to someone more senior in the dept
    heads = {}
    for dept_id, ids in by_dept.items():
        ids_sorted = sorted(ids, key=lambda e: (-grade_of[e], e))
        heads[dept_id] = ids_sorted[0]
        seniors = ids_sorted[: max(1, len(ids_sorted) // 8)]
        for e in ids:
            if e != heads[dept_id]:
                rows[e - 1][17] = g.choice(seniors) if e not in seniors else heads[dept_id]
    clean_iban = [r[20] for r in rows]  # payroll copies the clean value; defects only hit hr.employees
    db.emit(emps, rows)
    dep_rows = []
    for i, (code, ar, en) in enumerate(K.DEPARTMENTS, start=1):
        dep_rows.append([i, code, en, ar, f"CC-{100 + i * 10}", heads.get(i)])
    db.emit(deps, dep_rows)

    st["employees"] = people
    st["emp_rows"] = rows
    st["emp_by_dept"] = by_dept
    st["n_emp"] = n_emp

    # dependants (transliterated column names)
    dep_t = db.add(Table(
        "hr", "dependants", "Employee dependants (family members on iqama / medical insurance)",
        "التابعون للموظفين (أفراد الأسرة على الإقامة / التأمين الطبي)", "Human Resources",
        [
            C("dependant_id", "integer", "internal_reference", "clear", "Dependant row ID", "رقم السجل", nn=True),
            C("emp_id", "integer", "employee_id", "clear", "Employee", "الموظف", nn=True),
            C("ism_altabi", "varchar(120)", "family_member", "transliterated", "Dependant's full name", "اسم التابع", nn=True),
            C("silat_alqaraba", "varchar(10)", "family_member", "transliterated", "Relationship to employee", "صلة القرابة", nn=True),
            C("tarikh_almilad", "date", "date_of_birth", "transliterated", "Dependant's date of birth", "تاريخ ميلاد التابع"),
            C("raqam_aliqama", "varchar(10)", "iqama_number", "transliterated", "Dependant's iqama number", "رقم إقامة التابع"),
            C("qasir", "boolean", "minor_indicator", "transliterated", "Dependant is a minor", "التابع قاصر"),
            C("fiat_altamin", "varchar(2)", "insurance_policy", "transliterated", "Medical insurance class", "فئة التأمين الطبي"),
        ],
        pk=("dependant_id",),
        fks=[fk("emp_id", "hr.employees", "emp_id")],
    ))
    drows = []
    did = 0
    for e, p in enumerate(people, start=1):
        if p.marital != "married" or not g.chance(0.8):
            continue
        spouse = g.person(gender="F" if p.gender == "M" else "M", nationality=p.nationality, min_age=20, max_age=55,
                          family=(p.family_ar, p.family_en) if p.is_saudi else None)
        members = [(spouse, "زوجة" if p.gender == "M" else "زوج")]
        for _ in range(g.rng.choice((0, 1, 1, 2, 2, 3, 4))):
            c = g.child_of(p, max_age=20)
            members.append((c, "ابن" if c.gender == "M" else "ابنة"))
        cls = g.choice(("A", "B", "C"))
        for m, rel in members:
            did += 1
            drows.append([
                did, e, m.full_ar, rel, d(m.dob),
                None if p.is_saudi else g.iqama(),
                m.age() < 18,
                cls,
            ])
    db.emit(dep_t, drows)

    # sick leave (health data)
    sl = db.add(Table(
        "hr", "sick_leaves", "Sick leave records with medical reason", "سجلات الإجازات المرضية مع السبب الطبي", "Human Resources",
        [
            C("leave_id", "integer", "internal_reference", "clear", "Leave ID", "رقم الإجازة", nn=True),
            C("emp_id", "integer", "employee_id", "clear", "Employee", "الموظف", nn=True),
            C("start_date", "date", "timestamp", "clear", "Leave start", "بداية الإجازة", nn=True),
            C("end_date", "date", "timestamp", "clear", "Leave end", "نهاية الإجازة", nn=True),
            C("days", "smallint", "sick_leave", "clear", "Number of sick days", "عدد أيام الإجازة المرضية"),
            C("reason", "varchar(200)", "sick_leave", "clear", "Medical reason", "السبب الطبي"),
            C("medical_report_no", "varchar(20)", "sick_leave", "clear", "Sick-leave report number", "رقم تقرير الإجازة المرضية"),
            C("issuing_facility", "varchar(80)", "sick_leave", "clear", "Issuing hospital / clinic", "المنشأة الصحية المصدرة"),
            C("approved_by", "integer", "employee_id", "clear", "Approved by (employee)", "معتمد من (موظف)"),
        ],
        pk=("leave_id",),
        fks=[fk("emp_id", "hr.employees", "emp_id"), fk("approved_by", "hr.employees", "emp_id", declared=False)],
    ))
    srows = []
    for i in range(1, db.n(1500, 20) + 1):
        e = g.rng.randint(1, n_emp)
        start = g.date_between(date(2023, 1, 1), AS_OF - timedelta(days=3))
        days = g.rng.choice((1, 1, 2, 2, 3, 3, 5, 7, 14))
        r_ar, r_en = g.choice(SICK_LEAVE_REASONS)
        srows.append([
            i, e, d(start), d(start + timedelta(days=days - 1)), days,
            r_ar if g.chance(0.6) else r_en,
            "PSL" + g.digits(11),
            g.choice(STORE_HOSPITALS),
            rows[e - 1][17] or heads[rows[e - 1][16]],
        ])
    db.emit(sl, srows)
    db.restrict(sl, "purpose_limited", len(srows),
                "Health data: usable only by HR for leave administration; never for analytics or performance.",
                "بيانات صحية: تستخدم فقط من الموارد البشرية لإدارة الإجازات، ولا تستخدم للتحليلات أو تقييم الأداء.",
                "PDPL Art. 1(11) sensitive data; purpose limitation")

    # payroll
    pay = db.add(Table(
        "hr", "payroll", "Monthly payroll lines", "مسيرات الرواتب الشهرية", "Finance / Human Resources",
        [
            C("payroll_id", "integer", "internal_reference", "clear", "Payroll line ID", "رقم سطر المسير", nn=True),
            C("emp_id", "integer", "employee_id", "clear", "Employee", "الموظف", nn=True),
            C("period", "char(7)", "timestamp", "clear", "Payroll month (YYYY-MM)", "شهر المسير", nn=True),
            C("gross_pay", "numeric(10,2)", "salary_income", "clear", "Gross pay (SAR)", "إجمالي الراتب", nn=True),
            C("gosi_deduction", "numeric(10,2)", "salary_income", "abbreviated", "GOSI social-insurance deduction", "استقطاع التأمينات الاجتماعية"),
            C("other_deductions", "numeric(10,2)", "salary_income", "clear", "Other deductions (loans, penalties)", "استقطاعات أخرى"),
            C("net_pay", "numeric(10,2)", "salary_income", "clear", "Net pay (SAR)", "صافي الراتب", nn=True),
            C("iban", "varchar(34)", "iban", "clear", "IBAN paid to", "الآيبان المحول إليه"),
            C("paid_on", "date", "timestamp", "clear", "Payment date", "تاريخ الصرف"),
        ],
        pk=("payroll_id",),
        fks=[fk("emp_id", "hr.employees", "emp_id")],
    ))
    prow = []
    pid = 0
    months = [(AS_OF.year - (1 if m > AS_OF.month else 0), m) for m in range(1, 13)]
    months.sort()
    for e, r in enumerate(rows, start=1):
        basic = int(r[18].replace(".", ""))
        housing = int(r[19].replace(".", "")) if r[19] else 0
        hire = date.fromisoformat(r[13])
        for (y, m) in months:
            if date(y, m, 27) < hire or (r[28] and date(y, m, 1) > date.fromisoformat(r[28])):
                continue
            pid += 1
            gross = basic + housing + (g.rng.randrange(0, 150000, 500) if g.chance(0.15) else 0)
            gosi = round((basic + housing) * 0.0975) if r[8] == "SA" else 0
            other = g.rng.randrange(0, 200000, 1000) if g.chance(0.08) else 0
            prow.append([pid, e, f"{y:04d}-{m:02d}", money(gross), money(gosi), money(other), money(gross - gosi - other),
                         clean_iban[e - 1], d(date(y, m, 27))])
    db.emit(pay, prow)

    perf = db.add(Table(
        "hr", "performance_reviews", "Annual performance reviews and disciplinary notes", "تقييمات الأداء السنوية والملاحظات التأديبية",
        "Human Resources",
        [
            C("review_id", "integer", "internal_reference", "clear", "Review ID", "رقم التقييم", nn=True),
            C("emp_id", "integer", "employee_id", "clear", "Employee", "الموظف", nn=True),
            C("review_year", "smallint", "timestamp", "clear", "Review year", "سنة التقييم", nn=True),
            C("rating", "smallint", "performance_or_discipline", "clear", "Rating 1-5", "التقدير من ١ إلى ٥"),
            C("comments", "text", "performance_or_discipline", "clear", "Reviewer comments", "ملاحظات المقيّم"),
            C("disciplinary_action", "varchar(120)", "performance_or_discipline", "clear", "Disciplinary action", "الإجراء التأديبي"),
            C("reviewer_emp_id", "integer", "employee_id", "clear", "Reviewer (employee)", "المقيّم (موظف)"),
        ],
        pk=("review_id",),
        fks=[fk("emp_id", "hr.employees", "emp_id"), fk("reviewer_emp_id", "hr.employees", "emp_id", declared=False)],
        defects=[D("out_of_range", "rating", 0.01, values=[0, 7, 9])],
    ))
    rrows = []
    rid = 0
    for e, r in enumerate(rows, start=1):
        hire = date.fromisoformat(r[13])
        for y in (2023, 2024, 2025):
            if hire.year >= y:
                continue
            rid += 1
            rating = g.rng.choices((1, 2, 3, 4, 5), weights=(3, 8, 40, 35, 14), k=1)[0]
            c_ar, c_en = g.choice(PERFORMANCE_COMMENTS)
            disc = None
            if rating <= 2 and g.chance(0.5):
                disc = g.choice(("إنذار كتابي", "خصم يومين", "Final written warning", "Suspension 3 days"))
            rrows.append([rid, e, y, rating, c_ar if g.chance(0.6) else c_en, disc, r[17] or heads[r[16]]])
    db.emit(perf, rrows)


# ---------------------------------------------------------------- catalog
def _catalog(db: Database, st: dict) -> None:
    g = db.gen("catalog")
    cats = db.add(Table(
        "catalog", "categories", "Product categories (published on the website)", "تصنيفات المنتجات (منشورة في الموقع)",
        "E-commerce",
        [
            C("category_id", "integer", "product_catalog", "clear", "Category ID", "رقم التصنيف", nn=True),
            C("parent_id", "integer", "product_catalog", "clear", "Parent category", "التصنيف الأب"),
            C("code", "varchar(12)", "product_catalog", "clear", "Category code", "رمز التصنيف", nn=True),
            C("name_en", "varchar(80)", "product_catalog", "clear", "Category name (English)", "اسم التصنيف بالإنجليزية", nn=True),
            C("name_ar", "varchar(80)", "product_catalog", "clear", "Category name (Arabic)", "اسم التصنيف بالعربية", nn=True),
        ],
        pk=("category_id",),
        fks=[fk("parent_id", "catalog.categories", "category_id")],
    ))
    crow = []
    leaf: list[tuple[int, str, str, str, int, int]] = []
    cid = 0
    for code, ar, en, items in K.CATEGORIES:
        cid += 1
        top = cid
        crow.append([top, None, code, en, ar])
        for j, (iar, ien, lo, hi) in enumerate(items, start=1):
            cid += 1
            crow.append([cid, top, f"{code}-{j:02d}", ien, iar])
            leaf.append((cid, code, iar, ien, lo, hi))
    db.emit(cats, crow)

    prods = db.add(Table(
        "catalog", "products", "Product catalogue and list prices (public)", "كتالوج المنتجات والأسعار (عام)", "E-commerce",
        [
            C("product_id", "integer", "product_catalog", "clear", "Product ID", "رقم المنتج", nn=True),
            C("sku", "varchar(20)", "product_catalog", "clear", "Stock keeping unit", "رمز الصنف", nn=True, unique=True),
            C("barcode", "varchar(13)", "product_catalog", "clear", "EAN-13 barcode", "الباركود"),
            C("name_en", "varchar(120)", "product_catalog", "clear", "Product name (English)", "اسم المنتج بالإنجليزية", nn=True),
            C("name_ar", "varchar(120)", "product_catalog", "clear", "Product name (Arabic)", "اسم المنتج بالعربية", nn=True),
            C("category_id", "integer", "product_catalog", "clear", "Category", "التصنيف", nn=True),
            C("brand", "varchar(40)", "product_catalog", "clear", "Brand", "العلامة التجارية"),
            C("unit_price", "numeric(10,2)", "product_catalog", "clear", "List price incl. VAT (SAR)", "سعر البيع شامل الضريبة", nn=True),
            C("vat_rate", "numeric(4,2)", "product_catalog", "clear", "VAT rate %", "نسبة ضريبة القيمة المضافة", nn=True),
            C("is_active", "boolean", "product_catalog", "clear", "Listed for sale", "معروض للبيع", nn=True),
            C("launched_on", "date", "timestamp", "clear", "Launch date", "تاريخ الطرح"),
            C("description_en", "text", "public_info", "clear", "Marketing description", "الوصف التسويقي"),
            C("specs", "jsonb", "product_catalog", "json", "Technical specification (JSON)", "المواصفات الفنية"),
        ],
        pk=("product_id",),
        fks=[fk("category_id", "catalog.categories", "category_id")],
    ))
    prow = []
    pid = 0
    prices: list[int] = []
    for (cid, code, iar, ien, lo, hi) in leaf:
        for _ in range(db.n(36, 3)):
            pid += 1
            b_ar, b_en = g.choice(K.BRANDS)
            var = g.choice(K.VARIANTS)
            col_ar, col_en = g.choice(K.COLORS)
            price = max(lo, g.rng.randint(lo, hi) // 10 * 10 - 1) * 100
            prices.append(price)
            ean12 = "628" + g.digits(9)
            check = (10 - sum(int(c) * (3 if k % 2 else 1) for k, c in enumerate(ean12)) % 10) % 10
            warranty = g.choice((0, 6, 12, 24)) if code in ("ELEC", "HOME", "HLTH") else 0
            prow.append([
                pid, f"RWB-{code}-{pid:06d}", ean12 + str(check),
                f"{b_en} {ien}{var}", f"{iar} {b_ar}{var}", cid, b_en, money(price), "15.00",
                g.chance(0.9), d(g.date_between(date(2019, 1, 1), AS_OF)),
                f"{ien}{var} by {b_en}, {col_en.lower()}." + (f" {warranty}-month warranty." if warranty else ""),
                {"color": col_en, "warranty_months": warranty, "weight_kg": round(g.rng.uniform(0.1, 60), 1)},
            ])
    db.emit(prods, prow)
    st["prices"] = prices
    st["n_products"] = len(prow)
    st["product_names"] = [(r[4], r[3]) for r in prow]

    # stores
    stores = db.add(Table(
        "catalog", "stores", "Physical stores (published store locator)", "الفروع (دليل الفروع المنشور)", "Store Operations",
        [
            C("store_id", "integer", "public_info", "clear", "Store ID", "رقم الفرع", nn=True),
            C("store_code", "varchar(16)", "public_info", "clear", "Store code", "رمز الفرع", nn=True),
            C("name_en", "varchar(80)", "public_info", "clear", "Store name (English)", "اسم الفرع بالإنجليزية", nn=True),
            C("name_ar", "varchar(80)", "public_info", "clear", "Store name (Arabic)", "اسم الفرع بالعربية", nn=True),
            C("city", "varchar(40)", "public_info", "clear", "City", "المدينة", nn=True),
            C("district", "varchar(40)", "public_info", "clear", "District", "الحي"),
            C("latitude", "numeric(9,6)", "public_info", "clear", "Store latitude", "خط عرض الفرع"),
            C("longitude", "numeric(9,6)", "public_info", "clear", "Store longitude", "خط طول الفرع"),
            C("phone", "varchar(12)", "public_info", "clear", "Store landline", "هاتف الفرع"),
            C("opened_on", "date", "timestamp", "clear", "Opening date", "تاريخ الافتتاح"),
            C("manager_emp_id", "integer", "employee_id", "clear", "Store manager (employee)", "مدير الفرع (موظف)"),
        ],
        pk=("store_id",),
        fks=[fk("manager_emp_id", "hr.employees", "emp_id", declared=False)],
        defects=[D("orphan_fk", "manager_emp_id", 0.05, start=st["n_emp"] + 1000)],
    ))
    srow = []
    str_emps = st["emp_by_dept"][9] or [1]
    per_city: dict[str, int] = defaultdict(int)
    store_city: list[P.City] = []
    for sid in range(1, db.n(60, 6) + 1):
        city = g.city()
        per_city[city.code] += 1
        dar, den = g.choice(city.districts)
        lat, lng = g.latlng(city, 0.05)
        srow.append([
            sid, f"RWB-{city.code}-{per_city[city.code]:02d}", f"Rawabi {den}", f"روابي {dar}", city.en, den,
            f"{lat:.6f}", f"{lng:.6f}", g.landline(city), d(g.date_between(date(2012, 1, 1), date(2025, 6, 1))),
            g.choice(str_emps),
        ])
        store_city.append(city)
    db.emit(stores, srow)
    st["store_city"] = store_city
    st["stores_by_city"] = defaultdict(list)
    for sid, c in enumerate(store_city, start=1):
        st["stores_by_city"][c.code].append(sid)


# ---------------------------------------------------------------- CRM
def _crm(db: Database, st: dict) -> None:
    g = db.gen("crm")
    n = db.n(5000, 60)
    cust = db.add(Table(
        "crm", "customers", "Customer master (all channels)", "السجل الرئيسي للعملاء (جميع القنوات)", "Customer Experience",
        [
            C("customer_id", "integer", "username_or_account", "clear", "Customer account ID", "رقم حساب العميل", nn=True),
            C("first_name_ar", "varchar(40)", "name_part", "clear", "First name", "الاسم الأول"),
            C("father_name_ar", "varchar(40)", "name_part", "clear", "Father's name", "اسم الأب"),
            C("grandfather_name_ar", "varchar(40)", "name_part", "clear", "Grandfather's name", "اسم الجد"),
            C("family_name_ar", "varchar(40)", "name_part", "clear", "Family name", "اسم العائلة"),
            C("full_name_en", "varchar(120)", "full_name", "clear", "Full name (English)", "الاسم الكامل بالإنجليزية"),
            C("gender", "char(1)", "gender", "clear", "Gender (M/F)", "الجنس"),
            C("birth_date", "date", "date_of_birth", "clear", "Date of birth (Gregorian)", "تاريخ الميلاد (ميلادي)"),
            C("birth_date_hijri", "varchar(10)", "date_of_birth", "clear", "Date of birth (Hijri, YYYY-MM-DD)", "تاريخ الميلاد (هجري)"),
            C("nationality", "varchar(2)", "nationality", "clear", "Nationality (ISO code)", "الجنسية"),
            C("national_id", "varchar(10)", "national_id", "clear", "Saudi national ID (citizens only)", "رقم الهوية الوطنية"),
            C("mobile", "varchar(20)", "phone", "clear", "Mobile number", "رقم الجوال"),
            C("email", "varchar(120)", "email", "clear", "E-mail address", "البريد الإلكتروني"),
            C("city", "varchar(40)", "city_region", "clear", "City", "المدينة"),
            C("district", "varchar(40)", "city_region", "clear", "District", "الحي"),
            C("short_address", "varchar(8)", "national_address", "clear", "National short address", "العنوان المختصر"),
            C("preferred_language", "char(2)", "consent_or_preference", "clear", "Preferred language", "اللغة المفضلة"),
            C("marital_status", "varchar(10)", "marital_status", "clear", "Marital status", "الحالة الاجتماعية"),
            C("sms_opt_in", "boolean", "consent_or_preference", "clear", "Marketing SMS opt-in (NULL = never asked)", "الموافقة على الرسائل التسويقية"),
            C("registered_at", "timestamptz", "timestamp", "clear", "Registration time", "وقت التسجيل", nn=True),
            C("last_activity_at", "timestamptz", "timestamp", "clear", "Last activity", "آخر نشاط"),
            C("is_active", "boolean", "internal_reference", "clear", "Active flag", "نشط", nn=True),
            C("profile", "jsonb", "minor_indicator", "json", "Profile blob: interests, children, sizes",
              "ملف تعريفي: الاهتمامات، الأطفال، المقاسات", contains=("family_member", "online_behavior", "name_part")),
        ],
        pk=("customer_id",),
        defects=[
            D("duplicate", None, 0.02, mutate={"full_name_en": "space", "mobile": "phone", "email": "upper"}),
            D("invalid_checksum", "national_id", 0.015),
            D("inconsistent_format", "mobile", 0.06, fmt="phone"),
            D("null", "mobile", 0.01),
            D("inconsistent_format", "email", 0.02, fmt="upper"),
            D("stale_record", "last_activity_at", 0.04, years=(6, 9)),
            D("out_of_range", "birth_date", 0.004, values=["1900-01-01", "2030-05-17", "2026-10-30"]),
        ],
        csv_export="rawabi_crm_customers.csv",
    ))
    people: list[Person] = []
    reg: list[datetime] = []
    rows = []
    for i in range(1, n + 1):
        p = g.person(saudi_share=0.68, min_age=16, max_age=80)
        people.append(p)
        r = recent_ts(g, datetime(2019, 1, 1), skew=0.85)
        reg.append(r)
        last = recent_ts(g, r, skew=0.5)
        prof = None
        if g.chance(0.3):
            prof = {"interests": sorted(g.rng.sample(["perfume", "electronics", "home", "fashion", "kids", "coffee", "fitness"], 2))}
            if p.marital == "married" and g.chance(0.6):
                kids = []
                for _ in range(g.rng.randint(1, 3)):
                    c = g.child_of(p, max_age=12)
                    kids.append({"name": c.first_ar, "birth_year": c.dob.year})
                prof["kids"] = kids
            if g.chance(0.4):
                prof["sizes"] = {"thobe": g.rng.choice((52, 54, 56, 58, 60))} if p.gender == "M" else {"abaya": g.choice(("S", "M", "L"))}
        group = NAT_BY_CODE[p.nationality][3]
        rows.append([
            i, p.first_ar, p.father_ar, p.grandfather_ar, p.family_ar, p.full_en, p.gender, d(p.dob),
            to_hijri(p.dob) if (p.is_saudi and g.chance(0.4)) else None,
            p.nationality,
            p.id_number if (p.is_saudi and g.chance(0.75)) else None,
            p.mobile,
            p.email if g.chance(0.88) else None,
            p.address.city.en, p.address.district_en,
            p.address.short_address if g.chance(0.6) else None,
            "en" if group == "asian" else ("en" if g.chance(0.08) else "ar"),
            p.marital if g.chance(0.55) else None,
            g.rng.choices((True, False, None), weights=(45, 15, 40), k=1)[0],
            ts(r), ts(last), True, prof,
        ])
    rows = db.emit(cust, rows)
    st["customers"] = people
    st["cust_reg"] = reg
    st["n_cust"] = n
    st["sms_opt_in"] = {r[0]: r[18] for r in rows[:n]}
    stale_cut = (AS_OF - timedelta(days=5 * 365)).isoformat()
    n_stale = sum(1 for r in rows if r[20] and r[20][:10] < stale_cut)
    db.restrict(cust, "retention_exceeded", n_stale,
                "Customers inactive for more than 5 years: past the proposed retention period; should be deleted or anonymised.",
                "عملاء بلا نشاط لأكثر من ٥ سنوات: تجاوزوا مدة الاحتفاظ المقترحة ويجب حذفهم أو إخفاء هويتهم.",
                "PDPL Art. 18 (destroy when purpose ends); retention period proposed by platform", column="last_activity_at")
    db.restrict(cust, "consent_unknown", sum(1 for r in rows if r[18] is None),
                "Marketing preference never captured (NULL): SMS marketing is not allowed for these customers.",
                "تفضيل التسويق غير مسجل (فارغ): لا يجوز إرسال رسائل تسويقية لهؤلاء العملاء.",
                "PDPL consent requirements for direct marketing", column="sms_opt_in")
    db.restrict(cust, "excessive_collection", sum(1 for r in rows if r[17]),
                "Marital status is collected without a documented purpose (data minimisation).",
                "الحالة الاجتماعية تجمع دون غرض موثق (تقليل البيانات).",
                "PDPL data-minimisation principle", column="marital_status")

    # addresses
    addr = db.add(Table(
        "crm", "customer_addresses", "Delivery addresses (national address format)", "عناوين التوصيل (صيغة العنوان الوطني)",
        "Customer Experience",
        [
            C("address_id", "integer", "internal_reference", "clear", "Address ID", "رقم العنوان", nn=True),
            C("customer_id", "integer", "username_or_account", "clear", "Customer", "العميل", nn=True),
            C("label", "varchar(10)", "internal_reference", "clear", "Address label (home/work/other)", "تسمية العنوان"),
            C("building_no", "varchar(4)", "street_address", "clear", "Building number", "رقم المبنى"),
            C("street", "varchar(80)", "street_address", "clear", "Street name", "اسم الشارع"),
            C("district", "varchar(40)", "city_region", "clear", "District", "الحي"),
            C("city", "varchar(40)", "city_region", "clear", "City", "المدينة"),
            C("region", "varchar(40)", "city_region", "clear", "Region", "المنطقة"),
            C("postal_code", "varchar(5)", "postal_code", "clear", "Postal code", "الرمز البريدي"),
            C("additional_no", "varchar(4)", "national_address", "clear", "Additional number", "الرقم الإضافي"),
            C("short_address", "varchar(8)", "national_address", "clear", "Short address (4 letters + 4 digits)", "العنوان المختصر"),
            C("full_address_ar", "text", "national_address", "clear", "Full national address (Arabic)", "العنوان الوطني الكامل"),
            C("latitude", "numeric(9,6)", "geolocation", "clear", "Pin latitude", "خط العرض"),
            C("longitude", "numeric(9,6)", "geolocation", "clear", "Pin longitude", "خط الطول"),
            C("is_default", "boolean", "internal_reference", "clear", "Default address", "العنوان الافتراضي", nn=True),
        ],
        pk=("address_id",),
        fks=[fk("customer_id", "crm.customers", "customer_id")],
        defects=[
            D("null", "postal_code", 0.03),
            D("out_of_range", None, 0.005, columns=["latitude", "longitude"], values=[["0.000000", "0.000000"]]),
        ],
    ))
    arow = []
    default_addr: dict[int, int] = {}
    aid = 0
    for cid, p in enumerate(people, start=1):
        k = g.rng.choices((1, 2, 3), weights=(70, 22, 8), k=1)[0]
        for j in range(k):
            aid += 1
            a = p.address if j == 0 else g.address(p.address.city if g.chance(0.8) else None)
            if j == 0:
                default_addr[cid] = aid
            arow.append([
                aid, cid, ("home", "work", "other")[j], a.building_no, a.street_ar if g.chance(0.7) else a.street_en,
                a.district_ar, a.city.ar, a.region_ar, a.postal_code, a.additional_no, a.short_address, a.full_ar(),
                f"{a.lat:.6f}", f"{a.lng:.6f}", j == 0,
            ])
    db.emit(addr, arow)
    st["default_addr"] = default_addr

    # contacts: `notes` actually holds phone numbers (misleading name)
    con = db.add(Table(
        "crm", "customer_contacts", "Alternate / gift-recipient contacts", "جهات اتصال بديلة / مستلمو الهدايا", "Customer Experience",
        [
            C("contact_id", "integer", "internal_reference", "clear", "Contact ID", "رقم جهة الاتصال", nn=True),
            C("customer_id", "integer", "username_or_account", "clear", "Customer", "العميل", nn=True),
            C("contact_type", "varchar(16)", "internal_reference", "clear", "Contact type", "نوع جهة الاتصال"),
            C("contact_name", "varchar(120)", "full_name", "clear", "Contact person's name", "اسم جهة الاتصال"),
            C("relation", "varchar(16)", "family_member", "clear", "Relation to customer", "صلة القرابة"),
            C("notes", "varchar(40)", "phone", "misleading", "Contact's phone number (stored in a 'notes' field)", "رقم جوال جهة الاتصال (مخزن في حقل ملاحظات)"),
            C("created_at", "timestamptz", "timestamp", "clear", "Created", "تاريخ الإنشاء"),
        ],
        pk=("contact_id",),
        fks=[fk("customer_id", "crm.customers", "customer_id")],
        defects=[D("inconsistent_format", "notes", 0.15, fmt="phone")],
    ))
    crow = []
    rels = (("أخ", "brother"), ("أخت", "sister"), ("زوجة", "wife"), ("زوج", "husband"), ("أم", "mother"), ("صديق", "friend"))
    for cid, p in enumerate(people, start=1):
        if not g.chance(0.3):
            continue
        o = g.contact(nationality=p.nationality)
        rel = g.choice(rels)
        crow.append([
            len(crow) + 1, cid, g.choice(("alternate", "emergency", "gift_recipient")), o.full_ar,
            rel[0] if g.chance(0.7) else rel[1], o.mobile, ts(recent_ts(g, reg[cid - 1])),
        ])
    db.emit(con, crow)


# ---------------------------------------------------------------- sales
def _sales(db: Database, st: dict) -> None:
    g = db.gen("sales")
    people: list[Person] = st["customers"]
    reg = st["cust_reg"]
    n_cust = st["n_cust"]
    prices = st["prices"]
    n_prod = st["n_products"]
    weights = [min(g.rng.paretovariate(1.2), 40.0) for _ in range(n_cust)]
    cum_c = list(itertools.accumulate(weights))
    prod_cum = list(itertools.accumulate(1.0 / (k + 3) ** 0.9 for k in range(n_prod)))
    prod_perm = list(range(1, n_prod + 1))
    g.rng.shuffle(prod_perm)
    stores_by_city = st["stores_by_city"]
    n_stores = len(st["store_city"])

    orders = db.add(Table(
        "sales", "orders", "Customer orders (all channels)", "طلبات العملاء (جميع القنوات)", "Sales Operations",
        [
            C("order_id", "integer", "internal_reference", "clear", "Order ID", "رقم الطلب الداخلي", nn=True),
            C("order_no", "varchar(20)", "internal_reference", "clear", "Order number shown to customer", "رقم الطلب", nn=True, unique=True),
            C("customer_id", "integer", "username_or_account", "clear", "Customer (NULL = guest)", "العميل"),
            C("store_id", "integer", "internal_reference", "clear", "Store (NULL = online)", "الفرع"),
            C("channel", "varchar(12)", "internal_reference", "clear", "Sales channel", "قناة البيع", nn=True),
            C("order_ts", "timestamptz", "timestamp", "clear", "Order time", "وقت الطلب", nn=True),
            C("status", "varchar(12)", "internal_reference", "clear", "Order status", "حالة الطلب", nn=True),
            C("subtotal", "numeric(12,2)", "transaction_amount", "clear", "Subtotal (SAR)", "المجموع الفرعي", nn=True),
            C("discount_amount", "numeric(12,2)", "transaction_amount", "clear", "Discount (SAR)", "الخصم"),
            C("vat_amount", "numeric(12,2)", "transaction_amount", "clear", "VAT 15% (SAR)", "ضريبة القيمة المضافة", nn=True),
            C("total_amount", "numeric(12,2)", "transaction_amount", "clear", "Order total (SAR)", "إجمالي الطلب", nn=True),
            C("payment_method", "varchar(12)", "internal_reference", "clear", "Payment method", "طريقة الدفع"),
            C("shipping_address_id", "integer", "internal_reference", "clear", "Delivery address", "عنوان التوصيل"),
            C("coupon_code", "varchar(20)", "internal_reference", "clear", "Coupon code", "رمز القسيمة"),
            C("gift_message", "varchar(200)", "free_text_personal", "free_text", "Gift card message", "رسالة الهدية", contains=("name_part",)),
        ],
        pk=("order_id",),
        fks=[
            fk("customer_id", "crm.customers", "customer_id"),
            fk("store_id", "catalog.stores", "store_id"),
            fk("shipping_address_id", "crm.customer_addresses", "address_id"),
        ],
        defects=[D("out_of_range", "total_amount", 0.002, values=["-1.00", "0.00", "999999.99"])],
    ))
    items_t = db.add(Table(
        "sales", "order_items", "Order lines (what each customer bought)", "بنود الطلب (ما اشتراه كل عميل)", "Sales Operations",
        [
            C("order_item_id", "bigint", "internal_reference", "clear", "Order line ID", "رقم البند", nn=True),
            C("order_id", "integer", "internal_reference", "clear", "Order", "الطلب", nn=True),
            C("product_id", "integer", "purchase_history", "clear", "Product bought", "المنتج المشترى", nn=True),
            C("quantity", "smallint", "purchase_history", "clear", "Quantity", "الكمية", nn=True),
            C("unit_price", "numeric(10,2)", "transaction_amount", "clear", "Unit price paid (SAR)", "سعر الوحدة المدفوع", nn=True),
            C("discount_pct", "numeric(5,2)", "transaction_amount", "clear", "Line discount %", "نسبة الخصم"),
            C("line_total", "numeric(12,2)", "transaction_amount", "clear", "Line total (SAR)", "إجمالي البند", nn=True),
        ],
        pk=("order_item_id",),
        fks=[fk("order_id", "sales.orders", "order_id"), fk("product_id", "catalog.products", "product_id")],
        defects=[D("out_of_range", "quantity", 0.003, values=[-1, 0, 999])],
    ))
    pays = db.add(Table(
        "sales", "payments", "Payment transactions (tokenised)", "عمليات الدفع (مرمّزة)", "Finance",
        [
            C("payment_id", "integer", "internal_reference", "clear", "Payment ID", "رقم العملية", nn=True),
            C("order_id", "integer", "internal_reference", "clear", "Order", "الطلب", nn=True),
            C("method", "varchar(12)", "internal_reference", "clear", "Method", "الطريقة", nn=True),
            C("card_brand", "varchar(12)", "internal_reference", "clear", "Card scheme", "شبكة البطاقة"),
            C("card_last4", "char(4)", "card_token_or_last4", "clear", "Card last 4 digits", "آخر ٤ أرقام من البطاقة"),
            C("card_token", "varchar(40)", "card_token_or_last4", "clear", "Payment-gateway card token", "رمز البطاقة لدى بوابة الدفع"),
            C("auth_code", "varchar(8)", "internal_reference", "clear", "Authorisation code", "رمز التفويض"),
            C("amount", "numeric(12,2)", "transaction_amount", "clear", "Amount (SAR)", "المبلغ", nn=True),
            C("paid_at", "timestamptz", "timestamp", "clear", "Payment time", "وقت الدفع"),
            C("status", "varchar(12)", "internal_reference", "clear", "Payment status", "حالة الدفع", nn=True),
        ],
        pk=("payment_id",),
        fks=[fk("order_id", "sales.orders", "order_id")],
    ))
    rets = db.add(Table(
        "sales", "returns", "Returns and refunds", "المرتجعات والمبالغ المستردة", "Sales Operations",
        [
            C("return_id", "integer", "internal_reference", "clear", "Return ID", "رقم المرتجع", nn=True),
            C("order_id", "integer", "internal_reference", "clear", "Order", "الطلب", nn=True),
            C("requested_at", "timestamptz", "timestamp", "clear", "Requested at", "وقت الطلب", nn=True),
            C("reason", "varchar(200)", "free_text_personal", "free_text", "Return reason (customer's words)", "سبب الإرجاع (بكلمات العميل)",
              contains=("health_condition",)),
            C("ref_code", "varchar(12)", "national_id", "misleading", "National ID of the person collecting a cash refund",
              "رقم هوية مستلم المبلغ النقدي"),
            C("refund_iban", "varchar(34)", "iban", "clear", "Refund IBAN (bank transfer refunds)", "آيبان الاسترداد"),
            C("refund_amount", "numeric(12,2)", "transaction_amount", "clear", "Refund amount (SAR)", "مبلغ الاسترداد"),
            C("status", "varchar(12)", "internal_reference", "clear", "Return status", "حالة المرتجع", nn=True),
            C("processed_by", "integer", "employee_id", "clear", "Processed by (employee)", "عولج بواسطة (موظف)"),
        ],
        pk=("return_id",),
        fks=[fk("order_id", "sales.orders", "order_id"), fk("processed_by", "hr.employees", "emp_id", declared=False)],
        defects=[
            D("invalid_checksum", "refund_iban", 0.02, validator="iban"),
            D("inconsistent_format", "refund_iban", 0.05, fmt="iban_spaces"),
            D("orphan_fk", "processed_by", 0.01, start=st["n_emp"] + 1000),
        ],
        csv_export="rawabi_sales_returns.csv",
    ))

    n_orders = db.n(50000, 300)
    orow, irow, payrow, rrow = [], [], [], []
    order_meta = []  # (order_id, cust_id, channel, ts, status, total, order_no)
    acc: dict[tuple[int, str], list[int]] = {}
    item_id = 0
    coupons = ("WELCOME10", "RAMADAN25", "NATIONALDAY96", "WHITEFRIDAY", "APP15", "EID20")
    csv_emps = st["emp_by_dept"][2] or [1]
    for oid in range(1, n_orders + 1):
        guest = g.chance(0.03)
        cid = None if guest else g.rng.choices(range(1, n_cust + 1), cum_weights=cum_c, k=1)[0]
        p = people[cid - 1] if cid else None
        start = max(reg[cid - 1], datetime(2022, 1, 1)) if cid else datetime(2022, 1, 1)
        t = recent_ts(g, start, skew=0.8)
        channel = g.rng.choices(("store", "app", "web", "call_center"), weights=(45, 35, 15, 5), k=1)[0]
        if guest and channel == "call_center":
            channel = "web"
        store_id = None
        if channel == "store":
            local = stores_by_city.get(p.address.city.code) if p else None
            store_id = g.choice(local) if local else g.rng.randint(1, n_stores)
        recent = (AS_OF_TS - t).days < 3
        status = "processing" if recent else g.rng.choices(
            ("completed", "cancelled", "returned"), weights=(91, 4, 5), k=1)[0]
        k = min(8, 1 + int(g.rng.expovariate(0.9)))
        sub = 0
        lines = []
        for _ in range(k):
            pid = prod_perm[g.rng.choices(range(n_prod), cum_weights=prod_cum, k=1)[0]]
            qty = 1 if g.chance(0.8) else g.rng.randint(2, 4)
            price = prices[pid - 1]
            disc = g.choice((0, 0, 0, 0, 10, 15, 20, 25)) if g.chance(0.25) else 0
            line = qty * price * (100 - disc) // 100
            sub += line
            item_id += 1
            lines.append([item_id, oid, pid, qty, money(price), f"{disc}.00" if disc else None, money(line)])
        coupon = g.choice(coupons) if g.chance(0.1) else None
        discount = sub * g.choice((10, 15, 20)) // 100 if coupon else 0
        net = sub - discount
        vat = round(net * 0.15 / 1.15)  # prices include VAT
        total = net
        if channel == "store":
            pm = g.rng.choices(("mada", "credit_card", "apple_pay", "cash"), weights=(50, 15, 25, 10), k=1)[0]
        else:
            pm = g.rng.choices(("mada", "credit_card", "apple_pay", "cod", "bnpl"), weights=(35, 22, 20, 10, 13), k=1)[0]
        ship = st["default_addr"].get(cid) if (channel != "store" and cid) else None
        gift = None
        if g.chance(0.02) and p:
            other = g.contact()
            gift = g.choice((f"كل عام وأنت بخير يا {other.first_ar}، من {p.first_ar}",
                             f"Happy birthday {other.first_en}! Love, {p.first_en}",
                             f"مبروك التخرج {other.first_ar} 🎓"))
        order_no = f"SO-{t.year}-{oid:07d}"
        orow.append([oid, order_no, cid, store_id, channel, ts(t), status, money(sub), money(discount) if discount else None,
                     money(vat), money(total), pm, ship, coupon, gift])
        irow.extend(lines)
        order_meta.append((oid, cid, channel, t, status, total, order_no))
        if store_id is not None and status != "cancelled":
            a = acc.setdefault((store_id, d(t)), [0, 0])
            a[0] += 1
            a[1] += total
        # payment
        pstat = {"completed": "captured", "returned": "refunded", "cancelled": "voided", "processing": "authorised"}[status]
        card = pm in ("mada", "credit_card", "apple_pay")
        brand = ("MADA" if pm == "mada" else g.choice(("VISA", "MASTERCARD"))) if card else None
        payrow.append([oid, oid, pm, brand, g.last4() if card else None, g.card_token() if card else None,
                       g.hexs(6).upper() if card else None, money(total),
                       ts(after(g, t, 0, 5)) if pm not in ("cod",) or status == "completed" else None, pstat])
        if status == "returned":
            cash = channel == "store" and pm == "cash"
            rtext, ents = compose(g.choice(RETURN_REASONS)[1], {})
            rrow.append([
                len(rrow) + 1, oid, ts(after(g, t, 60 * 24, 60 * 24 * 14)), rtext,
                p.id_number if (cash and p and p.is_saudi) else None,
                g.iban() if (pm in ("cod", "bnpl") or (cash and g.chance(0.3))) else None,
                money(total), g.choice(("refunded", "refunded", "rejected", "pending")), g.choice(csv_emps),
            ])
            db.annotate(rets, "reason", len(rrow), ents)
    db.emit(orders, orow)
    db.emit(items_t, irow)
    db.emit(pays, payrow)
    db.emit(rets, rrow)
    st["order_meta"] = order_meta
    st["n_orders"] = n_orders

    # aggregated daily store sales (non-personal)
    agg = db.add(Table(
        "sales", "daily_store_sales", "Daily sales per store (aggregated KPI)", "المبيعات اليومية لكل فرع (مؤشر مجمّع)",
        "Finance",
        [
            C("store_id", "integer", "internal_reference", "clear", "Store", "الفرع", nn=True),
            C("sales_date", "date", "timestamp", "clear", "Business date", "تاريخ العمل", nn=True),
            C("orders_count", "integer", "business_metric", "clear", "Number of orders", "عدد الطلبات", nn=True),
            C("gross_sales", "numeric(14,2)", "business_metric", "clear", "Gross sales (SAR)", "إجمالي المبيعات", nn=True),
            C("avg_basket", "numeric(10,2)", "business_metric", "clear", "Average basket (SAR)", "متوسط السلة"),
        ],
        pk=("store_id", "sales_date"),
        fks=[fk("store_id", "catalog.stores", "store_id")],
    ))
    arows = [[k[0], k[1], v[0], money(v[1]), money(v[1] // v[0])] for k, v in sorted(acc.items())]
    db.emit(agg, arows)


# ---------------------------------------------------------------- loyalty
def _loyalty(db: Database, st: dict) -> None:
    g = db.gen("loyalty")
    people = st["customers"]
    mem = db.add(Table(
        "loyalty", "members", "Loyalty programme members", "أعضاء برنامج الولاء", "Loyalty Programme",
        [
            C("member_id", "integer", "username_or_account", "clear", "Member ID", "رقم العضوية", nn=True),
            C("customer_id", "integer", "username_or_account", "clear", "Customer", "العميل", nn=True, unique=True),
            C("card_no", "varchar(14)", "username_or_account", "clear", "Loyalty card number", "رقم بطاقة الولاء", nn=True),
            C("cust_nid", "varchar(10)", "national_id", "abbreviated", "Customer national ID (copied for card issuance)",
              "رقم هوية العميل (منسوخ لإصدار البطاقة)"),
            C("tier", "varchar(10)", "loyalty_points", "clear", "Tier", "الفئة", nn=True),
            C("points_balance", "integer", "loyalty_points", "clear", "Points balance", "رصيد النقاط", nn=True),
            C("bday_mm", "smallint", "date_of_birth", "abbreviated", "Birthday month (for birthday offers)", "شهر الميلاد"),
            C("ext_id", "varchar(120)", "email", "misleading", "Partner-programme login e-mail (stored as an 'external id')",
              "البريد الإلكتروني لبرنامج الشريك (مخزن كمعرّف خارجي)"),
            C("enrolled_at", "timestamptz", "timestamp", "clear", "Enrolment time", "وقت الانضمام", nn=True),
        ],
        pk=("member_id",),
        fks=[fk("customer_id", "crm.customers", "customer_id")],
        defects=[D("invalid_checksum", "cust_nid", 0.02), D("out_of_range", "bday_mm", 0.005, values=[0, 13, 99])],
    ))
    mrow = []
    member_of: dict[int, int] = {}
    for cid, p in enumerate(people, start=1):
        if not g.chance(0.65):
            continue
        mid = len(mrow) + 1
        member_of[cid] = mid
        mrow.append([mid, cid, "RWD" + g.digits(11), p.id_number if p.is_saudi and g.chance(0.85) else None,
                     g.rng.choices(("Bronze", "Silver", "Gold", "Platinum"), weights=(55, 28, 13, 4), k=1)[0],
                     0, p.dob.month if g.chance(0.7) else None, p.email if g.chance(0.25) else None,
                     ts(recent_ts(g, st["cust_reg"][cid - 1]))])
    led = db.add(Table(
        "loyalty", "points_ledger", "Points earned / redeemed", "النقاط المكتسبة والمستبدلة", "Loyalty Programme",
        [
            C("entry_id", "bigint", "internal_reference", "clear", "Ledger entry", "رقم القيد", nn=True),
            C("member_id", "integer", "username_or_account", "clear", "Member", "العضو", nn=True),
            C("order_id", "integer", "internal_reference", "clear", "Related order", "الطلب المرتبط"),
            C("points", "integer", "loyalty_points", "clear", "Points (+ earn / - redeem)", "النقاط", nn=True),
            C("entry_type", "varchar(10)", "internal_reference", "clear", "Entry type", "نوع القيد", nn=True),
            C("created_at", "timestamptz", "timestamp", "clear", "Created", "التاريخ", nn=True),
        ],
        pk=("entry_id",),
        fks=[fk("member_id", "loyalty.members", "member_id"), fk("order_id", "sales.orders", "order_id", declared=False)],
        defects=[D("orphan_fk", "order_id", 0.01, start=st["n_orders"] + 1000)],
    ))
    lrow = []
    bal: dict[int, int] = defaultdict(int)
    for (oid, cid, channel, t, status, total, _) in st["order_meta"]:
        mid = member_of.get(cid)
        if not mid or status in ("cancelled", "processing"):
            continue
        pts = total // 1000
        lrow.append([len(lrow) + 1, mid, oid, pts, "earn", ts(after(g, t, 1, 60))])
        bal[mid] += pts
        if bal[mid] > 500 and g.chance(0.15):
            red = -g.rng.randrange(100, bal[mid], 50) if bal[mid] > 150 else -100
            bal[mid] += red
            lrow.append([len(lrow) + 1, mid, None, red, "redeem", ts(after(g, t, 60, 60 * 24 * 20))])
    for r in mrow:
        r[5] = bal[r[0]]  # points_balance
    db.emit(mem, mrow)
    db.emit(led, lrow)


# ---------------------------------------------------------------- app
def _app(db: Database, st: dict) -> None:
    g = db.gen("app")
    people = st["customers"]
    users = db.add(Table(
        "app", "app_users", "Mobile-app / web login accounts", "حسابات الدخول للتطبيق والموقع", "Digital Channels",
        [
            C("user_id", "integer", "username_or_account", "clear", "App user ID", "رقم مستخدم التطبيق", nn=True),
            C("customer_id", "integer", "username_or_account", "clear", "Customer", "العميل", nn=True),
            C("username", "varchar(120)", "username_or_account", "clear", "Login username", "اسم المستخدم", nn=True, unique=True),
            C("password_hash", "varchar(160)", "credential_secret", "clear", "Password hash (argon2id)", "كلمة المرور المشفرة", nn=True),
            C("otp_seed", "varchar(32)", "credential_secret", "abbreviated", "TOTP secret (2FA)", "مفتاح التحقق الثنائي"),
            C("failed_logins", "smallint", "internal_reference", "clear", "Failed login counter", "محاولات الدخول الفاشلة"),
            C("last_login_at", "timestamptz", "timestamp", "clear", "Last login", "آخر دخول"),
            C("last_login_ip", "inet", "ip_address", "clear", "Last login IP address", "عنوان IP لآخر دخول"),
            C("created_at", "timestamptz", "timestamp", "clear", "Account created", "إنشاء الحساب", nn=True),
        ],
        pk=("user_id",),
        fks=[fk("customer_id", "crm.customers", "customer_id")],
    ))
    urow = []
    user_cust: list[int] = []
    b32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
    for cid, p in enumerate(people, start=1):
        if not g.chance(0.7):
            continue
        uid = len(urow) + 1
        user_cust.append(cid)
        created = recent_ts(g, st["cust_reg"][cid - 1])
        uname = p.email if g.chance(0.5) else (p.mobile if g.chance(0.6) else f"{p.first_en.lower().replace(' ', '')}_{uid}")
        urow.append([uid, cid, uname, argon_hash(g), "".join(g.choice(b32) for _ in range(32)) if g.chance(0.3) else None,
                     g.rng.choice((0, 0, 0, 0, 1, 2, 5)), ts(recent_ts(g, created, skew=0.4)), g.ipv4(), ts(created)])
    db.emit(users, urow)

    dev = db.add(Table(
        "app", "devices", "Registered mobile devices", "الأجهزة المسجلة", "Digital Channels",
        [
            C("device_pk", "integer", "internal_reference", "clear", "Device row ID", "رقم السجل", nn=True),
            C("user_id", "integer", "username_or_account", "clear", "App user", "مستخدم التطبيق", nn=True),
            C("device_id", "varchar(40)", "device_id", "clear", "Advertising / vendor device ID (IDFA/GAID)", "معرّف الجهاز الإعلاني", nn=True),
            C("platform", "varchar(10)", "internal_reference", "clear", "OS platform", "نظام التشغيل"),
            C("os_version", "varchar(10)", "internal_reference", "clear", "OS version", "إصدار النظام"),
            C("app_version", "varchar(10)", "internal_reference", "clear", "App version", "إصدار التطبيق"),
            C("push_token", "varchar(200)", "device_id", "clear", "Push-notification token", "رمز الإشعارات"),
            C("first_seen_at", "timestamptz", "timestamp", "clear", "First seen", "أول ظهور"),
            C("last_seen_at", "timestamptz", "timestamp", "clear", "Last seen", "آخر ظهور"),
        ],
        pk=("device_pk",),
        fks=[fk("user_id", "app.app_users", "user_id")],
    ))
    drow = []
    dev_user: list[int] = []
    for uid in range(1, len(urow) + 1):
        for _ in range(g.rng.choices((0, 1, 2), weights=(15, 70, 15), k=1)[0]):
            plat = g.rng.choices(("ios", "android", "huawei"), weights=(55, 40, 5), k=1)[0]
            first = recent_ts(g, datetime(2021, 1, 1))
            drow.append([len(drow) + 1, uid, g.device_ad_id(), plat,
                         {"ios": g.choice(("17.5", "18.1", "18.4", "26.0")), "android": g.choice(("13", "14", "15", "16")),
                          "huawei": "12"}[plat],
                         g.choice(("5.8.1", "5.9.0", "6.0.2", "6.1.0")),
                         g.hexs(64) if g.chance(0.85) else None, ts(first), ts(recent_ts(g, first, skew=0.4))])
            dev_user.append(uid)
    db.emit(dev, drow)

    ev = db.add(Table(
        "app", "events", "App analytics events (clickstream, location)", "أحداث تحليلات التطبيق (مسار النقر، الموقع)",
        "Digital Channels",
        [
            C("event_id", "bigint", "internal_reference", "clear", "Event ID", "رقم الحدث", nn=True),
            C("device_pk", "integer", "internal_reference", "clear", "Device", "الجهاز"),
            C("customer_id", "integer", "username_or_account", "clear", "Customer (when logged in)", "العميل"),
            C("event_name", "varchar(40)", "online_behavior", "clear", "Event name", "اسم الحدث", nn=True),
            C("screen_name", "varchar(40)", "online_behavior", "clear", "Screen", "الشاشة"),
            C("event_ts", "timestamptz", "timestamp", "clear", "Event time", "وقت الحدث", nn=True),
            C("lat", "double precision", "geolocation", "abbreviated", "Device latitude", "خط عرض الجهاز"),
            C("lng", "double precision", "geolocation", "abbreviated", "Device longitude", "خط طول الجهاز"),
            C("ip", "inet", "ip_address", "clear", "Client IP", "عنوان IP"),
            C("props", "jsonb", "online_behavior", "json", "Event properties (search terms, product, order)",
              "خصائص الحدث (عبارات البحث، المنتج، الطلب)"),
        ],
        pk=("event_id",),
        fks=[fk("device_pk", "app.devices", "device_pk", declared=False),
             fk("customer_id", "crm.customers", "customer_id", declared=False)],
        defects=[
            D("orphan_fk", "device_pk", 0.005, start=len(drow) + 1000),
            D("out_of_range", None, 0.003, columns=["lat", "lng"], values=[[0.0, 0.0], [91.5, 200.1]]),
        ],
    ))
    erow = []
    events = (("app_open", "home"), ("view_product", "product"), ("search", "search"), ("add_to_cart", "cart"),
              ("checkout_start", "checkout"), ("purchase", "checkout"), ("view_offer", "offers"), ("store_locator", "stores"))
    ev_w = (20, 30, 18, 12, 6, 4, 6, 4)
    searches = ("عطر", "قلاية هوائية", "جهاز قياس السكر", "حليب أطفال", "iphone case", "abaya", "dates", "coffee", "فيتامين د")
    names = st["product_names"]
    for eid in range(1, db.n(80000, 400) + 1):
        dpk = g.rng.randint(1, len(drow))
        uid = dev_user[dpk - 1]
        cid = user_cust[uid - 1]
        p = people[cid - 1]
        name, screen = g.rng.choices(events, weights=ev_w, k=1)[0]
        t = recent_ts(g, datetime(2024, 1, 1), skew=0.7)
        lat = lng = None
        if g.chance(0.55):
            lat, lng = g.latlng(p.address.city, 0.03)
        props: dict | None = None
        if name == "search":
            props = {"query": g.choice(searches), "results": g.rng.randint(0, 120)}
        elif name in ("view_product", "add_to_cart"):
            pid = g.rng.randint(1, len(names))
            props = {"product_id": pid, "price": st["prices"][pid - 1] / 100}
        elif name == "purchase":
            props = {"order_no": f"SO-{t.year}-{g.rng.randint(1, st['n_orders']):07d}"}
        erow.append([eid, dpk, None if g.chance(0.2) else cid, name, screen, ts(t), lat, lng, g.ipv4(), props])
    db.emit(ev, erow)
    db.restrict(ev, "consent_required", sum(1 for r in erow if r[6] is not None),
                "Precise location captured in analytics without a recorded location-consent purpose.",
                "الموقع الدقيق مسجل في التحليلات دون غرض موافقة موثق.",
                "PDPL consent / purpose limitation", column="lat")


# ---------------------------------------------------------------- delivery
def _delivery(db: Database, st: dict) -> None:
    g = db.gen("delivery")
    people = st["customers"]
    drv = db.add(Table(
        "delivery", "drivers", "Delivery drivers (contracted)", "مناديب التوصيل (متعاقدون)", "Delivery Operations",
        [
            C("driver_id", "integer", "employee_id", "clear", "Driver ID", "رقم المندوب", nn=True),
            C("full_name_ar", "varchar(120)", "full_name", "clear", "Name (Arabic)", "الاسم بالعربية", nn=True),
            C("full_name_en", "varchar(120)", "full_name", "clear", "Name (English)", "الاسم بالإنجليزية"),
            C("iqama_no", "varchar(10)", "iqama_number", "clear", "Iqama number", "رقم الإقامة"),
            C("license_no", "varchar(10)", "iqama_number", "misleading", "Driving licence number (in KSA equals the iqama number)",
              "رقم رخصة القيادة (يساوي رقم الإقامة)"),
            C("nationality", "varchar(2)", "nationality", "clear", "Nationality", "الجنسية"),
            C("mobile", "varchar(16)", "phone", "clear", "Mobile (+966)", "الجوال"),
            C("vehicle_plate", "varchar(16)", "internal_reference", "clear", "Company vehicle plate", "لوحة مركبة الشركة"),
            C("payout_iban", "varchar(34)", "iban", "clear", "Payout IBAN", "آيبان المستحقات"),
            C("photo_url", "varchar(200)", "photo", "clear", "Profile photo URL", "رابط الصورة الشخصية"),
            C("hired_on", "date", "timestamp", "clear", "Contract start", "بداية العقد"),
        ],
        pk=("driver_id",),
    ))
    drow = []
    letters = (("أ", "A"), ("ب", "B"), ("ح", "J"), ("د", "D"), ("ر", "R"), ("س", "S"), ("ص", "X"), ("ط", "T"), ("ع", "E"),
               ("ق", "G"), ("ك", "K"), ("ل", "L"), ("م", "Z"), ("ن", "N"), ("هـ", "H"), ("و", "U"), ("ى", "V"))
    for i in range(1, db.n(180, 10) + 1):
        nat = g.rng.choices(("IN", "PK", "BD", "EG", "YE", "SD"), weights=(30, 30, 15, 10, 10, 5), k=1)[0]
        p = g.person(gender="M", nationality=nat, min_age=22, max_age=50)
        ls = [g.choice(letters) for _ in range(3)]
        num = g.digits(4)
        plate = (" ".join(x[0] for x in ls) + " " + num) if g.chance(0.5) else ("".join(x[1] for x in ls) + " " + num)
        drow.append([i, p.full_ar, p.full_en, p.id_number, p.id_number if g.chance(0.9) else None, nat, p.mobile_intl, plate,
                     g.iban(), f"{CDN}/drivers/{g.uuid()}.jpg" if g.chance(0.8) else None,
                     d(g.date_between(date(2019, 1, 1), AS_OF - timedelta(days=30)))])
    db.emit(drv, drow)
    n_drv = len(drow)

    sh = db.add(Table(
        "delivery", "shipments", "Home deliveries", "شحنات التوصيل للمنازل", "Delivery Operations",
        [
            C("shipment_id", "integer", "internal_reference", "clear", "Shipment ID", "رقم الشحنة", nn=True),
            C("order_id", "integer", "internal_reference", "clear", "Order", "الطلب", nn=True),
            C("driver_id", "integer", "employee_id", "clear", "Driver", "المندوب"),
            C("recipient_name", "varchar(120)", "full_name", "clear", "Recipient name", "اسم المستلم"),
            C("recipient_mobile", "varchar(20)", "phone", "clear", "Recipient mobile", "جوال المستلم"),
            C("short_address", "varchar(8)", "national_address", "clear", "Short address", "العنوان المختصر"),
            C("drop_geo", "jsonb", "geolocation", "json", "Drop-off pin {lat, lng, accuracy_m}", "موقع التسليم"),
            C("delivery_instructions", "varchar(200)", "free_text_personal", "free_text", "Customer delivery instructions",
              "تعليمات التوصيل من العميل", contains=("phone", "disability", "street_address")),
            C("status", "varchar(12)", "internal_reference", "clear", "Delivery status", "حالة التوصيل", nn=True),
            C("dispatched_at", "timestamptz", "timestamp", "clear", "Dispatched", "وقت الإرسال"),
            C("delivered_at", "timestamptz", "timestamp", "clear", "Delivered", "وقت التسليم"),
        ],
        pk=("shipment_id",),
        fks=[fk("order_id", "sales.orders", "order_id"), fk("driver_id", "delivery.drivers", "driver_id", declared=False)],
        defects=[
            D("orphan_fk", "driver_id", 0.01, start=n_drv + 500),
            D("null", "recipient_mobile", 0.01),
            D("inconsistent_format", "recipient_mobile", 0.05, fmt="phone"),
        ],
    ))
    srow = []
    recent_ship: list[tuple[int, int, datetime, Person]] = []
    for (oid, cid, channel, t, status, total, _) in st["order_meta"]:
        if channel == "store" or status == "cancelled" or cid is None:
            continue
        p = people[cid - 1]
        sid = len(srow) + 1
        rec = p if g.chance(0.85) else g.contact(nationality=p.nationality, family=(p.family_ar, p.family_en))
        disp = after(g, t, 60, 60 * 30)
        dstat = "in_transit" if status == "processing" else g.rng.choices(("delivered", "failed", "returned"), weights=(94, 4, 2), k=1)[0]
        instr = None
        if g.chance(0.4):
            instr, ents = compose(g.choice(DELIVERY_INSTRUCTIONS)[1], person_slots(g, p))
            db.annotate(sh, "delivery_instructions", sid, ents)
        lat, lng = p.address.lat + g.rng.gauss(0, 0.0005), p.address.lng + g.rng.gauss(0, 0.0005)
        drv_id = g.rng.randint(1, n_drv)
        srow.append([sid, oid, drv_id, rec.full_ar if g.chance(0.7) else rec.full_en, rec.mobile, p.address.short_address,
                     {"lat": round(lat, 6), "lng": round(lng, 6), "accuracy_m": g.rng.randint(3, 60)}, instr, dstat,
                     ts(disp), ts(after(g, disp, 20, 60 * 8)) if dstat == "delivered" else None])
        if t > datetime(2026, 4, 1):
            recent_ship.append((sid, drv_id, disp, p))
    db.emit(sh, srow)

    tp = db.add(Table(
        "delivery", "tracking_points", "Driver GPS breadcrumbs during deliveries", "مسار GPS للمندوب أثناء التوصيل",
        "Delivery Operations",
        [
            C("point_id", "bigint", "internal_reference", "clear", "Point ID", "رقم النقطة", nn=True),
            C("shipment_id", "integer", "internal_reference", "clear", "Shipment", "الشحنة", nn=True),
            C("driver_id", "integer", "employee_id", "clear", "Driver", "المندوب"),
            C("lat", "numeric(9,6)", "geolocation", "abbreviated", "Latitude", "خط العرض", nn=True),
            C("lon", "numeric(9,6)", "geolocation", "abbreviated", "Longitude", "خط الطول", nn=True),
            C("speed_kmh", "smallint", "internal_reference", "clear", "Speed km/h", "السرعة"),
            C("recorded_at", "timestamptz", "timestamp", "clear", "Recorded at", "وقت التسجيل", nn=True),
        ],
        pk=("point_id",),
        fks=[fk("shipment_id", "delivery.shipments", "shipment_id"), fk("driver_id", "delivery.drivers", "driver_id", declared=False)],
    ))
    trow = []
    for (sid, drv_id, disp, p) in recent_ship:
        lat, lng = g.latlng(p.address.city, 0.05)
        t = disp
        for _ in range(g.rng.randint(4, 8)):
            lat += (p.address.lat - lat) * 0.35
            lng += (p.address.lng - lng) * 0.35
            t = after(g, t, 2, 9)
            trow.append([len(trow) + 1, sid, drv_id, f"{lat:.6f}", f"{lng:.6f}", g.rng.randint(0, 90), ts(t)])
    db.emit(tp, trow)
    db.restrict(tp, "employee_monitoring", len(trow),
                "Continuous location tracking of drivers: allowed for delivery operations only, not for performance scoring "
                "without notice.",
                "تتبع مستمر لموقع المناديب: مسموح لعمليات التوصيل فقط، ولا يستخدم لتقييم الأداء دون إشعار.",
                "PDPL purpose limitation; transparency to data subjects")


# ---------------------------------------------------------------- support
def _support(db: Database, st: dict) -> None:
    g = db.gen("support")
    people = st["customers"]
    tk = db.add(Table(
        "support", "tickets", "Customer-care tickets", "تذاكر خدمة العملاء", "Customer Care",
        [
            C("ticket_id", "integer", "internal_reference", "clear", "Ticket ID", "رقم التذكرة", nn=True),
            C("ticket_no", "varchar(16)", "internal_reference", "clear", "Ticket number", "رقم البلاغ", nn=True),
            C("customer_id", "integer", "username_or_account", "clear", "Customer", "العميل"),
            C("channel", "varchar(12)", "internal_reference", "clear", "Contact channel", "قناة التواصل"),
            C("category", "varchar(20)", "internal_reference", "clear", "Category", "التصنيف"),
            C("body", "text", "free_text_personal", "free_text", "Customer's message", "رسالة العميل",
              contains=("phone", "national_id", "iqama_number", "email", "iban", "full_name", "health_condition",
                        "card_token_or_last4", "national_address")),
            C("status", "varchar(10)", "internal_reference", "clear", "Status", "الحالة", nn=True),
            C("priority", "varchar(8)", "internal_reference", "clear", "Priority", "الأولوية"),
            C("opened_at", "timestamptz", "timestamp", "clear", "Opened", "وقت الفتح", nn=True),
            C("closed_at", "timestamptz", "timestamp", "clear", "Closed", "وقت الإغلاق"),
            C("agent_emp_id", "integer", "employee_id", "clear", "Assigned agent (employee)", "الموظف المسؤول"),
        ],
        pk=("ticket_id",),
        fks=[fk("customer_id", "crm.customers", "customer_id"), fk("agent_emp_id", "hr.employees", "emp_id", declared=False)],
        defects=[D("orphan_fk", "agent_emp_id", 0.01, start=st["n_emp"] + 1000)],
        csv_export="rawabi_support_tickets.csv",
    ))
    msg = db.add(Table(
        "support", "ticket_messages", "Conversation messages on tickets", "رسائل المحادثة على التذاكر", "Customer Care",
        [
            C("message_id", "integer", "internal_reference", "clear", "Message ID", "رقم الرسالة", nn=True),
            C("ticket_id", "integer", "internal_reference", "clear", "Ticket", "التذكرة", nn=True),
            C("sender_type", "varchar(10)", "internal_reference", "clear", "Sender (customer/agent/bot)", "المرسل", nn=True),
            C("message_text", "text", "free_text_personal", "free_text", "Message text", "نص الرسالة",
              contains=("phone", "national_id", "iqama_number", "email", "iban", "full_name", "health_condition",
                        "card_token_or_last4", "national_address", "name_part")),
            C("sent_at", "timestamptz", "timestamp", "clear", "Sent", "وقت الإرسال", nn=True),
        ],
        pk=("message_id",),
        fks=[fk("ticket_id", "support.tickets", "ticket_id")],
    ))
    agents = st["emp_by_dept"][2] or [1]
    names = st["product_names"]
    trow, mrow = [], []
    replies_ar = ("أهلاً {name}، نعتذر عن التأخير وتم رفع طلبك للقسم المختص.", "شكراً لتواصلك، تم تحديث بياناتك.",
                  "تم إصدار الاسترداد وسيظهر خلال ٥ أيام عمل.")
    replies_en = ("Hi {name}, sorry for the delay - we've escalated this.", "Thanks, your details have been updated.",
                  "Refund issued; it will appear within 5 working days.")
    cats = ("delivery", "refund", "product", "account", "payment", "other")
    same_lang = {lg: [t for t in RETAIL_TICKETS if t[0] == lg] for lg in ("ar", "en", "mix")}
    for tid in range(1, db.n(4000, 30) + 1):
        cid = g.rng.randint(1, st["n_cust"]) if g.chance(0.95) else None
        p = people[cid - 1] if cid else g.person()
        lang, tpl = g.choice(RETAIL_TICKETS)
        slots = person_slots(g, p)
        slots["order_no"] = f"SO-{g.rng.choice((2024, 2025, 2026))}-{g.rng.randint(1, st['n_orders']):07d}"
        slots["product"] = g.choice(names)[0 if lang == "ar" else 1]
        body, ents = compose(tpl, slots)
        opened = recent_ts(g, datetime(2023, 1, 1))
        status = g.rng.choices(("open", "pending", "closed"), weights=(8, 7, 85), k=1)[0]
        trow.append([tid, f"TCK-{opened.year}-{tid:06d}", cid, g.choice(("phone", "whatsapp", "email", "app_chat", "x")),
                     g.choice(cats), body, status, g.choice(("low", "normal", "high")), ts(opened),
                     ts(after(g, opened, 30, 60 * 72)) if status == "closed" else None, g.choice(agents)])
        db.annotate(tk, "body", tid, ents)
        t = opened
        mid = len(mrow) + 1
        mrow.append([mid, tid, "customer", body, ts(t)])
        db.annotate(msg, "message_text", mid, ents)
        for k in range(g.rng.randint(0, 4)):
            t = after(g, t, 5, 600)
            if k % 2 == 0:
                tpl = g.choice(replies_ar if lang == "ar" else replies_en)
                nm = p.first_ar if lang == "ar" else p.first_en
                text, ents2 = compose(tpl.replace("{name}", "{nm}"), {"nm": (nm, "name_part")})
                sender = "agent" if g.chance(0.8) else "bot"
            else:
                lang2, tpl2 = g.choice(same_lang[lang])
                slots2 = person_slots(g, p)
                slots2["order_no"] = slots["order_no"]
                slots2["product"] = slots["product"]
                text, ents2 = compose(tpl2, slots2)
                sender = "customer"
            mid = len(mrow) + 1
            mrow.append([mid, tid, sender, text, ts(t)])
            db.annotate(msg, "message_text", mid, ents2)
    db.emit(tk, trow)
    db.emit(msg, mrow)
    db.restrict(tk, "unstructured_personal_data", sum(1 for a in db.annotations if a["table"] == "tickets"),
                "Free-text bodies contain identifiers, bank details and health remarks; mask before analytics or AI use.",
                "نصوص البلاغات تحتوي على معرفات وبيانات بنكية وملاحظات صحية؛ يجب إخفاؤها قبل التحليل أو استخدام الذكاء الاصطناعي.",
                "PDPL data minimisation; sensitive data handling", column="body")


# ---------------------------------------------------------------- marketing
def _marketing(db: Database, st: dict) -> None:
    g = db.gen("marketing")
    people = st["customers"]
    camp = db.add(Table(
        "marketing", "campaigns", "Marketing campaigns", "الحملات التسويقية", "Marketing",
        [
            C("campaign_id", "integer", "internal_reference", "clear", "Campaign ID", "رقم الحملة", nn=True),
            C("name_en", "varchar(80)", "public_info", "clear", "Campaign name (English)", "اسم الحملة بالإنجليزية", nn=True),
            C("name_ar", "varchar(80)", "public_info", "clear", "Campaign name (Arabic)", "اسم الحملة بالعربية"),
            C("channel", "varchar(10)", "internal_reference", "clear", "Channel", "القناة", nn=True),
            C("start_date", "date", "timestamp", "clear", "Start date", "تاريخ البداية"),
            C("end_date", "date", "timestamp", "clear", "End date", "تاريخ النهاية"),
            C("budget_sar", "numeric(12,2)", "business_metric", "clear", "Budget (SAR)", "الميزانية"),
            C("legal_basis", "varchar(24)", "internal_reference", "clear", "Declared legal basis", "الأساس النظامي المعلن"),
            C("created_by", "integer", "employee_id", "clear", "Created by (employee)", "أنشئت بواسطة"),
        ],
        pk=("campaign_id",),
        fks=[fk("created_by", "hr.employees", "emp_id")],
    ))
    themes = (("Ramadan Offers", "عروض رمضان"), ("Eid Gifts", "هدايا العيد"), ("Back to School", "العودة للمدارس"),
              ("National Day", "اليوم الوطني"), ("White Friday", "الجمعة البيضاء"), ("Summer Sale", "تخفيضات الصيف"),
              ("Founding Day", "يوم التأسيس"), ("New App Launch", "إطلاق التطبيق الجديد"))
    crow = []
    mkt = st["emp_by_dept"][6] or [1]
    for cid in range(1, 41):
        th = themes[(cid - 1) % len(themes)]
        y = 2023 + (cid - 1) // 14
        start = g.date_between(date(y, 1, 1), date(y, 12, 1))
        crow.append([cid, f"{th[0]} {y}", f"{th[1]} {y}", g.choice(("sms", "email", "push", "whatsapp")), d(start),
                     d(start + timedelta(days=g.rng.randint(5, 30))), money(g.rng.randrange(20000, 900000, 5000) * 100),
                     g.choice(("consent", "consent", "legitimate_interest", None)) or "not_recorded", g.choice(mkt)])
    db.emit(camp, crow)

    cons = db.add(Table(
        "marketing", "consents", "Consent records per purpose (incomplete)", "سجلات الموافقة لكل غرض (غير مكتملة)", "Marketing",
        [
            C("consent_id", "integer", "internal_reference", "clear", "Consent record ID", "رقم سجل الموافقة", nn=True),
            C("customer_id", "integer", "username_or_account", "clear", "Customer", "العميل", nn=True),
            C("purpose", "varchar(24)", "consent_or_preference", "clear", "Purpose", "الغرض", nn=True),
            C("status", "varchar(10)", "consent_or_preference", "clear", "granted / refused / withdrawn", "الحالة", nn=True),
            C("captured_at", "timestamptz", "timestamp", "clear", "When captured", "وقت التسجيل"),
            C("source", "varchar(12)", "internal_reference", "clear", "Capture channel", "قناة التسجيل"),
            C("notice_version", "varchar(8)", "internal_reference", "clear", "Privacy-notice version shown", "إصدار إشعار الخصوصية"),
            C("ip_address", "inet", "ip_address", "clear", "IP at capture (web/app)", "عنوان IP عند التسجيل"),
        ],
        pk=("consent_id",),
        fks=[fk("customer_id", "crm.customers", "customer_id")],
        defects=[D("null", "captured_at", 0.08), D("null", "notice_version", 0.15)],
    ))
    purposes = ("marketing_sms", "marketing_email", "push_offers", "profiling", "third_party_sharing")
    corow = []
    granted: set[tuple[int, str]] = set()
    for cid in range(1, st["n_cust"] + 1):
        if not g.chance(0.55):
            continue
        for pur in g.rng.sample(purposes, g.rng.randint(1, 4)):
            stt = g.rng.choices(("granted", "refused", "withdrawn"), weights=(60, 30, 10), k=1)[0]
            if stt == "granted":
                granted.add((cid, pur))
            src = g.choice(("app", "web", "store", "call_center"))
            corow.append([len(corow) + 1, cid, pur, stt, ts(recent_ts(g, st["cust_reg"][cid - 1])), src,
                          g.choice(("v1.0", "v1.1", "v2.0")), g.ipv4() if src in ("app", "web") else None])
    db.emit(cons, corow)
    db.restrict(cons, "incomplete_proof",
                sum(1 for r in corow if r[4] is None or r[6] is None),
                "Consent records missing capture time or notice version cannot prove valid consent.",
                "سجلات موافقة تنقصها وقت التسجيل أو إصدار الإشعار ولا تصلح كإثبات للموافقة.",
                "PDPL Implementing Regulation: proof of consent")

    aud = db.add(Table(
        "marketing", "audience_members", "Campaign target lists (exported from CRM)", "قوائم استهداف الحملات (مصدرة من CRM)",
        "Marketing",
        [
            C("row_id", "integer", "internal_reference", "clear", "Row ID", "رقم السجل", nn=True),
            C("campaign_id", "integer", "internal_reference", "clear", "Campaign", "الحملة", nn=True),
            C("customer_id", "integer", "username_or_account", "clear", "Customer", "العميل"),
            C("email", "varchar(120)", "email", "clear", "E-mail (copy)", "البريد الإلكتروني (نسخة)"),
            C("mobile", "varchar(20)", "phone", "clear", "Mobile (copy)", "الجوال (نسخة)"),
            C("added_at", "timestamptz", "timestamp", "clear", "Added to list", "وقت الإضافة"),
            C("source_list", "varchar(30)", "internal_reference", "clear", "Source list", "القائمة المصدر"),
        ],
        pk=("row_id",),
        fks=[fk("campaign_id", "marketing.campaigns", "campaign_id"),
             fk("customer_id", "crm.customers", "customer_id", declared=False)],
        defects=[D("orphan_fk", "customer_id", 0.01, start=st["n_cust"] + 5000),
                 D("inconsistent_format", "mobile", 0.07, fmt="phone")],
    ))
    arow = []
    not_ok = 0
    chan_purpose = {"sms": "marketing_sms", "whatsapp": "marketing_sms", "email": "marketing_email", "push": "push_offers"}
    for _ in range(db.n(15000, 100)):
        c = g.choice(crow)
        cid = g.rng.randint(1, st["n_cust"])
        p = people[cid - 1]
        if (cid, chan_purpose[c[3]]) not in granted:
            not_ok += 1
        arow.append([len(arow) + 1, c[0], cid, p.email, p.mobile, ts(recent_ts(g, datetime(2023, 1, 1))),
                     g.choice(("crm_export_q1", "crm_export_q3", "loyalty_gold", "app_active_90d"))])
    db.emit(aud, arow)
    db.restrict(aud, "marketing_not_consented", not_ok,
                "Audience rows for customers with no granted consent for the campaign's channel: must not be contacted.",
                "سجلات في قوائم الحملات لعملاء دون موافقة على قناة الحملة: لا يجوز التواصل معهم.",
                "PDPL consent for direct marketing")


# ---------------------------------------------------------------- finance
def _finance(db: Database, st: dict) -> None:
    g = db.gen("finance")
    sup = db.add(Table(
        "finance", "suppliers", "Supplier master (companies)", "السجل الرئيسي للموردين (شركات)", "Finance",
        [
            C("supplier_id", "integer", "company_identifier", "clear", "Supplier ID", "رقم المورد", nn=True),
            C("supplier_code", "varchar(10)", "company_identifier", "clear", "Supplier code", "رمز المورد", nn=True),
            C("name_en", "varchar(120)", "public_info", "clear", "Company name (English)", "اسم الشركة بالإنجليزية", nn=True),
            C("name_ar", "varchar(120)", "public_info", "clear", "Company name (Arabic)", "اسم الشركة بالعربية"),
            C("cr_number", "varchar(10)", "company_identifier", "clear", "Commercial registration (CR)", "السجل التجاري"),
            C("vat_number", "varchar(15)", "company_identifier", "clear", "VAT registration number", "الرقم الضريبي"),
            C("city", "varchar(40)", "public_info", "clear", "City", "المدينة"),
            C("contact_person", "varchar(120)", "full_name", "clear", "Account manager at supplier", "مسؤول التواصل لدى المورد"),
            C("contact_mobile", "varchar(16)", "phone", "clear", "Contact mobile", "جوال مسؤول التواصل"),
            C("contact_email", "varchar(120)", "email", "clear", "Contact e-mail", "بريد مسؤول التواصل"),
            C("iban", "varchar(34)", "iban", "clear", "Company bank account (IBAN)", "الحساب البنكي للشركة",
              override={"pdpl": "non_personal", "flags": [], "ndmo": "confidential", "identifier": "none",
                        "reason": "Account belongs to a legal entity, not a natural person"}),
            C("payment_terms", "varchar(8)", "internal_reference", "clear", "Payment terms", "شروط الدفع"),
        ],
        pk=("supplier_id",),
        defects=[D("null", "vat_number", 0.03), D("null", "cr_number", 0.02)],
    ))
    words = (("الأفق", "Al Ofuq"), ("المسار", "Al Masar"), ("الريادة", "Al Riyadah"), ("النخبة", "Al Nukhbah"),
             ("الواحة", "Al Waha"), ("السنابل", "Al Sanabel"), ("الجزيرة الخضراء", "Green Peninsula"), ("الصقر", "Al Saqr"),
             ("البيان", "Al Bayan"), ("النجم الساطع", "Bright Star"), ("الرواد", "Al Ruwad"), ("الشروق", "Al Shurooq"))
    kinds = (("للتجارة", "Trading Co."), ("للاستيراد", "Import Co."), ("للتوزيع", "Distribution"), ("للصناعة", "Industries"),
             ("للخدمات اللوجستية", "Logistics"))
    srow = []
    for i in range(1, db.n(150, 10) + 1):
        w = g.choice(words)
        k = g.choice(kinds)
        city = g.city()
        p = g.person(city=city, email_domain=f"{w[1].lower().replace(' ', '')}.example")
        srow.append([i, f"SUP-{i:05d}", f"{w[1]} {k[1]}", f"شركة {w[0]} {k[0]}", g.cr(city), g.vat(), city.en, p.full_en,
                     p.mobile_intl, p.email, g.iban(), g.choice(("NET30", "NET45", "NET60", "COD"))])
    db.emit(sup, srow)

    inv = db.add(Table(
        "finance", "supplier_invoices", "Supplier invoices (ZATCA e-invoices)", "فواتير الموردين (فواتير إلكترونية)", "Finance",
        [
            C("invoice_id", "integer", "internal_reference", "clear", "Invoice ID", "رقم الفاتورة الداخلي", nn=True),
            C("supplier_id", "integer", "company_identifier", "clear", "Supplier", "المورد", nn=True),
            C("invoice_no", "varchar(20)", "internal_reference", "clear", "Supplier invoice number", "رقم فاتورة المورد", nn=True),
            C("invoice_date", "date", "timestamp", "clear", "Invoice date (Gregorian)", "تاريخ الفاتورة", nn=True),
            C("invoice_date_hijri", "varchar(10)", "timestamp", "clear", "Invoice date (Hijri)", "تاريخ الفاتورة (هجري)"),
            C("due_date", "date", "timestamp", "clear", "Due date", "تاريخ الاستحقاق"),
            C("amount_excl_vat", "numeric(14,2)", "business_metric", "clear", "Amount excl. VAT (SAR)", "المبلغ قبل الضريبة", nn=True),
            C("vat_amount", "numeric(14,2)", "business_metric", "clear", "VAT (SAR)", "الضريبة", nn=True),
            C("total_amount", "numeric(14,2)", "business_metric", "clear", "Total (SAR)", "الإجمالي", nn=True),
            C("supplier_vat", "varchar(15)", "company_identifier", "clear", "Supplier VAT number on invoice", "الرقم الضريبي للمورد"),
            C("status", "varchar(10)", "internal_reference", "clear", "Status", "الحالة", nn=True),
            C("posted_date_txt", "varchar(20)", "timestamp", "clear", "Posting date (legacy text field)", "تاريخ الترحيل (حقل نصي قديم)"),
        ],
        pk=("invoice_id",),
        fks=[fk("supplier_id", "finance.suppliers", "supplier_id")],
        defects=[D("mixed_date_format", "posted_date_txt", 0.12), D("out_of_range", "vat_amount", 0.004, values=["-15.00"])],
    ))
    irow = []
    for i in range(1, db.n(3000, 30) + 1):
        s = g.choice(srow)
        dt = g.date_between(date(2023, 1, 1), AS_OF)
        amt = g.rng.randrange(500_00, 900_000_00)
        vat = amt * 15 // 100
        irow.append([i, s[0], f"INV-{dt.year}-{g.digits(6)}", d(dt), to_hijri(dt), d(dt + timedelta(days=45)), money(amt),
                     money(vat), money(amt + vat), s[5], g.choice(("paid", "paid", "approved", "pending", "disputed")),
                     d(dt + timedelta(days=g.rng.randint(0, 10)))])
    db.emit(inv, irow)


# ---------------------------------------------------------------- legacy
def _legacy(db: Database, st: dict) -> None:
    g = db.gen("legacy")
    old = db.add(Table(
        "legacy", "customers_2015", "Old POS loyalty import (Arabic column names, unowned)",
        "استيراد قديم لعملاء نقاط البيع (أسماء أعمدة عربية، بلا مالك)", "IT (unowned)",
        [
            C("رقم_العميل", "integer", "username_or_account", "arabic", "Old customer number", "رقم العميل القديم", nn=True),
            C("الاسم", "varchar(120)", "full_name", "arabic", "Customer name", "اسم العميل"),
            C("رقم_الهوية", "varchar(14)", "national_id", "arabic", "National ID", "رقم الهوية"),
            C("الجوال", "varchar(20)", "phone", "arabic", "Mobile", "الجوال"),
            C("المدينة", "varchar(40)", "city_region", "arabic", "City", "المدينة"),
            C("تاريخ_الميلاد", "varchar(16)", "date_of_birth", "arabic", "Date of birth (text, mixed formats)", "تاريخ الميلاد (نص بصيغ مختلفة)"),
            C("البريد", "varchar(120)", "email", "arabic", "E-mail", "البريد الإلكتروني"),
            C("ملاحظات", "text", "free_text_personal", "arabic", "Cashier notes", "ملاحظات الكاشير",
              contains=("phone", "health_condition")),
            C("آخر_زيارة", "varchar(20)", "timestamp", "arabic", "Last visit (text)", "آخر زيارة (نص)"),
        ],
        pk=("رقم_العميل",),
        defects=[
            D("mixed_date_format", "تاريخ_الميلاد", 0.3),
            D("invalid_checksum", "رقم_الهوية", 0.03),
            D("inconsistent_format", "الجوال", 0.25, fmt="phone"),
            D("inconsistent_format", "رقم_الهوية", 0.04, fmt="arabic_digits"),
        ],
    ))
    orow = []
    notes = ("يفضل التواصل بعد المغرب", "عميل مميز", "[[health_condition:مريض قلب]] - يحتاج مساعدة في حمل المشتريات",
             "رقم أخوه {other_phone}", "", "طلب فاتورة باسم الشركة")
    for i in range(1, db.n(1500, 20) + 1):
        p = g.person(saudi_share=0.85)
        note = g.choice(notes)
        text, ents = compose(note, person_slots(g, p)) if note else (None, [])
        orow.append([100000 + i, p.full_ar, p.id_number if p.is_saudi else None, p.mobile, p.address.city.ar, d(p.dob),
                     p.email if g.chance(0.4) else None, text,
                     d(g.date_between(date(2014, 1, 1), date(2018, 12, 31)))])
        db.annotate(old, "ملاحظات", 100000 + i, ents)
    db.emit(old, orow)
    db.restrict(old, "retention_exceeded", len(orow),
                "Whole table: last activity 2014-2018, no owner, no purpose; candidate for secure deletion.",
                "الجدول كاملاً: آخر نشاط ٢٠١٤-٢٠١٨، بلا مالك ولا غرض؛ مرشح للحذف الآمن.",
                "PDPL Art. 18 (destroy when purpose ends)")

    card = db.add(Table(
        "legacy", "pos_card_log", "Old POS card log (BAD PRACTICE: full card numbers stored)",
        "سجل بطاقات نقاط البيع القديم (ممارسة خاطئة: تخزين أرقام البطاقات كاملة)", "IT (unowned)",
        [
            C("fld_a1", "bigint", "internal_reference", "cryptic", "Log row ID", "رقم السجل", nn=True),
            C("fld_a2", "varchar(19)", "card_number", "cryptic", "Full card number (PAN) - test numbers", "رقم البطاقة كاملاً (أرقام اختبار)"),
            C("fld_a3", "varchar(5)", "card_token_or_last4", "cryptic", "Card expiry MM/YY", "تاريخ انتهاء البطاقة"),
            C("fld_a4", "varchar(80)", "full_name", "cryptic", "Cardholder name", "اسم حامل البطاقة"),
            C("fld_a5", "numeric(10,2)", "transaction_amount", "cryptic", "Amount (SAR)", "المبلغ"),
            C("fld_a6", "varchar(20)", "timestamp", "cryptic", "Transaction time (text)", "وقت العملية (نص)"),
            C("fld_a7", "varchar(16)", "internal_reference", "cryptic", "Store code", "رمز الفرع"),
            C("fld_a8", "char(3)", "credential_secret", "cryptic", "Card security code (CVV)", "رمز التحقق من البطاقة"),
        ],
        pk=("fld_a1",),
        defects=[D("invalid_checksum", "fld_a2", 0.02, validator="luhn")],
    ))
    crow = []
    for i in range(1, db.n(2000, 20) + 1):
        pan, scheme = g.test_card()
        p = g.person(saudi_share=0.7)
        dt = recent_ts(g, datetime(2016, 1, 1), datetime(2019, 12, 31), skew=1.0)
        crow.append([i, pan, f"{g.rng.randint(1, 12):02d}/{g.rng.randint(19, 27)}", p.full_en.upper(),
                     money(g.rng.randrange(1000, 500000)), dt.isoformat(" "),
                     f"RWB-{g.choice(('RUH', 'JED', 'DMM'))}-{g.rng.randint(1, 9):02d}", g.digits(3)])
    db.emit(card, crow)
    db.restrict(card, "prohibited_storage", len(crow),
                "Full PAN and CVV stored in clear: prohibited by PCI DSS; must be purged, never used.",
                "تخزين رقم البطاقة كاملاً ورمز التحقق بنص واضح: محظور وفق معيار PCI DSS ويجب حذفه.",
                "PCI DSS 3.2/3.3 (industry rule, not PDPL)")

    tmp = db.add(Table(
        "legacy", "tmp_import_2019", "Unknown spreadsheet import (cryptic columns)", "استيراد جدول بيانات مجهول (أعمدة مبهمة)",
        "IT (unowned)",
        [
            C("col_01", "integer", "internal_reference", "cryptic", "Row number", "رقم الصف", nn=True),
            C("col_02", "varchar(120)", "full_name", "cryptic", "Person name", "اسم الشخص"),
            C("col_03", "varchar(20)", "phone", "cryptic", "Mobile", "الجوال"),
            C("col_04", "varchar(10)", "national_id", "cryptic", "National ID", "رقم الهوية"),
            C("col_05", "varchar(120)", "email", "cryptic", "E-mail", "البريد الإلكتروني"),
            C("col_06", "varchar(40)", "city_region", "cryptic", "City", "المدينة"),
            C("col_07", "numeric(10,2)", "transaction_amount", "cryptic", "Spend amount", "مبلغ الإنفاق"),
            C("col_08", "varchar(20)", "timestamp", "cryptic", "Date (text)", "التاريخ (نص)"),
            C("col_09", "varchar(34)", "iban", "cryptic", "IBAN", "الآيبان"),
            C("col_10", "varchar(10)", "date_of_birth", "cryptic", "Date of birth", "تاريخ الميلاد"),
            C("attr_x", "varchar(6)", "gender", "cryptic", "Gender", "الجنس"),
            C("attr_y", "varchar(20)", "nationality", "cryptic", "Nationality (Arabic)", "الجنسية"),
        ],
        pk=("col_01",),
        defects=[D("mixed_date_format", "col_08", 0.2), D("null", "col_04", 0.05), D("duplicate", None, 0.03,
                 mutate={"col_02": "space", "col_03": "phone"})],
    ))
    trow = []
    for i in range(1, db.n(1200, 20) + 1):
        p = g.person(saudi_share=1.0, min_age=26, max_age=70)
        trow.append([i, p.full_ar if g.chance(0.6) else p.full_en, p.mobile, p.id_number, p.email, p.address.city.ar,
                     money(g.rng.randrange(1000, 2_000_000)), d(g.date_between(date(2018, 6, 1), date(2019, 12, 31))),
                     g.iban(), d(p.dob), g.choice(("ذكر", "أنثى", "M", "F", "male", "female")),
                     NAT_BY_CODE[p.nationality][1]])
    db.emit(tmp, trow)
    db.restrict(tmp, "unknown_purpose", len(trow),
                "No owner, source or purpose recorded; personal data cannot be used until a purpose and legal basis are documented.",
                "لا يوجد مالك أو مصدر أو غرض مسجل؛ لا يجوز استخدام البيانات الشخصية حتى يوثق الغرض والأساس النظامي.",
                "PDPL purpose limitation; records of processing")
