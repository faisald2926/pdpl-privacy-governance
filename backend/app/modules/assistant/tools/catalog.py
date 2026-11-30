"""Discovery tools: sources, tables, columns, join paths, linkability, map insights, the connection
view, domains, review and value.

Every call goes through `catalog.query`'s explore extension (and, for the map insights, the
linkability tiers and the connection view, its insight extension) with the asking user's roles,
so a source the user may not see is never returned. Outputs are compact (names, labels, counts)
and never contain sample values. A lookup that finds nothing says what it searched and returns
the closest names instead, so the model can answer "I couldn't find X; the closest are …".
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from app.core.contracts.catalog import (
    ColumnDetail,
    LinkabilityRef,
    LinkReachRef,
    RelationshipRef,
    TableRef,
)
from app.core.i18n import LocalizedText
from app.modules.assistant import citations as cite
from app.modules.assistant.knowledge import topics as help_topics
from app.modules.assistant.taxonomy import (
    concept_flags,
    concept_types,
    flag_names,
    type_name,
)
from app.modules.assistant.taxonomy import types as known_types
from app.modules.assistant.tools.base import (
    Tool,
    ToolArgs,
    ToolContext,
    ToolResult,
    error_result,
)
from app.modules.assistant.tools.entities import (
    catalog_index,
    closest,
    closest_labels,
    domain_names,
)
from app.modules.assistant.tools.graph import Hop, reachable, shortest_path
from app.modules.assistant.tools.match import match_flags, match_types
from app.modules.assistant.tools.resolve import (
    column_label,
    resolve_column,
    resolve_table,
    table_label,
)

PdplFilter = Literal["personal", "sensitive", "non_personal", "personal_or_sensitive"]
_PDPL_RANK = {"non_personal": 0, "personal": 1, "sensitive": 2}
TEXTS_PATH = Path(__file__).resolve().parents[1] / "data" / "discovery_texts.json"

# What each certainty band means (Discovery's review rules), for the review queue.
BANDS = {
    "en": {
        "high": "high certainty: a checksum, or a declared and an observed source agree",
        "review": "needs a specialist's review",
        "safe_default": "too little evidence: the safe (more protective) default label was used",
    },
    "ar": {
        "high": "يقين مرتفع: رقم تحقق، أو اتفاق مصدر معلن ومصدر ملاحظ",
        "review": "يحتاج إلى مراجعة مختص",
        "safe_default": "أدلة غير كافية: استُخدم التصنيف الافتراضي الأكثر حماية",
    },
}
TIERS = {
    "en": {
        "direct": "rows tied to the same identified record through ownership keys",
        "value_match": "tables that store the same kind of identifier (matched by type; values "
        "were not compared)",
        "indirect": "other tables reachable through any join (mostly other people or shared "
        "records)",
    },
    "ar": {
        "direct": "صفوف مرتبطة بالسجل نفسه عبر مفاتيح الملكية",
        "value_match": "جداول تخزن النوع نفسه من المعرّفات (مطابقة بالنوع دون مقارنة القيم)",
        "indirect": "جداول أخرى يمكن الوصول إليها عبر أي ربط (غالبًا أشخاص آخرون أو سجلات مشتركة)",
    },
}


def _l10n(text: LocalizedText | None, lang: str) -> str:
    if text is None:
        return ""
    return text.ar if lang == "ar" and text.ar else text.en


@lru_cache(maxsize=1)
def _texts() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(TEXTS_PATH.read_text(encoding="utf-8"))
    return data


def pct(rate: float | None) -> str:
    if rate is None:
        return ""
    value = rate * 100
    text = f"{value:.1f}" if value < 10 else f"{value:.0f}"
    return f"{text.removesuffix('.0')}%"


def discovery_text(group: str, key: str, lang: str, **params: Any) -> str:
    """Discovery's own sentence for a restriction, quality finding or value reason."""
    template = str(_texts().get(group, {}).get(lang, {}).get(key, key.replace("_", " ")))
    for name, value in params.items():
        template = template.replace("{{" + name + "}}", str(value))
    return template.replace("{{column}}", "").replace("{{types}}", "").replace("{{count}}", "")


def _not_found(ctx: ToolContext, kind: str, ref: str, candidates: list[str]) -> ToolResult:
    if candidates:
        return error_result("ambiguous", kind=kind, ref=ref, candidates=candidates)
    near = closest_labels(ctx, ref, (kind,))
    return error_result(
        "not_found",
        kind=kind,
        ref=ref,
        closest=near,
        note="no exact match: say you could not find it and offer the closest names; "
        "do not say it does not exist"
        if near
        else "nothing close either: say what you searched for",
    )


def _status(column: ColumnDetail) -> str:
    if column.needs_review and not column.confirmed:
        return "needs_review"
    if column.confirmed:
        return "confirmed"
    return column.review_status


def _column_row(column: ColumnDetail, lang: str) -> dict[str, Any]:
    row: dict[str, Any] = {
        "column": column_label(column),
        "type": column.type_key or "unknown",
        "type_name": type_name(column.type_key, lang),
        "category": column.pdpl_category,
        "ndmo": column.ndmo_level,
    }
    if column.special_flags:
        row["flags"] = column.special_flags
    row["certainty"] = round(column.certainty, 2)
    row["status"] = _status(column)
    return row


def _table_row(table: TableRef) -> dict[str, Any]:
    row: dict[str, Any] = {
        "table": table_label(table),
        "system": table.system,
        "domain": table.domain,
        "max_category": table.pdpl_max,
        "personal_columns": table.personal_columns,
        "sensitive_columns": table.sensitive_columns,
        "columns": table.column_count,
    }
    if table.row_estimate is not None:
        row["rows_estimate"] = table.row_estimate
    if table.value_score is not None:
        row["value_score"] = table.value_score
    if table.has_primary_key is False:
        row["has_primary_key"] = False
    return row


def _hop_explanation(hop: Hop, labels: dict[str, str], lang: str) -> dict[str, Any]:
    rel = hop.relationship
    left = f"{labels.get(hop.from_table_id, '?')}({', '.join(hop.from_columns)})"
    right = f"{labels.get(hop.to_table_id, '?')}({', '.join(hop.to_columns)})"
    if rel.declared:
        how = "declared foreign key" if lang == "en" else "مفتاح أجنبي معرّف في قاعدة البيانات"
    else:
        how = (
            f"inferred (confidence {rel.confidence:.2f})"
            if lang == "en"
            else f"علاقة مستنتجة (الثقة {rel.confidence:.2f})"
        )
    hop_row: dict[str, Any] = {
        "join": f"{left} = {right}",
        "kind": "declared" if rel.declared else "inferred",
        "how": how,
    }
    evidence = _l10n(rel.evidence, lang)
    if evidence:
        hop_row["evidence"] = evidence
    return hop_row


