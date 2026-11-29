"""Database builder: registers tables, applies defects, writes every output file."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from . import __version__, defects, taxonomy
from .gen import AS_OF, Gen
from .model import PgArray, Table, qi, qt

_ESC = str.maketrans({"\\": "\\\\", "\t": "\\t", "\n": "\\n", "\r": "\\r"})


def _json(v) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(", ", ": "))


def _array_literal(items: list) -> str:
    def el(x) -> str:
        if x is None:
            return "NULL"
        s = str(x).replace("\\", "\\\\").replace('"', '\\"')
        return f'"{s}"'

    return "{" + ",".join(el(x) for x in items) + "}"


def copy_value(v) -> str:
    if v is None:
        return "\\N"
    if v is True:
        return "t"
    if v is False:
        return "f"
    if isinstance(v, str):
        return v.translate(_ESC)
    if isinstance(v, int):
        return str(v)
    if isinstance(v, PgArray):
        return _array_literal(v).translate(_ESC)
    if isinstance(v, (dict, list)):
        return _json(v).translate(_ESC)
    if isinstance(v, bytes):
        return "\\\\x" + v.hex()
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, float):
        return repr(v)
    raise TypeError(f"unsupported value {type(v)}")


def csv_value(v) -> str:
    if v is None:
        return ""
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, PgArray):
        return "; ".join(str(x) for x in v)
    if isinstance(v, (dict, list)):
        return _json(v)
    if isinstance(v, bytes):
        return v.hex()
    return str(v)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def write_json(path: Path, obj) -> None:
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


@dataclass
class DbMeta:
    name: str
    company_en: str
    company_ar: str
    sector: str
    split: str  # train | test
    description_en: str
    description_ar: str
    schema_owners: dict[str, tuple[str, str]] = field(default_factory=dict)  # schema -> (owner_en, owner_ar)


class Database:
    def __init__(self, meta: DbMeta, *, seed: int, scale: float, out_dir: Path) -> None:
        self.meta = meta
        self.name = meta.name
        self.seed = seed
        self.scale = scale
        self.out = out_dir / meta.name
        self.tables: list[Table] = []
        self.defect_records: list[dict] = []
        self.restrictions: list[dict] = []
        self.annotations: list[dict] = []
        self.csv_files: list[tuple[str, Table]] = []
        self.csv_root = out_dir / "csv"
        (self.out / "data").mkdir(parents=True, exist_ok=True)

    # ---------- helpers for company modules ----------
    def gen(self, *stream: object) -> Gen:
        return Gen(self.seed, self.name, *stream)

    def n(self, base: int, minimum: int = 8) -> int:
        return max(minimum, round(base * self.scale))

    def add(self, table: Table) -> Table:
        if any(t.fq == table.fq for t in self.tables):
            raise ValueError(f"duplicate table {table.fq}")
        self.tables.append(table)
        return table

    def restrict(
        self, table: Table, kind: str, rows: int, en: str, ar: str, basis: str = "", column: str | None = None
    ) -> None:
        self.restrictions.append(
            {
                "schema": table.schema,
                "table": table.name,
                "column": column,
                "kind": kind,
                "rows_affected": rows,
                "description_en": en,
                "description_ar": ar,
                "basis": basis,
            }
        )

    def annotate(self, table: Table, column: str, key: object, ents: list[dict]) -> None:
        if ents:
            self.annotations.append(
                {"schema": table.schema, "table": table.name, "column": column, "key": key, "entities": ents}
            )

    # ---------- emit ----------
    def emit(self, table: Table, rows: list[list]) -> list[list]:
        ncol = len(table.cols)
        for r in rows:
            if len(r) != ncol:
                raise ValueError(f"{table.fq}: row has {len(r)} values, expected {ncol}: {r!r}")
        if table.defects:
            g = self.gen("defects", table.fq)
            self.defect_records.extend(defects.apply(table, rows, table.defects, g))
        table.rows = len(rows)
        table.null_counts = [col.count(None) for col in zip(*rows)] if rows else [0] * ncol
        for ci, c in enumerate(table.cols):
            if c.nn and table.null_counts[ci]:
                raise ValueError(f"{table.fq}.{c.name}: NULL in NOT NULL column")
        path = self.out / "data" / f"{table.fq}.tsv"
        esc = _ESC
        lines = [
            "\t".join([v.translate(esc) if type(v) is str else ("\\N" if v is None else copy_value(v)) for v in r])
            for r in rows
        ]
        lines.append("")
        write_text(path, "\n".join(lines))
        if table.csv_export:
            out = io.StringIO()
            w = csv.writer(out, lineterminator="\n")
            w.writerow(table.col_names)
            for r in rows:
                w.writerow([csv_value(x) for x in r])
            write_text(self.csv_root / table.csv_export, out.getvalue())
            self.csv_files.append((table.csv_export, table))
        return rows

    # ---------- finish ----------
    def finish(self) -> dict:
        for t in self.tables:
            if not (self.out / "data" / f"{t.fq}.tsv").exists():
                raise RuntimeError(f"{t.fq} was declared but never emitted")
        write_text(self.out / "schema.sql", self._schema_sql())
        write_text(self.out / "constraints.sql", self._constraints_sql())
        write_text(self.out / "load.psql", self._load_psql())
        write_json(self.out / "labels.json", self._labels())
        write_json(self.out / "quality_defects.json", self._quality())
        write_text(self.out / "data_dictionary.md", self._dictionary())
        with (self.out / "free_text_annotations.jsonl").open("w", encoding="utf-8", newline="\n") as f:
            for a in self.annotations:
                f.write(json.dumps(a, ensure_ascii=False) + "\n")
        return self._manifest()

    def _manifest(self) -> dict:
        files = sorted(
            (p for p in self.out.rglob("*") if p.is_file() and p.name != "manifest.json"),
            key=lambda p: p.relative_to(self.out).as_posix(),
        )
        entries = [
            {"path": p.relative_to(self.out).as_posix(), "sha256": sha256_file(p), "bytes": p.stat().st_size}
            for p in files
        ]
        content = hashlib.sha256("".join(e["path"] + e["sha256"] for e in entries).encode()).hexdigest()
        manifest = {
            "database": self.name,
            "split": self.meta.split,
            "generator": "mizan_synth",
            "generator_version": __version__,
            "seed": self.seed,
            "scale": self.scale,
            "as_of": AS_OF.isoformat(),
            "content_sha256": content,
            "tables": [{"table": t.fq, "rows": t.rows, "columns": len(t.cols)} for t in self.tables],
            "files": entries,
        }
        write_json(self.out / "manifest.json", manifest)
        return manifest

    # ---------- SQL ----------
    def _schema_sql(self) -> str:
        lines = [
            f"-- {self.meta.company_en} ({self.name}) - FICTIONAL synthetic data generated by mizan_synth {__version__}",
            f"-- seed={self.seed} scale={self.scale} as_of={AS_OF.isoformat()}",
            "-- Pre-data DDL: schemas, tables, primary keys, unique and check constraints.",
            "-- Foreign keys and indexes are in constraints.sql (applied after the data is loaded).",
            "",
        ]
        for s in dict.fromkeys(t.schema for t in self.tables):
            lines.append(f"CREATE SCHEMA IF NOT EXISTS {qi(s)};")
        lines.append("")
        for t in self.tables:
            defs = []
            for c in t.cols:
                d = f"    {qi(c.name)} {c.sql}"
                if c.nn:
                    d += " NOT NULL"
                if c.unique:
                    d += " UNIQUE"
                defs.append(d)
            if t.pk:
                defs.append(f"    PRIMARY KEY ({', '.join(qi(k) for k in t.pk)})")
            for u in t.uniques:
                defs.append(f"    UNIQUE ({', '.join(qi(k) for k in u)})")
            for ch in t.checks:
                defs.append(f"    CHECK ({ch})")
            lines.append(f"CREATE TABLE {qt(t)} (\n" + ",\n".join(defs) + "\n);")
            lines.append("")
        return "\n".join(lines)

    def _constraints_sql(self) -> str:
        lines = ["-- Post-data DDL: declared foreign keys and supporting indexes.", ""]
        for t in self.tables:
            for i, f in enumerate(t.fks):
                if not f.declared:
                    continue
                cname = qi(f"fk_{t.name}_{'_'.join(f.cols)}"[:63])
                lines.append(
                    f"ALTER TABLE {qt(t)} ADD CONSTRAINT {cname} FOREIGN KEY ({', '.join(qi(c) for c in f.cols)}) "
                    f"REFERENCES {qt(f.ref)} ({', '.join(qi(c) for c in f.ref_cols)});"
                )
        lines.append("")
        for t in self.tables:
            for f in t.fks:
                iname = qi(f"ix_{t.name}_{'_'.join(f.cols)}"[:63])
                lines.append(f"CREATE INDEX {iname} ON {qt(t)} ({', '.join(qi(c) for c in f.cols)});")
        lines.append("")
        lines.append("ANALYZE;")
        lines.append("")
        return "\n".join(lines)

    def _load_psql(self) -> str:
        lines = [
            f"-- Manual load for {self.name}: psql -d {self.name} -v ON_ERROR_STOP=1 -f load.psql (run from this folder)",
            "BEGIN;",
            "\\i schema.sql",
        ]
        for t in self.tables:
            cols = ", ".join(qi(c.name) for c in t.cols)
            lines.append(f"\\copy {qt(t)} ({cols}) FROM 'data/{t.fq}.tsv'")
        lines += ["\\i constraints.sql", "COMMIT;", ""]
        return "\n".join(lines)

    # ---------- labels / manifests ----------
    def _labels(self) -> dict:
        tax = taxonomy.load()
        cols = []
        tables = []
        for t in self.tables:
            tables.append(
                {
                    "schema": t.schema,
                    "table": t.name,
                    "description_en": t.en,
                    "description_ar": t.ar,
                    "owner": t.owner,
                    "rows": t.rows,
                    "primary_key": list(t.pk),
                    "foreign_keys": [
                        {
                            "columns": list(f.cols),
                            "references": f.ref,
                            "ref_columns": list(f.ref_cols),
                            "declared": f.declared,
                        }
                        for f in t.fks
                    ],
                }
            )
            for ci, c in enumerate(t.cols):
                lab = c.label()
                entry = {
                    "schema": t.schema,
                    "table": t.name,
                    "column": c.name,
                    "data_type": c.sql,
                    "type": c.type,
                    "pdpl": lab["pdpl"],
                    "flags": lab["flags"],
                    "ndmo": lab["ndmo"],
                    "identifier": lab["identifier"],
                    "domain": lab["domain"],
                    "meaning_en": c.en,
                    "meaning_ar": c.ar,
                    "naming_style": c.style,
                    "contains": list(c.contains),
                    "null_rate": round(t.null_counts[ci] / t.rows, 4) if t.rows else 0.0,
                }
                if c.override:
                    entry["override_reason"] = c.override.get("reason", "")
                cols.append(entry)
        return {
            "database": self.name,
            "company_en": self.meta.company_en,
            "company_ar": self.meta.company_ar,
            "sector": self.meta.sector,
            "split": self.meta.split,
            "description_en": self.meta.description_en,
            "description_ar": self.meta.description_ar,
            "fictional": True,
            "as_of": AS_OF.isoformat(),
            "seed": self.seed,
            "generator_version": __version__,
            "taxonomy_version": tax.version,
            "schema_owners": {s: {"en": o[0], "ar": o[1]} for s, o in self.meta.schema_owners.items()},
            "tables": tables,
            "columns": cols,
        }

    def _quality(self) -> dict:
        undeclared = []
        for t in self.tables:
            for f in t.fks:
                if f.declared:
                    continue
                orphans = sum(
                    r["count"]
                    for r in self.defect_records
                    if r["kind"] == "orphan_fk" and r["schema"] == t.schema and r["table"] == t.name and r["column"] == f.cols[0]
                )
                undeclared.append(
                    {
                        "table": t.fq,
                        "columns": list(f.cols),
                        "references": f.ref,
                        "ref_columns": list(f.ref_cols),
                        "orphans": orphans,
                    }
                )
        return {
            "database": self.name,
            "seed": self.seed,
            "as_of": AS_OF.isoformat(),
            "dimensions": sorted(set(defects.DIMENSION.values())),
            "defects": self.defect_records,
            "undeclared_foreign_keys": undeclared,
            "usage_restrictions": self.restrictions,
        }

    def _dictionary(self) -> str:
        m = self.meta
        out = [
            f"# {m.company_en} | {m.company_ar}",
            "",
            f"Database `{self.name}` (sector: {m.sector}; split: **{m.split}**). "
            "All data is synthetic and fictional. / جميع البيانات اصطناعية وغير حقيقية.",
            "",
            m.description_en,
            "",
            m.description_ar,
            "",
            f"Snapshot date / تاريخ اللقطة: {AS_OF.isoformat()} · seed {self.seed} · generator {__version__}",
            "",
            "| Schema | Owner | المالك |",
            "|---|---|---|",
        ]
        for s, (en, ar) in m.schema_owners.items():
            out.append(f"| `{s}` | {en} | {ar} |")
        out.append("")
        for t in self.tables:
            out += [
                f"## `{t.fq}`",
                "",
                f"{_md(t.en)}  ",
                f"{_md(t.ar)}",
                "",
                f"Rows: {t.rows:,} · Owner: {t.owner} · PK: {', '.join(t.pk) or '-'}",
                "",
            ]
            if t.fks:
                for f in t.fks:
                    tag = "declared" if f.declared else "**undeclared** (logical only)"
                    out.append(f"- FK `{', '.join(f.cols)}` → `{f.ref}({', '.join(f.ref_cols)})` {tag}")
                out.append("")
            out += [
                "| Column | SQL type | Meaning | المعنى | Label | PDPL | NDMO | Flags | Naming |",
                "|---|---|---|---|---|---|---|---|---|",
            ]
            for c in t.cols:
                lab = c.label()
                out.append(
                    f"| `{_md(c.name)}` | {_md(c.sql)} | {_md(c.en)} | {_md(c.ar)} | {c.type} | {lab['pdpl']} | "
                    f"{lab['ndmo']} | {', '.join(lab['flags']) or '-'} | {c.style} |"
                )
            out.append("")
        return "\n".join(out)


def _md(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ")
