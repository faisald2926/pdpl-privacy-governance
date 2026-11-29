# ruff: noqa: PT018 - pytest asserts (backend/tests gets the same exemption in pyproject)
"""Discovery through the HTTP API and the database: sources, scans, review (D2), value (D3),
correction memory across rescans, visibility, events, export, the capability and status."""

from __future__ import annotations

import base64
import os
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.contracts import CATALOG_QUERY, CatalogQuery
from app.core.events import Event, EventEnvelope
from app.core.registry import ModuleRegistry
from app.modules.discovery import _purge
from app.modules.discovery.models import CatalogColumn, Source
from app.modules.discovery.scan import classification_changed_payload, run_scan

M = "/api/m/discovery"
UserFactory = Callable[..., object]
PASSWORD = "correct-horse-battery-staple"  # the platform test fixtures' password


def login(client: TestClient, username: str) -> TestClient:
    response = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return client


NIDS = ["1000000008", "1000000016", "1000000024", "1000000032", "1000000040", "1000000057"]
CSV = (
    "customer_id,col_04,notes,iban,remarks,email\n"
    + "\n".join(
        f"{i},{NIDS[i % 6] if i % 9 else '1000000009'},055123456{i % 10},"
        f"SA0380000000608010167519,عميل مريض بالسكري يحتاج توصيل,user{i}@example.com"
        for i in range(1, 61)
    )
    + "\n"
)


def _file_source(client: TestClient, name: str = "Legacy export", **extra: Any) -> dict[str, Any]:
    r = client.post(
        f"{M}/sources", json={"name": name, "kind": "file", "owner": "Data office", **extra}
    )
    assert r.status_code == 201, r.text
    source = r.json()
    payload = {
        "filename": "customers_2015.csv",
        "content_base64": base64.b64encode(CSV.encode()).decode(),
    }
    r = client.post(f"{M}/sources/{source['id']}/upload", json=payload)
    assert r.status_code == 200, r.text
    assert r.json()["file"]["pending_scan"] is True
    body: dict[str, Any] = r.json()
    return body


def _scan(
    client: TestClient, db_session: Session, settings: Settings, source_id: str
) -> dict[str, Any]:
    r = client.post(f"{M}/sources/{source_id}/scans")
    assert r.status_code == 202, r.text
    scan_id = uuid.UUID(r.json()["id"])
    run_scan(db_session, scan_id, lambda _: None, settings)  # what the worker's job handler does
    db_session.commit()
    r = client.get(f"{M}/scans/{scan_id}")
    assert r.json()["status"] == "succeeded", r.text
    body: dict[str, Any] = r.json()
    return body


def _columns(client: TestClient, source_id: str) -> dict[str, dict[str, Any]]:
    items = client.get(f"{M}/columns", params={"source_id": source_id, "page_size": 100}).json()[
        "items"
    ]
    return {c["column_name"]: c for c in items}


def test_status_needs_setup_then_ready(admin_client: TestClient) -> None:
    info = next(
        m for m in admin_client.get("/api/platform/modules").json() if m["key"] == "discovery"
    )
    assert info["status"] == "needs_setup" and info["setup_route"] == "/m/discovery/sources/new"
    _file_source(admin_client)
    info = next(
        m for m in admin_client.get("/api/platform/modules").json() if m["key"] == "discovery"
    )
    assert info["status"] == "ready"


def test_file_scan_d1_d3_and_upload_is_not_kept(
    admin_client: TestClient, session: Session, settings: Settings
) -> None:
    source = _file_source(admin_client)
    scan = _scan(admin_client, session, settings, source["id"])
    assert scan["stats"]["columns"] == 6
    cols = _columns(admin_client, source["id"])
    # D1: cryptic and misleading names are classified from their content, with reasons.
    assert cols["col_04"]["type_key"] == "national_id"
    assert cols["notes"]["type_key"] == "phone"
    assert cols["remarks"]["pdpl_category"] == "sensitive"  # health remark inside free text
    detail = admin_client.get(f"{M}/columns/{cols['col_04']['id']}").json()
    assert any(sig["hard"] and sig["reason"]["key"] == "checksum_pass" for sig in detail["signals"])
    assert all("1000000" not in sample for sample in detail["masked_samples"])  # masked only
    # D3: the value statement names the defect (IDs failing their checksum).
    table = admin_client.get(f"{M}/tables/{cols['col_04']['table_id']}").json()
    assert table["value"]["score"] < 100
    assert "checksum" in table["value"]["statement"]["en"]
    assert {r["kind"] for r in table["restrictions"]} >= {
        "special_category",
        "unstructured_personal_data",
    }
    # The uploaded file is deleted once scanned; only metadata and masked samples remain.
    after = admin_client.get(f"{M}/sources/{source['id']}").json()
    assert after["file"]["pending_scan"] is False
    assert admin_client.post(f"{M}/sources/{source['id']}/scans").status_code == 409


