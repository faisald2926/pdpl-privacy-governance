"""Schema model: columns (with ground-truth labels), tables, foreign keys."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import taxonomy

NAMING_STYLES = (
    "clear",
    "transliterated",
    "arabic",
    "abbreviated",
    "cryptic",
    "misleading",
    "free_text",
    "json",
)


class PgArray(list):
    """Marks a Python list as a Postgres array (not JSON)."""


@dataclass
class Col:
    name: str
    sql: str
    type: str  # taxonomy type key
    style: str  # naming style
    en: str  # meaning (English)
    ar: str  # meaning (Arabic)
    nn: bool = False  # NOT NULL
    contains: tuple[str, ...] = ()  # other types present in the values (free text / JSON)
    override: dict | None = None  # context override of pdpl/flags/ndmo/identifier (+ reason)
    unique: bool = False

    def __post_init__(self) -> None:
        if self.style not in NAMING_STYLES:
            raise ValueError(f"{self.name}: bad naming style {self.style}")
        tax = taxonomy.load()
        for t in (self.type, *self.contains):
            if t not in tax.types:
                raise ValueError(f"{self.name}: unknown taxonomy type {t}")

    def label(self) -> dict:
        return taxonomy.build_label(self.type, contains=self.contains, override=self.override)


def C(name: str, sql: str, type_: str, style: str, en: str, ar: str, **kw) -> Col:
    return Col(name, sql, type_, style, en, ar, **kw)


@dataclass
class FK:
    cols: tuple[str, ...]
    ref: str  # "schema.table"
    ref_cols: tuple[str, ...]
    declared: bool = True


def fk(col: str, ref: str, ref_col: str, *, declared: bool = True) -> FK:
    return FK((col,), ref, (ref_col,), declared)


@dataclass
class DefectSpec:
    kind: str
    column: str | None
    rate: float
    params: dict = field(default_factory=dict)


def D(kind: str, column: str | None, rate: float, **params) -> DefectSpec:
    return DefectSpec(kind, column, rate, params)


@dataclass
class Table:
    schema: str
    name: str
    en: str
    ar: str
    owner: str
    cols: list[Col]
    pk: tuple[str, ...] = ()
    fks: list[FK] = field(default_factory=list)
    uniques: list[tuple[str, ...]] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)
    defects: list[DefectSpec] = field(default_factory=list)
    csv_export: str | None = None
    rows: int = 0
    null_counts: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        names = [c.name for c in self.cols]
        if len(set(names)) != len(names):
            raise ValueError(f"{self.fq}: duplicate column names")
        for k in self.pk:
            if k not in names:
                raise ValueError(f"{self.fq}: pk column {k} missing")
        for f in self.fks:
            for c in f.cols:
                if c not in names:
                    raise ValueError(f"{self.fq}: fk column {c} missing")
        for d in self.defects:
            if d.column is not None and d.column not in names:
                raise ValueError(f"{self.fq}: defect column {d.column} missing")

    @property
    def fq(self) -> str:
        return f"{self.schema}.{self.name}"

    @property
    def col_names(self) -> list[str]:
        return [c.name for c in self.cols]

    def idx(self, name: str) -> int:
        return self.col_names.index(name)

    def col(self, name: str) -> Col:
        return self.cols[self.idx(name)]

    def key_of(self, row: list) -> object:
        if not self.pk:
            return None
        if len(self.pk) == 1:
            return row[self.idx(self.pk[0])]
        return [row[self.idx(k)] for k in self.pk]


def qi(name: str) -> str:
    """Always-quoted SQL identifier."""
    return '"' + name.replace('"', '""') + '"'


def qt(table: Table | str) -> str:
    fq = table.fq if isinstance(table, Table) else table
    schema, name = fq.split(".", 1)
    return f"{qi(schema)}.{qi(name)}"
