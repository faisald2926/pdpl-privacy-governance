"""Name resolution: find the table, column or activity a person (or the model) means.

Matching uses identifier tokens, singulars, Arabic folding and the bilingual glossary, so
"customers", "crm.customers" and "جدول العملاء" all find `crm.customers`.
"""

from __future__ import annotations

import math
from collections import Counter

from app.core.contracts.catalog import ColumnDetail, TableRef
from app.core.contracts.risk import ActivityRef
from app.modules.assistant.text import content_tokens, fold_ar, name_tokens, singular
from app.modules.assistant.tools.base import ToolContext

_SPELLING = {
    "personalisation": "personalization",
    "analyse": "analyze",
    "organisation": "organization",
}


def _norm(token: str) -> str:
    token = _SPELLING.get(token, token)
    return singular(token)


def query_tokens(text: str) -> set[str]:
    return {_norm(t) for t in content_tokens(text)}


def table_label(table: TableRef) -> str:
    if table.schema_name and not table.table.startswith(f"{table.schema_name}."):
        return f"{table.schema_name}.{table.table}"
    return table.table


def table_core(table: TableRef) -> str:
    """The table's own name, without schema."""
    return table.table.rsplit(".", 1)[-1]


def column_label(column: ColumnDetail) -> str:
    return f"{column.table}.{column.column}"


def _core_tokens(name: str) -> set[str]:
    return {_norm(t) for t in name_tokens(name)}


def _table_score(table: TableRef, text: str, wanted: set[str]) -> float:
    folded = fold_ar(text).lower()
    label = table_label(table).lower()
    if label in folded:
        return 3.0 + len(label) / 100
    core = table_core(table).lower()
    core_tokens = {_norm(t) for t in name_tokens(core)}
    if core_tokens and core_tokens <= wanted:
        score = 2.0 + 0.1 * len(core_tokens)
        if table.schema_name and _norm(table.schema_name.lower()) in wanted:
            score += 0.5
        return score
    return 0.0


def tables_in_text(ctx: ToolContext, text: str) -> list[TableRef]:
    """Tables a question mentions, best first (several tables may tie)."""
    wanted = query_tokens(text)
    scored = [(t, _table_score(t, text, wanted)) for t in ctx.tables()]
    scored = [(t, s) for t, s in scored if s > 0]
    # A longer, more specific name hides the shorter one it contains (order_items over orders
    # only when both its tokens are asked for).
    scored.sort(key=lambda pair: (-pair[1], table_label(pair[0])))
    return [t for t, _ in scored]


def resolve_table(  # noqa: PLR0911 - one exit per way of naming a table
    ctx: ToolContext, ref: str
) -> tuple[TableRef | None, list[TableRef]]:
    """(the table, []) when `ref` names exactly one; (None, candidates) otherwise."""
    ref = ref.strip()
    tables = ctx.tables()
    for table in tables:
        if table.id == ref:
            return table, []
    lowered = ref.lower()
    exact = [t for t in tables if table_label(t).lower() == lowered]
    if len(exact) == 1:
        return exact[0], []
    by_core = [t for t in tables if table_core(t).lower() == lowered.rsplit(".", 1)[-1]]
    if len(by_core) == 1:
        return by_core[0], []
    if len(by_core) > 1:
        return None, by_core
    found = tables_in_text(ctx, ref)
    if len(found) == 1:
        return found[0], []
    if found:
        best = _table_score(found[0], ref, query_tokens(ref))
        top = [t for t in found if _table_score(t, ref, query_tokens(ref)) == best]
        if len(top) == 1:
            return top[0], []
        return None, top[:6]
    by_id = {t.id: t for t in tables}
    fuzzy = _clear_winner(ctx, ref, "table")
    return (by_id[fuzzy], []) if fuzzy in by_id else (None, [])