def test_d2_review_correct_with_reason_is_remembered_on_rescan(
    admin_client: TestClient, session: Session, settings: Settings
) -> None:
    source = _file_source(admin_client)
    _scan(admin_client, session, settings, source["id"])
    iban = _columns(admin_client, source["id"])["iban"]
    detail = admin_client.get(f"{M}/columns/{iban['id']}").json()
    assert 0 <= detail["certainty"] <= 1 and detail["band"] in ("high", "review", "safe_default")
    assert detail["reasons"]  # certainty and its reasons are visible
    r = admin_client.post(
        f"{M}/columns/{iban['id']}/correct", json={"type_key": "iban", "reason": "x"}
    )
    assert r.status_code == 422  # a reason is required (at least 3 characters)
    r = admin_client.post(
        f"{M}/columns/{iban['id']}/correct",
        json={
            "type_key": "iban",
            "pdpl_category": "non_personal",
            "reason": "Company refund account",
        },
    )
    assert r.status_code == 200, r.text
    corrected = r.json()
    assert (
        corrected["review_status"] == "corrected" and corrected["pdpl_category"] == "non_personal"
    )
    assert corrected["basis"] == "specialist_confirmed"
    assert corrected["memory"]["reason"] == "Company refund account"
    events = session.scalars(
        select(Event).where(Event.type == "discovery.element.classification_changed")
    ).all()
    assert events
    payload = events[-1].payload
    assert payload["sensitivity_raised"] is False
    # old / new carry every label other modules act on (Risk reads flags and the type).
    labels = {"type_key", "pdpl_category", "special_flags", "ndmo_level"}
    assert set(payload["old"]) == set(payload["new"]) == labels
    assert (payload["new"]["type_key"], payload["new"]["pdpl_category"]) == ("iban", "non_personal")
    assert payload["pdpl_category"] == "non_personal"
    assert payload["system"] == "Legacy export"  # consumers map the change to linked products
    # Rescan a new upload of the same file: the correction is applied from memory.
    admin_client.post(
        f"{M}/sources/{source['id']}/upload",
        json={
            "filename": "customers_2015.csv",
            "content_base64": base64.b64encode(CSV.encode()).decode(),
        },
    )
    _scan(admin_client, session, settings, source["id"])
    again = admin_client.get(f"{M}/columns/{iban['id']}").json()
    assert again["pdpl_category"] == "non_personal" and again["memory_applied"] is True
    assert again["review_status"] == "corrected"
    assert any(r["key"] == "memory_applied" for r in again["reasons"])
    assert [h["action"] for h in again["history"]][-1] == "classified"
    assert "corrected" in [h["action"] for h in again["history"]]


def test_bulk_confirm_only_high_band(
    admin_client: TestClient, session: Session, settings: Settings
) -> None:
    source = _file_source(admin_client)
    _scan(admin_client, session, settings, source["id"])
    cols = list(_columns(admin_client, source["id"]).values())
    r = admin_client.post(f"{M}/columns/bulk-confirm", json={"ids": [c["id"] for c in cols]})
    body = r.json()
    high = [c for c in cols if c["band"] == "high"]
    assert body["confirmed"] == len(high)
    assert {s["reason"] for s in body["skipped"]} <= {"not_high_band"}
    summary = admin_client.get(f"{M}/review/summary").json()
    assert summary["confirmed"] == len(high) and summary["high_ready"] == 0
    queue = admin_client.get(f"{M}/review", params={"band": ["review", "safe_default"]}).json()
    assert queue["total"] == len(cols) - len(high)
    certainties = [c["certainty"] for c in queue["items"]]
    assert certainties == sorted(certainties)


