"""Manara Schools (مدارس المنارة الأهلية): TRAINING-ONLY company, private K-12 schools.

Column names are Arabic transliterations (ism_altalib, hawiyat_wali, ...): the
classifier must recognise content when the English lexicon does not help.
Almost every row describes a minor. All data is fictional.
"""

from __future__ import annotations

from datetime import date, datetime

from ..database import Database, DbMeta
from ..gen import Person
from ..model import C, D, Table, fk
from ..reference.names import TRIBES
from ..text import SCHOOL_NOTES, compose
from ._common import AS_OF, d, money, person_slots, recent_ts, to_hijri, ts

META = DbMeta(
    name="manara_schools",
    company_en="Manara Private Schools",
    company_ar="مدارس المنارة الأهلية",
    sector="education",
    split="train",
    description_en="Fictional private school group: students (minors), guardians, grades, attendance, nurse/behaviour notes, "
    "fees, teachers and bus pick-up points. Transliterated Arabic column names. Training-only database.",
    description_ar="مجموعة مدارس أهلية وهمية: الطلاب (قاصرون) وأولياء الأمور والدرجات والغياب وملاحظات الممرض والسلوك "
    "والرسوم والمعلمون ونقاط ركوب الحافلات. أسماء الأعمدة عربية بحروف لاتينية. قاعدة تدريب فقط.",
    schema_owners={
        "shuoon_tullab": ("Student Affairs", "شؤون الطلاب"),
        "akadimi": ("Academic Affairs", "الشؤون الأكاديمية"),
        "maliya": ("Finance", "المالية"),
        "muallimun": ("Human Resources", "الموارد البشرية"),
        "naql": ("Transport", "النقل المدرسي"),
    },
)

FAMILY_STATUS = (("يعيش مع والديه", 90), ("يتيم الأب", 4), ("يتيم الأم", 2), ("والدان منفصلان", 3.6), ("مجهول الأبوين", 0.4))
NEEDS = (("لا يوجد", 92), ("صعوبات تعلم", 3), ("فرط حركة وتشتت انتباه", 2), ("إعاقة سمعية", 1), ("إعاقة حركية", 1),
         ("طيف التوحد", 1))
SUBJECTS = ("الرياضيات", "العلوم", "اللغة العربية", "اللغة الإنجليزية", "الدراسات الإسلامية", "الاجتماعيات", "الحاسب")


