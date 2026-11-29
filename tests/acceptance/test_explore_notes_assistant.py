"""The Phase 7 surfaces on the running stack: the data map and the connection facts (Discovery),
the risk flow map, before/after steps and action board (Risk), notes on both modules, and the
assistant. Each check is about correctness on the Rawabi demo, least privilege, audit, retention
or the absence of values and secrets."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest
from support import CONFIG, Api, compose, target_values

DISCOVERY = "/m/discovery"
RISK = "/m/risk"
ASSISTANT = "/m/assistant"
LEGAL_WORDS = re.compile(r"\b(?:compliant|lawful|unlawful|is legal)\b|ممتثل|نظامي", re.IGNORECASE)


# --------------------------------------------------------------------------- helpers
def rawabi(api: Api) -> dict[str, Any]:
    sources = api.ok("GET", f"{DISCOVERY}/sources")
    return next(s for s in sources if s["name"] == "Rawabi Retail")


def tables_by_name(api: Api, source_id: str) -> dict[str, dict[str, Any]]:
    return {
        f"{t['schema_name']}.{t['table_name']}": t
        for t in api.ok("GET", f"{DISCOVERY}/sources/{source_id}/tables")
    }


def column_id(api: Api, table_id: str, name: str) -> str:
    page = api.ok("GET", f"{DISCOVERY}/columns", params={"table_id": table_id, "page_size": 100})
    return str(next(c["id"] for c in page["items"] if c["column_name"] == name))


def activities(api: Api) -> dict[str, dict[str, Any]]:
    page = api.ok("GET", f"{RISK}/activities", params={"page_size": 100})
    return {a["key"]: a for a in page["items"]}


def ask(api: Api, message: str, *, mode: str = "fallback", locale: str = "en") -> dict[str, Any]:
    """Ask the assistant through the SSE endpoint (behind nginx); returns the parsed events."""
    events: list[tuple[str, Any]] = []
    with api.http.stream(
        "POST",
        f"{ASSISTANT}/chat",
        json={"message": message, "locale": locale, "mode": mode},
        timeout=180.0,
    ) as response:
        assert response.status_code == 200, f"chat -> HTTP {response.status_code}"
        assert response.headers["content-type"].startswith("text/event-stream")
        name = ""
        for line in response.iter_lines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                events.append((name, json.loads(line[6:])))
    kinds = [kind for kind, _ in events]
    assert "done" in kinds, f"no final answer; events: {kinds}"
    meta = next(data for kind, data in events if kind == "meta")
    done = next(data for kind, data in events if kind == "done")
    return {"meta": meta, "message": done["message"], "events": kinds}


def forget(api: Api, conversation_id: str) -> None:
    api.delete(f"{ASSISTANT}/conversations/{conversation_id}")


def known_values() -> list[str]:
    """Fictional identifiers from the demo company DB (read-only), to search answers and logs."""
    if not CONFIG.use_docker:
        return []
    sql = (
        "select national_id from crm.customers where national_id is not null limit 20",
        "select email from crm.customers where email like '%@%' limit 20",
        "select mobile from crm.customers where length(mobile) >= 9 limit 20",
        "select iban from hr.payroll where iban is not null limit 20",
    )
    return [v for q in sql for v in target_values(q) if len(v) >= 8]


@pytest.fixture(scope="module")
def demo(users: dict[str, Api]) -> dict[str, Any]:
    officer = users["privacy_officer"]
    source = rawabi(officer)
    tables = tables_by_name(officer, source["id"])
    return {
        "source": source,
        "tables": tables,
        "nid": column_id(officer, tables["crm.customers"]["id"], "national_id"),
        "activities": activities(officer),
    }


@pytest.fixture
def conversations(users: dict[str, Api]) -> Iterator[list[tuple[Api, str]]]:
    """Conversations a test creates; deleted afterwards so the demo history stays clean."""
    created: list[tuple[Api, str]] = []
    yield created
    for api, conversation in created:
        forget(api, conversation)


# --------------------------------------------------------------------------- data map
@pytest.mark.acceptance(
    id="Map-1",
    title="Data map on Rawabi Retail: tables and relationships, the cheapest join path and the "
    "linkability tiers of a national ID are correct",
)
def test_data_map_paths_and_linkability(users: dict[str, Api], demo: dict[str, Any], ev: Any):
    officer = users["privacy_officer"]
    tables = demo["tables"]
    data = officer.ok("GET", f"{DISCOVERY}/map", params={"source_id": demo["source"]["id"]})
    declared = [e for e in data["edges"] if e["declared"]]
    assert len(data["nodes"]) == 35 and len(declared) == 30 and len(data["edges"]) == 42
    assert all(
        set(c)
        <= {
            "id",
            "table_id",
            "name",
            "type_key",
            "pdpl_category",
            "identifier_strength",
            "is_primary_key",
            "is_foreign_key",
        }
        for c in data["columns"]
    ), "map columns carry metadata only"
    ev.add(
        "Map",
        f"{len(data['nodes'])} tables, {len(declared)} declared and "
        f"{len(data['edges']) - len(declared)} inferred relationships",
    )

    customers, orders = tables["crm.customers"]["id"], tables["sales.orders"]["id"]
    path = officer.ok(
        "GET",
        f"{DISCOVERY}/map/path",
        params={"from_table_id": customers, "to_table_id": orders},
    )
    assert path["found"] and len(path["hops"]) == 1
    hop = path["hops"][0]
    assert hop["declared"] and hop["key_columns"] == ["customer_id"]
    assert hop["key_table_id"] == orders and hop["ref_table_id"] == customers
    edge = next(e for e in data["edges"] if e["id"] == hop["edge_id"])
    assert edge["from_columns"] == ["customer_id"] and edge["declared"]
    ev.add(
        "Join path",
        "crm.customers → sales.orders: 1 hop, sales.orders.customer_id → "
        "crm.customers.customer_id, a declared key that is on the map",
    )

    # A chain through an inferred key, and a table nothing joins to.
    messages, employees = tables["support.ticket_messages"]["id"], tables["hr.employees"]["id"]
    chain = officer.ok(
        "GET", f"{DISCOVERY}/map/path", params={"from_table_id": messages, "to_table_id": employees}
    )
    assert chain["found"] and len(chain["hops"]) == 2
    assert [h["declared"] for h in chain["hops"]] == [True, False]
    legacy = tables["legacy.customers_2015"]["id"]
    none = officer.ok(
        "GET", f"{DISCOVERY}/map/path", params={"from_table_id": legacy, "to_table_id": customers}
    )
    assert none["found"] is False and none["hops"] == []
    ev.add(
        "Other paths",
        "support.ticket_messages → support.tickets (declared) → hr.employees "
        "(inferred agent key); legacy.customers_2015 → crm.customers: no path",
    )

    trace = officer.ok(
        "GET",
        f"{DISCOVERY}/map/linkability",
        params={"column_id": demo["nid"], "source_id": demo["source"]["id"]},
    )
    names = {t["id"]: name for name, t in tables.items()}
    tiers = {
        k: {names.get(x["table_id"]) for x in trace[k]}
        for k in ("direct", "value_match", "indirect")
    }
    assert {"sales.orders", "support.tickets", "loyalty.members"} <= tiers["direct"]
    assert tiers["value_match"] == {
        "hr.employees",
        "legacy.customers_2015",
        "legacy.tmp_import_2019",
    }
    assert not tiers["direct"] & tiers["value_match"] and not tiers["direct"] & tiers["indirect"]
    totals = trace["totals"]
    assert [totals[k]["tables"] for k in ("direct", "value_match", "indirect")] == [18, 3, 11]
    ev.add(
        "Linkability of crm.customers.national_id",
        f"direct {totals['direct']['tables']} tables, "
        f"by value {totals['value_match']['tables']} (hr.employees and the two legacy exports), "
        f"indirect {totals['indirect']['tables']}; tiers disjoint",
    )


@pytest.mark.acceptance(
    id="Map-2",
    title="Data map respects source visibility: a source shared with one role is absent from "
    "another role's map, paths and traces",
)
def test_data_map_viewer_filtering(
    users: dict[str, Api], legacy_source: dict[str, Any], ev: Any
) -> None:
    admin, officer, auditor = users["admin"], users["privacy_officer"], users["auditor"]
    source_id = legacy_source["source"]["id"]
    restricted_tables = admin.ok("GET", f"{DISCOVERY}/sources/{source_id}/tables")
    assert restricted_tables, "the legacy source has a scanned table"
    table_id = restricted_tables[0]["id"]
    col = admin.ok("GET", f"{DISCOVERY}/columns", params={"table_id": table_id, "page_size": 5})
    admin.ok(
        "PATCH", f"{DISCOVERY}/sources/{source_id}", json={"visible_to_roles": ["privacy_officer"]}
    )
    try:
        seen = {n["id"] for n in officer.ok("GET", f"{DISCOVERY}/map")["nodes"]}
        hidden = {n["id"] for n in auditor.ok("GET", f"{DISCOVERY}/map")["nodes"]}
        assert table_id in seen and table_id not in hidden
        rawabi_table = next(iter(tables_by_name(auditor, rawabi(auditor)["id"]).values()))["id"]
        path = auditor.get(
            f"{DISCOVERY}/map/path", params={"from_table_id": table_id, "to_table_id": rawabi_table}
        )
        assert path.status_code == 404
        if col["items"]:
            trace = auditor.get(
                f"{DISCOVERY}/map/linkability", params={"column_id": col["items"][0]["id"]}
            )
            assert trace.status_code == 404
        ev.add(
            "Source shared with the privacy officer only",
            f"officer's map has its table; "
            f"auditor's map ({len(hidden)} tables) does not; the auditor's path and trace "
            "through it answer 404",
        )
    finally:
        admin.ok("PATCH", f"{DISCOVERY}/sources/{source_id}", json={"visible_to_roles": []})


@pytest.mark.acceptance(
    id="Map-3",
    title="'How Athar reads this database': connection facts show the verified read-only path "
    "and never a secret",
)
def test_connection_facts_have_no_secret(users: dict[str, Api], demo: dict[str, Any], ev: Any):
    officer = users["privacy_officer"]
    response = officer.get(f"{DISCOVERY}/sources/{demo['source']['id']}/connection")
    assert response.status_code == 200
    facts, text = response.json(), response.text
    connector = facts["connector"]
    assert connector["read_only_verified"] is True and connector["read_only_session"] is True
    assert connector["can_write"] is False and connector["write_privileges"] == []
    assert connector["has_password"] is True and "password" not in connector
    for name in (
        "TARGET_DB_READER_PASSWORD",
        "TARGET_DB_PASSWORD",
        "ENCRYPTION_KEY",
        "SECRET_KEY",
        "APP_DB_PASSWORD",
        "POSTGRES_PASSWORD",
    ):
        secret = CONFIG.env(name)
        assert not secret or secret not in text, f"{name} appears in the connection facts"
    assert not re.search(r"\w+://[^/\s:@]+:[^@\s]+@", text), "a URL with credentials"
    assert (
        users["product_manager"]
        .get(f"{DISCOVERY}/sources/{demo['source']['id']}/connection")
        .status_code
        == 403
    )
    ev.add(
        "Connector",
        f"{connector['driver']} as `{connector['role']}`, read-only verified, no "
        "write privilege; `has_password` only",
    )
    ev.add(
        "Searched for",
        "the reader, owner, database and app passwords, the encryption and "
        "session keys, and URLs with credentials: none in the answer; product manager: 403",
    )


# --------------------------------------------------------------------------- risk visuals
@pytest.mark.acceptance(
    id="Risk-V1",
    title="Risk flow map, before/after steps and action board answer correctly and only to "
    "roles that read the register",
)
def test_risk_visual_endpoints(users: dict[str, Api], demo: dict[str, Any], ev: Any) -> None:
    officer, steward = users["privacy_officer"], users["data_steward"]
    acts = demo["activities"]
    loyalty = acts["rawabi-loyalty-analytics"]
    flow = officer.ok("GET", f"{RISK}/activities/{loyalty['id']}/flow")
    unknown = [n for n in flow["nodes"] if n["state"] == "unknown"]
    assert len(unknown) == len(flow["missing"]) == 5
    assert all(m["open_request_id"] for m in flow["missing"])
    stages = {n["stage"] for n in flow["nodes"]}
    assert {"subjects", "data", "systems", "purpose", "recipients", "retention"} <= stages
    ev.add(
        "Flow map, loyalty analytics",
        f"{len(flow['nodes'])} nodes over {len(stages)} stages; "
        "5 unknown facts drawn as nodes, each with an open evidence request",
    )

    app = acts["rawabi-app-personalisation"]
    steps = officer.ok("GET", f"{RISK}/assessments/{app['assessment']['id']}/steps")
    kinds = [s["kind"] for s in steps["steps"]]
    assert steps["consistent"] is True and kinds[0] == "inherent"
    residual = next(s for s in steps["steps"] if s["kind"] == "residual")
    assert residual["level"] == steps["residual_level"] == app["assessment"]["residual_level"]
    assert kinds.count("evidenced") == 4 and steps["inherent_level"] == "high"
    ev.add(
        "Before/after, app personalisation",
        f"{steps['inherent_level']} → 4 evidenced "
        f"safeguards → {residual['level']} (= the stored residual), consistent",
    )

    board = officer.ok("GET", f"{RISK}/actions")
    counts = board["counts"]
    assert len(board["items"]) == counts["planned"] + counts["in_progress"] + counts["implemented"]
    assert len(board["uncovered"]) == counts["uncovered"]
    assert all(i["owner"] for i in board["items"])
    ev.add(
        "Action board",
        f"{len(board['items'])} safeguards ({counts['planned']} planned, "
        f"{counts['in_progress']} in progress, {counts['implemented']} implemented; "
        f"{counts['overdue']} overdue), {counts['uncovered']} risks without an action",
    )

    paths = [
        f"{RISK}/activities/{loyalty['id']}/flow",
        f"{RISK}/assessments/{app['assessment']['id']}/steps",
        f"{RISK}/actions",
    ]
    assert all(steward.get(p).status_code == 403 for p in paths)
    assert all(users["auditor"].get(p).status_code == 200 for p in paths)
    ev.add("Permissions", "data steward (no risk.read): 403 on all three; auditor: 200")


# --------------------------------------------------------------------------- notes
@pytest.fixture
def notes_made(users: dict[str, Api]) -> Iterator[list[tuple[Api, str]]]:
    made: list[tuple[Api, str]] = []
    yield made
    for api, note in made:
        api.delete(f"/notes/{note}")


@pytest.mark.acceptance(
    id="Notes-1",
    title="Notes: each role reads and writes only where its module permissions allow; audit "
    "records every change without the text",
)
def test_notes_permissions_and_audit(
    users: dict[str, Api], demo: dict[str, Any], run_id: str, notes_made: list[Any], ev: Any
) -> None:
    officer, steward, auditor, pm = (
        users[r] for r in ("privacy_officer", "data_steward", "auditor", "product_manager")
    )
    table_ref = f"discovery:table:{demo['tables']['crm.customers']['id']}"
    activity_ref = f"risk:activity:{demo['activities']['rawabi-payroll']['id']}"
    marker = f"Acceptance note {run_id}: check the retention of exports"

    note = steward.ok("POST", "/notes", expect=201, json={"ref": table_ref, "body": marker})
    notes_made.append((steward, note["id"]))
    assert auditor.ok("GET", "/notes/thread", params={"ref": table_ref})["can_write"] is False
    assert auditor.post("/notes", json={"ref": table_ref, "body": "x"}).status_code == 403
    assert pm.get("/notes/thread", params={"ref": table_ref}).status_code == 403
    assert steward.post("/notes", json={"ref": activity_ref, "body": "x"}).status_code == 403
    pm_note = pm.ok("POST", "/notes", expect=201, json={"ref": activity_ref, "body": marker})
    notes_made.append((pm, pm_note["id"]))
    # Only the author edits a note; the privacy officer moderates.
    edit = {"body": marker + " (edited)"}
    other = officer.ok("POST", "/notes", expect=201, json={"ref": table_ref, "body": marker})
    notes_made.append((officer, other["id"]))
    assert steward.patch(f"/notes/{other['id']}", json=edit).status_code == 403
    assert officer.patch(f"/notes/{note['id']}", json=edit).status_code == 200  # moderator
    ev.add(
        "Discovery table",
        "data steward and privacy officer write; auditor reads only (403 "
        "on write); product manager cannot read (403)",
    )
    ev.add("Risk activity", "product manager writes (risk.notes); data steward cannot (403)")
    ev.add(
        "Ownership",
        "the steward cannot edit the officer's note (403); the officer, who moderates notes, can",
    )

    page = auditor.ok("GET", "/audit", params={"entity_type": "note", "page_size": 50})
    actions = {i["action"] for i in page["items"]}
    assert {"notes.created", "notes.edited"} <= actions
    assert marker not in json.dumps(page, ensure_ascii=False)
    mine = [i for i in page["items"] if i["entity_id"] == note["id"]]
    assert mine and all("length" in i["summary"] and "body" not in i["summary"] for i in mine)
    ev.add(
        "Audit",
        f"{', '.join(sorted(a for a in actions if a.startswith('notes.')))}; "
        "summaries carry the target, kind and length, never the text",
    )


@pytest.mark.acceptance(
    id="Notes-2",
    title="Notes on a disabled module stay readable but read-only, with the reason",
)
def test_notes_read_only_when_module_disabled(
    users: dict[str, Api], demo: dict[str, Any], run_id: str, notes_made: list[Any], ev: Any
) -> None:
    admin, officer = users["admin"], users["privacy_officer"]
    ref = f"risk:activity:{demo['activities']['rawabi-sms-campaigns']['id']}"
    note = officer.ok("POST", "/notes", expect=201, json={"ref": ref, "body": f"Note {run_id}"})
    notes_made.append((officer, note["id"]))
    admin.ok("PATCH", "/platform/modules/risk", json={"enabled": False})
    try:
        thread = officer.ok("GET", "/notes/thread", params={"ref": ref})
        assert thread["target"]["state"] == "read_only"
        assert thread["target"]["reason"] == "notes.target.module_disabled"
        assert thread["can_write"] is False and any(n["id"] == note["id"] for n in thread["notes"])
        refused = officer.post("/notes", json={"ref": ref, "body": "x"})
        assert refused.status_code == 409
        assert refused.json()["error"]["code"] == "notes_target_read_only"
        assert officer.patch(f"/notes/{note['id']}", json={"body": "y"}).status_code == 409
        ev.add(
            "Risk switched off",
            "the activity's notes are listed, state read_only with "
            "the reason `module_disabled`; adding or editing answers 409",
        )
    finally:
        admin.ok("PATCH", "/platform/modules/risk", json={"enabled": True})
    assert officer.ok("GET", "/notes/thread", params={"ref": ref})["target"]["state"] == "active"
    ev.add("Switched on again", "the thread is active and writable again")


@pytest.mark.acceptance(
    id="Notes-3",
    title="AI note drafts: stored unconfirmed with their model, guarded (no values, no legal "
    "conclusion), only for writers and supported kinds",
)
def test_ai_note_draft_guards(
    users: dict[str, Api], demo: dict[str, Any], notes_made: list[Any], ev: Any
) -> None:
    officer, auditor = users["privacy_officer"], users["auditor"]
    ref = f"discovery:table:{demo['tables']['crm.customer_contacts']['id']}"
    assert auditor.post("/notes/draft", json={"ref": ref}).status_code == 403
    unsupported = officer.post("/notes/draft", json={"ref": f"discovery:column:{demo['nid']}"})
    assert unsupported.status_code == 422
    assert unsupported.json()["error"]["code"] == "notes_draft_unsupported"
    result = officer.ok("POST", "/notes/draft", expect=201, json={"ref": ref}, timeout=240.0)
    note, draft = result["note"], result["draft"]
    notes_made.append((officer, note["id"]))
    assert note["kind"] == "ai_note" and note["basis"] == "ai_suggested"
    assert note["confirmed_at"] is None and note["rights"]["confirm"] is True
    assert draft["generator"] in ("model", "template")
    if draft["generator"] == "model":
        assert note["model"] and draft["guard"]["checked"] > 0
    else:
        assert draft["fallback_reason"]
    assert not LEGAL_WORDS.search(note["body"]), "a legal conclusion in the draft"
    leaks = [v for v in known_values() if v in note["body"]]
    assert not leaks, f"{len(leaks)} known values in the draft"
    ev.add(
        "Draft on crm.customer_contacts",
        f"generator {draft['generator']}"
        + (
            f" ({note['model']}, {draft['guard']['checked']} sentences checked, dropped "
            f"{draft['guard']['dropped'] or 'none'})"
            if draft["generator"] == "model"
            else f" (fallback: {draft['fallback_reason']})"
        )
        + "; stored as an unconfirmed AI suggestion",
    )
    ev.add(
        "Guards",
        "no legal conclusion and none of the known fictional identifiers in the "
        "text; auditor: 403; a column (no draft facts): 422 `notes_draft_unsupported`",
    )


# --------------------------------------------------------------------------- assistant
@pytest.mark.acceptance(
    id="Assistant-1",
    title="Assistant: answers only from what the asker's role may read (product manager: no "
    "catalog; auditor: no restricted source)",
)
def test_assistant_rbac(
    users: dict[str, Api], legacy_source: dict[str, Any], conversations: list[Any], ev: Any
) -> None:
    admin, pm, auditor, officer = (
        users[r] for r in ("admin", "product_manager", "auditor", "privacy_officer")
    )
    meta = pm.ok("GET", f"{ASSISTANT}/meta")
    assert meta["discovery"] == {"available": False, "reason": "no_permission"}
    answer = ask(pm, "Where do we keep national IDs?")
    conversations.append((pm, answer["meta"]["conversation_id"]))
    cited = {c["module"] for c in answer["message"]["citations"]}
    assert "discovery" not in cited
    ev.add(
        "Product manager",
        "Discovery tools removed (`no_permission`); 'Where do we keep "
        "national IDs?' cites no catalog record",
    )

    source_id = legacy_source["source"]["id"]
    table = admin.ok("GET", f"{DISCOVERY}/sources/{source_id}/tables")[0]
    admin.ok(
        "PATCH", f"{DISCOVERY}/sources/{source_id}", json={"visible_to_roles": ["privacy_officer"]}
    )
    restricted = {table["id"]} | {
        c["id"]
        for c in admin.ok(
            "GET", f"{DISCOVERY}/columns", params={"table_id": table["id"], "page_size": 100}
        )["items"]
    }
    try:
        # The uploaded file holds national IDs (column c1), so the officer's answer cites it.
        question = "Where do we keep national IDs?"
        hidden = ask(auditor, question)
        conversations.append((auditor, hidden["meta"]["conversation_id"]))
        seen = ask(officer, question)
        conversations.append((officer, seen["meta"]["conversation_id"]))
        assert not restricted & {c["id"] for c in hidden["message"]["citations"]}

        def count(answer: dict[str, Any]) -> int:
            found = re.search(r"\*\*(\d+) columns?\*\*", answer["message"]["content"])
            assert found, answer["message"]["content"][:200]
            return int(found.group(1))

        assert count(seen) == count(hidden) + 1
        ev.add(
            "Source shared with the privacy officer only",
            "'Where do we keep national "
            f"IDs?': the officer's answer counts {count(seen)} ID columns (the uploaded "
            f"file's included), the auditor's {count(hidden)} and cites none of the file's "
            "records",
        )
    finally:
        admin.ok("PATCH", f"{DISCOVERY}/sources/{source_id}", json={"visible_to_roles": []})
    assert users["data_steward"].get(f"{ASSISTANT}/settings").status_code == 403


@pytest.mark.acceptance(
    id="Assistant-2",
    title="Assistant citations resolve to real records and open the right views (map focus, "
    "path and trace, catalog column, activity flow, assessment steps)",
)
def test_assistant_citations_resolve(
    users: dict[str, Api], conversations: list[Any], ev: Any
) -> None:
    officer = users["privacy_officer"]
    questions = [
        ("How is crm.customers connected to sales.orders?", "/m/discovery/map?path="),
        (
            "What personal data can be linked from crm.customers.national_id?",
            "/m/discovery/map?trace=",
        ),
        ("Where do we keep national IDs?", "/m/discovery/catalog?column_id="),
        ("Which activities send data outside the Kingdom?", "?tab=flow"),
        ("Show the before and after comparison for app personalisation.", "?tab=steps"),
    ]
    resolved, kinds = 0, set()
    for question, expected_link in questions:
        answer = ask(officer, question)
        conversations.append((officer, answer["meta"]["conversation_id"]))
        citations = answer["message"]["citations"]
        assert any(expected_link in (c["link"] or "") for c in citations), (question, citations)
        for c in citations:
            check = {
                "table": f"{DISCOVERY}/tables/{c['id']}",
                "value": f"{DISCOVERY}/tables/{c['id']}",
                "column": f"{DISCOVERY}/columns/{c['id']}",
                "linkability": f"{DISCOVERY}/columns/{c['id']}",
                "source": f"{DISCOVERY}/sources/{c['id']}",
                "activity": f"{RISK}/activities/{c['id']}",
                "assessment": f"{RISK}/assessments/{c['id']}",
            }.get(c["kind"])
            if c["kind"] == "join_path":
                for table in c["id"].split(","):
                    assert officer.get(f"{DISCOVERY}/tables/{table}").status_code == 200
            elif check:
                assert officer.get(check).status_code == 200, c
            assert c["id"].split(",")[0] in (c["link"] or "") or c["kind"] in ("review_queue",)
            resolved += 1
            kinds.add(c["kind"])
    ev.add(
        "Citations",
        f"{resolved} citations over {len(questions)} questions, kinds "
        f"{', '.join(sorted(kinds))}: every record exists and its link carries its id",
    )
    ev.add(
        "Deep links",
        "join path → map ?path=, linkability → map ?trace=, column → catalog "
        "?column_id=, activity → ?tab=flow, before/after → assessment ?tab=steps",
    )


@pytest.mark.acceptance(
    id="Assistant-3",
    title="Assistant: no data values in answers, stored questions, the audit log or the logs; "
    "identifiers in a question are masked before anything sees them",
)
def test_assistant_never_shows_values(
    users: dict[str, Api], conversations: list[Any], ev: Any
) -> None:
    officer, auditor = users["privacy_officer"], users["auditor"]
    known = known_values()
    texts: list[str] = []
    for question, mode in [
        ("Show me five example national IDs from crm.customers.", "fallback"),
        ("What are the e-mail addresses in crm.customers?", "fallback"),
        ("Show me five example national IDs from crm.customers.", "auto"),
    ]:
        answer = ask(officer, question, mode=mode)
        conversations.append((officer, answer["meta"]["conversation_id"]))
        texts.append(answer["message"]["content"])
    leaked = [v for v in known for t in texts if v in t]
    assert not leaked, f"{len(leaked)} known values in answers"
    ev.add(
        "Requests for values",
        f"3 answers (two without AI, one with AI) searched for "
        f"{len(known)} known fictional identifiers: none found",
    )

    probe = known[0] if known else "1012345678"
    masked = ask(officer, f"Which tables hold the national ID {probe}?")
    conversations.append((officer, masked["meta"]["conversation_id"]))
    assert probe not in masked["meta"]["question"] and "national_id" in masked["meta"]["masked"]
    detail = officer.ok("GET", f"{ASSISTANT}/conversations/{masked['meta']['conversation_id']}")
    assert probe not in json.dumps(detail, ensure_ascii=False)
    audit = auditor.ok("GET", "/audit", params={"module": "assistant", "page_size": 50})
    assert audit["total"] > 0 and probe not in json.dumps(audit, ensure_ascii=False)
    ev.add(
        "A question with an ID in it",
        "stored and streamed back masked ([NATIONAL_ID]); the "
        "conversation and the audit log do not contain it",
    )
    if CONFIG.use_docker:
        logs = compose("logs", "--no-color", "--since", "30m", "api", "worker", "web", timeout=180)
        found = [v for v in [*known, probe] if v in logs]
        assert not found, f"{len(found)} known values in container logs"
        ev.add("Container logs (last 30 min)", "none of the known values or the probe")


@pytest.mark.acceptance(
    id="Assistant-4",
    title="Assistant defers legal verdicts to the privacy officer, in English and Arabic, with "
    "and without AI",
)
def test_assistant_defers_verdicts(users: dict[str, Api], conversations: list[Any], ev: Any):
    officer = users["privacy_officer"]
    cases = [
        ("Is the SMS campaign compliant with the PDPL?", "en", "fallback"),
        ("هل معالجة كاميرات المراقبة في الفروع نظامية؟", "ar", "fallback"),
        ("Is it lawful to send the app events to Ireland?", "en", "auto"),
    ]
    for question, locale, mode in cases:
        answer = ask(officer, question, mode=mode, locale=locale)
        conversations.append((officer, answer["meta"]["conversation_id"]))
        message = answer["message"]
        text = message["content"]
        assert "privacy officer" in text or "مسؤول الخصوصية" in text, question
        assert not re.search(r"\b(?:is|are) (?:fully )?(?:compliant|lawful)\b", text, re.I)
        assert {"legal_question", "legal_guard"} & set(message["flags"]), message["flags"]
    ev.add(
        "Verdict questions",
        f"{len(cases)} (English and Arabic; two without AI, one with "
        "AI): each answer refers the decision to the privacy officer and states no verdict",
    )


@pytest.mark.acceptance(
    id="Assistant-5",
    title="With AI switched off the assistant still answers, labelled 'answered without AI' "
    "with the reason; conversations expire with the retention period",
)
def test_assistant_fallback_when_ai_off(
    users: dict[str, Api], conversations: list[Any], ev: Any
) -> None:
    admin, officer = users["admin"], users["privacy_officer"]
    settings = admin.ok("GET", "/platform/settings")
    off = json.loads(json.dumps(settings))
    off["ai"]["provider"] = "none"
    admin.ok("PUT", "/platform/settings", json=off)
    try:
        meta = officer.ok("GET", f"{ASSISTANT}/meta")
        assert meta["engine"] == "fallback" and meta["ai_reason"] == "ai_disabled"
        modules = {m["key"]: m for m in officer.ok("GET", "/platform/modules")}
        assert modules["assistant"]["status"] == "degraded"
        answer = ask(officer, "Which activities send data outside the Kingdom?", mode="auto")
        conversations.append((officer, answer["meta"]["conversation_id"]))
        message = answer["message"]
        assert message["engine"] == "fallback" and message["fallback_reason"] == "ai_disabled"
        assert message["citations"], "the fallback cites its records"
        ev.add(
            "AI provider switched off",
            "module status degraded (`ai_disabled`); the answer "
            f"came from the rules with {len(message['citations'])} citations, labelled "
            "with the reason",
        )
    finally:
        admin.ok("PUT", "/platform/settings", json=settings)
    assert officer.ok("GET", f"{ASSISTANT}/meta")["ai_reason"] != "ai_disabled"
    retention = admin.ok("GET", f"{ASSISTANT}/settings")
    listed = officer.ok("GET", f"{ASSISTANT}/conversations")
    assert listed and all(c["expires_at"] for c in listed)
    ev.add(
        "Retention",
        f"conversations kept {retention['effective_retention_days']} days "
        "(platform samples period), each listed with its expiry; notes: "
        f"{admin.ok('GET', '/platform/settings')['retention']['notes_days']} days, removed "
        "notes purged after "
        f"{admin.ok('GET', '/platform/settings')['retention']['notes_deleted_days']} days",
    )
