"""Logical domains, their grouping reasons and descriptions: taxonomy domain plus table semantics.

Each element joins the domain of its taxonomy type. Keys, timestamps and other technical
elements join the dominant domain of their table instead, so `orders.status` sits with
commerce, not with "technical". A domain's description (meaning, contents, boundaries,
relations) is templated here, AI-drafted in Phase 4 and always editable by a specialist.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.modules.discovery.taxonomy import taxonomy

TECHNICAL = frozenset({"technical", "business", "free_text"})

MEANING: dict[str, tuple[str, str]] = {
    "identity": (
        "Who a person is: names, official identifiers and core demographic attributes.",
        "من هو الشخص: الأسماء والمعرّفات الرسمية والسمات الديموغرافية الأساسية.",
    ),
    "contact": (
        "How a person can be reached: phone numbers and e-mail addresses.",
        "كيف يمكن الوصول إلى الشخص: أرقام الهاتف وعناوين البريد الإلكتروني.",
    ),
    "location": (
        "Where a person lives or is: addresses, cities and precise coordinates.",
        "أين يسكن الشخص أو يوجد: العناوين والمدن والإحداثيات الدقيقة.",
    ),
    "financial": (
        "A person's money: bank accounts, cards, salaries and credit.",
        "أموال الشخص: الحسابات البنكية والبطاقات والرواتب والائتمان.",
    ),
    "health": (
        "A person's physical or mental health, care and treatment (sensitive data).",
        "صحة الشخص البدنية أو النفسية ورعايته وعلاجه (بيانات حساسة).",
    ),
    "employment": (
        "A person's work: employee numbers, jobs, grades and performance.",
        "عمل الشخص: الأرقام الوظيفية والوظائف والمراتب والأداء.",
    ),
    "education": (
        "A person's schooling, qualifications and results.",
        "تعليم الشخص ومؤهلاته ونتائجه.",
    ),
    "family": (
        "A person's family: marital status, dependants and minors.",
        "أسرة الشخص: الحالة الاجتماعية والتابعون والقاصرون.",
    ),
    "special": (
        "Special categories under PDPL Art. 1(11): beliefs, origin, criminal records.",
        "الفئات الخاصة وفق المادة 1(11): المعتقد والأصل والسجل الجنائي.",
    ),
    "online": (
        "A person's digital footprint: accounts, devices, IP addresses and activity.",
        "الأثر الرقمي للشخص: الحسابات والأجهزة وعناوين IP والنشاط.",
    ),
    "commerce": (
        "What a person buys: orders, amounts, purchase history and loyalty.",
        "ما يشتريه الشخص: الطلبات والمبالغ وسجل المشتريات والولاء.",
    ),
    "business": (
        "The organisation's own reference data: products, suppliers and figures.",
        "بيانات المنشأة المرجعية: المنتجات والموردون والأرقام المجمعة.",
    ),
    "technical": (
        "System keys, codes, statuses and timestamps that hold records together.",
        "مفاتيح النظام والرموز والحالات والطوابع الزمنية التي تربط السجلات.",
    ),
    "free_text": (
        "Free text that may contain personal data of any kind.",
        "نص حر قد يحتوي بيانات شخصية من أي نوع.",
    ),
}


@dataclass
class DomainDraft:
    key: str
    columns: list[str] = field(default_factory=list)  # column ids
    types: Counter[str] = field(default_factory=Counter)
    tables: Counter[str] = field(default_factory=Counter)  # table id -> columns
    personal: int = 0
    sensitive: int = 0
    related: Counter[tuple[str, str]] = field(default_factory=Counter)  # (domain, table id)


@dataclass(frozen=True)
class Element:
    column_id: str
    table_id: str
    type_key: str
    pdpl: str


def table_domain(elements: Sequence[Element]) -> str:
    """The table's dominant non-technical domain (personal elements weigh more)."""
    weights: Counter[str] = Counter()
    for e in elements:
        domain = taxonomy().type(e.type_key).domain
        if domain in TECHNICAL:
            continue
        weights[domain] += 1 + (e.pdpl != "non_personal") + 2 * (e.pdpl == "sensitive")
    if weights:
        return weights.most_common(1)[0][0]
    business = sum(1 for e in elements if taxonomy().type(e.type_key).domain == "business")
    return "business" if business else "technical"


