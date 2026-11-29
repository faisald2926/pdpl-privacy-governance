"""Generic clinical vocabulary (ICD-10 codes, common medications, lab tests)."""

from __future__ import annotations

from . import parse_table

# ICD-10 | ar | en | weight | medication keys (space separated)
DIAGNOSES = parse_table(
    """
E11.9|داء السكري من النوع الثاني|Type 2 diabetes mellitus|14|MET INSG
I10|ارتفاع ضغط الدم الأساسي|Essential hypertension|12|AML LOS
E55.9|نقص فيتامين د|Vitamin D deficiency|12|VITD
J06.9|التهاب الجهاز التنفسي العلوي الحاد|Acute upper respiratory infection|14|PCM AMX
E78.5|فرط شحميات الدم|Hyperlipidemia|8|ATV
J45.909|الربو|Asthma|6|SAL
M54.5|ألم أسفل الظهر|Low back pain|8|IBU
K21.9|ارتجاع المريء|Gastro-oesophageal reflux disease|6|OMP
E66.9|السمنة|Obesity|6|
E03.9|قصور الغدة الدرقية|Hypothyroidism|4|LEV
F32.9|نوبة اكتئاب|Depressive episode|3|SER ESC
F41.1|اضطراب القلق العام|Generalized anxiety disorder|3|ESC
G43.9|الصداع النصفي|Migraine|4|SUM IBU
N39.0|التهاب المسالك البولية|Urinary tract infection|5|AMX
O24.4|سكري الحمل|Gestational diabetes|2|INSG
Z34.9|متابعة حمل طبيعي|Supervision of normal pregnancy|4|FOL
D57.3|سمة الخلايا المنجلية|Sickle-cell trait|2|FOL
D57.1|فقر الدم المنجلي|Sickle-cell disease|1|HYD FOL
D56.1|ثلاسيميا بيتا|Beta thalassaemia|1|FOL
B18.1|التهاب الكبد الوبائي ب المزمن|Chronic viral hepatitis B|1|TEN
L20.9|التهاب الجلد التأتبي|Atopic dermatitis|3|CET
M17.9|خشونة الركبة|Osteoarthritis of knee|4|IBU
K29.7|التهاب المعدة|Gastritis|4|OMP
Z00.0|فحص طبي عام|General medical examination|8|
"""
)

MEDICATIONS = {
    k: (ar, en)
    for k, ar, en in parse_table(
        """
MET|ميتفورمين ٥٠٠ ملغ|Metformin 500 mg
INSG|إنسولين جلارجين|Insulin glargine 100 U/mL
AML|أملوديبين ٥ ملغ|Amlodipine 5 mg
LOS|لوسارتان ٥٠ ملغ|Losartan 50 mg
VITD|فيتامين د٣ ٥٠٠٠٠ وحدة|Vitamin D3 50,000 IU
PCM|باراسيتامول ٥٠٠ ملغ|Paracetamol 500 mg
AMX|أموكسيسيلين ٥٠٠ ملغ|Amoxicillin 500 mg
ATV|أتورفاستاتين ٢٠ ملغ|Atorvastatin 20 mg
SAL|بخاخ سالبوتامول|Salbutamol inhaler 100 mcg
IBU|إيبوبروفين ٤٠٠ ملغ|Ibuprofen 400 mg
OMP|أوميبرازول ٢٠ ملغ|Omeprazole 20 mg
LEV|ليفوثيروكسين ٥٠ مكغ|Levothyroxine 50 mcg
SER|سيرترالين ٥٠ ملغ|Sertraline 50 mg
ESC|إسيتالوبرام ١٠ ملغ|Escitalopram 10 mg
SUM|سوماتريبتان ٥٠ ملغ|Sumatriptan 50 mg
FOL|حمض الفوليك ٥ ملغ|Folic acid 5 mg
HYD|هيدروكسي يوريا ٥٠٠ ملغ|Hydroxyurea 500 mg
TEN|تينوفوفير ٣٠٠ ملغ|Tenofovir 300 mg
CET|سيتريزين ١٠ ملغ|Cetirizine 10 mg
""",
        3,
    )
}

# code | en | unit | normal lo | normal hi | abnormal lo | abnormal hi
LAB_TESTS = parse_table(
    """
HBA1C|HbA1c|%|4.0|5.6|6.5|12.5
FBG|Fasting blood glucose|mg/dL|70|99|126|320
LDL|LDL cholesterol|mg/dL|60|129|160|240
VITD25|25-OH vitamin D|ng/mL|30|80|5|19
TSH|TSH|mIU/L|0.4|4.0|5.5|18
HGB|Haemoglobin|g/dL|12|16|7|10.5
CREA|Creatinine|mg/dL|0.6|1.2|1.6|4.5
ALT|ALT|U/L|7|55|80|300
""",
    7,
)

SYMPTOMS = parse_table(
    """
صداع|headache
سعال|cough
ألم في الصدر|chest pain
حرارة|fever
ألم في البطن|abdominal pain
دوخة|dizziness
ألم في الركبة|knee pain
ضيق تنفس|shortness of breath
""",
    2,
)

ALLERGIES = parse_table(
    """
البنسلين|Penicillin
الفول السوداني|Peanuts
أدوية السلفا|Sulfa drugs
اللاتكس|Latex
المأكولات البحرية|Shellfish
مضادات الالتهاب غير الستيرويدية|NSAIDs
""",
    2,
)

SPECIALTIES = parse_table(
    """
طب الأسرة|Family medicine
الباطنة|Internal medicine
طب الأطفال|Paediatrics
النساء والولادة|Obstetrics & gynaecology
العظام|Orthopaedics
الجلدية|Dermatology
الطب النفسي|Psychiatry
الغدد الصماء|Endocrinology
""",
    2,
)

BLOOD_TYPES = ("O+", "A+", "B+", "AB+", "O-", "A-", "B-", "AB-")
BLOOD_W = (38, 28, 20, 4, 4, 3, 2, 1)