def _table_of(ctx: ToolContext, column: ColumnDetail) -> TableRef | None:
    return next(
        (t for t in ctx.tables() if table_label(t) == column.table or t.table == column.table),
        None,
    )


def _resolved(data: dict[str, Any], ref: str, label: str) -> dict[str, Any]:
    """Say so when a name was read as a different one (fuzzy resolution)."""
    if ref.strip().lower() not in (label.lower(), label.rsplit(".", 1)[-1].lower()):
        data["matched_name"] = f"'{ref}' read as {label}"
    return data


def _activities_using(ctx: ToolContext, column_ids: list[str]) -> list[dict[str, str]]:
    """Processing activities that use these catalog elements (Risk's lineage), names only."""
    if ctx.risk is None or not column_ids:
        return []
    try:
        found = ctx.risk.activities_using(column_ids)
    except Exception:  # noqa: BLE001 - lineage is optional context
        return []
    out = []
    for activity in found[:10]:
        name = activity.name.ar if ctx.lang == "ar" and activity.name.ar else activity.name.en
        out.append({"activity": name or activity.key, "owner": activity.owner})
    return out


def _restriction_rows(table: TableRef, lang: str) -> list[dict[str, Any]]:
    rows = []
    for r in table.restriction_details:
        names = ", ".join(type_name(t, lang) for t in r.types)
        rows.append(
            {
                "restriction": r.kind,
                "text": discovery_text(
                    "restrictions",
                    r.kind,
                    lang,
                    rate=pct(r.rate),
                    column=r.column or "",
                    types=names,
                ),
                **({"column": r.column} if r.column else {}),
                **({"severity": r.severity} if r.severity else {}),
            }
        )
    if not rows:
        rows = [
            {"restriction": k, "text": discovery_text("restrictions", k, lang)}
            for k in table.restrictions
        ]
    return rows


def _value_reason_rows(table: TableRef, lang: str) -> list[dict[str, Any]]:
    rows = []
    for r in table.value_reasons[:8]:
        rows.append(
            {
                "reason": r.key,
                "points_off": r.impact,
                "text": discovery_text("value_reasons", r.key, lang, rate=pct(r.rate)),
                **({"column": r.column} if r.column else {}),
                **({"share": pct(r.rate)} if r.rate is not None else {}),
                **({"check": r.check} if r.check else {}),
            }
        )
    return rows


# ---------------------------------------------------------------- list_sources
class ListSourcesArgs(ToolArgs):
    pass


def _list_sources(ctx: ToolContext, _: ListSourcesArgs) -> ToolResult:
    sources = ctx.sources()
    rows: list[dict[str, Any]] = []
    for s in sources:
        rows.append(
            {
                "name": s.name,
                "kind": s.kind,
                "owner": s.owner,
                "environment": s.environment,
                "business_description": s.business_description[:200],
                "access_limits": s.access_limits[:200],
                "connection_status": s.connection_status,
                "read_only_verified": s.read_only,
                "last_scan_at": s.last_scan_at.date().isoformat() if s.last_scan_at else None,
                "tables": s.tables,
                "columns": s.columns,
                "personal_columns": s.personal,
                "sensitive_columns": s.sensitive,
                "pending_review": s.pending_review,
            }
        )
    return ToolResult(
        data={"sources": rows, "count": len(rows)},
        citations=[cite.source(s.id, s.name) for s in sources],
    )


# ---------------------------------------------------------------- list_tables
class ListTablesArgs(ToolArgs):
    source: str | None = Field(default=None, description="Source name, to limit the list.")
    query: str | None = Field(
        default=None, description="Words in the table name or its domain.", max_length=80
    )
    domain: str | None = Field(default=None, description="Domain key or name, e.g. customer.")
    min_category: PdplFilter | None = Field(
        default=None, description="Only tables holding at least this category."
    )
    without_primary_key: bool | None = Field(
        default=None, description="True: only tables without a primary key."
    )
    limit: int = Field(default=25, ge=1, le=60)


def _domain_key(ctx: ToolContext, ref: str) -> str | None:
    wanted = ref.strip().lower()
    for key, (_, en, ar) in domain_names(ctx).items():
        if wanted in (key.lower(), en.lower(), ar):
            return key
    hits = closest(ctx, ref, ("domain",), limit=1)
    return str(hits[0].entry.info.get("key")) if hits else None


def _list_tables(ctx: ToolContext, args: ListTablesArgs) -> ToolResult:
    tables = list(ctx.tables())
    notes: list[str] = []
    if args.source:
        wanted = args.source.lower()
        tables = [t for t in tables if wanted in t.system.lower() or t.source_id == args.source]
    if args.domain:
        key = _domain_key(ctx, args.domain)
        tables = [t for t in tables if key is not None and (t.domain or "") == key]
        if key is not None and key.lower() != args.domain.strip().lower():
            notes.append(f"domain '{args.domain}' read as {key}")
    if args.query:
        words = [w for w in args.query.lower().split() if w]
        exact = [t for t in tables if all(w in table_label(t).lower() for w in words)]
        types = concept_types(args.query) or ([] if exact else match_types(args.query))
        flags = concept_flags(args.query)
        if exact:
            tables = exact
        elif types or flags:
            # A kind of data ("geolocation", "الموقع الجغرافي"): the tables holding columns of it.
            holders = {
                c.table
                for c in ctx.all_columns()
                if c.type_key in types or set(flags) & set(c.special_flags)
            }
            tables = [t for t in tables if table_label(t) in holders]
            kinds = [type_name(t, ctx.lang) for t in types] + [
                flag_label(f, ctx.lang) for f in flags
            ]
            notes.append(
                f"'{args.query}' is a kind of data: tables holding columns classified as "
                + " / ".join(kinds)
                + "; a column search lists the columns themselves"
            )
        else:
            ids = {t.id for t in tables}
            hits = catalog_index(ctx).search(args.query, kinds=("table",), limit=12)
            by_id = {t.id: t for t in tables}
            tables = [by_id[h.entry.id] for h in hits if h.entry.id in ids]
            notes.append(
                f"no table name contains '{args.query}': closest names by meaning"
                if tables
                else f"no table matches '{args.query}'"
            )
    if args.min_category:
        floor = 1 if args.min_category in ("personal", "personal_or_sensitive") else 0
        if args.min_category == "sensitive":
            floor = 2
        tables = [t for t in tables if _PDPL_RANK.get(t.pdpl_max, 0) >= floor]
    if args.without_primary_key:
        tables = [t for t in tables if t.has_primary_key is False]
    if not args.query:
        tables.sort(key=lambda t: (-t.sensitive_columns, -t.personal_columns, table_label(t)))
    shown = tables[: args.limit]
    data: dict[str, Any] = {
        "tables": [_table_row(t) for t in shown],
        "count": len(tables),
        "truncated": len(tables) > len(shown),
    }
    if notes:
        data["note"] = "; ".join(notes)
    return ToolResult(data=data, citations=[cite.table(t.id, table_label(t)) for t in shown[:12]])