def element_domain(element: Element, table_dom: str) -> str:
    domain = taxonomy().type(element.type_key).domain
    return table_dom if domain in ("technical",) else domain


def group(
    elements: Sequence[Element],
) -> tuple[dict[str, DomainDraft], dict[str, str], dict[str, str]]:
    """Domains, plus element -> domain and table -> dominant domain."""
    by_table: dict[str, list[Element]] = defaultdict(list)
    for e in elements:
        by_table[e.table_id].append(e)
    table_dom = {t: table_domain(items) for t, items in by_table.items()}
    drafts: dict[str, DomainDraft] = {}
    assigned: dict[str, str] = {}
    for e in elements:
        key = element_domain(e, table_dom[e.table_id])
        assigned[e.column_id] = key
        draft = drafts.setdefault(key, DomainDraft(key))
        draft.columns.append(e.column_id)
        draft.types[e.type_key] += 1
        draft.tables[e.table_id] += 1
        draft.personal += e.pdpl != "non_personal"
        draft.sensitive += e.pdpl == "sensitive"
    for table_id, items in by_table.items():
        present = {assigned[e.column_id] for e in items}
        for a in present:
            for b in present - {a}:
                drafts[a].related[(b, table_id)] += sum(
                    1 for e in items if assigned[e.column_id] == b
                )
    return drafts, assigned, table_dom


def describe(draft: DomainDraft, table_names: dict[str, str]) -> dict[str, dict[str, str]]:
    """Templated bilingual description: meaning, contents, boundaries, relations."""
    tax = taxonomy()
    meaning_en, meaning_ar = MEANING.get(draft.key, (draft.key, draft.key))
    top = draft.types.most_common(6)
    contents_en = ", ".join(f"{tax.type(t).en.lower()} ({n})" for t, n in top)
    contents_ar = "، ".join(f"{tax.type(t).ar} ({n})" for t, n in top)
    tables = [table_names.get(t, t) for t, _ in draft.tables.most_common(5)]
    more = len(draft.tables) - len(tables)
    tables_text = ", ".join(tables) + (f" (+{more})" if more > 0 else "")
    n_cols, n_tables = len(draft.columns), len(draft.tables)
    contents = {
        "en": f"{n_cols} elements in {n_tables} tables ({tables_text}): {contents_en}.",
        "ar": f"{n_cols} عنصرًا في {n_tables} جداول ({tables_text}): {contents_ar}.",
    }
    boundaries = {
        "en": (
            "Includes every element whose type belongs to this domain; keys, codes and timestamps "
            "of tables whose personal data is mostly from this domain. "
            f"{draft.personal} elements are personal, {draft.sensitive} sensitive."
        ),
        "ar": (
            "يشمل كل عنصر ينتمي نوعه إلى هذا المجال، ومفاتيح ورموز وطوابع الجداول التي تغلب عليها "
            f"بيانات هذا المجال. منها {draft.personal} شخصية و{draft.sensitive} حساسة."
        ),
    }
    related: Counter[str] = Counter()
    for (other, _), n in draft.related.items():
        related[other] += n
    shared = Counter(other for (other, _) in draft.related)
    if related:
        rel_en = "; ".join(
            f"{tax.domains.get(k, {}).get('en', k)} (in {shared[k]} shared tables)"
            for k, _ in related.most_common(4)
        )
        rel_ar = "؛ ".join(
            f"{tax.domains.get(k, {}).get('ar', k)} (في {shared[k]} جداول مشتركة)"
            for k, _ in related.most_common(4)
        )
        relations = {"en": f"Linked to {rel_en}.", "ar": f"مرتبط بـ {rel_ar}."}
    else:
        relations = {"en": "Not linked to other domains.", "ar": "غير مرتبط بمجالات أخرى."}
    return {
        "meaning": {"en": meaning_en, "ar": meaning_ar},
        "contents": contents,
        "boundaries": boundaries,
        "relations": relations,
    }


def related_list(draft: DomainDraft, table_names: dict[str, str]) -> list[dict[str, Any]]:
    via: dict[str, list[str]] = defaultdict(list)
    columns: Counter[str] = Counter()
    for (other, table_id), n in draft.related.items():
        via[other].append(table_names.get(table_id, table_id))
        columns[other] += n
    return [
        {"key": key, "via": ", ".join(sorted(via[key])[:6]), "columns": n}
        for key, n in columns.most_common()
    ]
