"""The data map as a graph: tables are nodes, declared and inferred relationships are edges.

Pure (no database, no web stack), so the algorithms are unit-tested on hand-made and synthetic
graphs. `datamap.py` builds a `Graph` from the catalog.

- `shortest_path`: the cheapest join chain between two tables. Declared foreign keys cost 1;
  an inferred relationship costs more, the more so the lower its confidence, so a declared
  chain wins over an equally long inferred one.
- `linkability`: what personal data one identifier column can be joined to (re-identification
  reach), in three tiers:
  1. *direct*: rows tied to the identified record. Starting at the identifier's table, Mizan
     first resolves the identity upwards (through the identifier itself when it is a key, and
     through ownership keys into tables of people: an address to its customer, a device to its
     app user), then follows ownership keys downwards (the customer's orders, their items,
     payments and shipments). An *ownership* key has the same name as the key it points to
     (`orders.customer_id -> customers.customer_id`); a role key (`agent_emp_id`,
     `approved_by`, `manager_emp_id`) names another person and is not followed here.
  2. *value_match*: tables outside tier 1 that store the same kind of natural identifier
     (national ID, Iqama, passport, phone, e-mail, IBAN, card...), so they can be matched on
     the value itself even without a key. Matched by type: the values are not compared.
  3. *indirect*: every other table reachable through any join; its rows mostly describe other
     people (the agent who handled a ticket) or shared records (the store, the product).
- `insights`: hubs (most connected), isolated tables, personal tables without a primary key
  and the most linkable identifier.
"""

from __future__ import annotations

import heapq
import re
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field

PERSON_SUBJECT = "person"
VALUE_MATCH_TYPES = frozenset(
    {
        "national_id",
        "iqama_number",
        "passport_number",
        "border_number",
        "phone",
        "email",
        "iban",
        "card_number",
        "medical_record_number",
        "insurance_policy",
    }
)
DECLARED_COST = 1.0
INFERRED_PENALTY = 0.25
HUB_LIMIT = 5
_NON_ALNUM = re.compile(r"[^0-9a-z؀-ۿ]+")


def compact(name: str) -> str:
    return _NON_ALNUM.sub("", name.lower())


@dataclass(frozen=True)
class Node:
    id: str
    source_id: str
    name: str  # schema.table (or table)
    subject: str = "unknown"
    pdpl_max: str = "non_personal"
    personal: int = 0  # personal or sensitive columns
    sensitive: int = 0
    has_primary_key: bool = True


@dataclass(frozen=True)
class Edge:
    id: str
    from_id: str  # the table holding the key (child)
    from_columns: tuple[str, ...]
    to_id: str  # the referenced table (parent)
    to_columns: tuple[str, ...]
    declared: bool
    confidence: float = 1.0

    @property
    def self_loop(self) -> bool:
        return self.from_id == self.to_id

    @property
    def ownership(self) -> bool:
        """The key has the same name as the key it points to: the row belongs to the parent."""
        if not self.from_columns or len(self.from_columns) != len(self.to_columns):
            return False
        pairs = zip(self.from_columns, self.to_columns, strict=True)
        return all(compact(a) == compact(b) for a, b in pairs)

    @property
    def cost(self) -> float:
        if self.declared:
            return DECLARED_COST
        return DECLARED_COST + INFERRED_PENALTY + (1.0 - max(0.0, min(1.0, self.confidence)))


@dataclass(frozen=True)
class Column:
    id: str
    table_id: str
    name: str
    type_key: str = "unknown"
    pdpl: str = "personal"
    identifier_strength: str = "none"


@dataclass(frozen=True)
class Hop:
    edge: Edge
    forward: bool  # traversed from the key's table to the referenced table

    @property
    def start(self) -> str:
        return self.edge.from_id if self.forward else self.edge.to_id

    @property
    def end(self) -> str:
        return self.edge.to_id if self.forward else self.edge.from_id


@dataclass(frozen=True)
class Reach:
    table_id: str
    hops: int
    via: str | None = None  # the edge that reached it (None for the identifier's own table)
    column_ids: tuple[str, ...] = ()  # value match: the columns of the same identifier type


@dataclass(frozen=True)
class TierTotals:
    tables: int = 0
    personal: int = 0
    sensitive: int = 0


@dataclass
class Linkability:
    column: Column
    direct: list[Reach] = field(default_factory=list)
    value_match: list[Reach] = field(default_factory=list)
    indirect: list[Reach] = field(default_factory=list)
    totals: dict[str, TierTotals] = field(default_factory=dict)

    @property
    def score(self) -> tuple[int, int, int]:
        """Rank of an identifier: linkable personal columns (direct and by value), then tables."""
        d = self.totals.get("direct", TierTotals())
        v = self.totals.get("value_match", TierTotals())
        return (d.personal + v.personal, d.sensitive + v.sensitive, d.tables + v.tables)


