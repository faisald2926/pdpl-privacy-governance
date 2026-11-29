"""Undeclared relationships: name similarity first, then value overlap checked in the source.

A column is a candidate when its name points at another table's single-column key
(`manager_emp_id` -> `hr.employees.emp_id`, `driver_id` -> `delivery.drivers.driver_id`,
`processed_by` -> an employee table). The connector then checks how many of its distinct
values exist in the key; the share that does not is reported as orphans (a quality issue).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.modules.discovery.classification.lexicon import ID_MARKERS, entity_of, table_subject
from app.modules.discovery.classification.text import alternatives, name_tokens, singular
from app.modules.discovery.connectors.base import Snapshot, TableSnapshot
from app.modules.discovery.profiling import column_key, type_family

MIN_NAME_SCORE = 0.55
MIN_OVERLAP = 0.6
MAX_CANDIDATES = 120

OverlapFn = Callable[[TableSnapshot, str, TableSnapshot, str], tuple[int, int]]


@dataclass(frozen=True)
class Link:
    from_table: str
    from_column: str
    to_table: str
    to_column: str
    name_score: float
    checked: int = 0
    found: int = 0

    @property
    def overlap(self) -> float:
        return self.found / self.checked if self.checked else 0.0

    @property
    def orphan_rate(self) -> float:
        return 1.0 - self.overlap if self.checked else 0.0

    @property
    def confidence(self) -> float:
        return round(0.5 * self.name_score + 0.5 * self.overlap, 3)

    @property
    def target_key(self) -> str:
        return f"{self.to_table}.{self.to_column}"


def _compact(name: str) -> str:
    return "".join(name_tokens(name))


def name_score(column: str, target: TableSnapshot, key: str) -> float:  # noqa: PLR0911 - flat rule list
    words = name_tokens(column)
    col, pk = _compact(column), _compact(key)
    if not words or not pk:
        return 0.0
    stem = [w for w in words if not alternatives(w) & ID_MARKERS]
    target_words = {singular(w) for w in name_tokens(target.name)}
    if col == pk and len(pk) > 2 and pk not in ("id", "pk", "key"):
        return 1.0
    if len(pk) >= 4 and col.endswith(pk) and pk not in ("id",):
        return 0.9  # manager_emp_id -> emp_id
    if stem and {singular(w) for w in stem} <= target_words and len(words) > len(stem):
        return 0.85  # driver_id -> drivers.id
    subject, person = table_subject(target.name, target.schema)
    if words[-1] == "by" and subject == "person" and person == "employee_id":
        return 0.6  # processed_by -> an employee table
    entity = entity_of(stem[-1]) if stem else None
    if (
        entity
        and entity[0] == "person"
        and subject == "person"
        and entity[1] == person
        and len(words) > len(stem)
    ):
        return 0.6  # agent_id -> employees (same kind of person)
    return 0.0


def candidates(snapshot: Snapshot) -> list[Link]:
    keys = {t.key: t for t in snapshot.tables if len(t.primary_key) == 1}
    out: list[Link] = []
    for table in snapshot.tables:
        declared = {c for fk in table.foreign_keys for c in fk.columns}
        types = {c.name: c.data_type for c in table.columns}
        for col in table.columns:
            if col.name in declared or col.name in table.primary_key:
                continue
            words = name_tokens(col.name)
            if not words or not (alternatives(words[-1]) & ID_MARKERS or words[-1] == "by"):
                continue
            scored = []
            for target in keys.values():
                if target.key == table.key:
                    continue
                key = target.primary_key[0]
                target_type = next((c.data_type for c in target.columns if c.name == key), "")
                if type_family(types[col.name]) != type_family(target_type):
                    continue
                score = name_score(col.name, target, key)
                if score >= MIN_NAME_SCORE:
                    scored.append(Link(table.key, col.name, target.key, key, score))
            scored.sort(key=lambda link: -link.name_score)
            out.extend(scored[:2])
    return out[:MAX_CANDIDATES]


def infer(snapshot: Snapshot, overlap: OverlapFn) -> list[Link]:
    """Candidates confirmed by value overlap (one best target per column)."""
    tables = {t.key: t for t in snapshot.tables}
    best: dict[tuple[str, str], Link] = {}
    for link in candidates(snapshot):
        checked, found = overlap(
            tables[link.from_table], link.from_column, tables[link.to_table], link.to_column
        )
        confirmed = Link(
            link.from_table,
            link.from_column,
            link.to_table,
            link.to_column,
            link.name_score,
            checked,
            found,
        )
        if checked == 0 or confirmed.overlap < MIN_OVERLAP:
            continue
        key = (link.from_table, link.from_column)
        if key not in best or confirmed.confidence > best[key].confidence:
            best[key] = confirmed
    return list(best.values())


def references(snapshot: Snapshot, links: list[Link]) -> dict[str, str]:
    """column key -> referenced column key, for the classifier's table context."""
    out: dict[str, str] = {}
    tables = {t.key: t for t in snapshot.tables}
    for link in links:
        source, target = tables[link.from_table], tables[link.to_table]
        out[column_key(source.schema, source.name, link.from_column)] = column_key(
            target.schema, target.name, link.to_column
        )
    return out
