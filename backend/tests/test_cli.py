"""Operations CLI and the container healthcheck."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from typer.testing import CliRunner

from app import cli as cli_module
from app import healthcheck
from app.core.config import Settings, get_settings
from app.core.db import Database
from app.worker import HEARTBEAT_FILE

runner = CliRunner()


@pytest.fixture
def cli_env(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, clean_db: Database
) -> Iterator[Database]:
    monkeypatch.setattr(cli_module, "get_settings", lambda: settings)
    yield clean_db
    get_settings.cache_clear()


def test_wait_db_migrate_and_verify(cli_env: Database) -> None:
    assert runner.invoke(cli_module.cli, ["wait-db", "--timeout", "5"]).exit_code == 0
    migrated = runner.invoke(cli_module.cli, ["migrate"])
    assert migrated.exit_code == 0, migrated.output
    verified = runner.invoke(cli_module.cli, ["verify-audit"])
    assert verified.exit_code == 0
    assert "valid=True" in verified.output
    checked = runner.invoke(cli_module.cli, ["db-check"])
    assert checked.exit_code == 0, checked.output
    assert "result: ok" in checked.output


def test_bootstrap_and_seed_demo(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, cli_env: Database
) -> None:
    configured = settings.model_copy(
        update={"admin_password": settings.secret_key, "demo_password": settings.secret_key}
    )
    monkeypatch.setattr(cli_module, "get_settings", lambda: configured)
    first = runner.invoke(cli_module.cli, ["bootstrap"])
    assert first.exit_code == 0, first.output
    assert "admin created=True" in first.output
    assert "privacy_officer" in first.output
    second = runner.invoke(cli_module.cli, ["bootstrap"])
    assert "admin created=False; demo users created=none" in second.output
    seeded = runner.invoke(cli_module.cli, ["seed-demo"])
    assert seeded.exit_code == 0  # the skeleton modules have nothing to seed yet


def test_bootstrap_fails_on_weak_password(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, cli_env: Database
) -> None:
    from pydantic import SecretStr

    weak = settings.model_copy(update={"admin_password": SecretStr("weak")})
    monkeypatch.setattr(cli_module, "get_settings", lambda: weak)
    result = runner.invoke(cli_module.cli, ["bootstrap"])
    assert result.exit_code == 1
    assert "ADMIN_PASSWORD" in result.output


def test_wait_db_gives_up(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    unreachable = settings.model_copy(
        update={"database_url": "postgresql+psycopg://x:y@127.0.0.1:1/none"}
    )
    monkeypatch.setattr(cli_module, "get_settings", lambda: unreachable)
    result = runner.invoke(cli_module.cli, ["wait-db", "--timeout", "0"])
    assert result.exit_code == 1


def test_healthcheck_worker_heartbeat(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MIZAN_PROCESS", "worker")
    HEARTBEAT_FILE.unlink(missing_ok=True)
    assert not healthcheck.check()
    HEARTBEAT_FILE.touch()
    assert healthcheck.check()
    old = HEARTBEAT_FILE.stat().st_mtime - 3600
    os.utime(HEARTBEAT_FILE, (old, old))
    assert not healthcheck.check()


def test_healthcheck_api_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MIZAN_PROCESS", "api")
    monkeypatch.setattr(healthcheck, "API_HEALTH_URL", "http://127.0.0.1:1/api/health")
    assert not healthcheck.check()
