# ruff: noqa: PT018 - pytest asserts (backend/tests gets the same exemption in pyproject)
"""Value and quality (scenario D3), file connector, relationships and the AI seam (pure, no DB)."""

from __future__ import annotations

import io
import zipfile

import pytest

from app.core.ai.tasks import ai_tasks
from app.modules.discovery import quality as q
from app.modules.discovery.ai import LlmColumnProducer
from app.modules.discovery.classification import (
    ClassificationContext,
    ColumnProfile,
    classify_columns,
)
from app.modules.discovery.classification.datatypes import TableView
from app.modules.discovery.connectors.base import (
    ColumnMeta,
    ColumnStats,
    ConnectorError,
    TableSnapshot,
)
from app.modules.discovery.connectors.files import FileConnector, parse_xlsx
from app.modules.discovery.profiling import build_profiles, fingerprint, masked_samples
from app.modules.discovery.relationships import name_score

VALID = ["1000000008", "1000000016", "1000000024", "1000000032", "1000000040", "1000000057"]


def _table(
    name: str, columns: dict[str, list[str | None]], schema: str = "marketing"
) -> TableSnapshot:
    rows = len(next(iter(columns.values())))
    table = TableSnapshot(
        schema=schema, name=name, columns=[], row_estimate=rows, primary_key=("row_id",)
    )
    for i, (col, values) in enumerate(columns.items()):
        filled = [x for x in values if x is not None]
        table.columns.append(ColumnMeta(col, "varchar(40)", i + 1))
        table.stats[col] = ColumnStats(rows=rows, non_null=len(filled), distinct=len(set(filled)))
        table.samples[col] = values
    return table


def test_d3_value_statement_names_defects_and_restrictions() -> None:
    # 18% of the national IDs fail the checksum; a marketing list with phones but no consent.
    ids: list[str | None] = [*VALID * 15, *["1000000009"] * 20]
    phones: list[str | None] = ["0551234567"] * len(ids)
    table = _table("campaign_audience", {"national_id": ids, "mobile": phones})
    snapshot_profiles = build_profiles(type("S", (), {"tables": [table]})())
    decisions = {d.key.rsplit(".", 1)[-1]: d for d in classify_columns(snapshot_profiles)}
    qualities = {c: q.column_quality(table, c, d) for c, d in decisions.items()}
    restrictions = q.restrictions(table, decisions, qualities, has_owner=True)
    value = q.value(q.table_quality(qualities), restrictions)
    kinds = {r["kind"] for r in restrictions}
    assert "marketing_without_consent" in kinds
    assert value["level"] in ("medium", "reduced", "low")
    assert "fail the checksum" in value["statement"]["en"]
    assert "consent" in value["statement"]["en"]
    assert "رقم التحقق" in value["statement"]["ar"]
    keys = {r["key"] for r in value["reasons"]}
    assert {"validity_checksum", "marketing_without_consent"} <= keys
    issue = next(i for i in qualities["national_id"]["issues"] if i["key"] == "validity_checksum")
    assert issue["rate"] == pytest.approx(20 / 110, abs=0.01)


def test_type_names_keep_acronyms_and_proper_nouns_in_statements() -> None:
    # Regression: the English statement lower-cased whole names ("saudi national id").
    reason = {"key": "validity_checksum", "params": {"rate": 0.1, "check": "national_id"}}
    assert q._phrase(reason, "en") == "10% of Saudi national ID values fail the checksum"
    card = {"key": "validity_checksum", "params": {"rate": 0.024, "check": "card_number"}}
    assert q._phrase(card, "en") == "2.4% of payment card number (PAN) values fail the checksum"
    iban = {"key": "validity_checksum", "params": {"rate": 0.12, "check": "iban"}}
    assert q._phrase(iban, "en").startswith("12% of IBAN / bank account values")


def test_value_is_high_without_defects() -> None:
    value = q.value({"issues": []}, [])
    assert value["score"] == 100 and value["level"] == "high"