def test_permissions_and_visibility(
    client: TestClient, make_user: UserFactory, session: Session
) -> None:
    make_user("root", "admin")
    make_user("steward", "data_steward")
    make_user("officer", "privacy_officer")
    make_user("pm", "product_manager")
    login(client, "root")
    _file_source(client, "HR sheet", visible_to_roles=["privacy_officer"])
    client.post("/api/auth/logout")
    login(client, "steward")
    assert client.get(f"{M}/sources").json() == []  # results not shared with data stewards
    client.post("/api/auth/logout")
    login(client, "officer")
    assert [s["name"] for s in client.get(f"{M}/sources").json()] == ["HR sheet"]
    client.post("/api/auth/logout")
    login(client, "pm")
    assert client.get(f"{M}/sources").status_code == 403  # no discovery permission by default
    assert client.post(f"{M}/sources", json={"name": "Nope", "kind": "file"}).status_code == 403


def test_domains_export_report_and_overview(
    admin_client: TestClient, session: Session, settings: Settings
) -> None:
    source = _file_source(admin_client)
    _scan(admin_client, session, settings, source["id"])
    domains = admin_client.get(f"{M}/domains").json()
    assert domains and all(d["description"]["meaning"]["ar"] for d in domains)
    first = domains[0]
    edited = {**first["description"], "meaning": {"en": "Edited", "ar": "معدل"}}
    r = admin_client.patch(f"{M}/domains/{first['id']}", json={"description": edited})
    assert (
        r.json()["basis"] == "specialist_confirmed"
        and r.json()["description"]["meaning"]["en"] == "Edited"
    )
    r = admin_client.patch(f"{M}/domains/{first['id']}", json={"reset": True})
    assert r.json()["basis"] == "rule"
    csv_out = admin_client.get(f"{M}/export.csv", params={"source_id": source["id"]})
    assert csv_out.status_code == 200 and "attachment" in csv_out.headers["content-disposition"]
    assert csv_out.text.splitlines()[0].lstrip("﻿").startswith("source,schema,table,column")
    assert len(admin_client.get(f"{M}/export.json").json()["columns"]) == 6
    report = admin_client.get(f"{M}/report", params={"source_id": source["id"]}).json()
    assert report["summary"]["columns"] == 6 and report["tables"][0]["columns"]
    overview = admin_client.get(f"{M}/overview").json()
    assert overview["kpis"]["columns"] == 6 and overview["kpis"]["sensitive"] >= 1
    dashboard = admin_client.get("/api/platform/dashboard").json()
    mine = next(m for m in dashboard["modules"] if m["key"] == "discovery")
    assert {k["key"] for k in mine["kpis"]} >= {
        "sources",
        "columns",
        "personal",
        "sensitive",
        "pending_review",
    }
    completed = session.scalars(
        select(Event).where(Event.type == "discovery.scan.completed")
    ).first()
    assert completed is not None
    assert completed.payload["system"] == "Legacy export"  # the catalog system it refreshed


def test_catalog_query_capability_and_disabled_module(
    admin_client: TestClient, session: Session, settings: Settings, registry: ModuleRegistry
) -> None:
    source = _file_source(admin_client)
    _scan(admin_client, session, settings, source["id"])
    catalog = registry.capability(CATALOG_QUERY, session, CatalogQuery)  # type: ignore[type-abstract]
    assert catalog is not None
    summary = catalog.summary()
    assert summary.elements == 6 and summary.sensitive >= 1
    personal = catalog.elements(personal_only=True)
    assert personal and all(e.pdpl_category != "non_personal" for e in personal)
    assert catalog.element(personal[0].id) == personal[0]
    assert catalog.element("not-a-uuid") is None
    registry.set_enabled(session, "discovery", False, updated_by=None)
    session.commit()
    assert registry.capability(CATALOG_QUERY, session) is None  # consumers degrade
    assert admin_client.get(f"{M}/overview").status_code == 404
    registry.set_enabled(session, "discovery", True, updated_by=None)
    session.commit()


def test_retention_purge_clears_masked_samples(
    admin_client: TestClient, session: Session, settings: Settings
) -> None:
    source = _file_source(admin_client)
    _scan(admin_client, session, settings, source["id"])
    future = "2999-01-01T00:00:00+00:00"
    envelope = EventEnvelope(
        id=uuid.uuid4(),
        type="core.retention.purge",
        payload={"samples_before": future},
        created_at=datetime.now(UTC),
    )
    _purge(session, envelope)
    session.commit()
    assert all(not c.masked_samples for c in session.scalars(select(CatalogColumn)))
    assert session.scalars(select(Source)).first() is not None


