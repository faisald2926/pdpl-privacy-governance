"""Every module and notes route needs a session, and every module route a permission.

A sweep over the real app's routes (all discovered modules): anonymous calls answer 401; a
signed-in user without any role gets 403 from every module route before the handler runs (path
ids are random UUIDs, required query parameters are left out on purpose), and reads nothing
from the notes API.
"""

from __future__ import annotations

import re
import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.conftest import CSRF, UserFactory, login

# Routes that need a session but no module permission (who may do what is decided per object).
NOTES_PREFIX = "/api/notes"


def _routes(app: FastAPI, prefix: str) -> list[tuple[str, str]]:
    """(method, path) of every route under `prefix`, from the app's OpenAPI description (which
    lists the routes of included routers too); path ids become random UUIDs."""
    found = []
    for template, operations in app.openapi()["paths"].items():
        if template.startswith(prefix):
            path = re.sub(r"\{[^}]+\}", lambda _: str(uuid.uuid4()), template)
            found += [(method.upper(), path) for method in sorted(operations)]
    return found


def test_module_routes_need_a_session_and_a_permission(
    app: FastAPI, make_user: UserFactory
) -> None:
    routes = _routes(app, "/api/m/")
    keys = {path.split("/")[3] for _, path in routes}
    assert {"discovery", "risk", "assistant"} <= keys
    anonymous = TestClient(app, headers=CSRF)
    for method, path in routes:
        status = anonymous.request(method, path, json={}).status_code
        assert status == 401, f"anonymous {method} {path} -> {status}"
    make_user("nobody")  # signed in, no role, no permission
    client = login(TestClient(app, headers=CSRF), "nobody")
    for method, path in routes:
        status = client.request(method, path, json={}).status_code
        assert status == 403, f"no-permission {method} {path} -> {status}"
    assert len(routes) > 60


def test_notes_routes_need_a_session_and_show_nothing_without_permissions(
    app: FastAPI, make_user: UserFactory
) -> None:
    routes = _routes(app, NOTES_PREFIX)
    assert len(routes) >= 12
    anonymous = TestClient(app, headers=CSRF)
    for method, path in routes:
        status = anonymous.request(method, path, json={}).status_code
        assert status == 401, f"anonymous {method} {path} -> {status}"
    make_user("nobody")
    client = login(TestClient(app, headers=CSRF), "nobody")
    assert client.get(f"{NOTES_PREFIX}").json()["total"] == 0
    targets = client.get(f"{NOTES_PREFIX}/targets").json()
    assert targets
    assert not any(t["can_read"] or t["can_write"] for t in targets)
    ref = f"discovery:table:{uuid.uuid4()}"
    assert client.get(f"{NOTES_PREFIX}/thread", params={"ref": ref}).status_code == 403
    assert client.post(NOTES_PREFIX, json={"ref": ref, "body": "x"}).status_code == 403
    assert client.post(f"{NOTES_PREFIX}/draft", json={"ref": ref}).status_code == 403