@dataclass(frozen=True)
class Insights:
    tables: int
    declared: int
    inferred: int
    hubs: list[tuple[str, int]]  # (table id, distinct neighbours)
    isolated: list[str]
    personal_without_pk: list[str]
    most_linkable: Linkability | None


class Graph:
    def __init__(
        self, nodes: Iterable[Node], edges: Iterable[Edge], columns: Iterable[Column] = ()
    ) -> None:
        self.nodes: dict[str, Node] = {n.id: n for n in nodes}
        self.edges: list[Edge] = [
            e for e in edges if e.from_id in self.nodes and e.to_id in self.nodes
        ]
        self.edge_by_id: dict[str, Edge] = {e.id: e for e in self.edges}
        self.columns: dict[str, Column] = {c.id: c for c in columns if c.table_id in self.nodes}
        self.out_edges: dict[str, list[Edge]] = {n: [] for n in self.nodes}
        self.in_edges: dict[str, list[Edge]] = {n: [] for n in self.nodes}
        for e in self.edges:
            if e.self_loop:
                continue
            self.out_edges[e.from_id].append(e)
            self.in_edges[e.to_id].append(e)
        for lists in (self.out_edges, self.in_edges):
            for items in lists.values():
                items.sort(key=lambda e: e.id)
        self.by_type: dict[str, list[Column]] = {}
        for c in self.columns.values():
            self.by_type.setdefault(c.type_key, []).append(c)
        self._incident: dict[str, list[tuple[Edge, bool]]] = {}

    def neighbours(self, table_id: str) -> set[str]:
        return {e.to_id for e in self.out_edges.get(table_id, [])} | {
            e.from_id for e in self.in_edges.get(table_id, [])
        }

    def degree(self, table_id: str) -> int:
        return len(self.neighbours(table_id))

    def incident(self, table_id: str) -> list[tuple[Edge, bool]]:
        """Edges at a table with the direction they are walked away from it (forward = to parent),
        in a stable order."""
        cached = self._incident.get(table_id)
        if cached is None:
            cached = sorted(
                [(e, True) for e in self.out_edges.get(table_id, [])]
                + [(e, False) for e in self.in_edges.get(table_id, [])],
                key=lambda x: (x[0].id, x[1]),
            )
            self._incident[table_id] = cached
        return cached


# ---------------------------------------------------------------------------- join paths
def shortest_path(graph: Graph, start: str, goal: str) -> list[Hop] | None:
    """Cheapest join chain from `start` to `goal` (Dijkstra; ties broken by fewer hops, then
    edge id for determinism). `[]` when both are the same table, `None` when unconnected."""
    if start not in graph.nodes or goal not in graph.nodes:
        return None
    if start == goal:
        return []
    best: dict[str, tuple[float, int]] = {start: (0.0, 0)}
    previous: dict[str, Hop] = {}
    queue: list[tuple[float, int, str]] = [(0.0, 0, start)]
    while queue:
        cost, hops, table = heapq.heappop(queue)
        if table == goal:
            break
        if (cost, hops) > best.get(table, (float("inf"), 0)):
            continue
        for edge, forward in graph.incident(table):
            nxt = edge.to_id if forward else edge.from_id
            candidate = (cost + edge.cost, hops + 1)
            if candidate < best.get(nxt, (float("inf"), 0)):
                best[nxt] = candidate
                previous[nxt] = Hop(edge, forward)
                heapq.heappush(queue, (candidate[0], candidate[1], nxt))
    if goal not in previous:
        return None
    path: list[Hop] = []
    node = goal
    while node != start:
        hop = previous[node]
        path.append(hop)
        node = hop.start
    path.reverse()
    return path


def neighbourhood(graph: Graph, table_id: str, depth: int) -> dict[str, int]:
    """Tables within `depth` joins of a table (any direction), with their distance."""
    if table_id not in graph.nodes:
        return {}
    seen = {table_id: 0}
    queue = deque([table_id])
    while queue:
        table = queue.popleft()
        if seen[table] >= depth:
            continue
        for nxt in sorted(graph.neighbours(table)):
            if nxt not in seen:
                seen[nxt] = seen[table] + 1
                queue.append(nxt)
    return seen


# ---------------------------------------------------------------------------- linkability
def _resolve_identity(graph: Graph, column: Column) -> tuple[dict[str, Reach], set[str]]:
    """Tier 1, upwards: the identifier's table, the record its key points to, and the
    tables of people its rows belong to (through ownership keys).

    When the identifier is a role key (`stores.manager_emp_id`), the identity is the person it
    names: its own table only *mentions* that person, so Mizan neither climbs nor descends from
    it. Returns the reached tables and the ones to descend from."""
    seed = column.table_id
    reached: dict[str, Reach] = {seed: Reach(seed, 0)}
    keys = [e for e in graph.out_edges.get(seed, []) if column.name in e.from_columns]
    role_key = any(not e.ownership for e in keys)
    queue = deque([] if role_key else [seed])
    for edge in keys:
        if edge.to_id not in reached:
            reached[edge.to_id] = Reach(edge.to_id, 1, edge.id)
            queue.append(edge.to_id)
    while queue:
        table = queue.popleft()
        for edge in graph.out_edges.get(table, []):
            parent = graph.nodes[edge.to_id]
            if edge.ownership and parent.subject == PERSON_SUBJECT and parent.id not in reached:
                reached[parent.id] = Reach(parent.id, reached[table].hops + 1, edge.id)
                queue.append(parent.id)
    roots = set(reached) - ({seed} if role_key else set())
    return reached, roots


