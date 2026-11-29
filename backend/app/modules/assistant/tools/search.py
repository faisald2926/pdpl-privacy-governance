"""`search`: find anything by name or meaning, across the catalog and the risk register.

The first step of a plan when a question names something that may not be written exactly
(a table, column, domain, source, activity, owner, safeguard or a kind of data): it returns the
best matches per kind with what they are, so the next tool call uses the right name.
"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from app.modules.assistant import citations as cite
from app.modules.assistant.taxonomy import concept_flags, concept_types, flag_names, type_name
from app.modules.assistant.tools.base import Tool, ToolArgs, ToolContext, ToolResult
from app.modules.assistant.tools.entities import catalog_index, risk_index
from app.modules.assistant.tools.match import Hit, match_flags, match_types

PER_KIND = 4
TOTAL = 12


class SearchArgs(ToolArgs):
    query: str = Field(
        description="A name or what something is about, in the user's words: e.g. 'Nora Al-Harbi', "
        "'loyalty', 'national IDs', 'جدول العملاء'.",
        max_length=160,
    )


def _row(ctx: ToolContext, hit: Hit) -> dict[str, Any]:
    e = hit.entry
    row: dict[str, Any] = {"kind": e.kind, "name": e.label}
    info = e.info
    if e.kind == "column":
        row["table"] = info.get("table")
        row["type_name"] = type_name(info.get("type_key"), ctx.lang)
        row["category"] = info.get("category")
    elif e.kind == "activity":
        row["owner"] = info.get("owner")
    elif e.kind == "safeguard":
        row["activity"] = info.get("activity")
        row["owner"] = info.get("owner")
    elif e.kind == "owner":
        row["owns"] = info.get("owns", [])[:8]
    row["matched_words"] = [m for m in hit.matched if m != "=name"] or ["name"]
    return row


_CITE = {
    "table": cite.table,
    "column": cite.column,
    "domain": cite.domain,
    "source": cite.source,
    "activity": cite.activity,
}


def _citation(hit: Hit) -> cite.Citation | None:
    e = hit.entry
    make = _CITE.get(e.kind)
    if make is not None:
        return make(e.id, e.label)
    if e.kind == "safeguard" and e.info.get("assessment_id"):
        return cite.assessment(str(e.info["assessment_id"]), str(e.info.get("activity", "")))
    return None


def _search(ctx: ToolContext, args: SearchArgs) -> ToolResult:
    query = args.query
    hits: list[Hit] = []
    if ctx.catalog is not None:
        hits.extend(catalog_index(ctx).search(query, limit=TOTAL))
    if ctx.risk is not None:
        hits.extend(risk_index(ctx).search(query, limit=TOTAL))
    hits.sort(key=lambda h: (-h.score, h.entry.label))
    per_kind: dict[str, int] = {}
    chosen: list[Hit] = []
    for hit in hits:
        if per_kind.get(hit.entry.kind, 0) >= PER_KIND:
            continue
        per_kind[hit.entry.kind] = per_kind.get(hit.entry.kind, 0) + 1
        chosen.append(hit)
        if len(chosen) >= TOTAL:
            break
    data: dict[str, Any] = {"query": query, "results": [_row(ctx, h) for h in chosen]}
    types = concept_types(query) or match_types(query)
    flags = concept_flags(query) or ([] if types else match_flags(query))
    if (types or flags) and ctx.catalog is not None:
        columns = ctx.all_columns()
        data["data_kinds"] = [
            {
                "type": t,
                "name": type_name(t, ctx.lang),
                "columns": sum(1 for c in columns if c.type_key == t),
            }
            for t in types
        ] + [
            {
                "flag": f,
                "name": flag_names().get(f, {}).get(ctx.lang, f),
                "columns": sum(1 for c in columns if f in c.special_flags),
            }
            for f in flags
        ]
        data["next"] = "a column search with these words lists the columns"
    if not chosen and not data.get("data_kinds"):
        data["note"] = (
            "nothing in the catalog or the register matches these words: say what was searched; "
            "try other words or ask the user"
        )
    citations = [c for c in (_citation(h) for h in chosen[:8]) if c is not None]
    return ToolResult(data=data, citations=citations)


SEARCH_TOOL = Tool(
    "search",
    "assistant",
    "Find anything by name or meaning across the catalog and the risk register: tables, "
    "columns, domains, sources, processing activities, owners (people and teams), safeguards "
    "and kinds of data. Use it first when a name may not be exact, or to learn what someone "
    "owns; then call the detail tool for what it found.",
    SearchArgs,
    _search,
    "find",
)
