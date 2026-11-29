"""Fixtures for the notes tests: a registry of the two fake modules, users and clients."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.db import Database
from app.core.registry import ModuleRegistry
from app.core.security.models import User
from app.core.security.passwords import hash_password
from app.core.security.principal import CurrentUser
from app.core.security.rbac import set_user_roles, sync_roles_and_permissions
from app.core.security.sessions import principal_for
from app.main import create_app
from tests.conftest import CSRF, PASSWORD, login
from tests.notes import fakes


@pytest.fixture
def notes_registry() -> ModuleRegistry:
    return ModuleRegistry([fakes.CATALOG_MODULE, fakes.RISK_MODULE])


@pytest.fixture
def notes_world(session: Session, notes_registry: ModuleRegistry) -> Session:
    sync_roles_and_permissions(session, notes_registry)
    session.commit()
    return session


People = Callable[..., User]


@pytest.fixture
def person(notes_world: Session) -> People:
    def factory(username: str, *roles: str) -> User:
        user = User(
            username=username,
            display_name=username.title(),
            password_hash=hash_password(PASSWORD),
            is_active=True,
        )
        notes_world.add(user)
        notes_world.flush()
        set_user_roles(notes_world, user, set(roles))
        notes_world.commit()
        return user

    return factory


def principal(session: Session, user: User) -> CurrentUser:
    return principal_for(session, user)


@pytest.fixture
def notes_app(settings: Settings, clean_db: Database, notes_registry: ModuleRegistry) -> FastAPI:
    return create_app(settings, registry=notes_registry, db=clean_db)


Clients = Callable[[str], TestClient]


@pytest.fixture
def client_for(notes_app: FastAPI, person: People) -> Clients:
    """A signed-in client for a new user with one role (username = role)."""
    roles = {
        "officer": "privacy_officer",
        "steward": "data_steward",
        "pm": "product_manager",
        "auditor": "auditor",
        "admin": "admin",
    }

    def make(username: str) -> TestClient:
        person(username, roles[username])
        return login(TestClient(notes_app, headers=CSRF), username)

    return make
