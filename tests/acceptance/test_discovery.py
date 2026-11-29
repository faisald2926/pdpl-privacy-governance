"""Discovery acceptance scenarios D1-D3: unclear names, an uncertain item corrected, limited value.

Two data sets are used: the seeded demo company database "Rawabi Retail" (scanned read-only through
the PostgreSQL connector) and a fictional legacy export this run registers, uploads and scans.
"""

from __future__ import annotations

from typing import Any

import pytest
from conftest import DISCOVERY, columns_by_name, scan_and_wait, upload
from support import Api

QUALITY_KEYS = {
    "validity_checksum",
    "validity_format",
    "validity_range",
    "completeness_nulls",
    "uniqueness_duplicates",
    "consistency_format",
    "consistency_orphans",
    "timeliness_stale",
}
CONTENT_PRODUCERS = {"checksum", "pattern", "content", "profile"}


def rawabi(api: Api) -> dict[str, Any]:
    sources = api.ok("GET", f"{DISCOVERY}/sources")
    found = [s for s in sources if s["name"] == "Rawabi Retail"]
    assert found, "the demo source 'Rawabi Retail' is missing: run `python -m app.cli seed-demo`"
    return found[0]


def find_column(api: Api, source_id: str, table: str, column: str) -> dict[str, Any]:
    page = api.ok(
        "GET", f"{DISCOVERY}/columns", params={"source_id": source_id, "q": column, "page_size": 50}
    )
    hits = [
        c
        for c in page["items"]
        if c["column_name"] == column and f"{c['schema_name']}.{c['table_name']}" == table
    ]
    assert hits, f"{table}.{column} not in the catalog"
    detail: dict[str, Any] = api.ok("GET", f"{DISCOVERY}/columns/{hits[0]['id']}")
    return detail


def content_signals(detail: dict[str, Any]) -> list[dict[str, Any]]:
    """Evidence that comes from the values themselves (not from the column's name)."""
    return [
        s
        for s in detail["signals"]
        if s["producer"] in CONTENT_PRODUCERS and s["basis"] == "observed" and s.get("supports")
    ]


