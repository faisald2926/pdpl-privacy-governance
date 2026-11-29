"""The per-question entity index (catalog and risk register) and "closest match" lookups.

`catalog_index(ctx)` and `risk_index(ctx)` build a `match.Index` over what the asking user may
see, once per question (cached on the context). The tools use them to resolve a name that is
not written exactly, and to answer "I couldn't find X; the closest are …" instead of "X does not
exist".
"""

from __future__ import annotations

from typing import Any

from app.core.contracts.risk import ActionBoardRef
from app.modules.assistant.taxonomy import flag_names, types
from app.modules.assistant.tools.base import ToolContext
from app.modules.assistant.tools.match import Entry, Hit, Index, entry
from app.modules.assistant.tools.resolve import column_label, table_core, table_label


def _l10n(value: Any, lang: str) -> str:
    if value is None:
        return ""
    return str(value.ar if lang == "ar" and value.ar else value.en)


def domain_names(ctx: ToolContext) -> dict[str, tuple[str, str, str]]:
    """Domain key -> (id, English name, Arabic name) for the domains the user may see."""
    key = "domain_names"
    if key not in ctx.cache:
        out: dict[str, tuple[str, str, str]] = {}
        if ctx.catalog is not None:
            for d in ctx.catalog.domains(viewer_roles=ctx.viewer_roles):
                out.setdefault(d.key, (d.id, d.name.en, d.name.ar))
        ctx.cache[key] = out
    result: dict[str, tuple[str, str, str]] = ctx.cache[key]
    return result


def catalog_index(ctx: ToolContext) -> Index:
    key = "index:catalog"
    if key in ctx.cache:
        cached: Index = ctx.cache[key]
        return cached
    entries: list[Entry] = []
    if ctx.catalog is not None:
        domains = domain_names(ctx)
        for t in ctx.tables():
            dom = domains.get(t.domain or "", ("", "", ""))
            entries.append(
                entry(
                    "table",
                    t.id,
                    table_label(t),
                    [
                        (table_core(t), 1.0),
                        (t.schema_name, 0.5),
                        (t.domain or "", 0.3),
                        (dom[1], 0.3),
                        (dom[2], 0.3),
                    ],
                    names=(table_label(t), table_core(t)),
                )
            )
        tax = types()
        flags = flag_names()
        for c in ctx.all_columns():
            info = tax.get(c.type_key or "")
            texts = [
                (c.column, 1.0),
                (c.meaning.en if c.meaning else "", 0.8),
                (c.meaning.ar if c.meaning else "", 0.8),
                ((c.type_key or "").replace("_", " "), 0.8),
                (info.en if info else "", 0.8),
                (info.ar if info else "", 0.8),
                (c.table.rsplit(".", 1)[-1], 0.3),
            ]
            for flag in c.special_flags:
                names = flags.get(flag, {})
                texts.extend(((flag, 0.5), (names.get("en", ""), 0.5), (names.get("ar", ""), 0.5)))
            entries.append(
                entry(
                    "column",
                    c.id,
                    column_label(c),
                    texts,
                    names=(c.column, column_label(c)),
                    table=c.table,
                    type_key=c.type_key,
                    category=c.pdpl_category,
                )
            )
        for domain_key, (domain_id, en, ar) in domains.items():
            entries.append(
                entry(
                    "domain",
                    domain_id,
                    ar if ctx.lang == "ar" and ar else en,
                    [(domain_key, 1.0), (en, 1.0), (ar, 1.0)],
                    names=(domain_key,),
                    key=domain_key,
                )
            )
        for s in ctx.sources():
            entries.append(
                entry(
                    "source",
                    s.id,
                    s.name,
                    [(s.name, 1.0), (s.owner, 0.6), (s.environment, 0.3)],
                    names=(s.name,),
                )
            )
    index = Index(entries)
    ctx.cache[key] = index
    return index


def action_board(ctx: ToolContext) -> ActionBoardRef | None:
    """The action board (cached), or None when the Risk provider does not offer it."""
    provider = ctx.actions()
    if provider is None:
        return None
    if "action_board" not in ctx.cache:
        ctx.cache["action_board"] = provider.action_board()
    board: ActionBoardRef = ctx.cache["action_board"]
    return board


def _recipient_names(facts: dict[str, Any]) -> list[str]:
    out = []
    for r in facts.get("recipients") or []:
        if isinstance(r, dict) and r.get("name"):
            out.append(str(r["name"]))
    return out


def risk_index(ctx: ToolContext) -> Index:
    key = "index:risk"
    if key in ctx.cache:
        cached: Index = ctx.cache[key]
        return cached
    entries: list[Entry] = []
    owners: dict[str, list[str]] = {}
    if ctx.risk is not None:
        for a in ctx.activities():
            name = _l10n(a.name, ctx.lang) or a.key
            texts = [
                (a.name.en, 1.0),
                (a.name.ar, 1.0),
                (a.key.replace("-", " "), 0.8),
                (a.owner, 0.9),
                (a.department or "", 0.6),
                (_l10n(a.purpose, "en"), 0.3),
                (_l10n(a.purpose, "ar"), 0.3),
            ]
            texts.extend((s, 0.5) for s in a.systems)
            texts.extend((r, 0.4) for r in a.internal_recipients)
            texts.extend((r, 0.5) for r in _recipient_names(a.facts))
            entries.append(
                entry("activity", a.id, name, texts, names=(a.name.en, a.key), owner=a.owner)
            )
            if a.owner:
                owners.setdefault(a.owner, []).append(f"activity:{name}")
        board = action_board(ctx)
        for item in board.items if board is not None else []:
            title = _l10n(item.title, ctx.lang)
            entries.append(
                entry(
                    "safeguard",
                    item.id,
                    title,
                    [(item.title.en, 1.0), (item.title.ar, 1.0), (item.owner, 0.7)],
                    activity=_l10n(item.activity, ctx.lang),
                    activity_id=item.activity_id,
                    assessment_id=item.assessment_id,
                    owner=item.owner,
                )
            )
            if item.owner:
                owners.setdefault(item.owner, []).append(f"safeguard:{title}")
    for owner, owns in owners.items():
        entries.append(entry("owner", owner, owner, [(owner, 1.0)], names=(owner,), owns=owns))
    index = Index(entries)
    ctx.cache[key] = index
    return index


def closest(ctx: ToolContext, ref: str, kinds: tuple[str, ...], limit: int = 5) -> list[Hit]:
    """Entries of these kinds that best match `ref` (empty when nothing is close)."""
    hits: list[Hit] = []
    catalog_kinds = {"table", "column", "domain", "source"}
    risk_kinds = {"activity", "owner", "safeguard"}
    if set(kinds) & catalog_kinds and ctx.catalog is not None:
        hits.extend(catalog_index(ctx).search(ref, kinds=kinds, limit=limit))
    if set(kinds) & risk_kinds and ctx.risk is not None:
        hits.extend(risk_index(ctx).search(ref, kinds=kinds, limit=limit))
    hits.sort(key=lambda h: (-h.score, h.entry.label))
    return hits[:limit]


def closest_labels(ctx: ToolContext, ref: str, kinds: tuple[str, ...], limit: int = 5) -> list[str]:
    return [h.entry.label for h in closest(ctx, ref, kinds, limit)]