def test_csv_upload_is_parsed_in_memory() -> None:
    data = "id,full_name,mobile\n1,Ahmed Al-Harbi,0551234567\n2,سارة القحطاني,0509876543\n".encode()
    with FileConnector(data, "customers.csv") as connector:
        snapshot = connector.snapshot()
    table = snapshot.tables[0]
    assert table.name == "customers" and [c.name for c in table.columns] == [
        "id",
        "full_name",
        "mobile",
    ]
    assert table.columns[0].data_type == "bigint"
    assert table.stats["mobile"].non_null == 2


def _xlsx(rows: list[list[str]]) -> bytes:
    cells = "".join(
        f'<row r="{r + 1}">'
        + "".join(
            f'<c r="{chr(65 + c)}{r + 1}" t="inlineStr"><is><t>{v}</t></is></c>'
            for c, v in enumerate(row)
        )
        + "</row>"
        for r, row in enumerate(rows)
    )
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>'
            '<sheet name="Staff" r:id="rId1"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
        )
        z.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{ns}"><sheetData>{cells}</sheetData></worksheet>',
        )
    return buffer.getvalue()


def test_xlsx_upload_is_parsed_without_third_party_libraries() -> None:
    sheets = parse_xlsx(_xlsx([["emp_no", "iqama"], ["7", "2000000006"], ["8", "2000000014"]]))
    assert sheets == [("Staff", [["emp_no", "iqama"], ["7", "2000000006"], ["8", "2000000014"]])]


def test_xlsx_with_a_dtd_is_refused() -> None:
    evil = _xlsx([["a"]]).replace(b"", b"")
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(evil)) as src, zipfile.ZipFile(buffer, "w") as dst:
        for item in src.infolist():
            content = src.read(item)
            if item.filename == "xl/workbook.xml":
                content = b'<!DOCTYPE x [<!ENTITY a "aaaa">]>' + content
            dst.writestr(item, content)
    with pytest.raises(ConnectorError):
        parse_xlsx(buffer.getvalue())


def test_relationship_name_similarity() -> None:
    employees = TableSnapshot(schema="hr", name="employees", columns=[], primary_key=("emp_id",))
    drivers = TableSnapshot(
        schema="delivery", name="drivers", columns=[], primary_key=("driver_id",)
    )
    assert name_score("manager_emp_id", employees, "emp_id") == 0.9
    assert name_score("driver_id", drivers, "driver_id") == 1.0
    assert name_score("processed_by", employees, "emp_id") == 0.6
    assert name_score("quantity", employees, "emp_id") == 0.0


def test_only_masked_samples_are_kept() -> None:
    table = _table(
        "t", {"national_id": ["1000000008", "1000000016"], "password": ["$2b$12$abcdefghijk"] * 2}
    )
    masked = masked_samples(table, "national_id", "national_id")
    assert masked == ["99999999" + "08", "99999999" + "16"]
    assert masked_samples(table, "password", "credential_secret") == []


def test_fingerprint_is_stable_across_sources_and_type_widths() -> None:
    assert fingerprint("finance", "suppliers", "iban", "varchar(34)") == fingerprint(
        "finance", "Suppliers", "IBAN", "character varying(40)"
    )


def test_ai_tasks_are_registered_and_the_producer_needs_answers() -> None:
    keys = {t.key for t in ai_tasks.all()}
    assert {"discovery.classify_column", "discovery.describe_domain"} <= keys
    schema = ai_tasks.get("discovery.classify_column").json_schema  # type: ignore[union-attr]
    item = schema["$defs"]["ColumnClassification"]["properties"]
    assert {"type", "pdpl", "flags", "ndmo", "meaning_en", "meaning_ar", "rationale"} <= set(item)
    # Without fetched answers (AI off, timeout, invalid output) the LLM producer adds nothing.
    profile = ColumnProfile(key="t.c", table="t", column="c")
    view = TableView(key="t", schema=None, name="t", columns=(profile,))
    assert LlmColumnProducer().produce(profile, view, ClassificationContext()) == []
