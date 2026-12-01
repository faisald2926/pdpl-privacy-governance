"""Fixtures for the Risk module tests.

The platform fixtures (throw-away Postgres database, sessions, users, app client) are re-used
from `tests/conftest.py`. Each client states its capability world explicitly (core
`ModuleRegistry.override_capabilities`): `pm` / `officer` run with `catalog.query` absent
(degraded mode: manual, declared entry), `cat_pm` / `cat_officer` with `catalog.query` answered
by `FakeCatalog`, whatever the real Discovery module would return.
"""

from __future__ import annotations

import importlib
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.ai.types import Basis
from app.core.config import Settings
from app.core.contracts import CATALOG_QUERY, CatalogSummary, DataElementRef
from app.core.db import Database
from app.core.registry import ModuleRegistry, discover_modules
from app.core.security.models import User
from app.core.security.rbac import sync_roles_and_permissions

# Re-use the platform suite's fixtures (database per test session, sessions, users, app).
# Imported dynamically: the platform test helpers are not part of the type-checked package.
_platform: Any = importlib.import_module("tests.conftest")
for _fixture in (
    "app",
    "capabilities",
    "clean_db",
    "client",
    "database_url",
    "db",
    "make_user",
    "registry",
    "seeded",
    "session",
    "settings",
):
    globals()[_fixture] = getattr(_platform, _fixture)

CSRF: dict[str, str] = {"X-Requested-With": "mizan"}
UserFactory = Callable[..., User]


def login(client: TestClient, username: str) -> TestClient:
    result: TestClient = _platform.login(client, username)
    return result


REPO_ROOT = Path(__file__).resolve().parents[5]
SCENARIOS = REPO_ROOT / "data" / "scenarios" / "risk"
BASE = "/api/m/risk"


def scenario_files() -> list[Path]:
    return sorted(SCENARIOS.glob("RK-*.json"))


def load_scenario(name: str) -> dict[str, Any]:
    path = next(p for p in scenario_files() if p.name.startswith(name))
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


# ---------------------------------------------------------------------- fake catalog
def element(
    element_id: str,
    column: str,
    type_key: str,
    *,
    table: str = "crm.customers",
    pdpl: str = "personal",
    flags: list[str] | None = None,
    ndmo: str = "confidential",
) -> DataElementRef:
    return DataElementRef.model_validate(
        {
            "id": element_id,
            "system": "rawabi_retail",
            "table": table,
            "column": column,
            "type_key": type_key,
            "pdpl_category": pdpl,
            "special_flags": flags or [],
            "ndmo_level": ndmo,
            "basis": Basis.SPECIALIST_CONFIRMED,
            "confirmed": True,
        }
    )


CATALOG: dict[str, DataElementRef] = {
    e.id: e
    for e in (
        element("el-email", "email", "email"),
        element("el-name", "full_name_en", "full_name"),
        element("el-body", "body", "free_text_personal", table="support.tickets"),
        element("el-geo", "lat", "geolocation", table="app.events", flags=["location"]),
        element("el-device", "device_id", "device_id", table="app.devices"),
        element("el-orders", "product_id", "purchase_history", table="sales.order_items"),
    )
}


class FakeCatalog:
    """`catalog.query` with a few Rawabi elements; tests may reclassify entries in CATALOG."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def summary(self) -> CatalogSummary:
        return CatalogSummary(
            systems=1, elements=len(CATALOG), personal=len(CATALOG), sensitive=0, pending_review=0
        )

    def elements(
        self,
        *,
        system: str | None = None,
        personal_only: bool = False,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[DataElementRef]:
        return [e for e in CATALOG.values() if system in (None, e.system)]

    def element(
        self, element_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> DataElementRef | None:
        return CATALOG.get(element_id)


@pytest.fixture
def no_catalog(capabilities: Callable[..., ModuleRegistry]) -> ModuleRegistry:
    """World: `catalog.query` absent (Discovery not installed): Risk runs degraded."""
    return capabilities({CATALOG_QUERY: None})


@pytest.fixture
def catalog_registry() -> Iterator[ModuleRegistry]:
    """World: the real modules, with `catalog.query` answered by `FakeCatalog`."""
    registry = ModuleRegistry(discover_modules())
    with registry.override_capabilities({CATALOG_QUERY: FakeCatalog}):
        yield registry


@pytest.fixture
def catalog_app(
    settings: Settings, clean_db: Database, catalog_registry: ModuleRegistry, session: Session
) -> Iterator[FastAPI]:
    original = dict(CATALOG.items())
    sync_roles_and_permissions(session, catalog_registry)
    session.commit()
    yield _platform.create_app(settings, registry=catalog_registry, db=clean_db)
    CATALOG.clear()
    CATALOG.update(original)


@pytest.fixture
def catalog_client(catalog_app: FastAPI) -> TestClient:
    return TestClient(catalog_app, headers=CSRF)


def user_client(app: FastAPI, make_user: UserFactory, username: str, *roles: str) -> TestClient:
    make_user(username, *roles)
    return login(TestClient(app, headers=CSRF), username)


@pytest.fixture
def pm(app: FastAPI, make_user: UserFactory, no_catalog: ModuleRegistry) -> TestClient:
    """A product manager (prepares assessments) on the app without a catalog (degraded)."""
    return user_client(app, make_user, "pm", "product_manager")


@pytest.fixture
def officer(app: FastAPI, make_user: UserFactory, no_catalog: ModuleRegistry) -> TestClient:
    """The privacy officer (approves) on the app without a catalog."""
    return user_client(app, make_user, "dpo", "privacy_officer")


@pytest.fixture
def cat_pm(catalog_app: FastAPI, make_user: UserFactory) -> TestClient:
    return user_client(catalog_app, make_user, "pm2", "product_manager")


@pytest.fixture
def cat_officer(catalog_app: FastAPI, make_user: UserFactory) -> TestClient:
    return user_client(catalog_app, make_user, "dpo2", "privacy_officer")


def activity_body(facts: dict[str, Any], **extra: Any) -> dict[str, Any]:
    """An API create body from scenario facts (data categories become manual elements)."""
    body: dict[str, Any] = {
        "name": {"en": facts.get("activity_name") or "Activity", "ar": ""},
        "owner": "Owner Name",
        "facts": {
            k: v
            for k, v in facts.items()
            if k
            not in (
                "activity_id",
                "activity_name",
                "purpose",
                "data_categories",
                "derived",
                "computed",
            )
        },
        "data_categories": [
            {
                "label": c["type"],
                "type": c["type"],
                "pdpl_category": c.get("pdpl_category"),
                "flags": c.get("flags") or [],
            }
            for c in facts.get("data_categories") or []
        ],
    }
    if facts.get("purpose"):
        body["purpose"] = {"en": facts["purpose"], "ar": ""}
    body.update(extra)
    return body
