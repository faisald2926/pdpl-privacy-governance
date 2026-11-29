"""Every assistant tool against the seeded demo (integration).

The throw-away test database is seeded the way `seed-demo` does it (Discovery scans the fictional
`rawabi_retail` database, rules only; Risk loads its seven processing activities), then each tool
runs through the real Discovery and Risk providers, as a privacy officer, and its output is
compared with what the modules' own pages show (their HTTP API, as the same user). Skipped when
the demo company database on localhost:5434 is not reachable.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.registry import ModuleRegistry
from app.core.security.principal import CurrentUser
from app.modules.assistant.service import tool_context
from app.modules.assistant.tools import available_tools, run_tool
from app.modules.assistant.tools.base import ToolContext

D = "/api/m/discovery"
R = "/api/m/risk"
OFFICER = CurrentUser(
    id=uuid.uuid4(),
    username="officer",
    display_name="Officer",
    roles=frozenset({"privacy_officer"}),
    permissions=frozenset({"assistant.use", "discovery.read", "risk.read"}),
    locale="en",
)


REPO = Path(__file__).resolve().parents[5]


def _target_password() -> str | None:
    value = os.environ.get("TARGET_DB_READER_PASSWORD")
    if value:
        return value
    env = REPO / ".env"
    if not env.is_file():
        return None
    for line in env.read_text(encoding="utf-8").splitlines():
        name, sep, raw = line.partition("=")
        if sep and name.strip() == "TARGET_DB_READER_PASSWORD" and raw.strip():
            return raw.strip()
    return None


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


def _tool(ctx: ToolContext, name: str, **args: Any) -> dict[str, Any]:
    result = run_tool(ctx, name, args)
    assert result.ok, (name, result.data)
    assert result.citations or name in ("platform_help",), name
    data: dict[str, Any] = result.data
    return data


@live
def test_every_tool_against_the_seeded_demo(
    client: TestClient,
    session: Session,
    registry: ModuleRegistry,
    make_user: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.conftest import login

    monkeypatch.setenv("TARGET_DB_HOST", "localhost")
    monkeypatch.setenv("TARGET_DB_PORT_INTERNAL", "5434")
    monkeypatch.setenv("TARGET_DB_READER_PASSWORD", _target_password() or "")
    for spec in registry.providers_first(registry.enabled_modules(session)):
        if spec.key in ("discovery", "risk") and spec.seed_demo is not None:
            spec.seed_demo(session)
            session.commit()
    make_user("officer", "privacy_officer")
    login(client, "officer")

    def api(path: str, **params: Any) -> Any:
        response = client.get(path, params=params)
        assert response.status_code == 200, (path, response.text[:300])
        return response.json()

    ctx = tool_context(session, registry, OFFICER, lang="en")
    names = {t.name for t in available_tools(ctx)}
    assert {"search", "map_insights", "connection_facts", "action_board", "get_column"} <= names

    # ------------------------------------------------------------ Discovery
    source = next(s for s in api(f"{D}/sources") if s["name"] == "Rawabi Retail")
    tables = api(f"{D}/sources/{source['id']}/tables")
    data = _tool(ctx, "list_sources")
    assert [s["name"] for s in data["sources"]] == ["Rawabi Retail"]
    assert data["sources"][0]["tables"] == len(tables)
    assert _tool(ctx, "list_tables", limit=60)["count"] == len(tables)

    by_name = {f"{t['schema_name']}.{t['table_name']}": t for t in tables}
    customers = api(f"{D}/tables/{by_name['crm.customers']['id']}")
    data = _tool(ctx, "get_table", table="crm.customers")
    assert data["personal_columns"] == customers["personal_columns"]
    assert data["value_score"] == customers["value"]["score"]
    assert [r["restriction"] for r in data["restrictions"]] == [
        r["kind"] for r in customers["restrictions"]
    ]
    assert data["primary_key"] == customers["primary_key"]
    assert len(data["columns"]) == len(customers["columns"])

    nid = next(c for c in customers["columns"] if c["column_name"] == "national_id")
    data = _tool(ctx, "get_column", column="crm.customers.national_id")
    assert (data["type"], data["category"], data["band"]) == (
        nid["type_key"],
        nid["pdpl_category"],
        nid["band"],
    )
    assert data["certainty"] == round(nid["certainty"], 2)
    assert data["reasons"]

    typed = api(f"{D}/columns", type="national_id", page_size=100)["items"]
    expected = {f"{c['schema_name']}.{c['table_name']}.{c['column_name']}" for c in typed}
    data = _tool(ctx, "search_columns", query="national IDs")
    assert {c["column"] for c in data["columns"]} == expected
    assert data["count"] == len(expected)
    data = _tool(ctx, "search_columns", query="religion")
    assert data["count"] >= 1  # found by meaning (type or flag), never "does not exist"

    path = api(
        f"{D}/map/path",
        from_table_id=by_name["crm.customers"]["id"],
        to_table_id=by_name["sales.orders"]["id"],
    )
    data = _tool(ctx, "find_join_path", from_table="crm.customers", to_table="sales.orders")
    assert data["connected"] is path["found"] is True
    assert data["hops"] == len(path["hops"])

    link = api(f"{D}/map/linkability", column_id=nid["id"])
    tiers = _tool(ctx, "linkability", column="crm.customers.national_id")["tiers"]
    for tier in ("direct", "value_match", "indirect"):
        assert tiers[tier]["tables"] == link["totals"][tier]["tables"], tier
        assert tiers[tier]["personal_columns"] == link["totals"][tier]["personal"], tier

    mapped = api(f"{D}/map")
    node = {n["id"]: f"{n['schema_name']}.{n['table_name']}" for n in mapped["nodes"]}
    data = _tool(ctx, "map_insights")
    insights = mapped["insights"]
    assert data["tables"] == insights["tables"]
    assert data["isolated_tables"] == [node[t] for t in insights["isolated"]]
    assert data["personal_tables_without_primary_key"] == [
        node[t] for t in insights["personal_without_pk"]
    ]
    assert [h["table"] for h in data["most_connected_tables"]] == [
        node[h["table_id"]] for h in insights["hubs"]
    ]

    facts = api(f"{D}/sources/{source['id']}/connection")
    data = _tool(ctx, "connection_facts")
    assert data["connector"]["role"] == facts["connector"]["role"]
    assert data["connector"]["read_only_verified"] == facts["connector"]["read_only_verified"]
    assert data["reading"]["rows_sampled_per_table"] == facts["read"]["sample_size"]

    domains = api(f"{D}/domains", source_id=source["id"])
    assert _tool(ctx, "list_domains")["count"] == len(domains)
    review = api(f"{D}/review", page_size=1)
    assert _tool(ctx, "review_queue")["pending"] == review["total"]
    data = _tool(ctx, "value_issues", table="crm.customers")
    assert data["tables"][0]["value_score"] == customers["value"]["score"]
    assert [r["reason"] for r in data["tables"][0]["why_reduced"]] == [
        r["key"] for r in sorted(customers["value"]["reasons"], key=lambda r: -r["impact"])
    ][:8]

    # ------------------------------------------------------------ Risk
    rows = api(f"{R}/activities", page_size=100)
    data = _tool(ctx, "list_activities")
    assert data["count"] == rows["total"]
    first = rows["items"][0]
    name = first["name"]["en"]
    assert _tool(ctx, "get_activity", activity=name)["owner"] == first["owner"]
    owned = [r for r in rows["items"] if r["owner"] == first["owner"]]
    assert _tool(ctx, "list_activities", owner=first["owner"])["count"] == len(owned)
    found = _tool(ctx, "search", query=first["owner"])
    owner = next(r for r in found["results"] if r["kind"] == "owner")
    assert owner["name"] == first["owner"]

    for row in rows["items"]:
        detail = api(f"{R}/assessments/{row['assessment']['id']}")
        data = _tool(ctx, "get_assessment", activity=row["name"]["en"])
        present = [t["id"] for t in detail["screening"]["triggers"] if t["present"]]
        listed = [t["trigger"] if isinstance(t, dict) else t for t in data["dpia_triggers"]]
        assert listed == present or (not present and not listed), row["key"]
        assert data["dpia_required"] == detail["screening"]["required"]
        assert len(data["mitigations"]) == len(detail["mitigations"])
        compared = _tool(ctx, "compare_before_after", activity=row["name"]["en"], limit=20)
        assert compared["count"] == len(detail["comparisons"])

    board = api(f"{R}/actions")
    data = _tool(ctx, "action_board", limit=60)
    assert data["counts"]["safeguards"] == len(board["items"])
    assert data["counts"]["overdue"] == board["counts"]["overdue"]
    assert data["counts"]["risks_without_a_safeguard"] == len(board["uncovered"])
    assert [s["owner"] for s in data["safeguards"]] == [i["owner"] for i in board["items"]]
    assert [s["due_date"] for s in data["safeguards"]] == [i["due_date"] for i in board["items"]]

    # ------------------------------------------------------------ help, in Arabic too
    assert _tool(ctx, "platform_help", question="read-only access")["topics"]
    ar = tool_context(session, registry, OFFICER, lang="ar")
    data = _tool(ar, "get_activity", activity=first["name"]["ar"])
    assert data["activity"] == first["name"]["ar"]