# ---------------------------------------------------------------- get_table
class GetTableArgs(ToolArgs):
    table: str = Field(description="Table name such as crm.customers (or just customers).")


def _relations_of(ctx: ToolContext, table: TableRef) -> list[RelationshipRef]:
    return [
        r
        for r in ctx.relationships()
        if table.id in (r.from_table_id, r.to_table_id) and r.from_table_id != r.to_table_id
    ]


def _get_table(ctx: ToolContext, args: GetTableArgs) -> ToolResult:
    table, candidates = resolve_table(ctx, args.table)
    if table is None:
        return _not_found(ctx, "table", args.table, [table_label(t) for t in candidates])
    labels = {t.id: table_label(t) for t in ctx.tables()}
    columns = ctx.table_columns(table.id)
    relations = []
    for rel in _relations_of(ctx, table)[:15]:
        outgoing = rel.from_table_id == table.id
        other = rel.to_table_id if outgoing else rel.from_table_id
        relations.append(
            {
                "direction": "references" if outgoing else "referenced_by",
                "other_table": labels.get(other, "?"),
                "columns": (rel.from_columns if outgoing else rel.to_columns),
                "other_columns": (rel.to_columns if outgoing else rel.from_columns),
                "kind": "declared" if rel.declared else "inferred",
                "confidence": round(rel.confidence, 2),
            }
        )
    lang = ctx.lang
    data: dict[str, Any] = {
        "table": table_label(table),
        "system": table.system,
        "domain": table.domain,
        "subject": table.subject,
        "rows_estimate": table.row_estimate,
        "max_category": table.pdpl_max,
        "max_ndmo": table.ndmo_max,
        "columns_total": table.column_count,
        "personal_columns": table.personal_columns,
        "sensitive_columns": table.sensitive_columns,
        "pending_review": table.pending_review,
        "primary_key": table.primary_key or None,
        "has_primary_key": table.has_primary_key,
        "value_score": table.value_score,
        "value_level": table.value_level,
        "value_statement": _l10n(table.value_statement, lang),
        "restrictions": _restriction_rows(table, lang),
        "columns": [_column_row(c, lang) for c in columns[:60]],
        "relationships": relations,
    }
    if len(columns) > 60:
        data["columns_truncated"] = len(columns)
    used_by = _activities_using(ctx, [c.id for c in columns])
    if ctx.risk is not None:
        data["used_by_activities"] = used_by
    data = {k: v for k, v in data.items() if v is not None}
    citations = [cite.table(table.id, table_label(table))]
    if table.value_score is not None:
        citations.append(cite.value(table.id, table_label(table)))
    # The columns too: the answer's mentions decide which of them are cited.
    citations.extend(cite.column(c.id, column_label(c)) for c in columns[:60])
    return ToolResult(data=_resolved(data, args.table, table_label(table)), citations=citations)


# ---------------------------------------------------------------- get_column
class GetColumnArgs(ToolArgs):
    column: str = Field(
        description="Column as schema.table.column (or table.column, or a column id)."
    )


def _get_column(ctx: ToolContext, args: GetColumnArgs) -> ToolResult:
    column, candidates = resolve_column(ctx, args.column)
    if column is None:
        return _not_found(ctx, "column", args.column, [column_label(c) for c in candidates])
    lang = ctx.lang
    table = _table_of(ctx, column)
    joins = []
    if table is not None:
        labels = {t.id: table_label(t) for t in ctx.tables()}
        for rel in _relations_of(ctx, table):
            outgoing = rel.from_table_id == table.id
            mine = rel.from_columns if outgoing else rel.to_columns
            if column.column not in mine:
                continue
            other = rel.to_table_id if outgoing else rel.from_table_id
            other_cols = rel.to_columns if outgoing else rel.from_columns
            joins.append(
                {
                    "joins": f"{labels.get(other, '?')}({', '.join(other_cols)})",
                    "kind": "declared" if rel.declared else "inferred",
                    "confidence": round(rel.confidence, 2),
                }
            )
    data: dict[str, Any] = {
        **_column_row(column, lang),
        "meaning": _l10n(column.meaning, lang),
        "data_type": column.data_type,
        "identifier_strength": column.identifier_strength,
        "primary_key": column.is_primary_key,
        "foreign_key": column.is_foreign_key,
        "band": column.band,
        "band_meaning": BANDS["ar" if lang == "ar" else "en"].get(column.band, column.band),
        "basis": str(column.basis.value if hasattr(column.basis, "value") else column.basis),
        "review_status": column.review_status,
        "reasons": [_l10n(r, lang) for r in column.reasons[:6]],
        "quality": {k: v for k, v in column.quality.items() if v is not None},
        "joins": joins,
    }
    if ctx.risk is not None:
        data["used_by_activities"] = _activities_using(ctx, [column.id])
    provider = ctx.history()
    if provider is not None:
        events = [
            e
            for e in provider.column_history(column.id, viewer_roles=ctx.viewer_roles)
            if e.action != "classified"
        ]
        if events:
            data["review_history"] = [_history_row(e, lang) for e in events[:4]]
    citations = [cite.column(column.id, column_label(column))]
    if table is not None:
        citations.append(cite.table(table.id, table_label(table)))
    return ToolResult(data=_resolved(data, args.column, column_label(column)), citations=citations)


# ---------------------------------------------------------------- search_columns
class SearchColumnsArgs(ToolArgs):
    query: str | None = Field(
        default=None,
        description="What to look for, in words: e.g. 'national ID', 'religion', 'رقم الهوية'.",
        max_length=120,
    )
    type_key: str | None = Field(default=None, description="Taxonomy type key, e.g. national_id.")
    category: PdplFilter | None = Field(default=None, description="PDPL category filter.")
    flag: str | None = Field(default=None, description="Special flag, e.g. health, financial.")
    table: str | None = Field(default=None, description="Limit to one table.")
    needs_review: bool | None = Field(default=None, description="Only items awaiting review.")
    limit: int = Field(default=30, ge=1, le=80)


def _matches_category(column: ColumnDetail, category: PdplFilter) -> bool:
    if category == "personal_or_sensitive":
        return column.pdpl_category in ("personal", "sensitive")
    return column.pdpl_category == category


def _word_match(column: ColumnDetail, words: list[str]) -> bool:
    label = column_label(column).lower().replace("_", " ")
    meaning = f"{column.meaning.en} {column.meaning.ar}".lower() if column.meaning else ""
    return all(w in label or w in meaning for w in words)


