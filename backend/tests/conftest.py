"""Shared fixtures. Database tests run against a real Postgres: a throw-away database is
created per test session (from TEST_DATABASE_URL, or the dev DB on localhost:5433) and
migrated with `alembic upgrade heads`; tables are emptied after each test that uses it."""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import Session

import app.core.models  # registers every core table (used by cleanup)
from app.core.config import Settings
from app.core.db import Base, Database
from app.core.migrate import upgrade_heads
from app.core.module_spec import CapabilityFactory
from app.core.registry import ModuleRegistry, discover_modules
from app.core.security.models import User
from app.core.security.passwords import hash_password
from app.core.security.rbac import set_user_roles, sync_roles_and_permissions
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "correct-horse-battery-staple"
CSRF = {"X-Requested-With": "mizan"}


def _dotenv(key: str) -> str | None:
    env_file = REPO_ROOT / ".env"
    if not env_file.is_file():
        return None
    for line in env_file.read_text(encoding="utf-8").splitlines():
        name, sep, value = line.partition("=")
        if sep and name.strip() == key:
            return value.strip()
    return None


def _admin_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        return url
    password = os.environ.get("POSTGRES_PASSWORD") or _dotenv("POSTGRES_PASSWORD")
    if not password:
        pytest.exit(
            "No test database: set TEST_DATABASE_URL, or run scripts/setup and "
            "`docker compose up -d db`.",
            returncode=2,
        )
    return f"postgresql+psycopg://postgres:{password}@localhost:5433/postgres"


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    admin = make_url(_admin_url())
    name = f"mizan_test_{uuid.uuid4().hex[:10]}"
    engine = create_engine(admin, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = admin.set(database=name).render_as_string(hide_password=False)
    try:
        upgrade_heads(url, ModuleRegistry(discover_modules()))
        yield url
    finally:
        with engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        engine.dispose()


def make_settings(database_url: str, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": database_url,
        "secret_key": "test-secret-key-" + "x" * 40,
        "encryption_key": Fernet.generate_key().decode(),
        "environment": "test",
        "log_format": "console",
        "log_level": "WARNING",
        "ai_provider": "none",
        "enabled_modules": "*",
        "admin_password": None,
        "demo_password": None,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


@pytest.fixture(scope="session")
def settings(database_url: str) -> Settings:
    return make_settings(database_url)


@pytest.fixture(scope="session")
def db(settings: Settings) -> Iterator[Database]:
    database = Database(settings.database_url)
    yield database
    database.dispose()


def _wipe(database: Database) -> None:
    # Superuser-only: `replica` skips the audit table's append-only trigger (and FK checks).
    # DELETE on these small tables is much faster than TRUNCATE.
    with database.engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())


@pytest.fixture
def clean_db(db: Database) -> Iterator[Database]:
    yield db
    _wipe(db)


@pytest.fixture
def session(clean_db: Database) -> Iterator[Session]:
    with clean_db.session() as s:
        yield s


@pytest.fixture(scope="session")
def registry() -> ModuleRegistry:
    return ModuleRegistry(discover_modules())


CapabilityWorld = Callable[[Mapping[str, CapabilityFactory | None]], ModuleRegistry]


@pytest.fixture
def capabilities(registry: ModuleRegistry) -> Iterator[CapabilityWorld]:
    """State this test's capability world on the shared registry (and so on `app`).

        capabilities({CATALOG_QUERY: None})         # catalog absent: consumers degrade
        capabilities({CATALOG_QUERY: FakeCatalog})  # catalog answered by this fake

    Built on `ModuleRegistry.override_capabilities`; undone when the test ends. Capabilities
    not named keep their real providers.
    """
    with ExitStack() as stack:

        def world(overrides: Mapping[str, CapabilityFactory | None]) -> ModuleRegistry:
            return stack.enter_context(registry.override_capabilities(overrides))

        yield world


@pytest.fixture
def seeded(session: Session, registry: ModuleRegistry) -> Session:
    """Roles and permissions synced (core + every discovered module)."""
    sync_roles_and_permissions(session, registry)
    session.commit()
    return session


UserFactory = Callable[..., User]


@pytest.fixture
def make_user(seeded: Session) -> UserFactory:
    def factory(username: str, *roles: str, password: str = PASSWORD, active: bool = True) -> User:
        user = User(
            username=username,
            display_name=username.title(),
            password_hash=hash_password(password),
            is_active=active,
        )
        seeded.add(user)
        seeded.flush()
        set_user_roles(seeded, user, set(roles))
        seeded.commit()
        return user

    return factory


@pytest.fixture
def app(settings: Settings, clean_db: Database, registry: ModuleRegistry) -> FastAPI:
    return create_app(settings, registry=registry, db=clean_db)


def fake_app(settings: Settings, db: Database, session: Session) -> FastAPI:
    """An app whose modules are tests.fake_modules (alpha provides, beta consumes)."""
    registry = ModuleRegistry(discover_modules("tests.fake_modules"))
    sync_roles_and_permissions(session, registry)
    session.commit()
    return create_app(settings, registry=registry, db=db)


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app, headers=CSRF)


def login(client: TestClient, username: str, password: str = PASSWORD) -> TestClient:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return client


@pytest.fixture
def admin_client(client: TestClient, make_user: UserFactory) -> TestClient:
    make_user("root", "admin")
    return login(client, "root")