# --------------------------------------------------------------------------- D1 unclear names
@pytest.mark.acceptance(
    id="D1",
    title="A cryptic or misleading field name is still recognised from its content, with reasons",
)
def test_d1_unclear_names_are_classified_from_content(
    users: dict[str, Api], legacy_source: dict[str, Any], ev: Any
) -> None:
    officer = users["privacy_officer"]  # the reviewer reads the catalog
    source = rawabi(officer)
    expected = {
        # (table, cryptic or misleading column): expected type read from the values
        ("legacy.tmp_import_2019", "col_04"): "national_id",
        ("legacy.pos_card_log", "fld_a2"): "card_number",
        ("sales.returns", "ref_code"): "national_id",
        ("crm.customer_contacts", "notes"): "phone",
        ("loyalty.members", "ext_id"): "email",
    }
    for (table, column), type_key in expected.items():
        detail = find_column(officer, source["id"], table, column)
        assert detail["type_key"] == type_key, (table, column, detail["type_key"])
        assert detail["pdpl_category"] in ("personal", "sensitive")
        assert content_signals(detail), f"{table}.{column}: no evidence from the values"
        assert detail["reasons"], f"{table}.{column}: no reasons shown"
        assert detail["meaning"]["en"] and detail["meaning"]["ar"]
        top = detail["top_reason"]["key"]
        ev.add(
            f"Rawabi `{table}.{column}`",
            f"{type_key} ({detail['pdpl_category']}, NDMO {detail['ndmo_level']}), "
            f"certainty {detail['certainty']:.2f}, band {detail['band']}, top reason `{top}`",
        )
    # The checksum is hard evidence: it cannot be argued down.
    col04 = find_column(officer, source["id"], "legacy.tmp_import_2019", "col_04")
    assert any(s["hard"] and s["reason"]["key"] == "checksum_pass" for s in col04["signals"])

    # A file nobody documented, scanned by the worker in this run.
    cols = columns_by_name(officer, legacy_source["source"]["id"])
    stats = legacy_source["first_scan"]["stats"]
    ev.add(
        "Fresh legacy export",
        f"source `{legacy_source['source']['id']}`, scan `{legacy_source['first_scan']['id']}`: "
        f"{stats['columns']} columns in {legacy_source['scan_seconds']} s, AI {stats['ai']['status']}",
    )
    assert cols["c1"]["type_key"] == "national_id"
    assert cols["c2"]["type_key"] == "phone"
    assert cols["ref_no"]["type_key"] == "email"
    memo = officer.ok("GET", f"{DISCOVERY}/columns/{cols['memo']['id']}")
    assert memo["pdpl_category"] == "sensitive" and "health" in memo["special_flags"]
    c1 = officer.ok("GET", f"{DISCOVERY}/columns/{cols['c1']['id']}")
    assert any(s["reason"]["key"] == "checksum_pass" for s in content_signals(c1))
    for name in ("c1", "c2", "ref_no"):
        c = cols[name]
        ev.add(
            f"Legacy `{name}`",
            f"{c['type_key']} ({c['pdpl_category']}), top reason `{c['top_reason']['key']}`",
        )
    found_in_text = sorted({s["reason"]["key"] for s in content_signals(memo)})
    ev.add(
        "Legacy `memo`",
        f"{memo['type_key']} raised to {memo['pdpl_category']} ({', '.join(memo['special_flags'])}) "
        f"by the free-text content scan: {', '.join(f'`{k}`' for k in found_in_text)}",
    )
    # Only masked samples are stored and shown.
    raw = set(legacy_source["values"]["c1"])
    assert not raw & set(c1["masked_samples"]), "a raw national ID appears in the samples"
    ev.add("Samples shown for `c1`", f"{len(c1['masked_samples'])} masked, 0 raw values")


# --------------------------------------------------------------------------- D2 uncertain item
@pytest.mark.acceptance(
    id="D2",
    title="An uncertain classification shows its certainty; the specialist corrects it and the "
    "correction is remembered on rescan",
)
def test_d2_uncertain_item_is_corrected_and_remembered(
    users: dict[str, Api], legacy_source: dict[str, Any], ev: Any
) -> None:
    steward = users["data_steward"]
    source_id = legacy_source["source"]["id"]
    queue = steward.ok(
        "GET", f"{DISCOVERY}/review", params={"source_id": source_id, "page_size": 50}
    )
    certainties = [c["certainty"] for c in queue["items"]]
    assert certainties == sorted(certainties), "the review queue starts with the least certain"
    # Undocumented row numbers: no usable signal, so `row` waits in the queue among the least
    # certain (first without a model; a connected model may rank an AI-raised column lower).
    first = next(c for c in queue["items"] if c["column_name"] == "row")
    assert queue["items"].index(first) < 3
    detail = steward.ok("GET", f"{DISCOVERY}/columns/{first['id']}")
    assert detail["needs_review"] is True and detail["band"] in ("review", "safe_default")
    assert 0 < detail["certainty"] < 0.9 and detail["reasons"]
    assert detail["pdpl_category"] != "non_personal"  # unknown falls to the safe side
    ev.add(
        "Before review",
        f"`row` is {detail['type_key']} / {detail['pdpl_category']}, band {detail['band']}, "
        f"certainty {detail['certainty']:.2f} (calibrated: {detail['calibrated']}), reasons "
        + ", ".join(f"`{r['key']}`" for r in detail["reasons"]),
    )
    assert (
        steward.post(
            f"{DISCOVERY}/columns/{first['id']}/correct",
            json={"type_key": "internal_reference", "reason": "x"},
        ).status_code
        == 422
    ), "a correction needs a reason"
    reason = "Row number of the export, not about a person"
    corrected = steward.ok(
        "POST",
        f"{DISCOVERY}/columns/{first['id']}/correct",
        json={"type_key": "internal_reference", "pdpl_category": "non_personal", "reason": reason},
    )
    assert corrected["review_status"] == "corrected"
    assert corrected["basis"] == "specialist_confirmed"
    assert corrected["memory"]["reason"] == reason
    ev.add("Correction", f'internal_reference / non_personal by data_steward, reason: "{reason}"')

    # The same export arrives again and is rescanned: the correction is applied from memory.
    upload(steward, source_id, legacy_source["filename"], legacy_source["text"])
    rescan = scan_and_wait(steward, source_id)
    again = steward.ok("GET", f"{DISCOVERY}/columns/{first['id']}")
    assert again["memory_applied"] is True
    assert (again["type_key"], again["pdpl_category"]) == ("internal_reference", "non_personal")
    assert again["review_status"] == "corrected"
    assert any(r["key"] == "memory_applied" for r in again["reasons"])
    actions = [h["action"] for h in again["history"]]
    assert "corrected" in actions and actions[-1] == "classified"
    assert rescan["stats"]["memory_applied"] >= 1
    ev.add(
        "After rescan",
        f"scan `{rescan['id']}`: memory applied to {rescan['stats']['memory_applied']} column(s); "
        f"`row` keeps the correction; history: {' -> '.join(actions)}",
    )