def _filter_rest(
    columns: list[ColumnDetail], args: SearchColumnsArgs, *, keep_category: bool = True
) -> list[ColumnDetail]:
    if args.category and keep_category:
        columns = [c for c in columns if _matches_category(c, args.category)]
    if args.flag and keep_category:
        columns = [c for c in columns if args.flag in c.special_flags]
    if args.needs_review is not None:
        columns = [c for c in columns if (c.needs_review and not c.confirmed) == args.needs_review]
    return columns


def _search_columns(ctx: ToolContext, args: SearchColumnsArgs) -> ToolResult:  # noqa: PLR0912, PLR0915
    pool: list[ColumnDetail]
    table: TableRef | None = None
    if args.table:
        table, candidates = resolve_table(ctx, args.table)
        if table is None:
            return _not_found(ctx, "table", args.table, [table_label(t) for t in candidates])
        pool = list(ctx.table_columns(table.id))
    else:
        pool = list(ctx.all_columns())
    types: list[str] = []
    flags: list[str] = []
    searched: dict[str, Any] = {}
    if args.type_key:
        if args.type_key in known_types():
            types.append(args.type_key)
        else:  # a model's guess such as "password": read it as words
            types.extend(concept_types(args.type_key) or match_types(args.type_key))
            if not types:
                return error_result(
                    "unknown_type",
                    type_key=args.type_key,
                    hint="use 'query' with plain words, e.g. query='passwords'",
                )
    words: list[str] = []
    by_meaning = False  # the words were read as a type or flag by similarity, not by name
    if args.query:
        found = concept_types(args.query)
        flags = concept_flags(args.query)
        if not found and not flags:
            # Search by meaning: "religion" is the type religion_or_belief, "medical" a flag.
            found = match_types(args.query)
            flags = match_flags(args.query) if not found else []
            by_meaning = bool(found or flags)
        types.extend(t for t in found if t not in types)
        if not found and not flags:
            words = [w for w in args.query.lower().replace("_", " ").split() if len(w) > 1]
    if types:
        searched["types"] = [type_name(t, ctx.lang) for t in types]
    if flags:
        searched["flags"] = [flag_label(f, ctx.lang) for f in flags]
    if words:
        searched["words"] = words
    if table is not None:
        searched["table"] = table_label(table)
    if args.category:
        searched["category"] = args.category
    if args.flag:
        searched["flag"] = args.flag

    if types or flags:
        # A type match, or a special-category flag ("health data" covers every column
        # flagged health, not only the health_condition type).
        matched = [c for c in pool if c.type_key in types or set(flags) & set(c.special_flags)]
    elif words:
        matched = [c for c in pool if _word_match(c, words)]
    else:
        matched = pool
    columns = _filter_rest(matched, args)
    broadened: list[str] = []
    if not columns and (types or flags or words):
        # Do not give up: drop the category/flag filter, then search names and meanings.
        if (args.category or args.flag) and _filter_rest(matched, args, keep_category=False):
            columns = _filter_rest(matched, args, keep_category=False)
            broadened.append("dropped the category/flag filter")
        elif args.query:
            ids = {c.id for c in pool}
            hits = catalog_index(ctx).search(args.query, kinds=("column",), limit=args.limit)
            by_id = {c.id: c for c in pool}
            columns = _filter_rest(
                [by_id[h.entry.id] for h in hits if h.entry.id in ids], args, keep_category=False
            )
            if columns:
                broadened.append("closest column names and meanings (not an exact match)")
    columns.sort(key=lambda c: (c.table, c.column))
    shown = columns[: args.limit]
    by_table: dict[str, int] = {}
    for c in columns:
        by_table[c.table] = by_table.get(c.table, 0) + 1
    data: dict[str, Any] = {
        "searched": searched,
        "matched_types": [{"type": t, "name": type_name(t, ctx.lang)} for t in types],
        "matched_flags": [{"flag": f, "name": flag_label(f, ctx.lang)} for f in flags],
        "columns": [_column_row(c, ctx.lang) for c in shown],
        "count": len(columns),
        "tables": [{"table": t, "columns": n} for t, n in sorted(by_table.items())],
    }
    if len(columns) > len(shown):
        data["truncated"] = True
    if by_meaning and columns and not broadened:
        kinds = " / ".join(
            [type_name(t, ctx.lang) for t in types] + [flag_label(f, ctx.lang) for f in flags]
        )
        data["read_as"] = kinds
        data["note"] = (
            f"the words '{args.query}' were read by similarity as the kind of data: {kinds}. "
            "If that is not what was asked, say that no column of the asked kind was found and "
            "mention these only as the closest"
        )
    if broadened:
        data["broadened"] = broadened
        if args.query and "closest column names" in broadened[-1]:
            # Not a match at all: say so in the field names, so it cannot be read as an answer.
            data["exact_matches"] = 0
            data["closest_columns_not_a_match"] = data.pop("columns")
            data.pop("tables", None)
        data["note"] = (
            f"no column holds '{args.query or args.type_key}' exactly; start the answer by "
            "saying none was found, then name these only as the closest"
        )
    if not columns:
        query = args.query or args.type_key or ""
        tables = closest_labels(ctx, query, ("table", "domain")) if query else []
        data["closest_tables_or_domains"] = tables
        data["note"] = (
            "a broadened search (types, flags, names and meanings) found no column: you may say "
            "the catalog has no matching column, and say what was searched"
            + ("; mention the closest tables or domains" if tables else "")
        )
    if (
        not types
        and not flags
        and not words
        and not any((args.category, args.flag, args.needs_review is not None, args.table))
    ):
        data["note"] = "no filter given: showing the first columns only"
    citations = [cite.column(c.id, column_label(c)) for c in shown[:10]]
    seen_tables: set[str] = set()
    for c in shown:
        match = _table_of(ctx, c)
        if match and match.id not in seen_tables:
            seen_tables.add(match.id)
            citations.append(cite.table(match.id, table_label(match)))
    return ToolResult(data=data, citations=citations)


# ---------------------------------------------------------------- find_join_path
class FindJoinPathArgs(ToolArgs):
    from_table: str = Field(description="Start table, e.g. crm.customers.")
    to_table: str = Field(description="End table, e.g. sales.orders.")
    max_hops: int = Field(default=4, ge=1, le=6)


