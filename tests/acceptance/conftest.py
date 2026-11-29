"""Fixtures and the run report for the acceptance suite.

Run from the repository root against the running stack (`docker compose up -d`, demo seeded),
on a disposable copy of its database so the demo stays clean (`on_copy.py`):

    uv run --project tests/acceptance python tests/acceptance/on_copy.py \
        -v --report docs/acceptance-report.md

`pytest tests/acceptance` directly runs on the demo database itself and leaves its records there.
"""

from __future__ import annotations

import base64
import os
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import report
from support import CONFIG, Api, git_commit, legacy_csv, wait_until

ROLES = ("admin", "privacy_officer", "data_steward", "product_manager", "auditor")
DISCOVERY = "/m/discovery"


# --------------------------------------------------------------------------- options and report
def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--report", default=None, help="write the Markdown run report to this path")
    parser.addoption("--keep", action="store_true", help="keep the run's test source")


@dataclass
class Outcome:
    nodeid: str
    ref: str
    title: str
    outcome: str = "not run"
    seconds: float = 0.0
    evidence: list[tuple[str, str]] = field(default_factory=list)
    failure: str = ""


RESULTS: dict[str, Outcome] = {}
RUN: dict[str, Any] = {}


def pytest_sessionstart(session: pytest.Session) -> None:
    RUN["started"] = datetime.now(UTC)
    RUN["commit"] = git_commit()
    RUN["stack_commit"] = os.environ.get("MIZAN_STACK_COMMIT", "")
    RUN["database"] = os.environ.get("MIZAN_ACCEPTANCE_DATABASE", "")
    RUN["base_url"] = CONFIG.base_url


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Iterator[None]:
    outcome = yield
    rep = outcome.get_result()
    marker = item.get_closest_marker("acceptance")
    if marker is None:
        return
    entry = RESULTS.setdefault(
        item.nodeid,
        Outcome(item.nodeid, marker.kwargs["id"], marker.kwargs["title"]),
    )
    entry.evidence = getattr(item, "evidence", entry.evidence)
    if rep.when == "call" or (rep.when == "setup" and rep.outcome != "passed"):
        entry.outcome = rep.outcome
        entry.seconds += rep.duration
        if rep.failed:
            entry.failure = report.short_failure(str(rep.longrepr))
    elif rep.when == "teardown" and rep.failed and entry.outcome == "passed":
        entry.outcome = "failed"
        entry.failure = report.short_failure(str(rep.longrepr))


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    target = session.config.getoption("--report")
    if not target:
        return
    RUN["finished"] = datetime.now(UTC)
    path = Path(target)
    if not path.is_absolute():
        path = Path(session.config.invocation_params.dir) / path
    path.write_text(report.render(RUN, list(RESULTS.values())), encoding="utf-8")


# --------------------------------------------------------------------------- fixtures
class Evidence(list[tuple[str, str]]):
    def add(self, label: str, value: Any) -> None:
        self.append((label, str(value)))


@pytest.fixture
def ev(request: pytest.FixtureRequest) -> Evidence:
    """Evidence for the run report: short, value-free facts (ids, states, counts)."""
    evidence = Evidence()
    request.node.evidence = evidence
    return evidence


@pytest.fixture(scope="session")
def run_id() -> str:
    return datetime.now(UTC).strftime("%m%d%H%M%S")


@pytest.fixture(scope="session")
def users() -> Iterator[dict[str, Api]]:
    clients = {role: Api(role if role != "admin" else CONFIG.admin_username) for role in ROLES}
    RUN["platform"] = clients["admin"].ok("GET", "/platform/info")
    RUN["ai"] = clients["admin"].ok("GET", "/ai/status")
    yield clients
    for client in clients.values():
        client.close()


@pytest.fixture(scope="session")
def keep(request: pytest.FixtureRequest) -> bool:
    return bool(request.config.getoption("--keep"))


def scan_and_wait(steward: Api, source_id: str, timeout: float = 240.0) -> dict[str, Any]:
    """Start a scan (the worker runs it as a job) and wait for its final state."""
    scan = steward.ok("POST", f"{DISCOVERY}/sources/{source_id}/scans", expect=202)

    def finished() -> dict[str, Any] | None:
        current: dict[str, Any] = steward.ok("GET", f"{DISCOVERY}/scans/{scan['id']}")
        return current if current["status"] in ("succeeded", "failed") else None

    done = wait_until(finished, timeout=timeout, what=f"scan {scan['id']}")
    assert done["status"] == "succeeded", f"scan failed: {done.get('error')}"
    return done


def upload(steward: Api, source_id: str, filename: str, text: str) -> None:
    steward.ok(
        "POST",
        f"{DISCOVERY}/sources/{source_id}/upload",
        json={"filename": filename, "content_base64": base64.b64encode(text.encode()).decode()},
    )


def columns_by_name(api: Api, source_id: str) -> dict[str, dict[str, Any]]:
    page = api.ok("GET", f"{DISCOVERY}/columns", params={"source_id": source_id, "page_size": 100})
    return {c["column_name"]: c for c in page["items"]}


@pytest.fixture(scope="session")
def legacy_source(users: dict[str, Api], run_id: str, keep: bool) -> Iterator[dict[str, Any]]:
    """A legacy spreadsheet the data steward registers, uploads and scans through the worker.

    Fictional values; a new file name per run, so correction memory starts empty for it.
    """
    steward = users["data_steward"]
    filename, text, values = legacy_csv(run_id)
    source = steward.ok(
        "POST",
        f"{DISCOVERY}/sources",
        expect=201,
        json={
            "name": f"Acceptance legacy export {run_id}",
            "kind": "file",
            "owner": "Data office (acceptance run)",
            "business_description": "Fictional legacy export with cryptic and misleading names.",
            "access_limits": "Data office only; results shared with the privacy officer.",
        },
    )
    upload(steward, source["id"], filename, text)
    started = time.monotonic()
    scan = scan_and_wait(steward, source["id"])
    state = {
        "source": source,
        "filename": filename,
        "text": text,
        "values": values,
        "first_scan": scan,
        "scan_seconds": round(time.monotonic() - started, 1),
    }
    yield state
    if not keep:
        steward.delete(f"{DISCOVERY}/sources/{source['id']}")
