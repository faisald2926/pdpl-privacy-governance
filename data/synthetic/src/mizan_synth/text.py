"""Free-text composer with span annotations.

Templates use two kinds of placeholders:

* ``{slot}``            replaced by a slot value; if the slot is typed, the span
                         is annotated with that taxonomy type
* ``[[type:literal]]``  a literal span annotated with ``type`` (e.g. a health remark)

``compose`` returns the text plus a list of ``{"type", "start", "end"}``
entities (Python string offsets), which become row-level ground truth.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from .reference import parse_table

_TOKEN = re.compile(r"\{([a-z_0-9]+)\}|\[\[([a-z_]+):([^\]]+)\]\]")

# A slot resolves to text, or to (text, type_key) when it should be annotated.
SlotValue = str | tuple[str, str | None]
Slots = dict[str, SlotValue | Callable[[], SlotValue]]


def compose(template: str, slots: Slots) -> tuple[str, list[dict[str, Any]]]:
    out: list[str] = []
    ents: list[dict[str, Any]] = []
    pos = 0
    length = 0
    for m in _TOKEN.finditer(template):
        lit = template[pos : m.start()]
        out.append(lit)
        length += len(lit)
        if m.group(1):
            val = slots[m.group(1)]
            if callable(val):
                val = val()
            text, typ = (val, None) if isinstance(val, str) else val
        else:
            text, typ = m.group(3), m.group(2)
        if typ:
            ents.append({"type": typ, "start": length, "end": length + len(text)})
        out.append(text)
        length += len(text)
        pos = m.end()
    out.append(template[pos:])
    return "".join(out), ents


def templates(block: str) -> list[tuple[str, str]]:
    """``lang|template`` lines."""
    return [(lang, tpl) for lang, tpl in parse_table(block, 2)]


RETAIL_TICKETS = templates(
    """
