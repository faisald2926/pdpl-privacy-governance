"""GET/PATCH /api/platform/modules and module router guarding."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.db import Database
from app.core.registry import ModuleRegistry, discover_modules
from app.main import create_app
from tests.conftest import CSRF, UserFactory, fake_app, login, make_settings

MODULE_INFO_KEYS = {
    "key",
    "name",
    "description",
    "order",
    "enabled",
    "status",
    "reason",
    "setup_route",
    "consumes",
    "can_access",
}


def test_two_modules_report_their_state(admin_client: TestClient) -> None:
    modules = admin_client.get("/api/platform/modules").json()
    assert [m["key"] for m in modules] == ["discovery", "risk", "assistant"]
    assert [m["order"] for m in modules] == [1, 2, 3]
    for info in modules:
        assert set(info) == MODULE_INFO_KEYS
        # Each module reports its own state; a built module may be ready or degraded.
        assert info["status"] in ("ready", "needs_setup", "degraded")
        assert info["enabled"] is True
        if info["reason"] is not None:
            assert info["reason"]["key"].startswith(f"{info['key']}.status.")
        assert info["name"]["ar"]
        assert info["name"]["en"]
        assert info["can_access"] is True
    risk = modules[1]
    registry = ModuleRegistry(discover_modules())
    assert risk["consumes"] == [
        {
            "capability": "catalog.query",
            "available": "catalog.query" in registry.get("discovery").provides,  # type: ignore[union-attr]
        }
    ]


def test_can_access_follows_permissions(client: TestClient, make_user: UserFactory) -> None:
    make_user("steward", "data_steward")
    login(client, "steward")
    access = {m["key"]: m["can_access"] for m in client.get("/api/platform/modules").json()}
    assert access == {"discovery": True, "risk": False, "assistant": True}


def test_requires_login(client: TestClient) -> None:
    assert client.get("/api/platform/modules").status_code == 401


def test_admin_disables_and_enables_a_module(
    admin_client: TestClient, make_user: UserFactory
) -> None:
    response = admin_client.patch("/api/platform/modules/risk", json={"enabled": False})
    assert response.status_code == 200
    body = response.json()
    assert (body["enabled"], body["status"]) == (False, "disabled")
    assert body["reason"]["key"] == "platform.module.disabled_by_admin"
    assert body["can_access"] is False
    audit = admin_client.get("/api/audit", params={"action": "module."}).json()["items"]
    assert audit[0]["action"] == "module.disabled"
    assert audit[0]["module"] == "risk"

    enabled = admin_client.patch("/api/platform/modules/risk", json={"enabled": True}).json()
    assert enabled["enabled"] is True
    assert enabled["status"] != "disabled"
    assert (
        admin_client.patch("/api/platform/modules/nope", json={"enabled": True}).status_code == 404
    )


def test_only_admins_toggle_modules(client: TestClient, make_user: UserFactory) -> None:
    make_user("officer", "privacy_officer")
    login(client, "officer")
    response = client.patch("/api/platform/modules/risk", json={"enabled": False})
    assert response.status_code == 403
    assert response.json()["error"]["params"] == {"permission": "platform.modules.manage"}


def test_module_excluded_by_config_cannot_be_enabled(
    database_url: str, clean_db: Database, registry: ModuleRegistry, make_user: UserFactory
) -> None:
    settings = make_settings(database_url, enabled_modules="discovery")
    restricted = ModuleRegistry(discover_modules(), allowed=settings.enabled_module_keys)
    client = TestClient(create_app(settings, registry=restricted, db=clean_db), headers=CSRF)
    make_user("root", "admin")
    login(client, "root")
    statuses = {m["key"]: m["status"] for m in client.get("/api/platform/modules").json()}
    assert set(statuses) == {"discovery", "risk", "assistant"}
    assert statuses["risk"] == statuses["assistant"] == "disabled"
    assert statuses["discovery"] != "disabled"
    response = client.patch("/api/platform/modules/risk", json={"enabled": True})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "module_locked_by_config"


# ------------------------------------------------------------------ with fake modules


def test_module_router_is_mounted_and_guarded(
    settings: Settings, clean_db: Database, session: Session, make_user: UserFactory
) -> None:
    client = TestClient(fake_app(settings, clean_db, session), headers=CSRF)
    make_user("root", "admin")
    login(client, "root")
    assert client.get("/api/m/alpha/ping").json() == {"pong": "alpha"}
    modules = {m["key"]: m for m in client.get("/api/platform/modules").json()}
    assert modules["beta"]["status"] == "ready"
    assert modules["beta"]["consumes"] == [{"capability": "catalog.query", "available": True}]

    client.patch("/api/platform/modules/alpha", json={"enabled": False})
    response = client.get("/api/m/alpha/ping")
    assert response.status_code == 404
    assert response.json()["error"] == {
        "code": "module_disabled",
        "message_key": "errors.module_disabled",
        "params": {"module": "alpha"},
        "details": None,
    }
    beta = {m["key"]: m for m in client.get("/api/platform/modules").json()}["beta"]
    assert beta["status"] == "degraded"
    assert beta["reason"]["key"] == "beta.status.catalog_missing"
    assert beta["consumes"] == [{"capability": "catalog.query", "available": False}]


def test_dashboard_aggregates_modules_and_skips_failures(
    settings: Settings, clean_db: Database, session: Session, make_user: UserFactory
) -> None:
    client = TestClient(fake_app(settings, clean_db, session), headers=CSRF)
    make_user("root", "admin")
    login(client, "root")
    body = client.get("/api/platform/dashboard").json()
    assert [m["key"] for m in body["modules"]] == ["alpha"]  # beta's dashboard raised
    alpha = body["modules"][0]
    assert alpha["status"] == "ready"
    assert alpha["pending_reviews"] == 3
    assert alpha["kpis"] == [
        {
            "key": "elements",
            "label": {"en": "Elements", "ar": "العناصر"},
            "value": 2,
            "unit": None,
            "tone": None,
        }
    ]
    assert body["pending_total"] == 3
    assert body["recent_activity"][0]["action"] == "auth.login"


def test_dashboard_for_real_modules(client: TestClient, make_user: UserFactory) -> None:
    make_user("pm", "product_manager")
    make_user("other", "auditor")
    login(client, "other")
    client.post("/api/auth/logout")
    login(client, "pm")
    body = client.get("/api/platform/dashboard").json()
    # Only the modules the product manager may use; their KPIs are their own business.
    assert [m["key"] for m in body["modules"]] == ["risk", "assistant"]
    assert all(m["status"] != "disabled" for m in body["modules"])
    assert body["pending_total"] == 0
    # Without audit.read only the user's own activity is shown.
    assert {item["actor"]["username"] for item in body["recent_activity"]} == {"pm"}
