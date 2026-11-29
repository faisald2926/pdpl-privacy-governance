"""Platform security and privacy, checked on the running platform: least privilege, an audit trail
that verifies, no raw sample values in API answers or logs, and defined retention."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from support import CONFIG, Api, compose, target_values

ZERO = "00000000-0000-0000-0000-000000000000"


# --------------------------------------------------------------------------- least privilege
@pytest.mark.acceptance(
    id="Platform-1",
    title="Least privilege: each role gets only what it needs; the auditor reads but cannot "
    "change anything",
)
def test_least_privilege(users: dict[str, Api], ev: Any) -> None:
    auditor = users["auditor"]
    reads = [
        "/platform/dashboard",
        "/m/discovery/overview",
        "/m/risk/overview",
        "/audit?page_size=1",
    ]
    for path in reads:
        assert auditor.get(path).status_code == 200, path
    writes = [
        ("POST", "/m/discovery/sources", {"name": "xyz", "kind": "file"}),
        ("POST", f"/m/discovery/columns/{ZERO}/correct", {"type_key": "email", "reason": "abc"}),
        ("POST", "/m/risk/activities", {"name": {"en": "x", "ar": "x"}, "owner": "x"}),
        ("POST", f"/m/risk/assessments/{ZERO}/approve", {"version": 1}),
        ("POST", "/admin/users", {"username": "x"}),
        ("PUT", "/platform/settings", {}),
        ("PATCH", "/platform/modules/risk", {"enabled": False}),
    ]
    for method, path, body in writes:
        status = auditor.request(method, path, json=body).status_code
        assert status == 403, f"auditor {method} {path} -> {status}"
    ev.add(
        "Auditor", f"{len(reads)} read endpoints answered 200; {len(writes)} writes answered 403"
    )

    denied = {
        "product_manager": [("GET", "/m/discovery/sources"), ("GET", "/audit")],
        "data_steward": [("GET", "/m/risk/overview"), ("GET", "/audit")],
        "privacy_officer": [("GET", "/admin/users"), ("POST", "/m/discovery/sources")],
    }
    for role, calls in denied.items():
        for method, path in calls:
            body = {"name": "xyz", "kind": "file"} if method == "POST" else None
            status = users[role].request(method, path, json=body).status_code
            assert status == 403, f"{role} {method} {path} -> {status}"
    ev.add(
        "Other roles",
        "product manager: no catalog or audit-log access; data steward: no risk or audit-log "
        "access; privacy officer: no user administration, cannot register sources (HTTP 403)",
    )
    # State changes need the anti-CSRF header; anonymous calls are refused.
    with httpx.Client(base_url=f"{CONFIG.base_url}/api", cookies=auditor.http.cookies) as bare:
        assert bare.patch("/auth/me", json={"theme": "dark"}).status_code == 403
    assert httpx.get(f"{CONFIG.base_url}/api/m/risk/overview").status_code == 401
    ev.add("Without the X-Requested-With header / without a session", "HTTP 403 / HTTP 401")

    # The demo company database is read through a read-only role, checked by the connector.
    steward = users["data_steward"]
    sources = steward.ok("GET", "/m/discovery/sources")
    check = next(s for s in sources if s["name"] == "Rawabi Retail")["connection_check"]
    assert check["read_only"] is True and check["can_write"] is False
    ev.add("Rawabi Retail connection", "read-only session; the role has no write privilege")
    if CONFIG.use_docker:
        superuser = compose(
            "exec",
            "-T",
            "db",
            "psql",
            "-U",
            "postgres",
            "-d",
            "postgres",
            "-tAc",
            "select rolsuper from pg_roles where rolname = "
            "(select pg_get_userbyid(datdba) from pg_database where datname = 'governance')",
        ).strip()
        assert superuser == "f", "the platform's database role must not be a superuser"
        ev.add("Platform database role", "owns the platform database; not a superuser")


# --------------------------------------------------------------------------- audit
@pytest.mark.acceptance(
    id="Platform-2",
    title="Changes and reviews are logged in a hash-chained audit trail that verifies",
)
def test_audit_chain_verifies(users: dict[str, Api], ev: Any) -> None:
    auditor = users["auditor"]
    result = auditor.ok("GET", "/audit/verify")
    assert result["valid"] is True and result["checked"] > 0 and result["first_broken_id"] is None
    modules: dict[str, tuple[int, set[str]]] = {}
    for key in ("discovery", "risk"):
        page = auditor.ok("GET", "/audit", params={"module": key, "page_size": 100})
        assert page["total"] > 0, f"no audited action from {key}"
        modules[key] = (page["total"], {item["action"] for item in page["items"]})
    ev.add("Chain", f"valid; {result['checked']} events re-hashed; first broken: none")
    ev.add(
        "Audited per module",
        "; ".join(
            f"{m}: {n} events ({', '.join(sorted(a)[:3])}, ...)" for m, (n, a) in modules.items()
        ),
    )


# --------------------------------------------------------------------------- no raw values
def _known_values(legacy: dict[str, Any]) -> dict[str, list[str]]:
    known: dict[str, list[str]] = {}
    if CONFIG.use_docker:
        queries = {
            "national IDs, legacy.tmp_import_2019.col_04": "select col_04 from "
            "legacy.tmp_import_2019 where col_04 is not null limit 15",
            "national IDs, crm.customers": "select national_id from crm.customers "
            "where national_id is not null limit 15",
            "e-mails, crm.customers": "select email from crm.customers where email like '%@%' "
            "limit 15",
            "mobiles, crm.customers": "select mobile from crm.customers "
            "where length(mobile) >= 9 limit 15",
            "card numbers, legacy.pos_card_log.fld_a2": "select fld_a2 from legacy.pos_card_log "
            "where fld_a2 is not null limit 15",
            "national IDs, sales.returns.ref_code": "select ref_code from sales.returns "
            "where ref_code is not null limit 15",
        }
        for label, sql in queries.items():
            known[label] = [v for v in target_values(sql) if len(v) >= 8]
    values = legacy["values"]
    known["uploaded national IDs (this run)"] = list(values["c1"])[:20]
    known["uploaded mobiles (this run)"] = list(values["c2"])[:20]
    known["uploaded e-mails (this run)"] = list(values["ref_no"])[:20]
    return known


def _leaks(text: str, known: dict[str, list[str]]) -> list[str]:
    """Labels and counts (never the values) of known values found in `text`."""
    return [
        f"{label}: {sum(v in text for v in values)}"
        for label, values in known.items()
        if any(v in text for v in values)
    ]


@pytest.mark.acceptance(
    id="Platform-3",
    title="No raw sample values in API answers or container logs (known fictional IDs, "
    "e-mails, phones and card numbers are searched for)",
)
def test_no_raw_values_in_api_or_logs(
    users: dict[str, Api], legacy_source: dict[str, Any], ev: Any
) -> None:
    officer, steward = users["privacy_officer"], users["data_steward"]
    known = _known_values(legacy_source)
    total = sum(len(v) for v in known.values())
    assert total >= 50, "not enough known values to search for"
    assert _leaks(legacy_source["text"], known), "self-check: the search finds the uploaded values"
    sources = steward.ok("GET", "/m/discovery/sources")
    rawabi = next(s for s in sources if s["name"] == "Rawabi Retail")
    texts: dict[str, str] = {}
    for source_id in (rawabi["id"], legacy_source["source"]["id"]):
        for path in ("export.json", "export.csv", "report", "quality", "review", "overview"):
            response = steward.get(f"/m/discovery/{path}", params={"source_id": source_id})
            assert response.status_code == 200, path
            texts[f"{path} {source_id[:8]}"] = response.text
        page = steward.ok(
            "GET", "/m/discovery/columns", params={"source_id": source_id, "page_size": 100}
        )
        for column in page["items"]:
            texts[f"column {column['id']}"] = steward.get(
                f"/m/discovery/columns/{column['id']}"
            ).text
        for table in steward.ok("GET", f"/m/discovery/sources/{source_id}/tables"):
            texts[f"table {table['id']}"] = steward.get(f"/m/discovery/tables/{table['id']}").text
    texts["risk catalog picker"] = (
        users["product_manager"]
        .get("/m/risk/catalog/elements", params={"personal_only": False})
        .text
    )
    texts["audit"] = users["auditor"].get("/audit", params={"page_size": 100}).text
    texts["dashboard"] = officer.get("/platform/dashboard").text
    found = {name: _leaks(text, known) for name, text in texts.items()}
    found = {name: labels for name, labels in found.items() if labels}
    assert not found, f"raw values found in API answers: {found}"
    ev.add(
        "API answers searched",
        f"{len(texts)} responses (catalog exports CSV and JSON, catalog report, quality, review, "
        f"every column and table detail of both sources, the risk catalog picker, "
        f"audit, dashboard) for {total} known values in {len(known)} sets: none found",
    )
    if CONFIG.use_docker:
        logs = compose("logs", "--no-color", "api", "worker", "web", timeout=180)
        leaks = _leaks(logs, known)
        assert not leaks, f"raw values found in container logs: {leaks}"
        ev.add(
            "Container logs searched",
            f"api, worker and web since start ({len(logs.splitlines())} lines): none found",
        )


# --------------------------------------------------------------------------- retention
@pytest.mark.acceptance(
    id="Platform-4",
    title="Retention and destruction are defined: sample and audit periods are set, a purge job "
    "runs, and uploads are deleted after scanning",
)
def test_retention_is_configured(
    users: dict[str, Api], legacy_source: dict[str, Any], ev: Any
) -> None:
    admin, steward = users["admin"], users["data_steward"]
    retention = admin.ok("GET", "/platform/settings")["retention"]
    assert retention["samples_days"] > 0 and retention["audit_days"] >= retention["samples_days"]
    jobs = admin.ok("GET", "/jobs", params={"kind": "retention.purge"})
    assert jobs["total"] >= 1
    latest = jobs["items"][0]
    assert latest["status"] in ("queued", "running", "succeeded", "retrying")
    ev.add(
        "Settings",
        f"masked samples and job payloads: {retention['samples_days']} days; audit: "
        f"{retention['audit_days']} days",
    )
    ev.add("Purge job", f"`retention.purge` {latest['status']} ({latest['updated_at'][:16]}Z)")
    source = steward.ok("GET", f"/m/discovery/sources/{legacy_source['source']['id']}")
    assert source["file"]["pending_scan"] is False
    ev.add("Uploaded file", "deleted after its scan; only metadata and masked samples remain")
