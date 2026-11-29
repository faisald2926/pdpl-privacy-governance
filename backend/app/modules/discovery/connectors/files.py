"""CSV and XLSX uploads, parsed in memory (stdlib only: csv, zipfile, ElementTree).

The file itself is never stored in clear: the API keeps it encrypted until its scan has run.
XLSX parsing refuses DTDs/entities and caps the decompressed size (zip-bomb guard).
"""

from __future__ import annotations

import csv
import io
import random
import re
import time
import zipfile
from collections.abc import Sequence
from xml.etree import ElementTree as ET

from app.modules.discovery.connectors.base import (
    ColumnMeta,
    ColumnStats,
    ConnectionTest,
    ConnectorError,
    ProgressFn,
    Snapshot,
    TableSnapshot,
)

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_XML_BYTES = 120 * 1024 * 1024
MAX_ROWS = 250_000
MAX_COLUMNS = 500
_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_INT = re.compile(r"^-?\d{1,18}$")
_NUM = re.compile(r"^-?\d+(?:\.\d+)?$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?$")


def file_format(filename: str, data: bytes) -> str:
    name = filename.lower()
    if data[:2] == b"PK" or name.endswith((".xlsx", ".xlsm")):
        return "xlsx"
    if name.endswith((".csv", ".tsv", ".txt")):
        return "csv"
    raise ConnectorError("file_unreadable", "unsupported_format")


def _table_name(raw: str, used: set[str]) -> str:
    base = re.sub(r"[^\w؀-ۿ]+", "_", raw.strip()).strip("_")[:120] or "sheet"
    name, n = base, 2
    while name in used:
        name, n = f"{base}_{n}", n + 1
    used.add(name)
    return name


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1256", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ConnectorError("file_unreadable", "encoding")


def parse_csv(data: bytes) -> list[list[str]]:
    text = _decode(data)
    sample = text[:20_000]
    try:
        dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = []
    for index, row in enumerate(csv.reader(io.StringIO(text), dialect)):
        if index > MAX_ROWS:
            break
        rows.append(row)
    return rows


def _xml(archive: zipfile.ZipFile, name: str) -> ET.Element:
    raw = archive.read(name)
    head = raw[:4096].upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in raw.upper():
        raise ConnectorError("file_unreadable", "dtd_not_allowed")
    return ET.fromstring(raw)  # noqa: S314 - no DTD/entities (checked above), size capped


def _col_index(ref: str) -> int:
    letters = "".join(ch for ch in ref if ch.isalpha())
    index = 0
    for ch in letters.upper():
        index = index * 26 + (ord(ch) - 64)
    return max(index - 1, 0)


def parse_xlsx(data: bytes) -> list[tuple[str, list[list[str]]]]:  # noqa: PLR0912 - flat rule list
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ConnectorError("file_unreadable", "bad_zip") from exc
    if sum(info.file_size for info in archive.infolist()) > MAX_XML_BYTES:
        raise ConnectorError("file_too_large", "decompressed")
    names = set(archive.namelist())
    shared: list[str] = []
    if "xl/sharedStrings.xml" in names:
        for si in _xml(archive, "xl/sharedStrings.xml").findall("m:si", _NS):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{_NS['m']}}}t")))
    workbook = _xml(archive, "xl/workbook.xml")
    rels = _xml(archive, "xl/_rels/workbook.xml.rels")
    targets = {r.get("Id"): r.get("Target", "") for r in rels.iter(f"{_PKG_REL}Relationship")}
    sheets: list[tuple[str, list[list[str]]]] = []
    for sheet in workbook.iter(f"{{{_NS['m']}}}sheet"):
        target = targets.get(sheet.get(f"{{{_REL_NS}}}id"), "")
        path = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
        if path not in names:
            continue
        rows: list[list[str]] = []
        for row in _xml(archive, path).iter(f"{{{_NS['m']}}}row"):
            cells: dict[int, str] = {}
            for cell in row.findall("m:c", _NS):
                kind = cell.get("t", "n")
                value = cell.find("m:v", _NS)
                text = value.text if value is not None and value.text is not None else ""
                if kind == "s" and text:
                    text = shared[int(text)] if int(text) < len(shared) else ""
                elif kind == "inlineStr":
                    text = "".join(t.text or "" for t in cell.iter(f"{{{_NS['m']}}}t"))
                elif kind == "b":
                    text = "true" if text == "1" else "false"
                cells[_col_index(cell.get("r", "A"))] = text
            if cells:
                width = min(max(cells) + 1, MAX_COLUMNS)
                rows.append([cells.get(i, "") for i in range(width)])
            if len(rows) > MAX_ROWS:
                break
        sheets.append((sheet.get("name", "sheet"), rows))
    return sheets