def _find_join_path(ctx: ToolContext, args: FindJoinPathArgs) -> ToolResult:
    start, c1 = resolve_table(ctx, args.from_table)
    if start is None:
        return _not_found(ctx, "table", args.from_table, [table_label(t) for t in c1])
    goal, c2 = resolve_table(ctx, args.to_table)
    if goal is None:
        return _not_found(ctx, "table", args.to_table, [table_label(t) for t in c2])
    labels = {t.id: table_label(t) for t in ctx.tables()}
    path = shortest_path(ctx.relationships(), start.id, goal.id, max_hops=args.max_hops)
    if path is None:
        return ToolResult(
            data={
                "from": labels[start.id],
                "to": labels[goal.id],
                "connected": False,
                "note": f"no chain of joins within {args.max_hops} hops in the catalog",
            },
            citations=[
                cite.table(start.id, labels[start.id]),
                cite.table(goal.id, labels[goal.id]),
            ],
        )
    ids = [start.id, *[hop.to_table_id for hop in path]]
    route = " → ".join(labels.get(i, "?") for i in ids)
    return ToolResult(
        data={
            "from": labels[start.id],
            "to": labels[goal.id],
            "connected": True,
            "hops": len(path),
            "route": route,
            "steps": [_hop_explanation(hop, labels, ctx.lang) for hop in path],
        },
        citations=[
            cite.join_path(ids, route),
            *[cite.table(i, labels.get(i, "?")) for i in ids],
        ],
    )


# ---------------------------------------------------------------- linkability
class LinkabilityArgs(ToolArgs):
    column: str = Field(
        description="An identifier column, e.g. crm.customers.national_id (or a column id)."
    )
    max_hops: int = Field(default=3, ge=1, le=5)


def _reach_rows(items: list[LinkReachRef], *, value: bool = False) -> list[dict[str, Any]]:
    rows = []
    for r in items[:14]:
        row: dict[str, Any] = {"table": r.table, "hops": r.hops}
        if value:
            row["same_identifier_columns"] = r.matched_columns
        elif r.via:
            row["via"] = r.via
        row["personal_columns"] = r.personal_columns
        if r.sensitive_columns:
            row["sensitive_columns"] = r.sensitive_columns
        rows.append(row)
    return rows


def _tiered(ctx: ToolContext, column: ColumnDetail, link: LinkabilityRef) -> ToolResult:
    lang = "ar" if ctx.lang == "ar" else "en"
    tiers: dict[str, Any] = {}
    for tier, items in (
        ("direct", link.direct),
        ("value_match", link.value_match),
        ("indirect", link.indirect),
    ):
        totals = link.totals.get(tier)
        tiers[tier] = {
            "meaning": TIERS[lang][tier],
            "tables": totals.tables if totals else len(items),
            "personal_columns": totals.personal if totals else 0,
            "sensitive_columns": totals.sensitive if totals else 0,
            "reached": _reach_rows(items, value=tier == "value_match"),
        }
        if len(items) > 14:
            tiers[tier]["reached_truncated"] = len(items)
    data = {
        "start_column": link.column,
        "type": link.type_key,
        "type_name": type_name(link.type_key, ctx.lang),
        "identifier_strength": link.identifier_strength,
        "value_match_applies": link.matched_by_value,
        "tiers": tiers,
        "tables_reachable_total": sum(t["tables"] for t in tiers.values()),
    }
    tables = [*link.direct, *link.value_match, *link.indirect]
    citations = [
        cite.linkability(column.id, column_label(column)),
        cite.column(column.id, column_label(column)),
        *[cite.table(r.table_id, r.table) for r in tables[:10]],
    ]
    return ToolResult(data=data, citations=citations)


def _linkability(ctx: ToolContext, args: LinkabilityArgs) -> ToolResult:
    column, candidates = resolve_column(ctx, args.column)
    if column is None:
        return _not_found(ctx, "column", args.column, [column_label(c) for c in candidates])
    insight = ctx.insight()
    if insight is not None:
        link = insight.linkability(column.id, viewer_roles=ctx.viewer_roles)
        if link is not None:
            return _tiered(ctx, column, link)
    # Without the insight extension: joins only (no value-match tier).
    tables = ctx.tables()
    labels = {t.id: table_label(t) for t in tables}
    home = _table_of(ctx, column)
    if home is None:
        return error_result("not_found", kind="table", ref=column.table)
    reaches = reachable(ctx.relationships(), home.id, max_hops=args.max_hops)
    reach_rows: list[dict[str, Any]] = []
    personal_total = 0
    sensitive_total = 0
    for reach in reaches:
        cols = [
            c
            for c in ctx.table_columns(reach.table_id)
            if c.pdpl_category in ("personal", "sensitive")
        ]
        personal_total += sum(1 for c in cols if c.pdpl_category == "personal")
        sensitive_total += sum(1 for c in cols if c.pdpl_category == "sensitive")
        reach_rows.append(
            {
                "table": labels.get(reach.table_id, "?"),
                "hops": reach.hops,
                "via": " → ".join(
                    [labels.get(home.id, "?"), *[labels.get(h.to_table_id, "?") for h in reach.via]]
                ),
                "personal_or_sensitive_columns": [
                    {
                        "column": c.column,
                        "type": c.type_key,
                        "category": c.pdpl_category,
                        **({"flags": c.special_flags} if c.special_flags else {}),
                    }
                    for c in cols[:12]
                ],
            }
        )
    own = [
        c.column
        for c in ctx.table_columns(home.id)
        if c.pdpl_category in ("personal", "sensitive") and c.id != column.id
    ]
    data = {
        "start_column": column_label(column),
        "identifier_strength": column.identifier_strength,
        "start_table": labels[home.id],
        "same_table_personal_columns": own[:20],
        "reachable_tables": reach_rows[:25],
        "reachable_count": len(reaches),
        "personal_columns_reachable": personal_total,
        "sensitive_columns_reachable": sensitive_total,
        "max_hops": args.max_hops,
        "note": "joins only: tables holding the same identifier type are not included here",
    }
    citations = [
        cite.linkability(column.id, column_label(column)),
        cite.column(column.id, column_label(column)),
        *[cite.table(r.table_id, labels.get(r.table_id, "?")) for r in reaches[:8]],
    ]
    return ToolResult(data=data, citations=citations)


# ---------------------------------------------------------------- map_insights
class MapInsightsArgs(ToolArgs):
    source: str | None = Field(default=None, description="Source name; omit for all sources.")


def _source_id(ctx: ToolContext, ref: str | None) -> tuple[str | None, ToolResult | None]:
    if not ref:
        return None, None
    sources = ctx.sources()
    wanted = ref.strip().lower()
    found = next(
        (
            s
            for s in sources
            if wanted in (s.id.lower(), s.name.lower()) or wanted in s.name.lower()
        ),
        None,
    )
    if found is None:
        hits = closest(ctx, ref, ("source",), limit=1)
        if hits:
            return hits[0].entry.id, None
        return None, error_result(
            "not_found", kind="source", ref=ref, available=[s.name for s in sources]
        )
    return found.id, None