def _clear_winner(ctx: ToolContext, ref: str, kind: str) -> str | None:
    """The id of the one entry that clearly matches `ref` by tokens, meaning or spelling."""
    from app.modules.assistant.tools.entities import closest

    hits = closest(ctx, ref, (kind,), limit=3)
    if not hits or hits[0].score < 2.0:
        return None
    if len(hits) > 1 and hits[0].score < 1.5 * hits[1].score:
        return None
    return hits[0].entry.id


def resolve_column(ctx: ToolContext, ref: str) -> tuple[ColumnDetail | None, list[ColumnDetail]]:
    ref = ref.strip()
    columns = ctx.all_columns()
    for column in columns:
        if column.id == ref:
            return column, []
    lowered = ref.lower()
    exact = [c for c in columns if column_label(c).lower() == lowered]
    if len(exact) == 1:
        return exact[0], []
    tail = [c for c in columns if column_label(c).lower().endswith(f".{lowered}")]
    if len(tail) == 1:
        return tail[0], []
    candidates = exact or tail
    if not candidates:
        name = lowered.rsplit(".", 1)[-1]
        candidates = [c for c in columns if c.column.lower() == name]
        if len(candidates) == 1:
            return candidates[0], []
    if not candidates:
        by_id = {c.id: c for c in columns}
        fuzzy = _clear_winner(ctx, ref, "column")
        if fuzzy in by_id:
            return by_id[fuzzy], []
    return None, candidates[:6]


# ---------------------------------------------------------------- activities
def _activity_tokens(activity: ActivityRef) -> set[str]:
    text = " ".join(
        [activity.name.en, activity.name.ar, activity.key.replace("-", " ").replace("_", " ")]
    )
    return query_tokens(text)


# Everyday words that appear in activity names but never identify one on their own
# ("do we store…" is not about "CCTV in stores"; "customers" is not "Customer support tickets").
_GENERIC = frozenset(
    _norm(w)
    for w in (
        "store",
        "stores",
        "customer",
        "customers",
        "client",
        "branch",
        "branches",
        "app",
        "data",
        "home",
        "live",
        "with",
        "service",
        "program",
        "monthly",
        "عميل",
        "عملاء",
        "فروع",
        "فرع",
        "تطبيق",
        "بيانات",
        "برنامج",
    )
)


def activities_in_text(ctx: ToolContext, text: str) -> list[tuple[ActivityRef, float]]:
    """Activities a question mentions with a match score (IDF-weighted shared tokens)."""
    activities = ctx.activities()
    if not activities:
        return []
    token_sets = {a.id: _activity_tokens(a) - _GENERIC for a in activities}
    frequency: Counter[str] = Counter()
    for tokens in token_sets.values():
        frequency.update(tokens)
    total = len(activities)
    wanted = query_tokens(text)
    scored: list[tuple[ActivityRef, float]] = []
    for activity in activities:
        shared = token_sets[activity.id] & wanted
        score = sum(math.log((1 + total) / frequency[t]) for t in shared if frequency[t] < total)
        if score > 0:
            scored.append((activity, score))
    scored.sort(key=lambda pair: -pair[1])
    return scored


def resolve_activity(ctx: ToolContext, ref: str) -> tuple[ActivityRef | None, list[ActivityRef]]:
    ref = ref.strip()
    activities = ctx.activities()
    for activity in activities:
        if ref in (activity.id, activity.key) or ref == activity.assessment_id:
            return activity, []
    lowered = fold_ar(ref).lower()
    for activity in activities:
        names = (fold_ar(activity.name.en).lower(), fold_ar(activity.name.ar).lower())
        if lowered in names:
            return activity, []
    scored = activities_in_text(ctx, ref)
    if not scored:
        by_id = {a.id: a for a in activities}
        fuzzy = _clear_winner(ctx, ref, "activity")
        return (by_id[fuzzy], []) if fuzzy in by_id else (None, [])
    best = scored[0][1]
    top = [a for a, s in scored if s >= best - 1e-9]
    if len(top) == 1:
        return top[0], []
    return None, top[:6]