def build(db: Database) -> None:
    g = db.gen("main")
    n_fam = db.n(1500, 20)
    guardians: list[Person] = []
    gt = db.add(Table(
        "shuoon_tullab", "awliya_alumur", "Guardians", "أولياء الأمور", "Student Affairs",
        [
            C("raqam_wali", "integer", "username_or_account", "transliterated", "Guardian ID", "رقم ولي الأمر", nn=True),
            C("ism_wali", "varchar(120)", "full_name", "transliterated", "Guardian name", "اسم ولي الأمر", nn=True),
            C("hawiyat_wali", "varchar(10)", "national_id", "transliterated", "Guardian national ID", "هوية ولي الأمر"),
            C("iqamat_wali", "varchar(10)", "iqama_number", "transliterated", "Guardian iqama", "إقامة ولي الأمر"),
            C("jawal_wali", "varchar(20)", "phone", "transliterated", "Guardian mobile", "جوال ولي الأمر"),
            C("barid_wali", "varchar(120)", "email", "transliterated", "Guardian e-mail", "بريد ولي الأمر"),
            C("mihnat_wali", "varchar(60)", "job_info", "transliterated", "Guardian occupation", "مهنة ولي الأمر"),
            C("dakhl_alusra", "numeric(10,2)", "salary_income", "transliterated", "Family monthly income (for fee discount)",
              "دخل الأسرة الشهري"),
            C("alunwan_almukhtasar", "varchar(8)", "national_address", "transliterated", "Short national address", "العنوان المختصر"),
        ],
        pk=("raqam_wali",),
        defects=[D("inconsistent_format", "jawal_wali", 0.12, fmt="phone"), D("invalid_checksum", "hawiyat_wali", 0.015)],
    ))
    grow = []
    for i in range(1, n_fam + 1):
        p = g.person(saudi_share=0.78, min_age=30, max_age=60, gender="M" if g.chance(0.8) else "F")
        guardians.append(p)
        grow.append([i, p.full_ar, p.id_number if p.is_saudi else None, None if p.is_saudi else p.id_number, p.mobile,
                     p.email if g.chance(0.6) else None,
                     g.choice(("موظف حكومي", "مهندس", "طبيب", "معلم", "أعمال حرة", "عسكري", "متقاعد")),
                     money(g.rng.randrange(6000, 60000, 500) * 100) if g.chance(0.4) else None,
                     p.address.short_address if g.chance(0.7) else None])
    db.emit(gt, grow)

    stt = db.add(Table(
        "shuoon_tullab", "altullab", "Students (all minors)", "الطلاب (جميعهم قاصرون)", "Student Affairs",
        [
            C("raqam_altalib", "integer", "username_or_account", "transliterated", "Student number", "رقم الطالب", nn=True),
            C("ism_altalib", "varchar(120)", "full_name", "transliterated", "Student name", "اسم الطالب", nn=True),
            C("hawiyat_altalib", "varchar(10)", "national_id", "transliterated", "Student national ID", "هوية الطالب"),
            C("iqamat_altalib", "varchar(10)", "iqama_number", "transliterated", "Student iqama", "إقامة الطالب"),
            C("aljins", "varchar(6)", "gender", "transliterated", "Gender", "الجنس"),
            C("tarikh_almilad", "date", "date_of_birth", "transliterated", "Date of birth", "تاريخ الميلاد"),
            C("tarikh_almilad_hijri", "varchar(10)", "date_of_birth", "transliterated", "Date of birth (Hijri)", "تاريخ الميلاد الهجري"),
            C("umr", "smallint", "age", "transliterated", "Age", "العمر"),
            C("aljinsiya", "varchar(2)", "nationality", "transliterated", "Nationality", "الجنسية"),
            C("alsaf", "varchar(20)", "education", "transliterated", "Grade level", "الصف"),
            C("al_qabila", "varchar(20)", "tribe_or_ethnicity", "transliterated", "Tribe", "القبيلة"),
            C("wad_alusra", "varchar(20)", "parent_unknown_indicator", "transliterated",
              "Family status (incl. orphan / parents-unknown)", "الوضع الأسري (يتيم / مجهول الأبوين)"),
            C("ihtiyajat_khassa", "varchar(30)", "disability", "transliterated", "Special needs", "الاحتياجات الخاصة"),
            C("sura_altalib", "varchar(200)", "photo", "transliterated", "Student photo URL", "رابط صورة الطالب"),
            C("qasir", "boolean", "minor_indicator", "transliterated", "Is a minor", "قاصر", nn=True),
            C("tarikh_altasjil", "timestamptz", "timestamp", "transliterated", "Enrolment date", "تاريخ التسجيل"),
        ],
        pk=("raqam_altalib",),
        defects=[D("out_of_range", "umr", 0.006, values=[0, 45, -2]), D("duplicate", None, 0.01, mutate={"ism_altalib": "space"})],
    ))
    link = db.add(Table(
        "shuoon_tullab", "talib_wali", "Student-guardian links", "ربط الطالب بولي الأمر", "Student Affairs",
        [
            C("raqam_altalib", "integer", "username_or_account", "transliterated", "Student", "الطالب", nn=True),
            C("raqam_wali", "integer", "username_or_account", "transliterated", "Guardian", "ولي الأمر", nn=True),
            C("silat_alqaraba", "varchar(10)", "family_member", "transliterated", "Relationship", "صلة القرابة"),
            C("wali_asasi", "boolean", "internal_reference", "transliterated", "Primary guardian", "ولي الأمر الأساسي"),
        ],
        pk=("raqam_altalib", "raqam_wali"),
        fks=[fk("raqam_altalib", "shuoon_tullab.altullab", "raqam_altalib"),
             fk("raqam_wali", "shuoon_tullab.awliya_alumur", "raqam_wali")],
    ))
    srow, lrow = [], []
    students: list[tuple[Person, int]] = []
    tribe_names = [t[0] for t in TRIBES]
    for fid, gp in enumerate(guardians, start=1):
        for _ in range(g.rng.choice((1, 1, 2, 2, 3))):
            c = g.child_of(gp, min_age=5, max_age=17)
            sid = len(srow) + 1
            students.append((c, fid))
            age = c.age()
            grade = max(1, min(12, age - 5))
            fs = g.rng.choices([f[0] for f in FAMILY_STATUS], weights=[f[1] for f in FAMILY_STATUS], k=1)[0]
            ne = g.rng.choices([x[0] for x in NEEDS], weights=[x[1] for x in NEEDS], k=1)[0]
            srow.append([sid, c.full_ar, c.id_number if c.is_saudi else None, None if c.is_saudi else c.id_number,
                         "ذكر" if c.gender == "M" else "أنثى", d(c.dob), to_hijri(c.dob), age, c.nationality,
                         f"الصف {grade}", g.choice(tribe_names) if (c.is_saudi and g.chance(0.35)) else None, fs, ne,
                         f"https://files.manara-schools.example/students/{g.uuid()}.jpg" if g.chance(0.8) else None, True,
                         ts(recent_ts(g, datetime(2015, 8, 1)))])
            lrow.append([sid, fid, "أب" if gp.gender == "M" else "أم", True])
    db.emit(stt, srow)
    db.emit(link, lrow)
    db.restrict(stt, "minors_data", len(srow),
                "Every row describes a child: guardian consent, strict access and no profiling or marketing.",
                "كل سجل يخص طفلاً: موافقة ولي الأمر ووصول مقيد ودون تنميط أو تسويق.",
                "PDPL / Implementing Regulation provisions on minors")
    db.restrict(stt, "excessive_collection", sum(1 for r in srow if r[10]),
                "Tribe recorded without any educational purpose (sensitive data, minimisation).",
                "تسجيل القبيلة دون غرض تعليمي (بيانات حساسة، تقليل البيانات).",
                "PDPL Art. 1(11) sensitive data; data minimisation", column="al_qabila")

    gr = db.add(Table(
        "akadimi", "aldarajat", "Grades per subject and term", "الدرجات لكل مادة وفصل", "Academic Affairs",
        [
            C("raqam_altalib", "integer", "username_or_account", "transliterated", "Student", "الطالب", nn=True),
            C("almadda", "varchar(30)", "education", "transliterated", "Subject", "المادة", nn=True),
            C("alfasl_aldirasi", "varchar(12)", "education", "transliterated", "Term", "الفصل الدراسي", nn=True),
            C("aldaraja", "numeric(5,2)", "education", "transliterated", "Score", "الدرجة"),
            C("altaqdir", "varchar(10)", "education", "transliterated", "Grade", "التقدير"),
        ],
        pk=("raqam_altalib", "almadda", "alfasl_aldirasi"),
        fks=[fk("raqam_altalib", "shuoon_tullab.altullab", "raqam_altalib")],
        defects=[D("out_of_range", "aldaraja", 0.003, values=["-5.00", "105.00", "999.00"])],
    ))
    grows = []
    for sid in range(1, len(students) + 1):
        for term in ("1446-1", "1446-2", "1447-1"):
            for subj in g.rng.sample(SUBJECTS, 5):
                sc = round(min(100, max(20, g.rng.gauss(82, 11))), 2)
                tq = "ممتاز" if sc >= 90 else ("جيد جداً" if sc >= 80 else ("جيد" if sc >= 65 else ("مقبول" if sc >= 50 else "راسب")))
                grows.append([sid, subj, term, f"{sc:.2f}", tq])
    db.emit(gr, grows)

    att = db.add(Table(
        "akadimi", "alghiyab", "Absences with reason", "الغياب مع السبب", "Academic Affairs",
        [
            C("raqam_alsijil", "integer", "internal_reference", "transliterated", "Record ID", "رقم السجل", nn=True),
            C("raqam_altalib", "integer", "username_or_account", "transliterated", "Student", "الطالب", nn=True),
            C("tarikh", "date", "timestamp", "transliterated", "Date", "التاريخ", nn=True),
            C("naw_alghiyab", "varchar(12)", "education", "transliterated", "Absence type", "نوع الغياب"),
            C("sabab", "varchar(120)", "free_text_personal", "transliterated", "Reason given by guardian", "السبب المقدم من ولي الأمر",
              contains=("health_condition",)),
        ],
        pk=("raqam_alsijil",),
        fks=[fk("raqam_altalib", "shuoon_tullab.altullab", "raqam_altalib")],
    ))
    reasons = (("مريض", "health_condition"), ("موعد في المستشفى", "health_condition"), ("ظرف عائلي", None), ("سفر", None),
               ("عملية لوز", "health_condition"), (None, None), ("حمى وزكام", "health_condition"))
    arow = []
    for i in range(1, db.n(20000, 50) + 1):
        sid = g.rng.randint(1, len(students))
        r, typ = g.choice(reasons)
        arow.append([i, sid, d(g.date_between(date(2025, 8, 24), AS_OF)), g.choice(("بعذر", "بدون عذر", "تأخر")), r])
        if r and typ:
            db.annotate(att, "sabab", i, [{"type": typ, "start": 0, "end": len(r)}])
    db.emit(att, arow)

    nt = db.add(Table(
        "akadimi", "mulahazat", "Nurse and behaviour notes", "ملاحظات الممرض والسلوك", "Student Affairs",
        [
            C("raqam_almulahaza", "integer", "internal_reference", "transliterated", "Note ID", "رقم الملاحظة", nn=True),
            C("raqam_altalib", "integer", "username_or_account", "transliterated", "Student", "الطالب", nn=True),
            C("katib", "integer", "employee_id", "transliterated", "Written by (staff)", "الكاتب (موظف)"),
            C("nass", "text", "free_text_personal", "transliterated", "Note text", "نص الملاحظة",
              contains=("health_condition", "phone", "full_name", "performance_or_discipline")),
            C("tarikh", "timestamptz", "timestamp", "transliterated", "Date", "التاريخ"),
        ],
        pk=("raqam_almulahaza",),
        fks=[fk("raqam_altalib", "shuoon_tullab.altullab", "raqam_altalib"),
             fk("katib", "muallimun.almuallimun", "raqam_almuallim", declared=False)],
    ))
    nrow = []
    n_teach = db.n(220, 10)
    for i in range(1, db.n(3000, 20) + 1):
        sid = g.rng.randint(1, len(students))
        c, fid = students[sid - 1]
        gp = guardians[fid - 1]
        s = person_slots(g, gp)
        s["guardian_name_ar"] = (gp.full_ar, "full_name")
        s["guardian_name_en"] = (gp.full_en, "full_name")
        lang, tpl = g.choice(SCHOOL_NOTES)
        txt, ents = compose(tpl, s)
        nrow.append([i, sid, g.rng.randint(1, n_teach), txt, ts(recent_ts(g, datetime(2024, 8, 25)))])
        db.annotate(nt, "nass", i, ents)
    db.emit(nt, nrow)

    fee = db.add(Table(
        "maliya", "alrusoom", "Tuition invoices and payments", "فواتير الرسوم الدراسية والسداد", "Finance",
        [
            C("raqam_alfatura", "integer", "internal_reference", "transliterated", "Invoice number", "رقم الفاتورة", nn=True),
            C("raqam_wali", "integer", "username_or_account", "transliterated", "Guardian", "ولي الأمر", nn=True),
            C("almablagh", "numeric(10,2)", "transaction_amount", "transliterated", "Amount (SAR)", "المبلغ"),
            C("alkhasm", "numeric(10,2)", "transaction_amount", "transliterated", "Discount (SAR)", "الخصم"),
            C("tariqat_aldaf", "varchar(12)", "internal_reference", "transliterated", "Payment method", "طريقة الدفع"),
            C("iban_alistirdad", "varchar(34)", "iban", "transliterated", "Refund IBAN", "آيبان الاسترداد"),
            C("mulahaza", "varchar(40)", "iban", "misleading", "Guardian's IBAN for instalment direct debit (in a 'note' field)",
              "آيبان ولي الأمر للخصم المباشر (في حقل ملاحظة)"),
            C("tarikh_aldaf", "varchar(20)", "timestamp", "transliterated", "Payment date (text)", "تاريخ الدفع (نص)"),
        ],
        pk=("raqam_alfatura",),
        fks=[fk("raqam_wali", "shuoon_tullab.awliya_alumur", "raqam_wali")],
        defects=[D("mixed_date_format", "tarikh_aldaf", 0.25), D("invalid_checksum", "iban_alistirdad", 0.03, validator="iban")],
    ))
    frow = []
    for fid in range(1, n_fam + 1):
        for term in range(3):
            amt = g.rng.randrange(8000_00, 35000_00, 500_00)
            frow.append([len(frow) + 1, fid, money(amt), money(amt // 10) if g.chance(0.25) else None,
                         g.choice(("سداد", "تحويل", "بطاقة", "نقدي")), g.iban() if g.chance(0.1) else None,
                         g.iban() if g.chance(0.08) else None,
                         d(g.date_between(date(2024, 8, 1), AS_OF))])
    db.emit(fee, frow)

    te = db.add(Table(
        "muallimun", "almuallimun", "Teachers and staff", "المعلمون والموظفون", "Human Resources",
        [
            C("raqam_almuallim", "integer", "employee_id", "transliterated", "Teacher number", "رقم المعلم", nn=True),
            C("alism", "varchar(120)", "full_name", "transliterated", "Name", "الاسم", nn=True),
            C("alhawiya", "varchar(10)", "national_id", "transliterated", "National ID", "الهوية"),
            C("aliqama", "varchar(10)", "iqama_number", "transliterated", "Iqama", "الإقامة"),
            C("almuahhal", "varchar(60)", "education", "transliterated", "Qualification", "المؤهل"),
            C("altakhassus", "varchar(40)", "job_info", "transliterated", "Subject taught", "التخصص"),
            C("alratib", "numeric(10,2)", "salary_income", "transliterated", "Salary", "الراتب"),
            C("aljawal", "varchar(20)", "phone", "transliterated", "Mobile", "الجوال"),
        ],
        pk=("raqam_almuallim",),
    ))
    trow = []
    for i in range(1, n_teach + 1):
        p = g.person(saudi_share=0.7, min_age=23, max_age=60, gender="F" if g.chance(0.55) else "M")
        trow.append([i, p.full_ar, p.id_number if p.is_saudi else None, None if p.is_saudi else p.id_number,
                     g.choice(("بكالوريوس تربية", "بكالوريوس رياضيات", "ماجستير لغة إنجليزية", "BEd Science", "دبلوم حاسب")),
                     g.choice(SUBJECTS), money(g.rng.randrange(5000, 18000, 250) * 100), p.mobile])
    db.emit(te, trow)

    bus = db.add(Table(
        "naql", "nuqat_alrukub", "Bus pick-up points (student homes)", "نقاط ركوب الحافلة (منازل الطلاب)", "Transport",
        [
            C("raqam_alnuqta", "integer", "internal_reference", "transliterated", "Point ID", "رقم النقطة", nn=True),
            C("raqam_altalib", "integer", "username_or_account", "transliterated", "Student", "الطالب", nn=True),
            C("khat_alard", "numeric(9,6)", "geolocation", "transliterated", "Latitude", "خط العرض"),
            C("khat_altool", "numeric(9,6)", "geolocation", "transliterated", "Longitude", "خط الطول"),
            C("raqam_alhafila", "varchar(8)", "internal_reference", "transliterated", "Bus number", "رقم الحافلة"),
            C("waqt_alrukub", "time", "timestamp", "transliterated", "Pick-up time", "وقت الركوب"),
        ],
        pk=("raqam_alnuqta",),
        fks=[fk("raqam_altalib", "shuoon_tullab.altullab", "raqam_altalib")],
    ))
    brow = []
    for sid, (c, fid) in enumerate(students, start=1):
        if g.chance(0.4):
            a = guardians[fid - 1].address
            brow.append([len(brow) + 1, sid, f"{a.lat:.6f}", f"{a.lng:.6f}", f"B-{g.rng.randint(1, 40):02d}",
                         f"06:{g.rng.randint(0, 59):02d}:00"])
    db.emit(bus, brow)