ar|السلام عليكم، طلبي رقم {order_no} متأخر أكثر من أسبوع، أرجو التواصل معي على {phone}.
ar|وصلني الطلب {order_no} ناقص قطعة، رقم هويتي {national_id} إذا تحتاجونه للتحقق.
ar|أبغى أسترجع المبلغ على حسابي {iban} باسم {full_name_ar}.
ar|المنتج وصل مكسور، أرسلت الصور على الإيميل {email}.
ar|الطلب فيه أنسولين ولازم يكون مبرد [[health_condition:لأني مريض سكري]]، أرجو التوصيل قبل العصر.
ar|[[health_condition:الوالدة عندها زهايمر]] وما ترد على الجوال، الرجاء التواصل مع أخوي على {other_phone}.
ar|تم خصم المبلغ مرتين من بطاقتي المنتهية بـ {last4}، الرجاء المراجعة.
ar|كيف أغير عنوان التوصيل؟ العنوان المختصر الجديد {short_address}.
ar|استفسار عن أوقات دوام فرع {city_ar} في رمضان.
ar|المندوب كان تعامله سيئ وما التزم بالوقت.
ar|متى يتوفر المنتج {product} مرة ثانية؟
ar|[[health_condition:أنا حامل]] وما أقدر أشيل الكراتين الثقيلة، الرجاء التوصيل لباب الشقة.
ar|رقم الإقامة حقي {iqama} وأبي أحدث بياناتي في الحساب.
ar|نقاط الولاء ما انضافت على طلبي الأخير {order_no}.
ar|اتصلت على خدمة العملاء ٣ مرات بدون فايدة، أبي أكلم مشرف. جوالي {phone}.
ar|الكود ما اشتغل في السلة، وش الحل؟
en|Hi, my order {order_no} still hasn't arrived. Please call me on {phone_intl}.
en|I was charged twice on my card ending {last4}. Please refund to {iban}.
en|[[health_condition:My son has a severe peanut allergy]], please confirm the snack box has no nuts.
en|Please update my email to {email}, the old one is no longer active.
en|The driver left the parcel at the wrong building. My address is {full_address_en}.
en|Do you deliver to {city_en} on Fridays?
en|Item {product} arrived damaged. Requesting a replacement.
en|[[health_condition:I'm recovering from back surgery]] so I can't pick up from the store, please deliver.
en|My national ID is {national_id}; the app says it is already registered to another account.
en|Great service, thank you!
en|Where can I find my e-invoice for order {order_no}?
mix|hala, wain tlbi {order_no}? sar lih 5 ayam. jawali {phone}
mix|abi arj3 al mablagh, al iban {iban} b ism {full_name_en}
"""
)

RETURN_REASONS = templates(
    """
ar|المقاس غير مناسب
ar|المنتج معيب
ar|اللون مختلف عن الصورة
ar|غيرت رأيي
ar|وصل متأخر ولم أعد بحاجة له
ar|[[health_condition:سبب لي حساسية جلدية]]
en|Wrong size
en|Defective item
en|Changed my mind
en|Not as described
en|[[health_condition:Caused an allergic skin reaction]]
en|Duplicate order
"""
)

DELIVERY_INSTRUCTIONS = templates(
    """
ar|اتصل قبل الوصول على {phone}
ar|البوابة الخلفية، رمز الباب {door_code}
ar|بجوار مسجد حي {district_ar}
ar|إذا ما رديت كلم زوجتي على {other_phone}
ar|سلمه لحارس العمارة
ar|[[disability:أنا على كرسي متحرك]]، الرجاء التسليم عند الباب
en|Leave at the door
en|Call {phone_intl} on arrival
en|Building {building_no}, 3rd floor, flat 12
en|Please do not ring the bell, baby sleeping
en|[[disability:Hearing impaired - please text, do not call]] {phone}
en|Hand to security at gate 2
"""
)

CLINIC_NOTES = templates(
    """
en|Pt c/o {symptom} x{days} days. Hx of {dx}. On {med}. BP {bp}. Plan: {plan}. F/U {weeks} wks.
en|Follow-up visit for {dx}. Labs reviewed. Continue {med}. Spoke to pt's son {relative_name} ({phone}) re: results.
en|New pt, referred from {city_en}. {dx} suspected. Ordered labs. Advised diet + exercise.
en|Pt anxious about results; discussed {dx}. Started {med}. Next appt in {weeks} weeks.
ar|المريض يشكو من {symptom_ar} منذ {days} أيام. لديه {dx_ar}. تم صرف {med}. المراجعة بعد {weeks} أسابيع.
ar|مراجعة دورية لحالة {dx_ar}. الضغط {bp}. التواصل مع المرافق {relative_name_ar} على {phone}.
ar|تم إبلاغ المريض بالنتائج. يحتاج تحويل إلى أخصائي. رقم الملف {mrn}.
"""
)

FINTECH_TICKETS = templates(
    """
en|I didn't make this transaction of SAR {amount} at {merchant}. Please block my card ending {last4}.
en|My BNPL installment shows overdue but salary was deposited to {iban}.
en|Lost my phone, please disable device {device} on my wallet {wallet_no}.
en|KYC keeps failing. My iqama is {iqama} and it was renewed last month.
en|Please change my registered mobile to {phone_intl}.
en|Why was my credit limit reduced? I never missed a payment.
ar|تم إيقاف المحفظة بعد التحقق، رقم هويتي {national_id}.
ar|تحويل بمبلغ {amount} ريال لم يصل للمستفيد {full_name_ar}.
ar|أبغى أسدد القسط كامل، تواصلوا معي على {phone}.
ar|[[health_condition:كنت منوم في المستشفى]] ولهذا تأخرت في السداد، أرجو إعفائي من الغرامة.
ar|التطبيق يطلب صورة سيلفي ثانية والكاميرا ما تشتغل.
mix|7wlt flous ams w ma wslt, raqm al 7wala {txn_ref}
"""
)

AML_NOTES = templates(
    """
en|Name screening partial match against watchlist; analyst cleared as false positive.
en|Bureau report flags [[criminal_record:prior conviction for cheque fraud]]; escalated to compliance.
en|Unusual cash-in pattern, 9 top-ups below threshold within 48h.
ar|تطابق جزئي مع قائمة العقوبات، تم الرفع للالتزام.
ar|العميل لديه [[criminal_record:قضية احتيال مالي سابقة]] حسب الإفادة.
en|PEP check: customer declared relative in public office.
"""
)

TELECOM_COMPLAINTS = templates(
    """
ar|الشبكة ضعيفة جداً في حي {district_ar} خاصة بالليل.
ar|تم تفعيل خدمة بدون علمي على الرقم {phone}، أرجو إلغاؤها واسترجاع المبلغ.
ar|أرجو إرسال الفاتورة على {email}.
ar|نقلت رقمي من مشغل آخر وما زال الرقم {phone} موقوف.
en|My number {phone_intl} was ported without my consent.
en|Roaming charges on my last bill are wrong. Account holder {full_name_en}.
en|Internet speed is far below the plan in {city_en}.
en|Please stop the marketing SMS, I never agreed to them.
mix|el net 5arban, raqmi {phone}
"""
)

SCHOOL_NOTES = templates(
    """
ar|الطالب [[health_condition:يعاني من الربو]] ويحتاج بخاخ أثناء حصة الرياضة.
ar|تم التواصل مع ولي الأمر {guardian_name_ar} على الرقم {phone} بخصوص الغياب.
ar|[[health_condition:حساسية شديدة من الفول السوداني]]، يمنع إعطاؤه أي وجبات من المقصف.
ar|الطالب متميز في الرياضيات ويرشح للمسابقات.
ar|تم استدعاء ولي الأمر بسبب سلوك الطالب في الفصل.
en|Student has [[health_condition:type 1 diabetes]]; guardian {guardian_name_en} ({phone}) informed of nurse plan.
en|[[health_condition:ADHD diagnosis on file]], extra exam time approved.
en|Excellent participation this term.
"""
)

LOGISTICS_NOTES = templates(
    """
en|Deliver to warehouse gate 3, contact {full_name_en} {phone}
en|Fragile - glass items. Receiver ID {national_id} required.
en|Consignee unreachable, retry tomorrow
ar|المستلم {full_name_ar} جوال {phone} العنوان المختصر {short_address}
ar|التسليم للمستودع فقط من ٨ صباحاً إلى ٤ عصراً
ar|يرجى الاتصال على {other_phone} قبل الوصول
"""
)

SICK_LEAVE_REASONS = parse_table(
    """
التهاب حاد في الحلق|Acute pharyngitis
إنفلونزا موسمية|Seasonal influenza
عملية جراحية في الركبة|Knee surgery
حصوات في الكلى|Kidney stones
صداع نصفي مزمن|Chronic migraine
كسر في اليد|Fractured hand
آلام أسفل الظهر|Lower back pain
التهاب المعدة والأمعاء|Gastroenteritis
مضاعفات بعد الولادة|Postpartum complications
متابعة نفسية - اكتئاب|Psychiatric follow-up - depression
كوفيد-19|COVID-19
ارتفاع ضغط الدم|Hypertension crisis
""",
    2,
)

PERFORMANCE_COMMENTS = parse_table(
    """
أداء ممتاز وتجاوز المستهدف|Excellent, exceeded targets
أداء جيد جداً|Very good performance
يحتاج إلى تطوير في مهارات التواصل|Needs to improve communication skills
تأخر متكرر عن الدوام وتم توجيه إنذار كتابي|Repeated lateness, written warning issued
إنذار نهائي بسبب عجز في الصندوق|Final warning for cash shortage
خصم ثلاثة أيام بسبب الغياب بدون عذر|Three days deduction for unexcused absence
مرشح للترقية|Recommended for promotion
""",
    2,
)
