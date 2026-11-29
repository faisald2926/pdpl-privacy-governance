"""Shifa Clinics (عيادات شفاء): held-out TEST company, an outpatient clinic chain.

Naming style is deliberately different from the training companies: heavy
abbreviations (pt_nid, rx_drug, dx_code), a cryptic lab-interface table and a
misleading ``remarks`` column. All patients, doctors and results are fictional.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from ..database import Database, DbMeta
from ..gen import Person
from ..model import C, D, PgArray, Table, fk
from ..reference import catalog as K
from ..reference import health as H
from ..text import CLINIC_NOTES, compose
from ._common import AS_OF, AS_OF_TS, after, d, money, person_slots, recent_ts, to_hijri, ts

META = DbMeta(
    name="shifa_clinic",
    company_en="Shifa Clinics Co.",
    company_ar="شركة عيادات شفاء",
    sector="healthcare",
    split="test",
    description_en="Fictional outpatient clinic chain: patients, appointments, encounters, diagnoses, prescriptions, "
    "laboratory, premarital screening, insurance claims and staff. Held-out TEST database.",
    description_ar="سلسلة عيادات خارجية وهمية: المرضى والمواعيد والزيارات والتشخيصات والوصفات والمختبر وفحص ما قبل الزواج "
    "ومطالبات التأمين والكادر. قاعدة بيانات اختبار محجوزة.",
    schema_owners={
        "emr": ("Medical Records", "السجلات الطبية"),
        "lab": ("Laboratory", "المختبر"),
        "billing": ("Revenue Cycle", "دورة الإيرادات"),
        "staff": ("Medical Administration", "الإدارة الطبية"),
    },
)

DX_W = [float(x[3]) for x in H.DIAGNOSES]
DISABILITIES = (("لا يوجد", "none"), ("إعاقة بصرية", "visual impairment"), ("إعاقة حركية - كرسي متحرك", "wheelchair user"),
                ("إعاقة سمعية", "hearing impairment"), ("طيف التوحد", "autism spectrum"))


def build(db: Database) -> None:
    g = db.gen("main")
    # ---------------- staff
    clinics = db.add(Table(
        "staff", "clinics", "Clinic branches (published)", "فروع العيادات (منشورة)", "Medical Administration",
        [
            C("clinic_id", "integer", "public_info", "clear", "Clinic ID", "رقم العيادة", nn=True),
            C("clinic_nm_en", "varchar(80)", "public_info", "abbreviated", "Clinic name (English)", "اسم العيادة بالإنجليزية", nn=True),
            C("clinic_nm_ar", "varchar(80)", "public_info", "abbreviated", "Clinic name (Arabic)", "اسم العيادة بالعربية", nn=True),
            C("city", "varchar(40)", "public_info", "clear", "City", "المدينة"),
            C("tel", "varchar(12)", "public_info", "abbreviated", "Reception landline", "هاتف الاستقبال"),
            C("speciality", "varchar(40)", "public_info", "clear", "Speciality", "التخصص"),
        ],
        pk=("clinic_id",),
    ))
    crow = []
    for i in range(1, 19):
        city = g.city()
        sp_ar, sp_en = H.SPECIALTIES[(i - 1) % len(H.SPECIALTIES)]
        dar, den = g.choice(city.districts)
        crow.append([i, f"Shifa {den} - {sp_en}", f"شفاء {dar} - {sp_ar}", city.en, g.landline(city), sp_en])
    db.emit(clinics, crow)

    docs = db.add(Table(
        "staff", "practitioners", "Doctors and nurses", "الأطباء والممرضون", "Medical Administration",
        [
            C("dr_id", "integer", "employee_id", "abbreviated", "Practitioner ID", "رقم الممارس", nn=True),
            C("scfhs_lic", "varchar(12)", "employee_id", "abbreviated", "Professional licence number (health specialties registry)",
              "رقم الترخيص المهني"),
            C("dr_nm_ar", "varchar(120)", "full_name", "abbreviated", "Name (Arabic)", "الاسم بالعربية", nn=True),
            C("dr_nm_en", "varchar(120)", "full_name", "abbreviated", "Name (English)", "الاسم بالإنجليزية"),
            C("role", "varchar(12)", "job_info", "clear", "Role (doctor/nurse)", "الدور"),
            C("speciality", "varchar(40)", "job_info", "clear", "Speciality", "التخصص"),
            C("dr_nid", "varchar(10)", "national_id", "abbreviated", "National ID (Saudi staff)", "رقم الهوية"),
            C("dr_iqm", "varchar(10)", "iqama_number", "abbreviated", "Iqama (resident staff)", "رقم الإقامة"),
            C("dr_mob", "varchar(16)", "phone", "abbreviated", "Mobile", "الجوال"),
            C("monthly_sal", "numeric(10,2)", "salary_income", "abbreviated", "Monthly salary (SAR)", "الراتب الشهري"),
            C("clinic_id", "integer", "job_info", "clear", "Home clinic", "العيادة", nn=True),
            C("hired_on", "date", "timestamp", "clear", "Hire date", "تاريخ التعيين"),
        ],
        pk=("dr_id",),
        fks=[fk("clinic_id", "staff.clinics", "clinic_id")],
        defects=[D("invalid_checksum", "dr_iqm", 0.02)],
    ))
    drow = []
    for i in range(1, db.n(140, 12) + 1):
        p = g.person(saudi_share=0.4, min_age=26, max_age=64)
        role = "doctor" if g.chance(0.55) else "nurse"
        cl = g.rng.randint(1, len(crow))
        sal = g.rng.randrange(25000, 65000, 500) if role == "doctor" else g.rng.randrange(7000, 16000, 250)
        drow.append([i, ("1" if role == "doctor" else "2") + g.digits(2) + "R" + g.digits(7), p.full_ar, p.full_en, role,
                     crow[cl - 1][5], p.id_number if p.is_saudi else None, None if p.is_saudi else p.id_number,
                     p.mobile_intl, money(sal * 100), cl, d(g.date_between(date(2010, 1, 1), AS_OF - timedelta(days=30)))])
    db.emit(docs, drow)
    doctors = [r[0] for r in drow if r[4] == "doctor"] or [1]

    # ---------------- patients
    pts = db.add(Table(
        "emr", "patients", "Patient master index", "الفهرس الرئيسي للمرضى", "Medical Records",
        [
            C("pt_id", "integer", "medical_record_number", "abbreviated", "Patient internal ID", "المعرّف الداخلي للمريض", nn=True),
            C("mrn", "varchar(12)", "medical_record_number", "abbreviated", "Medical record number", "رقم الملف الطبي", nn=True),
            C("pt_nid", "varchar(10)", "national_id", "abbreviated", "Patient national ID", "رقم هوية المريض"),
            C("pt_iqm", "varchar(10)", "iqama_number", "abbreviated", "Patient iqama", "رقم إقامة المريض"),
            C("pt_pp_no", "varchar(12)", "passport_number", "abbreviated", "Passport (visitors)", "رقم الجواز (للزوار)"),
            C("pt_nm_ar", "varchar(120)", "full_name", "abbreviated", "Patient name (Arabic)", "اسم المريض", nn=True),
            C("pt_nm_en", "varchar(120)", "full_name", "abbreviated", "Patient name (English)", "اسم المريض بالإنجليزية"),
            C("sex", "char(1)", "gender", "clear", "Sex", "الجنس"),
            C("dob", "date", "date_of_birth", "abbreviated", "Date of birth", "تاريخ الميلاد"),
            C("dob_h", "varchar(10)", "date_of_birth", "abbreviated", "Date of birth (Hijri)", "تاريخ الميلاد هجري"),
            C("nat", "varchar(2)", "nationality", "abbreviated", "Nationality", "الجنسية"),
            C("marital", "varchar(10)", "marital_status", "clear", "Marital status", "الحالة الاجتماعية"),
            C("pt_mob", "varchar(20)", "phone", "abbreviated", "Mobile", "الجوال"),
            C("email", "varchar(120)", "email", "clear", "E-mail", "البريد الإلكتروني"),
            C("addr_short", "varchar(8)", "national_address", "abbreviated", "Short national address", "العنوان المختصر"),
            C("city", "varchar(40)", "city_region", "clear", "City", "المدينة"),
            C("blood_grp", "varchar(3)", "blood_type", "abbreviated", "Blood group", "فصيلة الدم"),
            C("disability_status", "varchar(40)", "disability", "clear", "Disability", "الإعاقة"),
            C("allergies", "text[]", "health_condition", "clear", "Known allergies", "الحساسية المعروفة"),
            C("guardian_nm", "varchar(120)", "family_member", "abbreviated", "Guardian name (minors)", "اسم ولي الأمر (للقاصرين)"),
            C("guardian_nid", "varchar(10)", "national_id", "abbreviated", "Guardian national ID", "هوية ولي الأمر"),
            C("remarks", "varchar(40)", "iqama_number", "misleading", "Sponsor's iqama number (stored in 'remarks')",
              "رقم إقامة الكفيل (مخزن في حقل الملاحظات)"),
            C("reg_dt", "timestamptz", "timestamp", "abbreviated", "Registered", "تاريخ التسجيل", nn=True),
            C("last_visit_dt", "timestamptz", "timestamp", "abbreviated", "Last visit", "آخر زيارة"),
        ],
        pk=("pt_id",),
        defects=[
            D("duplicate", None, 0.03, mutate={"pt_nm_en": "typo", "pt_mob": "phone", "mrn": "upper"}),
            D("invalid_checksum", "pt_nid", 0.015),
            D("inconsistent_format", "pt_mob", 0.08, fmt="phone"),
            D("null", "pt_mob", 0.02),
            D("stale_record", "last_visit_dt", 0.05, years=(8, 12)),
        ],
    ))
    n = db.n(4000, 50)
    people: list[Person] = []
    regs: list[datetime] = []
    prow = []
    for i in range(1, n + 1):
        minor = g.chance(0.22)
        p = g.person(saudi_share=0.7, min_age=0 if minor else 18, max_age=17 if minor else 88)
        if minor:
            guardian = g.person(nationality=p.nationality, gender="M", min_age=30, max_age=60,
                                family=(p.family_ar, p.family_en))
            p = g.child_of(guardian, max_age=17)
        else:
            guardian = None
        people.append(p)
        visitor = (not p.is_saudi) and g.chance(0.05)
        reg = recent_ts(g, max(datetime(2016, 1, 1), datetime.combine(p.dob, datetime.min.time())), skew=0.9)
        regs.append(reg)
        allergies = PgArray(sorted(g.rng.sample([a[1] if g.chance(0.6) else a[0] for a in H.ALLERGIES], g.rng.randint(1, 2)))) \
            if g.chance(0.18) else None
        sponsor = g.iqama() if (not p.is_saudi and g.chance(0.12)) else None
        dis = g.rng.choices(DISABILITIES, weights=(90, 3, 3, 2, 2), k=1)[0]
        prow.append([
            i, f"SH-{100000 + i:08d}", p.id_number if p.is_saudi else None,
            None if (p.is_saudi or visitor) else p.id_number, g.passport(p.nationality) if visitor else None,
            p.full_ar, p.full_en if g.chance(0.8) else None, p.gender, d(p.dob), to_hijri(p.dob) if g.chance(0.3) else None,
            p.nationality, p.marital if p.age() >= 18 else "single", p.mobile if not minor else guardian.mobile,
            p.email if (not minor and g.chance(0.5)) else None,
            p.address.short_address if g.chance(0.5) else None, p.address.city.en,
            g.rng.choices(H.BLOOD_TYPES, weights=H.BLOOD_W, k=1)[0] if g.chance(0.6) else None,
            dis[0] if g.chance(0.5) else dis[1], allergies,
            guardian.full_ar if guardian else None, guardian.id_number if guardian and guardian.is_saudi else None,
            sponsor, ts(reg), ts(recent_ts(g, reg, skew=0.6)),
        ])
    db.emit(pts, prow)
    db.restrict(pts, "minors_data", sum(1 for r in prow if r[19]),
                "Patients under 18: processing needs guardian consent and stricter access.",
                "مرضى دون ١٨ سنة: المعالجة تتطلب موافقة ولي الأمر ووصولاً أكثر تقييداً.",
                "PDPL / Implementing Regulation provisions on minors")

    # ---------------- appointments / encounters
    appt = db.add(Table(
        "emr", "appointments", "Appointments", "المواعيد", "Medical Records",
        [
            C("appt_id", "integer", "internal_reference", "abbreviated", "Appointment ID", "رقم الموعد", nn=True),
            C("pt_id", "integer", "medical_record_number", "abbreviated", "Patient", "المريض", nn=True),
            C("clinic_id", "integer", "internal_reference", "clear", "Clinic", "العيادة", nn=True),
            C("dr_id", "integer", "employee_id", "abbreviated", "Doctor", "الطبيب"),
            C("appt_ts", "timestamptz", "timestamp", "abbreviated", "Appointment time", "وقت الموعد", nn=True),
            C("status", "varchar(10)", "internal_reference", "clear", "Status", "الحالة", nn=True),
            C("pt_age", "smallint", "age", "abbreviated", "Patient age at booking", "عمر المريض عند الحجز"),
            C("visit_reason", "varchar(200)", "free_text_personal", "free_text", "Reason for visit (patient's words)",
              "سبب الزيارة بكلمات المريض", contains=("health_condition",)),
            C("booked_via", "varchar(10)", "internal_reference", "clear", "Booking channel", "قناة الحجز"),
            C("sms_reminder", "boolean", "consent_or_preference", "clear", "SMS reminder opted-in", "تفعيل تذكير الرسائل"),
        ],
        pk=("appt_id",),
        fks=[fk("pt_id", "emr.patients", "pt_id"), fk("clinic_id", "staff.clinics", "clinic_id"),
             fk("dr_id", "staff.practitioners", "dr_id")],
        defects=[D("out_of_range", "pt_age", 0.005, values=[-1, 150, 222])],
    ))
    enc = db.add(Table(
        "emr", "encounters", "Clinical encounters (visit notes, vitals)", "الزيارات السريرية (الملاحظات، العلامات الحيوية)",
        "Medical Records",
        [
            C("enc_id", "integer", "internal_reference", "abbreviated", "Encounter ID", "رقم الزيارة", nn=True),
            C("appt_id", "integer", "internal_reference", "abbreviated", "Appointment", "الموعد"),
            C("pt_id", "integer", "medical_record_number", "abbreviated", "Patient", "المريض", nn=True),
            C("dr_id", "integer", "employee_id", "abbreviated", "Treating doctor", "الطبيب المعالج"),
            C("enc_ts", "timestamptz", "timestamp", "abbreviated", "Encounter time", "وقت الزيارة", nn=True),
            C("chief_complaint", "varchar(80)", "health_condition", "clear", "Chief complaint", "الشكوى الرئيسية"),
            C("clinical_notes", "text", "free_text_personal", "free_text", "Doctor's free-text notes", "ملاحظات الطبيب",
              contains=("health_condition", "medication", "phone", "full_name", "medical_record_number")),
            C("vitals", "jsonb", "health_condition", "json", "Vital signs {bp, hr, temp, wt, ht, bmi, spo2}", "العلامات الحيوية"),
            C("fu_weeks", "smallint", "internal_reference", "abbreviated", "Follow-up in weeks", "المراجعة بعد (أسابيع)"),
        ],
        pk=("enc_id",),
        fks=[fk("appt_id", "emr.appointments", "appt_id"), fk("pt_id", "emr.patients", "pt_id"),
             fk("dr_id", "staff.practitioners", "dr_id")],
    ))
    dxt = db.add(Table(
        "emr", "diagnoses", "Diagnoses (ICD-10)", "التشخيصات (ICD-10)", "Medical Records",
        [
            C("dx_id", "integer", "internal_reference", "abbreviated", "Diagnosis row", "رقم التشخيص", nn=True),
            C("enc_id", "integer", "internal_reference", "abbreviated", "Encounter", "الزيارة", nn=True),
            C("pt_id", "integer", "medical_record_number", "abbreviated", "Patient", "المريض", nn=True),
            C("dx_code", "varchar(8)", "health_condition", "abbreviated", "ICD-10 code", "رمز التشخيص", nn=True),
            C("dx_desc", "varchar(120)", "health_condition", "abbreviated", "Diagnosis description", "وصف التشخيص"),
            C("dx_type", "varchar(10)", "internal_reference", "abbreviated", "Primary / secondary", "نوع التشخيص"),
        ],
        pk=("dx_id",),
        fks=[fk("enc_id", "emr.encounters", "enc_id"), fk("pt_id", "emr.patients", "pt_id")],
    ))
    rx = db.add(Table(
        "emr", "prescriptions", "Prescriptions", "الوصفات الطبية", "Medical Records",
        [
            C("rx_id", "integer", "internal_reference", "abbreviated", "Prescription ID", "رقم الوصفة", nn=True),
            C("enc_id", "integer", "internal_reference", "abbreviated", "Encounter", "الزيارة", nn=True),
            C("pt_id", "integer", "medical_record_number", "abbreviated", "Patient", "المريض", nn=True),
            C("rx_drug", "varchar(80)", "medication", "abbreviated", "Drug and strength", "الدواء والتركيز", nn=True),
            C("rx_freq", "varchar(20)", "medication", "abbreviated", "Frequency", "عدد المرات"),
            C("rx_days", "smallint", "medication", "abbreviated", "Duration (days)", "المدة بالأيام"),
            C("prescriber_id", "integer", "employee_id", "clear", "Prescriber", "الطبيب الواصف"),
            C("dispensed", "boolean", "internal_reference", "clear", "Dispensed", "تم الصرف"),
        ],
        pk=("rx_id",),
        fks=[fk("enc_id", "emr.encounters", "enc_id"), fk("pt_id", "emr.patients", "pt_id"),
             fk("prescriber_id", "staff.practitioners", "dr_id", declared=False)],
    ))
    arow, erow, xrow, rrow = [], [], [], []
    enc_meta: list[tuple[int, int, datetime, list[str]]] = []
    p_dx: dict[int, list] = {}
    for aid in range(1, db.n(20000, 150) + 1):
        pid = g.rng.randint(1, n)
        p = people[pid - 1]
        cl = g.rng.randint(1, len(crow))
        doc = g.choice(doctors)
        t = recent_ts(g, max(datetime(2023, 1, 1), regs[pid - 1]), AS_OF_TS + timedelta(days=30), skew=0.8)
        t = t.replace(minute=g.choice((0, 15, 30, 45)), second=0)
        future = t > AS_OF_TS
        status = "booked" if future else g.rng.choices(("attended", "no_show", "cancelled"), weights=(82, 10, 8), k=1)[0]
        if pid not in p_dx:
            p_dx[pid] = [g.rng.choices(H.DIAGNOSES, weights=DX_W, k=1)[0] for _ in range(g.rng.randint(1, 3))]
        dx = g.choice(p_dx[pid])
        reason = None
        if g.chance(0.5):
            reason = g.choice((f"متابعة {dx[1]}", f"follow-up {dx[2].lower()}", "تجديد الوصفة", "prescription refill",
                               f"{g.choice(H.SYMPTOMS)[0]} منذ أيام", "general check-up"))
        arow.append([aid, pid, cl, doc, ts(t), status, p.age(t.date()), reason, g.choice(("app", "call", "walk_in", "web")),
                     g.rng.choices((True, False, None), weights=(60, 15, 25), k=1)[0]])
        if status != "attended":
            continue
        eid = len(erow) + 1
        sym = g.choice(H.SYMPTOMS)
        meds = [H.MEDICATIONS[k] for k in dx[4].split()] if dx[4] else []
        med = g.choice(meds) if meds else None
        relative = g.contact(nationality=p.nationality, family=(p.family_ar, p.family_en))
        lang, tpl = g.choice(CLINIC_NOTES)
        slots = person_slots(g, p)
        slots.update({
            "symptom": sym[1], "symptom_ar": sym[0], "days": str(g.rng.randint(1, 14)), "weeks": str(g.rng.randint(1, 12)),
            "dx": (dx[2], "health_condition"), "dx_ar": (dx[1], "health_condition"),
            "med": ((med[1] if lang == "en" else med[0]) if med else "no medication", "medication" if med else None),
            "bp": f"{g.rng.randint(100, 170)}/{g.rng.randint(60, 105)}",
            "plan": g.choice(("labs", "ECG", "diet", "refer to specialist", "reassure")),
            "relative_name": (relative.full_en, "full_name"), "relative_name_ar": (relative.full_ar, "full_name"),
            "mrn": (prow[pid - 1][1], "medical_record_number"),
        })
        note, ents = compose(tpl, slots)
        age_now = p.age(t.date())
        if age_now >= 16:
            ht = g.gauss_int(168 if p.gender == "M" else 157, 8, 140, 200)
            bmi = min(48.0, max(16.0, g.rng.gauss(28.5, 5.5)))  # overweight/obesity is common in the adult population
        else:
            ht = g.gauss_int(55 + age_now * 7, 6, 45, 185)
            bmi = min(30.0, max(12.0, g.rng.gauss(16 + age_now * 0.3, 2.5)))
        wt = round(bmi * (ht / 100) ** 2, 1)
        vit = {"bp": slots["bp"], "hr": g.rng.randint(55, 120), "temp": round(g.rng.uniform(36.2, 39.4), 1), "wt": wt,
               "ht": ht, "bmi": round(wt / (ht / 100) ** 2, 1), "spo2": g.rng.randint(90, 100)}
        erow.append([eid, aid, pid, doc, ts(after(g, t, 5, 50)), sym[1] if lang == "en" else sym[0], note, vit,
                     g.choice((None, 1, 2, 4, 12))])
        db.annotate(enc, "clinical_notes", eid, ents)
        enc_meta.append((eid, pid, t, [dx[0]]))
        for k, dd in enumerate(p_dx[pid][: g.rng.randint(1, len(p_dx[pid]))]):
            xrow.append([len(xrow) + 1, eid, pid, dd[0], dd[2] if g.chance(0.7) else dd[1], "primary" if k == 0 else "secondary"])
        for mk in (dx[4].split() if dx[4] else [])[: g.rng.randint(0, 2)]:
            m_ar, m_en = H.MEDICATIONS[mk]
            rrow.append([len(rrow) + 1, eid, pid, m_en if g.chance(0.75) else m_ar, g.choice(("OD", "BID", "TID", "PRN", "مرة يومياً")),
                         g.choice((5, 7, 14, 30, 90)), doc, g.chance(0.85)])
    db.emit(appt, arow)
    db.emit(enc, erow)
    db.emit(dxt, xrow)
    db.emit(rx, rrow)

    # ---------------- premarital screening (genetic)
    pm = db.add(Table(
        "emr", "premarital_screening", "Premarital screening results (genetic blood disorders)",
        "نتائج فحص ما قبل الزواج (أمراض الدم الوراثية)", "Medical Records",
        [
            C("scr_id", "integer", "internal_reference", "abbreviated", "Screening ID", "رقم الفحص", nn=True),
            C("pt_id", "integer", "medical_record_number", "abbreviated", "Patient", "المريض", nn=True),
            C("partner_nid", "varchar(10)", "national_id", "abbreviated", "Fiancé(e)'s national ID", "هوية الطرف الآخر"),
            C("test_dt", "date", "timestamp", "abbreviated", "Test date", "تاريخ الفحص"),
            C("hb_electro", "varchar(6)", "genetic", "abbreviated", "Haemoglobin electrophoresis genotype", "النمط الجيني للهيموغلوبين"),
            C("sickle_sts", "varchar(10)", "genetic", "abbreviated", "Sickle-cell status", "حالة الخلايا المنجلية"),
            C("thal_sts", "varchar(10)", "genetic", "abbreviated", "Thalassaemia status", "حالة الثلاسيميا"),
            C("inf_panel", "varchar(40)", "health_condition", "abbreviated", "HIV / hepatitis B / C panel", "فحص الإيدز والتهاب الكبد"),
            C("compatible", "boolean", "genetic", "clear", "Couple genetically compatible", "توافق الزوجين وراثياً"),
        ],
        pk=("scr_id",),
        fks=[fk("pt_id", "emr.patients", "pt_id")],
    ))
    pmrow = []
    for pid, p in enumerate(people, start=1):
        if not (p.is_saudi and 18 <= p.age() <= 35 and g.chance(0.25)):
            continue
        geno = g.rng.choices(("HbAA", "HbAS", "HbSS", "HbAC"), weights=(80, 15, 2, 3), k=1)[0]
        thal = g.rng.choices(("normal", "trait", "major"), weights=(90, 9, 1), k=1)[0]
        pmrow.append([len(pmrow) + 1, pid, g.national_id(), d(g.date_between(date(2021, 1, 1), AS_OF)), geno,
                      {"HbAA": "normal", "HbAS": "carrier", "HbSS": "disease", "HbAC": "carrier"}[geno], thal,
                      "negative" if g.chance(0.98) else "HBsAg positive", not (geno != "HbAA" and g.chance(0.3))])
    db.emit(pm, pmrow)
    db.restrict(pm, "purpose_limited", len(pmrow),
                "Genetic results: only for the screening programme and the couple; never for insurance or employment.",
                "نتائج وراثية: لبرنامج الفحص والزوجين فقط، ولا تستخدم للتأمين أو التوظيف.",
                "PDPL Art. 1(11)-(12) genetic data")

    # ---------------- lab
    lo = db.add(Table(
        "lab", "lab_orders", "Laboratory orders", "طلبات المختبر", "Laboratory",
        [
            C("lab_order_id", "integer", "internal_reference", "clear", "Lab order ID", "رقم طلب المختبر", nn=True),
            C("enc_id", "integer", "internal_reference", "abbreviated", "Encounter", "الزيارة", nn=True),
            C("pt_id", "integer", "medical_record_number", "abbreviated", "Patient", "المريض", nn=True),
            C("test_cd", "varchar(8)", "health_condition", "abbreviated", "Test code", "رمز التحليل", nn=True),
            C("ordered_at", "timestamptz", "timestamp", "clear", "Ordered at", "وقت الطلب"),
            C("status", "varchar(10)", "internal_reference", "clear", "Status", "الحالة"),
        ],
        pk=("lab_order_id",),
        fks=[fk("enc_id", "emr.encounters", "enc_id"), fk("pt_id", "emr.patients", "pt_id")],
    ))
    lr = db.add(Table(
        "lab", "lis_result_feed", "Raw analyser interface feed (cryptic legacy columns)", "تغذية أجهزة التحليل الخام (أعمدة مبهمة)",
        "Laboratory",
        [
            C("fld_1", "bigint", "internal_reference", "cryptic", "Feed row", "رقم السجل", nn=True),
            C("fld_2", "integer", "internal_reference", "cryptic", "Lab order ID", "رقم طلب المختبر"),
            C("fld_3", "varchar(12)", "medical_record_number", "cryptic", "MRN", "رقم الملف الطبي"),
            C("fld_4", "varchar(8)", "health_condition", "cryptic", "Test code", "رمز التحليل"),
            C("fld_5", "varchar(12)", "health_condition", "cryptic", "Result value", "قيمة النتيجة"),
            C("fld_6", "varchar(10)", "internal_reference", "cryptic", "Unit", "الوحدة"),
            C("fld_7", "char(1)", "health_condition", "cryptic", "Abnormal flag H/L/N", "مؤشر غير طبيعي"),
            C("fld_8", "varchar(20)", "timestamp", "cryptic", "Result time (text)", "وقت النتيجة (نص)"),
        ],
        pk=("fld_1",),
        fks=[fk("fld_2", "lab.lab_orders", "lab_order_id", declared=False)],
        defects=[D("orphan_fk", "fld_2", 0.02, start=10_000_000), D("mixed_date_format", "fld_8", 0.1)],
    ))
    lorow, lrrow = [], []
    for (eid, pid, t, dxs) in enc_meta:
        if not g.chance(0.6):
            continue
        for test in g.rng.sample(H.LAB_TESTS, g.rng.randint(1, 3)):
            oid = len(lorow) + 1
            lorow.append([oid, eid, pid, test[0], ts(after(g, t, 10, 60)), g.choice(("resulted", "resulted", "cancelled"))])
            if lorow[-1][5] != "resulted":
                continue
            abnormal = g.chance(0.3)
            lo_, hi_ = (float(test[5]), float(test[6])) if abnormal else (float(test[3]), float(test[4]))
            val = round(g.rng.uniform(lo_, hi_), 1)
            flag = ("H" if val > float(test[4]) else "L") if abnormal else "N"
            lrrow.append([len(lrrow) + 1, oid, prow[pid - 1][1], test[0], str(val), test[2], flag,
                          after(g, t, 120, 60 * 30).isoformat(" ")])
    db.emit(lo, lorow)
    db.emit(lr, lrrow)

    # ---------------- billing
    pol = db.add(Table(
        "billing", "insurance_policies", "Patient insurance coverage", "التغطية التأمينية للمرضى", "Revenue Cycle",
        [
            C("policy_id", "integer", "internal_reference", "clear", "Policy row", "رقم السجل", nn=True),
            C("pt_id", "integer", "medical_record_number", "abbreviated", "Patient", "المريض", nn=True),
            C("insurer", "varchar(60)", "internal_reference", "clear", "Insurer", "شركة التأمين"),
            C("member_no", "varchar(16)", "insurance_policy", "clear", "Insurance member number", "رقم العضوية التأمينية"),
            C("policy_no", "varchar(16)", "insurance_policy", "clear", "Group policy number", "رقم الوثيقة"),
            C("class", "varchar(4)", "insurance_policy", "clear", "Coverage class", "فئة التغطية"),
            C("valid_to", "date", "timestamp", "clear", "Valid until", "صالحة حتى"),
            C("employer_nm", "varchar(120)", "job_info", "abbreviated", "Employer (group policy holder)", "جهة العمل"),
        ],
        pk=("policy_id",),
        fks=[fk("pt_id", "emr.patients", "pt_id")],
    ))
    polrow = []
    employers = ("شركة الأفق للتجارة", "Al Masar Logistics", "مستشفى خاص", "Najd Contracting", "شركة الواحة", "Government entity")
    for pid in range(1, n + 1):
        if g.chance(0.62):
            ins_ar, ins_en = g.choice(K.INSURERS)
            polrow.append([len(polrow) + 1, pid, ins_en, g.digits(8), "GP-" + g.digits(7), g.choice(("VIP", "A", "B", "C")),
                           d(g.date_between(AS_OF - timedelta(days=200), AS_OF + timedelta(days=365))), g.choice(employers)])
    db.emit(pol, polrow)
    pol_of = {r[1]: r[0] for r in polrow}

    clm = db.add(Table(
        "billing", "claims", "Insurance claims", "مطالبات التأمين", "Revenue Cycle",
        [
            C("claim_id", "integer", "internal_reference", "clear", "Claim ID", "رقم المطالبة", nn=True),
            C("enc_id", "integer", "internal_reference", "abbreviated", "Encounter", "الزيارة", nn=True),
            C("policy_id", "integer", "internal_reference", "clear", "Policy", "الوثيقة", nn=True),
            C("claim_amt", "numeric(10,2)", "transaction_amount", "abbreviated", "Claimed (SAR)", "المبلغ المطالب به", nn=True),
            C("approved_amt", "numeric(10,2)", "transaction_amount", "abbreviated", "Approved (SAR)", "المبلغ المعتمد"),
            C("status", "varchar(10)", "internal_reference", "clear", "Status", "الحالة", nn=True),
            C("rejection_reason", "varchar(200)", "free_text_personal", "free_text", "Rejection reason", "سبب الرفض",
              contains=("health_condition",)),
            C("submitted_at", "timestamptz", "timestamp", "clear", "Submitted", "وقت الإرسال"),
        ],
        pk=("claim_id",),
        fks=[fk("enc_id", "emr.encounters", "enc_id"), fk("policy_id", "billing.insurance_policies", "policy_id")],
        defects=[D("out_of_range", "approved_amt", 0.004, values=["-50.00", "999999.00"])],
    ))
    inv = db.add(Table(
        "billing", "invoices", "Patient invoices (cash / card part)", "فواتير المرضى (الجزء النقدي)", "Revenue Cycle",
        [
            C("inv_id", "integer", "internal_reference", "abbreviated", "Invoice ID", "رقم الفاتورة", nn=True),
            C("enc_id", "integer", "internal_reference", "abbreviated", "Encounter", "الزيارة", nn=True),
            C("pt_id", "integer", "medical_record_number", "abbreviated", "Patient", "المريض", nn=True),
            C("total", "numeric(10,2)", "transaction_amount", "clear", "Total (SAR)", "الإجمالي", nn=True),
            C("vat", "numeric(10,2)", "transaction_amount", "clear", "VAT (SAR)", "الضريبة"),
            C("paid_by", "varchar(10)", "internal_reference", "clear", "Payment means", "وسيلة الدفع"),
            C("card_l4", "char(4)", "card_token_or_last4", "abbreviated", "Card last 4", "آخر ٤ أرقام"),
            C("payer_ref", "varchar(12)", "national_id", "misleading", "National ID of the companion who paid",
              "هوية المرافق الذي دفع الفاتورة"),
            C("paid_at", "timestamptz", "timestamp", "clear", "Paid", "وقت الدفع"),
        ],
        pk=("inv_id",),
        fks=[fk("enc_id", "emr.encounters", "enc_id"), fk("pt_id", "emr.patients", "pt_id")],
    ))
    clrow, ivrow = [], []
    for (eid, pid, t, dxs) in enc_meta:
        amt = g.rng.randrange(150_00, 2500_00, 500)
        if pid in pol_of and g.chance(0.85):
            stt = g.rng.choices(("approved", "partial", "rejected", "pending"), weights=(70, 12, 10, 8), k=1)[0]
            rej = None
            if stt == "rejected":
                rej = g.choice((f"Diagnosis {dxs[0]} not covered under class C", "Pre-authorisation missing",
                                "التشخيص غير مشمول بالتغطية", "Duplicate claim", f"Exclusion: {dxs[0]} pre-existing condition"))
            appr = amt if stt == "approved" else (amt * 6 // 10 if stt == "partial" else (0 if stt == "rejected" else None))
            clrow.append([len(clrow) + 1, eid, pol_of[pid], money(amt), money(appr) if appr is not None else None, stt, rej,
                          ts(after(g, t, 60 * 24, 60 * 24 * 10))])
            if rej:
                ents = [{"type": "health_condition", "start": rej.index(dxs[0]), "end": rej.index(dxs[0]) + len(dxs[0])}] \
                    if dxs[0] in rej else []
                db.annotate(clm, "rejection_reason", len(clrow), ents)
            amt = amt // 5  # co-payment
        card = g.chance(0.6)
        ivrow.append([len(ivrow) + 1, eid, pid, money(amt), money(amt * 15 // 115), "card" if card else "cash",
                      g.last4() if card else None, g.national_id() if g.chance(0.15) else None, ts(after(g, t, 30, 120))])
    db.emit(clm, clrow)
    db.emit(inv, ivrow)

    # ---------------- digitised paper files (Arabic-script and transliterated column names)
    paper = db.add(Table(
        "emr", "milafat_waraqiya", "Digitised paper files from the first clinic (2009-2014)",
        "ملفات ورقية مرقمنة من العيادة الأولى (٢٠٠٩-٢٠١٤)", "Medical Records",
        [
            C("raqam_almilaf", "integer", "medical_record_number", "transliterated", "Paper file number", "رقم الملف الورقي", nn=True),
            C("اسم_المريض", "varchar(120)", "full_name", "arabic", "Patient name", "اسم المريض"),
            C("رقم_السجل_المدني", "varchar(14)", "national_id", "arabic", "Civil registry (national ID) number", "رقم السجل المدني"),
            C("هاتف", "varchar(20)", "phone", "arabic", "Phone", "الهاتف"),
            C("altashkhis", "varchar(120)", "health_condition", "transliterated", "Diagnosis (free text)", "التشخيص"),
            C("alhassasiya", "varchar(60)", "health_condition", "transliterated", "Allergies", "الحساسية"),
            C("ملاحظات_الطبيب", "text", "free_text_personal", "arabic", "Doctor's handwritten notes (transcribed)",
              "ملاحظات الطبيب المكتوبة بخط اليد", contains=("health_condition", "medication")),
            C("tarikh_alziyara", "varchar(20)", "timestamp", "transliterated", "Visit date (text)", "تاريخ الزيارة (نص)"),
        ],
        pk=("raqam_almilaf",),
        defects=[D("mixed_date_format", "tarikh_alziyara", 0.4), D("inconsistent_format", "هاتف", 0.3, fmt="phone"),
                 D("inconsistent_format", "رقم_السجل_المدني", 0.1, fmt="arabic_digits")],
    ))
    pprow = []
    for i in range(1, db.n(900, 10) + 1):
        p = g.person(saudi_share=1.0, min_age=20, max_age=80)
        dx = g.rng.choices(H.DIAGNOSES, weights=DX_W, k=1)[0]
        meds = [H.MEDICATIONS[k] for k in dx[4].split()] if dx[4] else []
        note = f"[[health_condition:{dx[1]}]]" + (f" - صرف [[medication:{meds[0][0]}]]" if meds else "") + " - مراجعة بعد شهر"
        text, ents = compose(note, {})
        pprow.append([5000 + i, p.full_ar, p.id_number, p.mobile, dx[1], g.choice(H.ALLERGIES)[0] if g.chance(0.15) else None,
                      text, d(g.date_between(date(2009, 1, 1), date(2014, 12, 31)))])
        db.annotate(paper, "ملاحظات_الطبيب", 5000 + i, ents)
    db.emit(paper, pprow)
    db.restrict(paper, "retention_exceeded", len(pprow),
                "Files untouched for 10+ years and not linked to the current EMR: review for archiving or destruction.",
                "ملفات لم تستخدم منذ أكثر من ١٠ سنوات وغير مرتبطة بالسجل الحالي: تراجع للأرشفة أو الإتلاف.",
                "Health-records retention rules; PDPL Art. 18")

    # ---------------- access audit
    acc = db.add(Table(
        "staff", "emr_access_log", "Who opened which patient file (audit)", "سجل الاطلاع على ملفات المرضى (تدقيق)",
        "Information Security",
        [
            C("log_id", "bigint", "internal_reference", "clear", "Log ID", "رقم السجل", nn=True),
            C("user_id", "integer", "employee_id", "clear", "Staff user", "المستخدم", nn=True),
            C("pt_id", "integer", "medical_record_number", "abbreviated", "Patient file opened", "ملف المريض"),
            C("action", "varchar(12)", "internal_reference", "clear", "Action", "الإجراء"),
            C("accessed_at", "timestamptz", "timestamp", "clear", "Time", "الوقت", nn=True),
            C("src_ip", "inet", "ip_address", "abbreviated", "Workstation IP", "عنوان IP"),
            C("ws_name", "varchar(16)", "internal_reference", "abbreviated", "Workstation", "محطة العمل"),
        ],
        pk=("log_id",),
        fks=[fk("user_id", "staff.practitioners", "dr_id", declared=False), fk("pt_id", "emr.patients", "pt_id", declared=False)],
        defects=[D("orphan_fk", "pt_id", 0.003, start=n + 10_000)],
    ))
    acrow = []
    for i in range(1, db.n(30000, 100) + 1):
        acrow.append([i, g.rng.randint(1, len(drow)), g.rng.randint(1, n), g.choice(("view", "view", "view", "edit", "print", "export")),
                      ts(recent_ts(g, datetime(2025, 1, 1))), f"10.{g.rng.randint(1, 40)}.{g.rng.randint(0, 255)}.{g.rng.randint(2, 254)}",
                      f"WS-{g.rng.randint(1, 18):02d}-{g.rng.randint(1, 30):02d}"])
    db.emit(acc, acrow)