def _map_insights(ctx: ToolContext, args: MapInsightsArgs) -> ToolResult:
    catalog = ctx.insight()
    if catalog is None:
        return error_result("tool_unavailable", module="discovery", reason="explore_missing")
    source_id, problem = _source_id(ctx, args.source)
    if problem is not None:
        return problem
    found = catalog.map_insights(source_id=source_id, viewer_roles=ctx.viewer_roles)
    most = found.most_linkable
    data: dict[str, Any] = {
        "tables": found.tables,
        "relationships": {
            "declared": found.declared,
            "inferred": found.inferred,
            "total": found.declared + found.inferred,
        },
        "most_connected_tables": [
            {"table": h.table, "joined_tables": h.neighbours} for h in found.hubs
        ],
        "isolated_tables": [h.table for h in found.isolated],
        "personal_tables_without_primary_key": [h.table for h in found.personal_without_pk],
    }
    if most is not None:
        data["most_linkable_identifier"] = {
            "column": most.column,
            "type": most.type_key,
            "type_name": type_name(most.type_key, ctx.lang),
            **{
                tier: {"tables": t.tables, "personal": t.personal, "sensitive": t.sensitive}
                for tier, t in most.totals.items()
            },
        }
    citations = [cite.data_map(source_id, "Data map" if ctx.lang == "en" else "خريطة البيانات")]
    for h in [*found.hubs, *found.isolated, *found.personal_without_pk][:8]:
        citations.append(cite.table(h.table_id, h.table))
    if most is not None:
        citations.append(cite.linkability(most.column_id, most.column))
    return ToolResult(data=data, citations=citations)


# ---------------------------------------------------------------- connection_facts
class ConnectionArgs(ToolArgs):
    source: str | None = Field(
        default=None, description="Source name; omit when there is only one source."
    )


def _connection_facts(ctx: ToolContext, args: ConnectionArgs) -> ToolResult:
    catalog = ctx.insight()
    if catalog is None:
        return error_result("tool_unavailable", module="discovery", reason="explore_missing")
    sources = ctx.sources()
    source_id, problem = _source_id(ctx, args.source)
    if problem is not None:
        return problem
    if source_id is None:
        if len(sources) != 1:
            return error_result(
                "ambiguous", kind="source", ref="", candidates=[s.name for s in sources]
            )
        source_id = sources[0].id
    facts = catalog.connection_facts(source_id, viewer_roles=ctx.viewer_roles)
    if facts is None:
        return error_result("not_found", kind="source", ref=args.source or source_id)
    c, r, k, v = facts.connector, facts.read, facts.classification, facts.review
    ai = k.get("ai") or {}
    data = {
        "source": facts.source,
        "kind": facts.kind,
        "connector": {
            "driver": c.get("driver"),
            "database": c.get("database"),
            "role": c.get("role"),
            "ssl_mode": c.get("sslmode"),
            "schemas_seen": c.get("schemas_seen"),
            "connection_status": c.get("connection_status"),
            "read_only_session": c.get("read_only_session"),
            "read_only_verified": c.get("read_only_verified"),
            "role_can_write": c.get("can_write"),
            "write_privileges": c.get("write_privileges"),
            "warnings": c.get("warnings"),
            "last_checked": str(c.get("checked_at") or "")[:10] or None,
            "connect_timeout_s": c.get("connect_timeout_s"),
            "statement_timeout_s": c.get("statement_timeout_s"),
        },
        "reading": {
            "rows_sampled_per_table": r.get("sample_size"),
            "masked_samples_kept_per_column": r.get("masked_samples_kept"),
            "exact_statistics_up_to_rows": r.get("exact_stats_up_to_rows"),
            "last_scan": str(r.get("scanned_at") or "")[:10] or None,
            "last_scan_status": r.get("scan_status"),
            "last_scan_seconds": round(r["duration_ms"] / 1000)
            if isinstance(r.get("duration_ms"), int | float)
            else None,
            "tables": r.get("tables"),
            "columns": r.get("columns"),
            "relationships_declared": r.get("relationships_declared"),
            "relationships_inferred": r.get("relationships_inferred"),
        },
        "classification": {
            "producers_in_order": k.get("producers"),
            "ai_provider": ai.get("provider"),
            "ai_model_configured": ai.get("configured_model"),
            "ai_last_scan": {
                "status": ai.get("last_status"),
                "model": ai.get("last_model"),
                "columns_asked": ai.get("columns_selected"),
                "columns_answered": ai.get("columns_answered"),
                "columns_raised": ai.get("columns_raised"),
            },
            "calibrated_for": k.get("calibrated_for"),
            "bands": k.get("bands"),
        },
        "review": {
            "pending": v.get("pending"),
            "confirmed": v.get("confirmed"),
            "corrected": v.get("corrected"),
            "corrections_remembered": v.get("corrections_in_memory"),
        },
        "retention_days": facts.retention,
    }
    return ToolResult(
        data=data,
        citations=[
            cite.connection(facts.source_id, facts.source),
            cite.source(facts.source_id, facts.source),
            *[
                cite.help_topic(key, topic.title.get(ctx.lang))
                for key in ("connection_pipeline", "read_only")
                if (topic := help_topics().get(key)) is not None
            ],
        ],
    )


# ---------------------------------------------------------------- list_domains
class ListDomainsArgs(ToolArgs):
    source: str | None = Field(default=None, description="Source name, to limit the list.")
    domain: str | None = Field(default=None, description="One domain by key or name.")


def _list_domains(ctx: ToolContext, args: ListDomainsArgs) -> ToolResult:
    catalog = ctx.catalog
    if catalog is None:  # pragma: no cover - guarded by Tool.call
        return error_result("tool_unavailable", module="discovery", reason="module_off")
    source_id, problem = _source_id(ctx, args.source)
    if problem is not None:
        return problem
    domains = catalog.domains(source_id=source_id, viewer_roles=ctx.viewer_roles)
    note = None
    if args.domain:
        key = _domain_key(ctx, args.domain)
        chosen = [d for d in domains if d.key == key]
        if not chosen:
            return error_result(
                "not_found",
                kind="domain",
                ref=args.domain,
                available=[_l10n(d.name, ctx.lang) for d in domains],
            )
        if key and key.lower() != args.domain.strip().lower():
            note = f"'{args.domain}' read as the domain {key}"
        domains = chosen
    labels = {t.id: table_label(t) for t in ctx.tables()}
    full = len(domains) == 1
    rows = [
        {
            "key": d.key,
            "name": _l10n(d.name, ctx.lang),
            "description": _l10n(d.description, ctx.lang)[: 800 if full else 300],
            "basis": str(d.basis.value if hasattr(d.basis, "value") else d.basis),
            "tables": [labels.get(t, "?") for t in d.table_ids[: 40 if full else 10]],
            "table_count": len(d.table_ids),
            "related_domains": d.related_keys,
            "personal_columns": d.personal,
            "sensitive_columns": d.sensitive,
        }
        for d in domains
    ]
    data: dict[str, Any] = {"domains": rows, "count": len(rows)}
    if note:
        data["note"] = note
    return ToolResult(
        data=data,
        citations=[cite.domain(d.id, _l10n(d.name, ctx.lang)) for d in domains[:10]],
    )


