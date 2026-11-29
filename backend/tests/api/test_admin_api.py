"""User and role administration endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import PASSWORD, UserFactory, login

USER_KEYS = {
    "id",
    "username",
    "display_name",
    "email",
    "roles",
    "is_active",
    "last_login_at",
    "created_at",
}


def new_user(client: TestClient, **overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "username": "Fatimah.A",
        "display_name": "Fatimah",
        "email": "fatimah@example.test",
        "roles": ["data_steward"],
        "password": "a-long-enough-password",
    }
    body.update(overrides)
    response = client.post("/api/admin/users", json=body)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def test_create_list_and_search_users(admin_client: TestClient) -> None:
    created = new_user(admin_client)
    assert set(created) == USER_KEYS
    assert created["username"] == "fatimah.a"
    assert created["roles"] == ["data_steward"]

    page = admin_client.get("/api/admin/users", params={"page_size": 1}).json()
    assert set(page) == {"items", "total", "page", "page_size"}
    assert (page["total"], page["page"], page["page_size"], len(page["items"])) == (2, 1, 1, 1)
    found = admin_client.get("/api/admin/users", params={"q": "FATIMAH"}).json()
    assert [u["username"] for u in found["items"]] == ["fatimah.a"]
    assert admin_client.get("/api/admin/users", params={"page_size": 500}).status_code == 422


def test_create_user_validation(admin_client: TestClient) -> None:
    new_user(admin_client)
    duplicate = admin_client.post(
        "/api/admin/users",
        json={"username": "fatimah.a", "display_name": "x", "roles": [], "password": "x" * 20},
    )
    assert (duplicate.status_code, duplicate.json()["error"]["code"]) == (409, "username_taken")
    unknown = admin_client.post(
        "/api/admin/users",
        json={"username": "other", "display_name": "x", "roles": ["wizard"], "password": "x" * 20},
    )
    assert unknown.json()["error"] == {
        "code": "unknown_role",
        "message_key": "errors.unknown_role",
        "params": {"roles": "wizard"},
        "details": None,
    }
    weak = admin_client.post(
        "/api/admin/users",
        json={"username": "other", "display_name": "x", "roles": [], "password": "short"},
    )
    assert weak.json()["error"]["code"] == "weak_password"
    for bad in ({"username": "a b"}, {"email": "not-an-email"}):
        body = {"username": "valid", "display_name": "x", "roles": [], "password": "x" * 20, **bad}
        assert admin_client.post("/api/admin/users", json=body).status_code == 422


def test_update_user_roles_and_deactivate(admin_client: TestClient, client: TestClient) -> None:
    created = new_user(admin_client)
    url = f"/api/admin/users/{created['id']}"
    updated = admin_client.patch(url, json={"roles": ["auditor"], "email": None}).json()
    assert (updated["roles"], updated["email"]) == (["auditor"], None)
    events = admin_client.get("/api/audit", params={"action": "user.updated"}).json()["items"]
    assert events[0]["summary"]["roles"] == {"before": ["data_steward"], "after": ["auditor"]}

    deactivated = admin_client.patch(url, json={"is_active": False}).json()
    assert deactivated["is_active"] is False
    assert (
        admin_client.patch(
            "/api/admin/users/00000000-0000-0000-0000-000000000000", json={}
        ).status_code
        == 404
    )


def test_last_admin_cannot_be_removed(admin_client: TestClient) -> None:
    me = admin_client.get("/api/auth/me").json()
    for change in ({"roles": ["auditor"]}, {"is_active": False}):
        response = admin_client.patch(f"/api/admin/users/{me['id']}", json=change)
        assert (response.status_code, response.json()["error"]["code"]) == (409, "last_admin")
    assert admin_client.get("/api/auth/me").json()["roles"] == ["admin"]


def test_reset_password(
    admin_client: TestClient, client: TestClient, make_user: UserFactory
) -> None:
    user = make_user("khalid", "auditor")
    temporary = admin_client.post(f"/api/admin/users/{user.id}/reset-password").json()
    assert set(temporary) == {"temporary_password"}
    assert len(temporary["temporary_password"]) >= 12
    other = TestClient(client.app, headers={"X-Requested-With": "mizan"})
    rejected = other.post("/api/auth/login", json={"username": "khalid", "password": PASSWORD})
    assert rejected.status_code == 401
    login(other, "khalid", temporary["temporary_password"])


def test_users_admin_requires_permission(client: TestClient, make_user: UserFactory) -> None:
    make_user("aud", "auditor")
    login(client, "aud")
    assert client.get("/api/admin/users").status_code == 403
    assert client.get("/api/admin/roles").status_code == 403


def test_roles_and_permissions(admin_client: TestClient) -> None:
    roles = {r["key"]: r for r in admin_client.get("/api/admin/roles").json()}
    assert set(roles) == {"admin", "privacy_officer", "data_steward", "product_manager", "auditor"}
    assert set(roles["auditor"]) == {"key", "name", "description", "permissions", "is_system"}
    assert roles["auditor"]["name"] == {"en": "Auditor", "ar": "المدقق"}
    assert roles["admin"]["is_system"] is True

    permissions = admin_client.get("/api/admin/permissions").json()
    modules = {p["key"]: p["module"] for p in permissions}
    assert modules["audit.read"] == "core"
    assert modules["discovery.scan"] == "discovery"
    assert modules["risk.approve"] == "risk"
    assert all(set(p["name"]) == {"en", "ar"} for p in permissions)

    updated = admin_client.put(
        "/api/admin/roles/auditor/permissions", json={"permissions": ["audit.read", "risk.read"]}
    )
    assert updated.status_code == 200
    assert updated.json()["permissions"] == ["audit.read", "risk.read"]
    change = admin_client.get("/api/audit", params={"entity_type": "role"}).json()["items"][0]
    assert change["summary"]["revoked"] == ["assistant.use", "discovery.read"]


def test_role_edit_errors(admin_client: TestClient) -> None:
    immutable = admin_client.put("/api/admin/roles/admin/permissions", json={"permissions": []})
    assert (immutable.status_code, immutable.json()["error"]["code"]) == (409, "role_immutable")
    unknown = admin_client.put(
        "/api/admin/roles/auditor/permissions", json={"permissions": ["made.up"]}
    )
    assert unknown.json()["error"]["code"] == "unknown_permission"
    missing = admin_client.put("/api/admin/roles/ghost/permissions", json={"permissions": []})
    assert missing.status_code == 404


def test_permission_changes_apply_to_existing_sessions(
    admin_client: TestClient, client: TestClient, make_user: UserFactory
) -> None:
    make_user("ahmad", "auditor")
    session = TestClient(client.app, headers={"X-Requested-With": "mizan"})
    login(session, "ahmad")
    assert session.get("/api/audit").status_code == 200
    admin_client.put("/api/admin/roles/auditor/permissions", json={"permissions": []})
    assert session.get("/api/audit").status_code == 403