def _infer_type(values: Sequence[str]) -> str:
    filled = [v for v in values if v != ""]
    if not filled:
        return "text"
    if all(_INT.match(v) for v in filled):
        return "bigint"
    if all(_NUM.match(v) for v in filled):
        return "numeric"
    if all(_DATE.match(v) for v in filled):
        return "timestamp" if any(" " in v or "T" in v for v in filled) else "date"
    if all(v.lower() in ("true", "false") for v in filled):
        return "boolean"
    longest = max(len(v) for v in filled)
    return "text" if longest > 255 else f"varchar({max(longest, 1)})"


def _table(name: str, rows: list[list[str]], sample_size: int) -> TableSnapshot:
    if not rows:
        return TableSnapshot(schema=None, name=name, columns=[], row_estimate=0)
    header = rows[0]
    used: set[str] = set()
    columns = [
        _table_name(h or f"column_{i + 1}", used) for i, h in enumerate(header[:MAX_COLUMNS])
    ]
    body = [r + [""] * (len(columns) - len(r)) for r in rows[1:]]
    table = TableSnapshot(schema=None, name=name, columns=[], row_estimate=len(body))
    rng = random.Random(len(body))  # noqa: S311 - sampling, not security
    picked = body if len(body) <= sample_size else rng.sample(body, sample_size)
    for index, column in enumerate(columns):
        values = [r[index].strip() for r in body]
        filled = [v for v in values if v != ""]
        lengths = [len(v) for v in filled]
        data_type = _infer_type(values[:5000])
        table.columns.append(ColumnMeta(name=column, data_type=data_type, ordinal=index + 1))
        table.stats[column] = ColumnStats(
            rows=len(values),
            non_null=len(filled),
            distinct=len(set(filled)),
            min_length=min(lengths) if lengths else None,
            max_length=max(lengths) if lengths else None,
            avg_length=sum(lengths) / len(lengths) if lengths else None,
        )
        table.samples[column] = [(r[index].strip() or None) for r in picked]
    table.value_sets = {
        c: {r[i].strip() for r in body if r[i].strip()} for i, c in enumerate(columns)
    }
    return table


class FileConnector:
    def __init__(self, data: bytes, filename: str, *, sample_size: int = 500) -> None:
        if len(data) > MAX_FILE_BYTES:
            raise ConnectorError("file_too_large")
        self.data = data
        self.filename = filename
        self.sample_size = sample_size

    def __enter__(self) -> FileConnector:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def tables(self) -> list[tuple[str, list[list[str]]]]:
        fmt = file_format(self.filename, self.data)
        stem = re.sub(r"\.[^.]+$", "", self.filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1])
        if fmt == "csv":
            return [(stem, parse_csv(self.data))]
        return parse_xlsx(self.data)

    def test(self) -> ConnectionTest:
        started = time.monotonic()
        try:
            parsed = self.tables()
        except ConnectorError as exc:
            return ConnectionTest(ok=False, error=exc.code)
        return ConnectionTest(
            ok=True,
            read_only=True,
            tables=len(parsed),
            latency_ms=int((time.monotonic() - started) * 1000),
        )

    def snapshot(self, progress: ProgressFn | None = None) -> Snapshot:
        parsed = self.tables()
        used: set[str] = set()
        snapshot = Snapshot(database=self.filename)
        for index, (name, rows) in enumerate(parsed):
            snapshot.tables.append(_table(_table_name(name, used), rows, self.sample_size))
            if progress:
                progress((index + 1) / max(len(parsed), 1))
        return snapshot

    def overlap(
        self,
        source: TableSnapshot,
        column: str,
        target: TableSnapshot,
        target_column: str,
        limit: int = 200,
    ) -> tuple[int, int]:
        src = source.value_sets.get(column, set())
        dst = target.value_sets.get(target_column, set())
        checked = sorted(src)[:limit]
        return len(checked), sum(1 for v in checked if v in dst)

    def close(self) -> None:
        return None