def test_connection_test_endpoint_reports_errors(admin_client: TestClient) -> None:
    r = admin_client.post(
        f"{M}/sources/test-connection",
        json={
            "kind": "postgresql",
            "connection": {"host": "127.0.0.1", "port": 1, "database": "x", "username": "u"},
        },
    )
    assert r.status_code == 200 and r.json()["ok"] is False and r.json()["error"]
    r = admin_client.post(
        f"{M}/sources/test-connection",
        json={"kind": "mysql", "connection": {"host": "h", "database": "x", "username": "u"}},
    )
    assert r.json()["error"] == "driver_missing"


# ------------------------------------------------------------------ live demo database (optional)
def _target_password() -> str | None:
    value = os.environ.get("TARGET_DB_READER_PASSWORD")
    if value:
        return value
    from app.modules.discovery.eval import _dotenv

    return _dotenv("TARGET_DB_READER_PASSWORD")


def _target_reachable() -> bool:
    password = _target_password()
    if not password:
        return False
    try:
        psycopg.connect(
            host="localhost",
            port=5434,
            dbname="rawabi_retail",
            user="mizan_reader",
            password=password,
            connect_timeout=2,
        ).close()
    except psycopg.Error:
        return False
    return True


live = pytest.mark.skipif(
    not _target_reachable(), reason="demo company DB on localhost:5434 not reachable"
)


@live
def test_live_postgres_read_only_and_full_rawabi_scan_under_a_minute(
    admin_client: TestClient, session: Session, settings: Settings
) -> None:
    body = {
        "name": "Rawabi live",
        "kind": "postgresql",
        "owner": "Data office",
        "connection": {
            "host": "localhost",
            "port": 5434,
            "database": "rawabi_retail",
            "username": "mizan_reader",
            "password": _target_password(),
        },
    }
    source = admin_client.post(f"{M}/sources", json=body).json()
    check = admin_client.post(f"{M}/sources/{source['id']}/test").json()
    assert check["ok"] and check["read_only"] and check["can_write"] is False
    started = time.monotonic()
    scan = _scan(admin_client, session, settings, source["id"])
    assert time.monotonic() - started < 60
    assert scan["stats"]["tables"] == 35 and scan["stats"]["columns"] == 354
    cryptic = _columns_by_table(admin_client, source["id"], "tmp_import_2019")
    assert (
        cryptic["col_04"]["type_key"] == "national_id" and cryptic["col_09"]["type_key"] == "iban"
    )
    misleading = _columns_by_table(admin_client, source["id"], "returns")
    assert misleading["ref_code"]["type_key"] == "national_id"
    secured = session.get(Source, uuid.UUID(source["id"]))
    password = _target_password() or "unset"
    assert secured is not None
    assert secured.secret_encrypted
    assert password not in secured.secret_encrypted


def _columns_by_table(client: TestClient, source_id: str, table: str) -> dict[str, dict[str, Any]]:
    items = client.get(
        f"{M}/columns", params={"source_id": source_id, "q": table, "page_size": 100}
    ).json()["items"]
    return {c["column_name"]: c for c in items if c["table_name"] == table}


def test_classification_changed_payload_carries_full_labels() -> None:
    element = uuid.uuid4()
    before = {
        "type_key": "free_text_personal",
        "pdpl_category": "personal",
        "special_flags": [],
        "ndmo_level": "confidential",
        "certainty": 0.7,
    }
    after = {**before, "pdpl_category": "sensitive", "special_flags": ["health"], "certainty": 0.9}
    payload = classification_changed_payload(element, before, after)
    assert payload == {
        "element_id": str(element),
        "old": {
            "type_key": "free_text_personal",
            "pdpl_category": "personal",
            "special_flags": [],
            "ndmo_level": "confidential",
        },
        "new": {
            "type_key": "free_text_personal",
            "pdpl_category": "sensitive",
            "special_flags": ["health"],
            "ndmo_level": "confidential",
        },
        "pdpl_category": "sensitive",
        "sensitivity_raised": True,
    }
    # A flag-only change is a change; a certainty-only change is not.
    flagged = {**before, "special_flags": ["financial"]}
    assert classification_changed_payload(element, before, flagged) is not None
    assert classification_changed_payload(element, before, {**before, "certainty": 0.1}) is None
