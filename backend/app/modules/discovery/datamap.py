"""The data map from the catalog: build a `graph.Graph` and serialise it for the UI.

Counts per table are live (from the current column labels, so a specialist's correction shows
at once) rather than the scan-time roll-up. Nothing here reads sample values.
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.modules.discovery import graph as g
from app.modules.discovery import schemas as s
from app.modules.discovery.models import CatalogColumn, CatalogTable, Domain, Relationship, Source
from app.modules.discovery.taxonomy import max_ndmo, max_pdpl, taxonomy


@dataclass
class MapData:
    sources: list[Source]
    tables: list[CatalogTable]
    columns: list[Any]  # rows of the column query below
    relationships: list[Relationship]
    domains: list[Domain]
    graph: g.Graph
    live: dict[uuid.UUID, dict[str, Any]]


def table_label(table: CatalogTable) -> str:
    return f"{table.schema_name}.{table.table_name}" if table.schema_name else table.table_name


def load(session: Session, source_ids: Sequence[uuid.UUID]) -> MapData:
    sources = list(
        session.scalars(select(Source).where(Source.id.in_(source_ids)).order_by(Source.name))
    )
    ids = [x.id for x in sources]
    tables = list(
        session.scalars(
            select(CatalogTable)
            .where(CatalogTable.source_id.in_(ids), CatalogTable.present.is_(True))
            .order_by(CatalogTable.schema_name, CatalogTable.table_name)
        )
    )
    columns = list(
        session.execute(
            select(
                CatalogColumn.id,
                CatalogColumn.table_id,
                CatalogColumn.column_name,
                CatalogColumn.type_key,
                CatalogColumn.pdpl_category,
                CatalogColumn.ndmo_level,
                CatalogColumn.identifier_strength,
                CatalogColumn.is_primary_key,
                CatalogColumn.is_foreign_key,
                CatalogColumn.review_status,
            )
            .where(CatalogColumn.source_id.in_(ids), CatalogColumn.present.is_(True))
            .order_by(CatalogColumn.table_id, CatalogColumn.ordinal)
        ).all()
    )
    table_ids = {t.id for t in tables}
    relationships = [
        r
        for r in session.scalars(select(Relationship).where(Relationship.source_id.in_(ids)))
        if r.from_table_id in table_ids and r.to_table_id in table_ids
    ]
    domains = list(session.scalars(select(Domain).where(Domain.source_id.in_(ids))))

    live: dict[uuid.UUID, dict[str, Any]] = {
        t.id: {
            "personal": 0,
            "sensitive": 0,
            "pending": 0,
            "pdpl": "non_personal",
            "ndmo": "public",
        }
        for t in tables
    }
    for c in columns:
        row = live.get(c.table_id)
        if row is None:
            continue
        row["personal"] += c.pdpl_category != "non_personal"
        row["sensitive"] += c.pdpl_category == "sensitive"
        row["pending"] += c.review_status == "pending"
        row["pdpl"] = max_pdpl(row["pdpl"], c.pdpl_category)
        row["ndmo"] = max_ndmo(row["ndmo"], c.ndmo_level)
    for t in tables:  # the scan's linkage rule may have raised the table level
        live[t.id]["ndmo"] = max_ndmo(live[t.id]["ndmo"], t.ndmo_max)

    graph = g.Graph(
        nodes=[
            g.Node(
                id=str(t.id),
                source_id=str(t.source_id),
                name=table_label(t),
                subject=t.subject,
                pdpl_max=live[t.id]["pdpl"],
                personal=live[t.id]["personal"],
                sensitive=live[t.id]["sensitive"],
                has_primary_key=bool(t.primary_key),
            )
            for t in tables
        ],
        edges=[
            g.Edge(
                id=str(r.id),
                from_id=str(r.from_table_id),
                from_columns=tuple(r.from_columns or ()),
                to_id=str(r.to_table_id),
                to_columns=tuple(r.to_columns or ()),
                declared=r.declared,
                confidence=float(r.confidence),
            )
            for r in relationships
        ],
        columns=[
            g.Column(
                id=str(c.id),
                table_id=str(c.table_id),
                name=c.column_name,
                type_key=c.type_key,
                pdpl=c.pdpl_category,
                identifier_strength=c.identifier_strength,
            )
            for c in columns
        ],
    )
    return MapData(sources, tables, columns, relationships, domains, graph, live)


def _totals(link: g.Linkability) -> dict[str, s.LinkTotals]:
    return {
        tier: s.LinkTotals(tables=x.tables, personal=x.personal, sensitive=x.sensitive)
        for tier, x in link.totals.items()
    }


def map_out(data: MapData) -> s.DataMapOut:
    graph = data.graph
    tax = taxonomy()
    tables_by_domain: Counter[tuple[str, str]] = Counter()
    personal_by_domain: Counter[tuple[str, str]] = Counter()
    sensitive_by_domain: Counter[tuple[str, str]] = Counter()
    for t in data.tables:
        group = (str(t.source_id), t.domain_key or "")
        tables_by_domain[group] += 1
        personal_by_domain[group] += data.live[t.id]["personal"]
        sensitive_by_domain[group] += data.live[t.id]["sensitive"]
    rows = {(str(d.source_id), d.key): d for d in data.domains}
    domains = []
    for (source_id, key), count in sorted(tables_by_domain.items()):
        row = rows.get((source_id, key))
        meta = tax.domains.get(key, {"en": key or "Unassigned", "ar": key or "غير مصنّف"})
        name = (row.name if row and row.name else None) or {"en": meta["en"], "ar": meta["ar"]}
        domains.append(
            s.MapDomain(
                id=row.id if row else None,
                source_id=uuid.UUID(source_id),
                key=key,
                name=name,  # type: ignore[arg-type]
                basis=row.basis if row else "rule",
                tables=count,
                personal=personal_by_domain[(source_id, key)],
                sensitive=sensitive_by_domain[(source_id, key)],
            )
        )
    found = g.insights(graph)
    most = found.most_linkable
    return s.DataMapOut(
        generated_at=utcnow(),
        sources=[s.MapSource(id=x.id, name=x.name, kind=x.kind) for x in data.sources],
        domains=domains,
        nodes=[
            s.MapNode(
                id=t.id,
                source_id=t.source_id,
                schema_name=t.schema_name,
                table_name=t.table_name,
                subject=t.subject,
                domain_key=t.domain_key,
                pdpl_max=data.live[t.id]["pdpl"],
                ndmo_max=data.live[t.id]["ndmo"],
                column_count=t.column_count,
                personal_columns=data.live[t.id]["personal"],
                sensitive_columns=data.live[t.id]["sensitive"],
                pending_review=data.live[t.id]["pending"],
                row_estimate=t.row_estimate,
                value_score=(t.value or {}).get("score"),
                value_level=(t.value or {}).get("level"),
                has_primary_key=bool(t.primary_key),
                degree=graph.degree(str(t.id)),
            )
            for t in data.tables
        ],
        edges=[
            s.MapEdge(
                id=r.id,
                source_id=r.source_id,
                from_table_id=r.from_table_id,
                from_columns=list(r.from_columns or []),
                to_table_id=r.to_table_id,
                to_columns=list(r.to_columns or []),
                declared=r.declared,
                confidence=float(r.confidence),
                ownership=graph.edge_by_id[str(r.id)].ownership,
                evidence={
                    k: v for k, v in (r.evidence or {}).items() if isinstance(v, int | float)
                },
            )
            for r in data.relationships
        ],
        columns=[
            s.MapColumn(
                id=c.id,
                table_id=c.table_id,
                name=c.column_name,
                type_key=c.type_key,
                pdpl_category=c.pdpl_category,
                identifier_strength=c.identifier_strength,
                is_primary_key=c.is_primary_key,
                is_foreign_key=c.is_foreign_key,
            )
            for c in data.columns
        ],
        insights=s.MapInsights(
            tables=found.tables,
            declared=found.declared,
            inferred=found.inferred,
            hubs=[s.MapHub(table_id=uuid.UUID(t), degree=d) for t, d in found.hubs],
            isolated=[uuid.UUID(t) for t in found.isolated],
            personal_without_pk=[uuid.UUID(t) for t in found.personal_without_pk],
            most_linkable=s.MostLinkable(
                column_id=uuid.UUID(most.column.id),
                table_id=uuid.UUID(most.column.table_id),
                totals=_totals(most),
            )
            if most
            else None,
        ),
    )


def path_out(data: MapData, start: uuid.UUID, goal: uuid.UUID) -> s.PathOut:
    hops = g.shortest_path(data.graph, str(start), str(goal))
    return s.PathOut(
        from_table_id=start,
        to_table_id=goal,
        found=hops is not None,
        hops=[
            s.PathHop(
                edge_id=uuid.UUID(h.edge.id),
                start_table_id=uuid.UUID(h.start),
                end_table_id=uuid.UUID(h.end),
                key_table_id=uuid.UUID(h.edge.from_id),
                key_columns=list(h.edge.from_columns),
                ref_table_id=uuid.UUID(h.edge.to_id),
                ref_columns=list(h.edge.to_columns),
                declared=h.edge.declared,
                confidence=h.edge.confidence,
                forward=h.forward,
            )
            for h in hops or []
        ],
    )


def linkability_out(data: MapData, column_id: uuid.UUID) -> s.LinkabilityOut | None:
    link = g.linkability(data.graph, str(column_id))
    if link is None:
        return None

    def reach(items: list[g.Reach]) -> list[s.LinkReach]:
        return [
            s.LinkReach(
                table_id=uuid.UUID(r.table_id),
                hops=r.hops,
                via_edge_id=uuid.UUID(r.via) if r.via else None,
                column_ids=[uuid.UUID(c) for c in r.column_ids],
            )
            for r in items
        ]

    return s.LinkabilityOut(
        column_id=column_id,
        table_id=uuid.UUID(link.column.table_id),
        type_key=link.column.type_key,
        matched_by_value=link.column.type_key in g.VALUE_MATCH_TYPES,
        direct=reach(link.direct),
        value_match=reach(link.value_match),
        indirect=reach(link.indirect),
        totals=_totals(link),
    )