# --------------------------------------------------------------------------- D3 limited value
@pytest.mark.acceptance(
    id="D3",
    title="Limited-value data: the value statement explains how quality defects and usage "
    "restrictions reduce value",
)
def test_d3_value_statement_explains_defects_and_restrictions(
    users: dict[str, Api], legacy_source: dict[str, Any], ev: Any
) -> None:
    officer = users["privacy_officer"]
    source = rawabi(officer)
    tables = officer.ok("GET", f"{DISCOVERY}/quality", params={"source_id": source["id"]})
    scores = [t["value"]["score"] for t in tables]
    assert scores == sorted(scores), "lowest value first"
    by_name = {f"{t['schema_name']}.{t['table_name']}": t for t in tables}

    def check(name: str, quality: set[str], restrictions: set[str], words: list[str]) -> None:
        value = by_name[name]["value"]
        keys = {r["key"] for r in value["reasons"]}
        assert quality <= keys and restrictions <= keys, (name, keys)
        assert value["score"] < 100 and value["level"] != "high"
        for word in words:
            assert word in value["statement"]["en"], (name, word)
        assert value["statement"]["ar"]
        ev.add(
            f"`{name}` value {value['score']}/100 ({value['level']})",
            f'"{value["statement"]["en"]}"',
        )

    check(
        "legacy.pos_card_log",
        {"validity_checksum"},
        {"prohibited_storage"},
        ["fail the checksum", "prohibited"],
    )
    check(
        "crm.customers",
        {"validity_checksum"},
        {"consent_unknown", "retention_exceeded"},
        ["no recorded consent", "retention"],
    )
    check("marketing.audience_members", set(), {"marketing_without_consent"}, ["consent"])

    # Every reduced table names at least one reason; quality defects are capped at 35 points.
    for table in tables:
        value = table["value"]
        if value["score"] < 100:
            assert value["reasons"], table["table_name"]
            quality_impact = sum(r["impact"] for r in value["reasons"] if r["key"] in QUALITY_KEYS)
            assert quality_impact <= 35
    # The fresh export: 10% of its IDs fail the checksum and its memo holds health data.
    cols = columns_by_name(officer, legacy_source["source"]["id"])
    detail = officer.ok("GET", f"{DISCOVERY}/tables/{cols['c1']['table_id']}")
    statement = detail["value"]["statement"]["en"]
    assert "10% of Saudi national ID values fail the checksum" in statement
    assert {"special_category", "unstructured_personal_data"} <= {
        r["kind"] for r in detail["restrictions"]
    }
    ev.add(f"Legacy export value {detail['value']['score']}/100", f'"{statement}"')