def _records_below(graph: Graph, reached: dict[str, Reach], roots: set[str]) -> None:
    """Tier 1, downwards: rows that belong to a reached record through ownership keys."""
    queue = deque(sorted(roots, key=lambda t: (reached[t].hops, t)))
    while queue:
        table = queue.popleft()
        for edge in graph.in_edges.get(table, []):
            if edge.ownership and edge.from_id not in reached:
                reached[edge.from_id] = Reach(edge.from_id, reached[table].hops + 1, edge.id)
                queue.append(edge.from_id)


def _totals(graph: Graph, reach: Iterable[Reach]) -> TierTotals:
    tables = [graph.nodes[r.table_id] for r in reach]
    return TierTotals(
        tables=len(tables),
        personal=sum(n.personal for n in tables),
        sensitive=sum(n.sensitive for n in tables),
    )


def linkability(graph: Graph, column_id: str) -> Linkability | None:
    column = graph.columns.get(column_id)
    if column is None:
        return None
    direct, roots = _resolve_identity(graph, column)
    _records_below(graph, direct, roots)

    value_match: dict[str, Reach] = {}
    if column.type_key in VALUE_MATCH_TYPES:
        for other in graph.by_type.get(column.type_key, []):
            if other.id == column.id or other.table_id in direct:
                continue
            prior = value_match.get(other.table_id)
            ids = (*prior.column_ids, other.id) if prior else (other.id,)
            value_match[other.table_id] = Reach(other.table_id, 0, None, tuple(sorted(ids)))

    # Tier 3: any join from tier 1, nearest first (unit cost per join).
    indirect: dict[str, Reach] = {}
    heap = [(r.hops, t) for t, r in direct.items()]
    heapq.heapify(heap)
    best = {t: r.hops for t, r in direct.items()}
    while heap:
        hops, table = heapq.heappop(heap)
        if hops > best.get(table, hops):
            continue
        for edge, forward in graph.incident(table):
            nxt = edge.to_id if forward else edge.from_id
            if nxt in direct or hops + 1 >= best.get(nxt, hops + 2):
                continue
            best[nxt] = hops + 1
            heapq.heappush(heap, (hops + 1, nxt))
            if nxt not in value_match:
                indirect[nxt] = Reach(nxt, hops + 1, edge.id)

    def ordered(reach: dict[str, Reach]) -> list[Reach]:
        return sorted(reach.values(), key=lambda r: (r.hops, graph.nodes[r.table_id].name))

    result = Linkability(
        column=column,
        direct=ordered(direct),
        value_match=ordered(value_match),
        indirect=ordered(indirect),
    )
    result.totals = {
        "direct": _totals(graph, result.direct),
        "value_match": _totals(graph, result.value_match),
        "indirect": _totals(graph, result.indirect),
    }
    return result


def identifier_columns(graph: Graph) -> list[Column]:
    """Columns that can single a person out: direct identifiers that are personal."""
    return sorted(
        (
            c
            for c in graph.columns.values()
            if c.identifier_strength == "direct" and c.pdpl != "non_personal"
        ),
        key=lambda c: (graph.nodes[c.table_id].name, c.name),
    )


# ---------------------------------------------------------------------------- insights
def insights(graph: Graph) -> Insights:
    degrees = {t: graph.degree(t) for t in graph.nodes}
    hubs = sorted(
        ((t, d) for t, d in degrees.items() if d >= 2),
        key=lambda x: (-x[1], graph.nodes[x[0]].name),
    )[:HUB_LIMIT]
    isolated = sorted((t for t, d in degrees.items() if d == 0), key=lambda t: graph.nodes[t].name)
    no_pk = sorted(
        (
            n.id
            for n in graph.nodes.values()
            if n.pdpl_max != "non_personal" and not n.has_primary_key
        ),
        key=lambda t: graph.nodes[t].name,
    )
    best: Linkability | None = None
    for column in identifier_columns(graph):
        result = linkability(graph, column.id)
        if result is not None and (best is None or result.score > best.score):
            best = result
    return Insights(
        tables=len(graph.nodes),
        declared=sum(1 for e in graph.edges if e.declared),
        inferred=sum(1 for e in graph.edges if not e.declared),
        hubs=hubs,
        isolated=isolated,
        personal_without_pk=no_pk,
        most_linkable=best,
    )
