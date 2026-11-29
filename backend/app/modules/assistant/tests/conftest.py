"""Fixtures for the Assistant tests: the platform fixtures (throw-away Postgres, users, app
client) re-used from `tests/conftest.py`, plus a capability world of fakes."""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from typing import Any

import pytest

from app.modules.assistant import runtime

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


@pytest.fixture(autouse=True)
def _reset_runtime() -> Iterator[None]:
    runtime.reset_health_cache()
    yield
    runtime.set_model_factory(None)
    runtime.reset_health_cache()