# ---------------------------------------------------------------- review_queue
class ReviewQueueArgs(ToolArgs):
    table: str | None = Field(default=None, description="Limit to one table.")
    band: Literal["high", "review", "safe_default"] | None = Field(
        default=None, description="Only items in this certainty band."
    )
    limit: int = Field(default=15, ge=1, le=50)


def _review_queue(ctx: ToolContext, args: ReviewQueueArgs) -> ToolResult:
    if args.table:
        table, candidates = resolve_table(ctx, args.table)
        if table is None:
            return _not_found(ctx, "table", args.table, [table_label(t) for t in candidates])
        pool = ctx.table_columns(table.id)
    else:
        pool = ctx.all_columns()
    # The review queue is every classification still pending (as the Review page lists it):
    # items that need a specialist and high-band items waiting for a bulk confirmation.
    pending = [c for c in pool if c.review_status == "pending"]
    by_band: dict[str, int] = {}
    for c in pending:
        by_band[c.band] = by_band.get(c.band, 0) + 1
    total = len(pending)
    if args.band:
        pending = [c for c in pending if c.band == args.band]
    pending.sort(key=lambda c: (c.certainty, column_label(c)))
    by_table: dict[str, int] = {}
    for c in pending:
        by_table[c.table] = by_table.get(c.table, 0) + 1
    shown = pending[: args.limit]
    lang = "ar" if ctx.lang == "ar" else "en"
    label = "Review queue" if ctx.lang == "en" else "قائمة المراجعة"
    return ToolResult(
        data={
            "pending": total,
            **({"band": args.band, "pending_in_band": len(pending)} if args.band else {}),
            "by_band": by_band,
            "band_meaning": {b: BANDS[lang].get(b, b) for b in by_band},
            "tables_with_most_pending": [
                {"table": t, "pending": n}
                for t, n in sorted(by_table.items(), key=lambda p: (-p[1], p[0]))[:8]
            ],
            "needs_a_specialist": sum(1 for c in pending if c.band != "high"),
            "high_band_ready_to_confirm": sum(1 for c in pending if c.band == "high"),
            "confirmed_or_corrected": sum(1 for c in pool if c.confirmed),
            "lowest_certainty_first": [{**_column_row(c, ctx.lang), "band": c.band} for c in shown],
        },
        citations=[
            cite.review_queue(label),
            *[cite.column(c.id, column_label(c)) for c in shown[:6]],
        ],
    )


# ---------------------------------------------------------------- value_issues
class ValueIssuesArgs(ToolArgs):
    table: str | None = Field(default=None, description="One table; omit for the lowest-value.")
    limit: int = Field(default=8, ge=1, le=30)


def _value_issues(ctx: ToolContext, args: ValueIssuesArgs) -> ToolResult:
    if args.table:
        table, candidates = resolve_table(ctx, args.table)
        if table is None:
            return _not_found(ctx, "table", args.table, [table_label(t) for t in candidates])
        tables = [table]
    else:
        tables = [t for t in ctx.tables() if t.value_score is not None]
        tables.sort(key=lambda t: (t.value_score or 0, table_label(t)))
        tables = tables[: args.limit]
    one = len(tables) == 1
    rows = []
    for t in tables:
        row: dict[str, Any] = {
            "table": table_label(t),
            "value_score": t.value_score,
            "value_level": t.value_level,
            "value_statement": _l10n(t.value_statement, ctx.lang),
            "restrictions": _restriction_rows(t, ctx.lang)
            if one
            else [r["restriction"] for r in _restriction_rows(t, ctx.lang)],
        }
        if one:
            row["why_reduced"] = _value_reason_rows(t, ctx.lang)
            row["quality_scores"] = {
                k: round(v, 3) for k, v in t.quality_scores.items() if v is not None
            }
        rows.append(row)
    return ToolResult(
        data={"tables": rows, "scale": "0-100, higher is more valuable"},
        citations=[cite.value(t.id, table_label(t)) for t in tables],
    )


def flag_label(flag: str, lang: str) -> str:
    names = flag_names().get(flag)
    return names[lang] if names else flag


# ---------------------------------------------------------------- review_history (Phase 8)
class ReviewHistoryArgs(ToolArgs):
    column: str | None = Field(
        default=None,
        description="One column (schema.table.column): its full history. Omit for the "
        "corrections, confirmations and reclassifications across the catalog.",
    )
    limit: int = Field(default=20, ge=1, le=60)


HISTORY_ACTIONS = {
    "en": {
        "classified": "classified by the scan",
        "reclassified": "reclassified by a later scan",
        "confirmed": "confirmed by a reviewer",
        "corrected": "corrected by a specialist",
        "memory_applied": "a remembered specialist correction was applied",
    },
    "ar": {
        "classified": "صنّفه الفحص",
        "reclassified": "أعاد فحص لاحق تصنيفه",
        "confirmed": "أكّده مراجع",
        "corrected": "صحّحه مختص",
        "memory_applied": "طُبّق تصحيح محفوظ لمختص",
    },
}


def _state(state: dict[str, Any] | None, lang: str) -> dict[str, Any] | None:
    if not state:
        return None
    out: dict[str, Any] = {}
    if state.get("type_key"):
        out["type"] = state["type_key"]
        out["type_name"] = type_name(state["type_key"], lang)
    for key in ("pdpl_category", "ndmo_level", "band"):
        if state.get(key):
            out[key] = state[key]
    if state.get("special_flags"):
        out["flags"] = state["special_flags"]
    return out


def _history_row(event: Any, lang: str) -> dict[str, Any]:
    words = HISTORY_ACTIONS["ar" if lang == "ar" else "en"]
    row: dict[str, Any] = {
        "column": event.column,
        "date": event.at.date().isoformat(),
        "action": event.action,
        "what": words.get(event.action, event.action),
    }
    if event.actor:
        row["by"] = event.actor
    before, after = _state(event.before, lang), _state(event.after, lang)
    if before:
        row["before"] = before
    if after:
        row["after"] = after
    if event.reason:
        row["reason"] = event.reason[:300]
    return row


