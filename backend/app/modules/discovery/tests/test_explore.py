# ruff: noqa: PT018 - pytest asserts (backend/tests gets the same exemption in pyproject)
"""The explore extension of `catalog.query`, the data map (graph algorithms and API) and the
"How Mizan reads this database" facts."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.contracts import (
    CATALOG_QUERY,
    CatalogExploreQuery,
    CatalogInsightQuery,
    CatalogQuery,
)
from app.core.i18n import LocalizedText
from app.core.registry import ModuleRegistry
from app.core.settings_store import load_platform_settings
from app.modules.discovery import datamap
from app.modules.discovery import graph as g
from app.modules.discovery.capability import DiscoveryCatalog
from app.modules.discovery.reason_text import reason_text, texts
from app.modules.discovery.tests.factory import SAMPLE, small_catalog, synthetic_catalog

M = "/api/m/discovery"
PASSWORD = "correct-horse-battery-staple"
UserFactory = Callable[..., object]
FRONTEND_I18N = Path(__file__).resolve().parents[5] / "frontend/src/modules/discovery/i18n"


def login(client: TestClient, username: str) -> TestClient:
    response = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return client


# ---------------------------------------------------------------------------- reason text
@pytest.mark.skipif(not FRONTEND_I18N.is_dir(), reason="frontend sources not present")
def test_reason_texts_are_a_copy_of_the_ui_strings() -> None:
    for lang in ("en", "ar"):
        ui = json.loads((FRONTEND_I18N / f"{lang}.json").read_text("utf-8"))
        for group, entries in texts()[lang].items():
            assert entries == ui[group], (
                f"{lang}.{group} differs from the UI: copy it into reason_texts.json"
            )


def test_reason_text_formats_parameters_in_both_languages() -> None:
    text = reason_text(
        {
            "key": "checksum_pass",
            "params": {
                "passed": 244,
                "checked": 1250,
                "check": "saudi_id_luhn",
                "type": "national_id",
            },
        }
    )
    assert (
        text.en
        == "244 of 1,250 sampled values pass the Saudi ID / Iqama check-digit: Saudi national ID."
    )
    assert "رقم الهوية الوطنية" in text.ar and "{{" not in text.ar
    share = reason_text({"key": "pattern_email", "params": {"share": 0.05, "checked": 40}})
    assert share.en.startswith("5.0% of 40")
    assert reason_text({"key": "referee.hard_evidence"}).en.startswith("Checksum-validated")
    unknown = reason_text({"key": "brand_new_reason"})
    assert unknown == LocalizedText(en="brand new reason", ar="brand new reason")


# ---------------------------------------------------------------------------- graph algorithms
def _graph() -> g.Graph:
    nodes = [
        g.Node("cust", "s", "crm.customers", "person", "sensitive", 3, 1),
        g.Node("addr", "s", "crm.addresses", "thing", "personal", 2, 0),
        g.Node("ord", "s", "sales.orders", "thing", "personal", 1, 0),
        g.Node("item", "s", "sales.items", "thing", "personal", 1, 0),
        g.Node("store", "s", "catalog.stores", "org", "personal", 1, 0),
        g.Node("emp", "s", "hr.employees", "person", "sensitive", 3, 1),
        g.Node("pay", "s", "hr.payroll", "thing", "personal", 2, 0),
        g.Node("tick", "s", "support.tickets", "thing", "personal", 2, 0),
        g.Node("old", "s", "legacy.customers", "person", "personal", 2, 0, has_primary_key=False),
        g.Node("prod", "s", "catalog.products", "catalog", "non_personal", 0, 0),
    ]
    edges = [
        g.Edge("e1", "ord", ("customer_id",), "cust", ("customer_id",), True),
        g.Edge("e2", "item", ("order_id",), "ord", ("order_id",), True),
        g.Edge("e3", "ord", ("store_id",), "store", ("store_id",), True),
        g.Edge("e4", "store", ("manager_emp_id",), "emp", ("emp_id",), False, 0.9),
        g.Edge("e5", "pay", ("emp_id",), "emp", ("emp_id",), True),
        g.Edge("e6", "tick", ("customer_id",), "cust", ("customer_id",), True),
        g.Edge("e7", "tick", ("agent_emp_id",), "emp", ("emp_id",), False, 0.95),
        g.Edge("e8", "addr", ("customer_id",), "cust", ("customer_id",), True),
        g.Edge("e9", "item", ("product_id",), "prod", ("product_id",), True),
        g.Edge("e10", "emp", ("manager_emp_id",), "emp", ("emp_id",), True),  # self-reference
    ]
    columns = [
        g.Column("c_nid", "cust", "national_id", "national_id", "personal", "direct"),
        g.Column("c_id", "cust", "customer_id", "username_or_account", "personal", "direct"),
        g.Column("a_phone", "addr", "phone", "phone", "personal", "direct"),
        g.Column("o_cust", "ord", "customer_id", "username_or_account", "personal", "direct"),
        g.Column("e_nid", "emp", "national_id", "national_id", "personal", "direct"),
        g.Column("old_nid", "old", "nid", "national_id", "personal", "direct"),
        g.Column("s_mgr", "store", "manager_emp_id", "employee_id", "personal", "direct"),
    ]
    return g.Graph(nodes, edges, columns)


def test_ownership_keys_are_same_named_keys() -> None:
    graph = _graph()
    assert graph.edge_by_id["e1"].ownership and graph.edge_by_id["e5"].ownership
    assert not graph.edge_by_id["e4"].ownership and not graph.edge_by_id["e7"].ownership
    assert graph.degree("emp") == 3  # stores, payroll, tickets (the self-reference is ignored)
    assert graph.degree("old") == 0


def test_shortest_path_prefers_declared_keys_and_explains_each_hop() -> None:
    graph = _graph()
    path = g.shortest_path(graph, "item", "cust")
    assert path is not None and [(h.start, h.end) for h in path] == [
        ("item", "ord"),
        ("ord", "cust"),
    ]
    assert all(h.forward and h.edge.declared for h in path)
    # items -> employees: through the store (declared, declared, inferred 0.9) beats the
    # ticket route (declared x3 + inferred 0.95): same idea, cheaper inferred hop.
    path = g.shortest_path(graph, "item", "emp")
    assert path is not None and [h.edge.id for h in path] == ["e2", "e3", "e4"]
    back = g.shortest_path(graph, "cust", "item")
    assert back is not None and [h.forward for h in back] == [False, False]
    assert g.shortest_path(graph, "item", "old") is None
    assert g.shortest_path(graph, "item", "item") == []
    assert g.shortest_path(graph, "item", "missing") is None


def test_neighbourhood_depth() -> None:
    graph = _graph()
    assert set(g.neighbourhood(graph, "ord", 1)) == {"ord", "cust", "item", "store"}
    assert g.neighbourhood(graph, "ord", 2)["emp"] == 2


def test_linkability_tiers() -> None:
    graph = _graph()
    link = g.linkability(graph, "c_nid")
    assert link is not None
    direct = {r.table_id for r in link.direct}
    # The customer's own records: addresses, orders, their items, tickets.
    assert direct == {"cust", "addr", "ord", "item", "tick"}
    # Same kind of identifier elsewhere: matched on the value, not by a key.
    assert {r.table_id for r in link.value_match} == {"emp", "old"}
    assert next(r for r in link.value_match if r.table_id == "old").column_ids == ("old_nid",)
    # Joinable, but through a role key or a shared record: other people, shared things.
    assert {r.table_id for r in link.indirect} == {"store", "prod", "pay"}
    assert link.totals["direct"] == g.TierTotals(tables=5, personal=9, sensitive=1)
    # A key column resolves the identity upwards: orders.customer_id reaches the customer.
    by_key = g.linkability(graph, "o_cust")
    assert by_key is not None and {r.table_id for r in by_key.direct} == direct
    # An address phone resolves to its customer (a table of people) through the ownership key.
    phone = g.linkability(graph, "a_phone")
    assert phone is not None and "cust" in {r.table_id for r in phone.direct}
    # A role key names another person: the manager's identity, not the store's customers.
    manager = g.linkability(graph, "s_mgr")
    assert manager is not None
    assert {r.table_id for r in manager.direct} == {"store", "emp", "pay"}
    assert g.linkability(graph, "nope") is None


def test_insights() -> None:
    found = g.insights(_graph())
    assert (found.tables, found.declared, found.inferred) == (10, 8, 2)
    assert found.hubs[0] == ("cust", 3) or found.hubs[0][1] >= 3
    assert found.isolated == ["old"]
    assert found.personal_without_pk == ["old"]
    assert found.most_linkable is not None
    assert found.most_linkable.column.table_id in {"cust", "ord", "addr"}


def test_large_synthetic_graph_is_fast(session: Session) -> None:
    catalog = synthetic_catalog(session, tables=260)

    started = time.perf_counter()
    data = datamap.load(session, [catalog.source.id])
    out = datamap.map_out(data)
    elapsed = time.perf_counter() - started
    assert len(out.nodes) == 260 and len(out.edges) > 240
    assert out.insights.isolated and out.insights.most_linkable is not None
    assert elapsed < 5.0, f"map took {elapsed:.2f}s"


# ---------------------------------------------------------------------------- capability
def test_explore_capability_every_method_and_role_filtering(
    session: Session, registry: ModuleRegistry
) -> None:
    open_ = small_catalog(session, "Open retail")
    hr = small_catalog(session, "HR system", visible_to_roles=["privacy_officer"])
    catalog = registry.capability(CATALOG_QUERY, session)
    assert isinstance(catalog, CatalogQuery) and isinstance(catalog, CatalogExploreQuery)
    assert isinstance(catalog, DiscoveryCatalog)

    # sources: role filtering (None = system caller; admin sees all, as in the UI)
    assert {s.name for s in catalog.sources()} == {"Open retail", "HR system"}
    assert {s.name for s in catalog.sources(viewer_roles=frozenset({"auditor"}))} == {"Open retail"}
    assert len(catalog.sources(viewer_roles=frozenset({"auditor", "privacy_officer"}))) == 2
    assert len(catalog.sources(viewer_roles=frozenset({"admin"}))) == 2
    src = next(s for s in catalog.sources() if s.name == "Open retail")
    assert (src.tables, src.columns, src.read_only, src.connection_status) == (7, 21, True, "ok")
    assert src.personal == 15 and src.sensitive == 2 and src.pending_review == 21
    assert src.last_scan_at is None or src.last_scan_at.year >= 2026

    # tables
    hidden = frozenset({"auditor"})
    assert len(catalog.tables()) == 14
    assert len(catalog.tables(viewer_roles=hidden)) == 7
    assert catalog.tables(source_id=str(hr.source.id), viewer_roles=hidden) == []
    found = catalog.tables(q="CUSTOMERS", source_id=str(open_.source.id))
    assert {t.table for t in found} == {"customers", "customers_2015"}
    table = catalog.table(open_.table_id("crm.customers"))
    assert table is not None and table.value_statement is not None
    assert table.value_statement.ar and table.restrictions == ["consent_unknown"]
    assert (table.personal_columns, table.sensitive_columns, table.pdpl_max) == (4, 1, "sensitive")
    assert catalog.table(hr.table_id("crm.customers"), viewer_roles=hidden) is None
    assert catalog.table("not-a-uuid") is None

    # columns: no sample values anywhere, reasons as LocalizedText, numeric quality only
    cols = catalog.columns(table_id=open_.table_id("crm.customers"))
    assert [c.column for c in cols] == ["customer_id", "national_id", "mobile", "religion"]
    dumped = json.dumps([c.model_dump(mode="json") for c in catalog.columns(limit=1000)])
    assert SAMPLE not in dumped and "top_shapes" not in dumped and "issues" not in dumped
    first = cols[1]
    assert all(isinstance(r, LocalizedText) for r in first.reasons) and first.reasons[0].ar
    assert first.meaning is not None and first.quality == {
        "validity": 0.98,
        "completeness": None,
        "sample": 250,
    }
    assert {c.column for c in catalog.columns(pdpl_category="sensitive")} == {
        "religion",
        "diagnosis",
    }
    assert catalog.columns(needs_review=False) == []
    assert len(catalog.columns(q="national", viewer_roles=hidden)) == 3
    assert len(catalog.columns(limit=5)) == 5
    assert catalog.columns(table_id=hr.table_id("crm.customers"), viewer_roles=hidden) == []

    # relationships: declared and inferred with their evidence in both languages
    rels = catalog.relationships(source_id=str(open_.source.id))
    assert len(rels) == 6 and sum(r.declared for r in rels) == 4
    inferred = next(r for r in rels if r.from_columns == ["manager_emp_id"])
    assert inferred.to_table == "hr.employees" and inferred.confidence == pytest.approx(0.92)
    assert inferred.evidence is not None and "95%" in inferred.evidence.en and inferred.evidence.ar
    by_table = catalog.relationships(table_id=open_.table_id("hr.employees"))
    assert {r.from_table for r in by_table} == {"catalog.stores", "support.tickets"}
    assert catalog.relationships(source_id=str(hr.source.id), viewer_roles=hidden) == []

    # domains
    domains = catalog.domains(source_id=str(open_.source.id))
    assert {d.key for d in domains} == {"identity", "commerce", "business", "employment", "online"}
    identity = next(d for d in domains if d.key == "identity")
    assert identity.description is not None and identity.table_ids and identity.related_keys
    assert len(catalog.domains(viewer_roles=hidden)) == 5


def test_insight_capability_matches_the_map_and_the_connection_view(
    admin_client: TestClient, session: Session, registry: ModuleRegistry
) -> None:
    cat = small_catalog(session, "Open retail")
    hr = small_catalog(session, "HR system", visible_to_roles=["privacy_officer"])
    catalog = registry.capability(CATALOG_QUERY, session)
    assert isinstance(catalog, CatalogInsightQuery)
    hidden = frozenset({"auditor"})
    source_id = str(cat.source.id)

    # Map insights: the same facts as GET /map for the same scope.
    found = catalog.map_insights(source_id=source_id)
    body = admin_client.get(f"{M}/map", params={"source_id": source_id}).json()
    names = {n["id"]: f"{n['schema_name']}.{n['table_name']}" for n in body["nodes"]}
    insights = body["insights"]
    assert (found.tables, found.declared, found.inferred) == (
        insights["tables"],
        insights["declared"],
        insights["inferred"],
    )
    assert [t.table for t in found.isolated] == [names[t] for t in insights["isolated"]]
    assert [t.table for t in found.personal_without_pk] == [
        names[t] for t in insights["personal_without_pk"]
    ]
    assert [(h.table, h.neighbours) for h in found.hubs] == [
        (names[h["table_id"]], h["degree"]) for h in insights["hubs"]
    ]
    assert found.most_linkable is not None
    assert found.most_linkable.column_id == str(insights["most_linkable"]["column_id"])
    assert catalog.map_insights(source_id=str(hr.source.id), viewer_roles=hidden).tables == 0

    # Linkability tiers: the same tables and totals as GET /map/linkability (all sources).
    column_id = cat.column_id("crm.customers.national_id")
    link = catalog.linkability(column_id)
    api = admin_client.get(f"{M}/map/linkability", params={"column_id": column_id}).json()
    assert link is not None and link.column == "crm.customers.national_id"
    for tier in ("direct", "value_match", "indirect"):
        assert [r.table_id for r in getattr(link, tier)] == [x["table_id"] for x in api[tier]]
        assert link.totals[tier].model_dump() == api["totals"][tier]
    assert link.value_match and all(r.matched_columns for r in link.value_match)
    assert (
        catalog.linkability(hr.column_id("crm.customers.national_id"), viewer_roles=hidden) is None
    )
    assert catalog.linkability("not-a-uuid") is None

    # The connection view, without host, port or any secret.
    facts = catalog.connection_facts(source_id)
    api_facts = admin_client.get(f"{M}/sources/{source_id}/connection").json()
    assert facts is not None and facts.connector["role"] == api_facts["connector"]["role"]
    assert facts.read == api_facts["read"] and facts.review == api_facts["review"]
    assert not {"host", "port", "has_password"} & set(facts.connector)
    assert catalog.connection_facts(str(hr.source.id), viewer_roles=hidden) is None

    # Tables carry what the value page shows: level, reasons, quality scores, restrictions.
    table = catalog.table(cat.table_id("crm.customers"))
    detail = admin_client.get(f"{M}/tables/{cat.table_id('crm.customers')}").json()
    assert table is not None and table.value_level == detail["value"].get("level")
    assert [r.key for r in table.value_reasons] == [
        r["key"] for r in sorted(detail["value"].get("reasons", []), key=lambda r: -r["impact"])
    ]
    assert [r.kind for r in table.restriction_details] == [
        r["kind"] for r in detail["restrictions"]
    ]
    assert table.has_primary_key is bool(detail["primary_key"])


# ---------------------------------------------------------------------------- data map API
def test_map_api_with_path_linkability_and_visibility(
    admin_client: TestClient, session: Session, make_user: UserFactory
) -> None:
    cat = small_catalog(session, "Open retail")
    hr = small_catalog(session, "HR system", visible_to_roles=["privacy_officer"])
    r = admin_client.get(f"{M}/map", params={"source_id": str(cat.source.id)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["nodes"]) == 7 and len(body["edges"]) == 6
    assert {e["declared"] for e in body["edges"]} == {True, False}
    stores = next(e for e in body["edges"] if e["from_columns"] == ["manager_emp_id"])
    assert stores["ownership"] is False and stores["evidence"]["overlap"] == 0.95
    names = {n["id"]: n["table_name"] for n in body["nodes"]}
    assert [names[t] for t in body["insights"]["isolated"]] == ["customers_2015"]
    assert [names[t] for t in body["insights"]["personal_without_pk"]] == ["customers_2015"]
    assert body["insights"]["declared"] == 4 and body["insights"]["inferred"] == 2
    assert SAMPLE not in r.text
    assert len(admin_client.get(f"{M}/map").json()["nodes"]) == 14  # all sources

    path = admin_client.get(
        f"{M}/map/path",
        params={
            "from_table_id": cat.table_id("sales.order_items"),
            "to_table_id": cat.table_id("crm.customers"),
        },
    ).json()
    assert path["found"] and [h["key_columns"] for h in path["hops"]] == [
        ["order_id"],
        ["customer_id"],
    ]
    lonely = admin_client.get(
        f"{M}/map/path",
        params={
            "from_table_id": cat.table_id("sales.orders"),
            "to_table_id": cat.table_id("legacy.customers_2015"),
        },
    ).json()
    assert lonely["found"] is False and lonely["hops"] == []

    link = admin_client.get(
        f"{M}/map/linkability",
        params={
            "column_id": cat.column_id("crm.customers.national_id"),
            "source_id": str(cat.source.id),
        },
    ).json()
    assert link["matched_by_value"] is True
    direct = {names[x["table_id"]] for x in link["direct"]}
    assert direct == {"customers", "orders", "order_items", "tickets"}
    assert {names[x["table_id"]] for x in link["value_match"]} == {"employees", "customers_2015"}
    assert link["totals"]["direct"]["sensitive"] == 1

    # Visibility: an auditor neither sees the HR source nor reaches it through the map.
    make_user("aud", "auditor")
    login(admin_client, "aud")
    assert len(admin_client.get(f"{M}/map").json()["nodes"]) == 7
    assert admin_client.get(f"{M}/map", params={"source_id": str(hr.source.id)}).status_code == 404
    r = admin_client.get(
        f"{M}/map/linkability", params={"column_id": hr.column_id("crm.customers.national_id")}
    )
    assert r.status_code == 404
    r = admin_client.get(
        f"{M}/map/path",
        params={
            "from_table_id": cat.table_id("sales.orders"),
            "to_table_id": hr.table_id("sales.orders"),
        },
    )
    assert r.status_code == 404
    # No read permission, no map.
    make_user("pm", "product_manager")
    login(admin_client, "pm")
    assert admin_client.get(f"{M}/map").status_code == 403


def test_overview_journey_counts_the_six_steps(admin_client: TestClient, session: Session) -> None:
    small_catalog(session, "Open retail")
    journey = admin_client.get(f"{M}/overview").json()["journey"]
    assert (
        journey["sources"] == journey["sources_with_owner"] == journey["sources_with_limits"] == 1
    )
    assert (journey["tables"], journey["columns"]) == (7, 21)
    assert (journey["relationships_declared"], journey["relationships_inferred"]) == (4, 2)
    assert journey["domains"] == journey["domains_described"] == 5
    assert journey["tables_valued"] == 7 and journey["tables_restricted"] == 7
    assert journey["pending"] == 21 and journey["corrected"] == 0


# ---------------------------------------------------------------------------- connection view
def test_connection_view_facts_without_secrets(
    admin_client: TestClient,
    session: Session,
    settings: Settings,
    make_user: UserFactory,
) -> None:
    token = "gAAAAA-encrypted-secret-token"
    cat = small_catalog(session, "Open retail", password_token=token)
    r = admin_client.get(f"{M}/sources/{cat.source.id}/connection")
    assert r.status_code == 200, r.text
    facts = r.json()
    assert token not in r.text and '"password"' not in r.text and SAMPLE not in r.text
    conn = facts["connector"]
    assert conn["role"] == "mizan_reader" and conn["sslmode"] == "require"
    assert conn["schemas_configured"] == ["crm", "sales"] and conn["read_only_verified"] is True
    assert conn["can_write"] is False and conn["has_password"] is True
    assert facts["read"]["sample_size"] == 500 and facts["read"]["masked_samples_kept"] == 6
    assert facts["read"]["relationships_declared"] == 4
    assert facts["read"]["relationships_inferred"] == 2
    ai = facts["classification"]["ai"]
    assert (
        ai["provider"] == "none" and ai["enabled"] is False and ai["last_reason"] == "ai_disabled"
    )
    assert facts["classification"]["bands"]["review"] == 21
    assert facts["review"]["pending"] == 21 and facts["review"]["memory_applied_last_scan"] == 1
    retention = load_platform_settings(session, settings).retention
    assert facts["retention"] == {
        "samples_days": retention.samples_days,
        "audit_days": retention.audit_days,
    }
    risk = next(c for c in facts["consumers"] if c["key"] == "risk")
    assert risk["enabled"] is True

    # A disabled consumer is reported as such (the UI greys it out with the reason).
    assert (
        admin_client.patch("/api/platform/modules/risk", json={"enabled": False}).status_code == 200
    )
    facts = admin_client.get(f"{M}/sources/{cat.source.id}/connection").json()
    risk = next(c for c in facts["consumers"] if c["key"] == "risk")
    assert risk["enabled"] is False and risk["state"] == "disabled" and risk["reason_key"]

    hidden = small_catalog(session, "HR system", visible_to_roles=["privacy_officer"])
    make_user("aud", "auditor")
    login(admin_client, "aud")
    assert admin_client.get(f"{M}/sources/{cat.source.id}/connection").status_code == 200
    assert admin_client.get(f"{M}/sources/{hidden.source.id}/connection").status_code == 404
    make_user("pm", "product_manager")
    login(admin_client, "pm")
    assert admin_client.get(f"{M}/sources/{cat.source.id}/connection").status_code == 403


def test_elements_respect_source_visibility(session: Session, registry: ModuleRegistry) -> None:
    """Risk's element picker and element lookup hide a source restricted to other roles."""
    small_catalog(session, "Open retail")
    small_catalog(session, "HR system", visible_to_roles=["privacy_officer"])
    catalog = registry.capability(CATALOG_QUERY, session)
    assert isinstance(catalog, CatalogQuery)
    hidden = frozenset({"product_manager"})
    both = {"Open retail", "HR system"}

    every = catalog.elements()
    assert {e.system for e in every} == both
    assert {e.system for e in catalog.elements(viewer_roles=hidden)} == {"Open retail"}
    assert {e.system for e in catalog.elements(viewer_roles=frozenset({"privacy_officer"}))} == both
    assert {e.system for e in catalog.elements(viewer_roles=frozenset({"admin"}))} == both

    hr_element = next(e for e in every if e.system == "HR system")
    assert catalog.element(hr_element.id) is not None
    assert catalog.element(hr_element.id, viewer_roles=hidden) is None
    assert catalog.element(hr_element.id, viewer_roles=frozenset({"privacy_officer"})) is not None
