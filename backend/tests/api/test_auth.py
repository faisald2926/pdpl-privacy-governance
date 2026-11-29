"""Login, session cookie, profile, logout, lockout and the CSRF header rule."""

from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.audit import AuditEvent
from app.core.db import utcnow
from app.core.security.models import User
from tests.conftest import PASSWORD, UserFactory, login


def assert_error(response: object, status: int, code: str) -> dict[str, object]:
    assert response.status_code == status, response.text  # type: ignore[attr-defined]
    error = response.json()["error"]  # type: ignore[attr-defined]
    assert error["code"] == code
    assert error["message_key"] == f"errors.{code}"
    assert set(error) == {"code", "message_key", "params", "details"}
    return error  # type: ignore[no-any-return]


def test_login_sets_a_strict_httponly_cookie(client: TestClient, make_user: UserFactory) -> None:
    make_user("sara", "privacy_officer")
    response = client.post("/api/auth/login", json={"username": " Sara ", "password": PASSWORD})
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("mizan_session=")
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Max-Age=28800" in cookie
    user = response.json()["user"]
    assert user["username"] == "sara"
    assert user["roles"] == ["privacy_officer"]
    assert "audit.read" in user["permissions"]
    assert (user["locale"], user["theme"]) == ("ar", "system")


def test_me_patch_and_logout(client: TestClient, make_user: UserFactory) -> None:
    make_user("omar", "auditor")
    assert_error(client.get("/api/auth/me"), 401, "not_authenticated")
    login(client, "omar")
    me = client.get("/api/auth/me").json()
    assert set(me) == {
        "id",
        "username",
        "display_name",
        "email",
        "roles",
        "permissions",
        "locale",
        "theme",
    }

    patched = client.patch(
        "/api/auth/me", json={"locale": "en", "theme": "dark", "display_name": " Omar "}
    )
    assert patched.status_code == 200
    assert (patched.json()["locale"], patched.json()["theme"]) == ("en", "dark")
    assert patched.json()["display_name"] == "Omar"
    assert_error(client.patch("/api/auth/me", json={"locale": "fr"}), 422, "validation_error")

    assert client.post("/api/auth/logout").status_code == 204
    assert_error(client.get("/api/auth/me"), 401, "not_authenticated")


def test_revoked_session_token_is_rejected(client: TestClient, make_user: UserFactory) -> None:
    make_user("huda", "auditor")
    login(client, "huda")
    token = client.cookies.get("mizan_session")
    assert client.post("/api/auth/logout").status_code == 204
    client.cookies.set("mizan_session", token or "")
    assert_error(client.get("/api/auth/me"), 401, "session_expired")
    client.cookies.set("mizan_session", "not-a-jwt")
    assert_error(client.get("/api/auth/me"), 401, "session_expired")


def test_bad_credentials(client: TestClient, make_user: UserFactory) -> None:
    make_user("ali", "auditor")
    make_user("gone", "auditor", active=False)
    for body in (
        {"username": "ali", "password": "wrong-password"},
        {"username": "nobody", "password": PASSWORD},
        {"username": "gone", "password": PASSWORD},
    ):
        assert_error(client.post("/api/auth/login", json=body), 401, "invalid_credentials")


def test_lockout_after_five_failures(
    client: TestClient, make_user: UserFactory, seeded: Session
) -> None:
    make_user("nora", "auditor")
    bad = {"username": "nora", "password": "wrong-password"}
    for _ in range(4):
        assert_error(client.post("/api/auth/login", json=bad), 401, "invalid_credentials")
    error = assert_error(client.post("/api/auth/login", json=bad), 423, "account_locked")
    assert error["params"] == {"minutes": 15}
    # Even the right password is refused while locked.
    locked = client.post("/api/auth/login", json={"username": "nora", "password": PASSWORD})
    assert_error(locked, 423, "account_locked")
    assert int(locked.headers["retry-after"]) > 0

    actions = list(seeded.scalars(select(AuditEvent.action).order_by(AuditEvent.seq)))
    assert actions.count("auth.login_failed") == 5
    assert "auth.account_locked" in actions

    # When the lock expires the user can log in again and the counter is reset.
    seeded.execute(
        update(User)
        .where(User.username == "nora")
        .values(locked_until=utcnow() - timedelta(seconds=1))
    )
    seeded.commit()
    login(client, "nora")
    seeded.expire_all()
    nora = seeded.scalars(select(User).where(User.username == "nora")).one()
    assert (nora.failed_login_count, nora.locked_until) == (0, None)


def test_mutations_require_the_csrf_header(app: object, make_user: UserFactory) -> None:
    make_user("lina", "auditor")
    bare = TestClient(app)  # type: ignore[arg-type]
    body = {"username": "lina", "password": PASSWORD}
    assert_error(bare.post("/api/auth/login", json=body), 403, "csrf_header_missing")
    assert_error(
        bare.post("/api/auth/login", json=body, headers={"X-Requested-With": "XMLHttpRequest"}),
        403,
        "csrf_header_missing",
    )
    logged_in = bare.post("/api/auth/login", json=body, headers={"X-Requested-With": "mizan"})
    assert logged_in.status_code == 200
    assert bare.get("/api/auth/me").status_code == 200  # reads need no header
    assert_error(bare.patch("/api/auth/me", json={"locale": "en"}), 403, "csrf_header_missing")
    assert_error(bare.post("/api/auth/logout"), 403, "csrf_header_missing")


def test_change_password(client: TestClient, make_user: UserFactory) -> None:
    make_user("reem", "auditor")
    login(client, "reem")
    url = "/api/auth/change-password"
    assert_error(
        client.post(url, json={"current_password": "nope-nope-nope", "new_password": "x" * 20}),
        400,
        "invalid_current_password",
    )
    error = assert_error(
        client.post(url, json={"current_password": PASSWORD, "new_password": "short"}),
        422,
        "weak_password",
    )
    assert error["params"]["min_length"] == 12  # type: ignore[index]
    assert_error(
        client.post(url, json={"current_password": PASSWORD, "new_password": PASSWORD}),
        422,
        "password_unchanged",
    )
    assert (
        client.post(
            url, json={"current_password": PASSWORD, "new_password": "a-brand-new-passphrase"}
        ).status_code
        == 204
    )
    assert client.get("/api/auth/me").status_code == 200  # current session survives
    client.post("/api/auth/logout")
    login(client, "reem", "a-brand-new-passphrase")


def test_responses_carry_request_id_and_security_headers(client: TestClient) -> None:
    response = client.get("/api/platform/info", headers={"X-Request-ID": "req-123"})
    assert response.headers["x-request-id"] == "req-123"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"
    generated = client.get("/api/platform/info", headers={"X-Request-ID": "bad id with spaces"})
    assert len(generated.headers["x-request-id"]) == 32


def test_unknown_route_uses_the_envelope(client: TestClient) -> None:
    assert_error(client.get("/api/does-not-exist"), 404, "not_found")


def test_validation_errors_do_not_echo_input(client: TestClient) -> None:
    response = client.post("/api/auth/login", json={"username": "x", "password": ""})
    error = assert_error(response, 422, "validation_error")
    assert error["details"]
    assert "input" not in error["details"][0]  # type: ignore[index]
