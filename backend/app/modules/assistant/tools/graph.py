"""Join graph over catalog relationships: shortest join paths and what is reachable by joins.

Pure functions over `RelationshipRef` lists (declared foreign keys and inferred ones). Edges are
walked in both directions; among equally short paths, declared and more confident edges win.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from app.core.contracts.catalog import RelationshipRef


@dataclass(frozen=True)
class Hop:
    """One join step from `from_table_id` to `to_table_id` over `relationship`."""

    from_table_id: str
    to_table_id: str
    relationship: RelationshipRef

    @property
    def forward(self) -> bool:
        """True when the hop follows the relationship's own direction (FK side to key side)."""
        return self.relationship.from_table_id == self.from_table_id

    @property
    def from_columns(self) -> list[str]:
        rel = self.relationship
        return rel.from_columns if self.forward else rel.to_columns

    @property
    def to_columns(self) -> list[str]:
        rel = self.relationship
        return rel.to_columns if self.forward else rel.from_columns


def _adjacency(relationships: list[RelationshipRef]) -> dict[str, list[Hop]]:
    ordered = sorted(relationships, key=lambda r: (not r.declared, -r.confidence, r.id))
    graph: dict[str, list[Hop]] = {}
    for rel in ordered:
        if rel.from_table_id == rel.to_table_id:
            continue
        graph.setdefault(rel.from_table_id, []).append(Hop(rel.from_table_id, rel.to_table_id, rel))
        graph.setdefault(rel.to_table_id, []).append(Hop(rel.to_table_id, rel.from_table_id, rel))
    return graph


def shortest_path(
    relationships: list[RelationshipRef], start: str, goal: str, *, max_hops: int = 4
) -> list[Hop] | None:
    """The shortest chain of joins from `start` to `goal` (None if none within `max_hops`)."""
    if start == goal:
        return []
    graph = _adjacency(relationships)
    previous: dict[str, Hop] = {}
    depth = {start: 0}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        if depth[node] >= max_hops:
            continue
        for hop in graph.get(node, []):
            nxt = hop.to_table_id
            if nxt in depth:
                continue
            depth[nxt] = depth[node] + 1
            previous[nxt] = hop
            if nxt == goal:
                path: list[Hop] = []
                cursor = goal
                while cursor != start:
                    step = previous[cursor]
                    path.append(step)
                    cursor = step.from_table_id
                return list(reversed(path))
            queue.append(nxt)
    return None


@dataclass(frozen=True)
class Reach:
    table_id: str
    hops: int
    via: list[Hop]


def reachable(
    relationships: list[RelationshipRef], start: str, *, max_hops: int = 3
) -> list[Reach]:
    """Every table reachable from `start` by at most `max_hops` joins, nearest first."""
    graph = _adjacency(relationships)
    previous: dict[str, Hop] = {}
    depth = {start: 0}
    queue = deque([start])
    order: list[str] = []
    while queue:
        node = queue.popleft()
        if depth[node] >= max_hops:
            continue
        for hop in graph.get(node, []):
            nxt = hop.to_table_id
            if nxt in depth:
                continue
            depth[nxt] = depth[node] + 1
            previous[nxt] = hop
            order.append(nxt)
            queue.append(nxt)
    reaches: list[Reach] = []
    for table_id in order:
        path: list[Hop] = []
        cursor = table_id
        while cursor != start:
            step = previous[cursor]
            path.append(step)
            cursor = step.from_table_id
        reaches.append(Reach(table_id=table_id, hops=depth[table_id], via=list(reversed(path))))
    return reaches