def _review_history(ctx: ToolContext, args: ReviewHistoryArgs) -> ToolResult:
    provider = ctx.history()
    if provider is None:
        return error_result("tool_unavailable", module="discovery", reason="explore_missing")
    lang = ctx.lang
    if args.column:
        column, candidates = resolve_column(ctx, args.column)
        if column is None:
            return _not_found(ctx, "column", args.column, [column_label(c) for c in candidates])
        events = provider.column_history(column.id, viewer_roles=ctx.viewer_roles)
        data: dict[str, Any] = {
            "column": column_label(column),
            "current": _column_row(column, lang),
            "review_status": column.review_status,
            "history_newest_first": [_history_row(e, lang) for e in events[: args.limit]],
        }
        return ToolResult(
            data=_resolved(data, args.column, column_label(column)),
            citations=[cite.column(column.id, column_label(column))],
        )
    events = provider.review_events(limit=args.limit, viewer_roles=ctx.viewer_roles)
    memory = provider.correction_memory(viewer_roles=ctx.viewer_roles)
    by_label = {column_label(c): c for c in ctx.all_columns()}
    counts: dict[str, int] = {}
    for e in provider.review_events(limit=500, viewer_roles=ctx.viewer_roles):
        counts[e.action] = counts.get(e.action, 0) + 1
    data = {
        "specialist_corrections_in_memory": [
            {
                "column": m.column,
                "corrected_to": _state(
                    {
                        "type_key": m.type_key,
                        "pdpl_category": m.pdpl_category,
                        "special_flags": m.special_flags,
                    },
                    lang,
                ),
                "reason": m.reason[:300],
                **({"by": m.corrected_by} if m.corrected_by else {}),
                **({"date": m.at.date().isoformat()} if m.at else {}),
                "applied_to": m.applied_to[:10],
            }
            for m in memory
        ],
        "changes_after_first_classification": counts,
        "recent_newest_first": [_history_row(e, lang) for e in events],
        "meaning": "corrected = a specialist changed the classification (kept in memory and "
        "re-applied on rescans); confirmed = a reviewer accepted it; reclassified = a later "
        "scan changed it",
    }
    citations: list[cite.Citation] = []
    for label in [m.column for m in memory] + [e.column for e in events]:
        col = by_label.get(label)
        if col is not None:
            citations.append(cite.column(col.id, label))
    label = "Review queue" if lang == "en" else "قائمة المراجعة"
    return ToolResult(data=data, citations=[*citations[:12], cite.review_queue(label)])


TOOLS: list[Tool] = [
    Tool(
        "list_sources",
        "discovery",
        "List the registered data sources (information assets): owner, environment, access "
        "limits, connection status, whether read-only access was verified, and counts.",
        ListSourcesArgs,
        _list_sources,
        "sources",
    ),
    Tool(
        "list_tables",
        "discovery",
        "List catalogued tables with their domain, highest PDPL category, counts of personal and "
        "sensitive columns, row estimate and value score. Filter by source, words in the name, "
        "domain, category or tables without a primary key. For which tables hold a kind of data "
        "(location, national IDs…), prefer search_columns.",
        ListTablesArgs,
        _list_tables,
        "tables",
    ),
    Tool(
        "get_table",
        "discovery",
        "One table in detail: its columns with classification (type, PDPL category, flags, NDMO "
        "level, certainty, review status), primary key, its joins to other tables, value score "
        "and level, usage restrictions (with text) and the processing activities that use it.",
        GetTableArgs,
        _get_table,
        "table",
    ),
    Tool(
        "get_column",
        "discovery",
        "One column in detail: its meaning, data type, classification with certainty, band and "
        "the reasons behind it, review status, identifier strength, keys, joins, quality numbers "
        "and the processing activities that use it. Use it for 'why is X classified as Y'.",
        GetColumnArgs,
        _get_column,
        "column",
    ),
    Tool(
        "search_columns",
        "discovery",
        "Find columns by what they hold, in words or by meaning ('national IDs', 'religion', "
        "'phone', 'رقم الهوية'), by taxonomy type key, PDPL category, special flag, table or "
        "review state. When nothing matches exactly it broadens the search and returns the "
        "closest matches with what was searched.",
        SearchColumnsArgs,
        _search_columns,
        "search",
    ),
    Tool(
        "find_join_path",
        "discovery",
        "How two tables are connected: the shortest chain of joins between them, with each "
        "join's columns and whether it is a declared foreign key or inferred.",
        FindJoinPathArgs,
        _find_join_path,
        "joins",
    ),
    Tool(
        "linkability",
        "discovery",
        "What one identifier column can be linked to (re-identification exposure), in the data "
        "map's three tiers: direct (rows of the same record through ownership keys), value match "
        "(other tables storing the same identifier type) and indirect (other joins), each with "
        "its tables and personal and sensitive column counts.",
        LinkabilityArgs,
        _linkability,
        "linkability",
    ),
    Tool(
        "map_insights",
        "discovery",
        "The data map's insights: number of tables and declared or inferred relationships, the "
        "most connected (hub) tables, isolated tables, personal tables without a primary key and "
        "the most linkable identifier with its tier totals.",
        MapInsightsArgs,
        _map_insights,
        "insights",
        extension="insight",
    ),
    Tool(
        "connection_facts",
        "discovery",
        "How Athar reads one source database (the source's 'How Athar reads it' view): driver, "
        "database role, read-only session and its verification, write privileges and warnings, "
        "rows sampled, masked samples kept, the last scan, the classifiers and AI model used, "
        "review counts and retention.",
        ConnectionArgs,
        _connection_facts,
        "connection",
        extension="insight",
    ),
    Tool(
        "list_domains",
        "discovery",
        "The logical data domains (e.g. customer, finance, HR) with their description, tables, "
        "related domains and personal or sensitive column counts; or one domain in full.",
        ListDomainsArgs,
        _list_domains,
        "domains",
    ),
    Tool(
        "review_queue",
        "discovery",
        "The review queue: classifications still pending, lowest certainty first, with counts by "
        "certainty band (and what each band means), how many need a specialist and how many "
        "high-band items wait for a bulk confirmation, and the tables with the most pending.",
        ReviewQueueArgs,
        _review_queue,
        "review",
    ),
    Tool(
        "value_issues",
        "discovery",
        "Data value and quality: tables with their value score and level, the statement of why "
        "value is reduced, usage restrictions; for one table also each reason with its points "
        "and the quality dimension scores.",
        ValueIssuesArgs,
        _value_issues,
        "value",
    ),
    Tool(
        "review_history",
        "discovery",
        "Review history: for one column, every recorded change of its classification (scan, "
        "reclassification, reviewer confirmation, specialist correction) with who, when, before "
        "and after, and the reason. Without a column: the specialist corrections kept in memory "
        "(which column, corrected to what, why, by whom, where re-applied) and the recent "
        "confirmations, corrections and reclassifications across the catalog.",
        ReviewHistoryArgs,
        _review_history,
        "review",
        extension="history",
    ),
]
