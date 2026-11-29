"""Module migrations: each module is its own Alembic branch that depends on the core branch."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, make_url, text

from app.core.contracts import ModuleStatus
from app.core.i18n import l10n
from app.core.migrate import check_database, upgrade_heads
from app.core.module_spec import ModuleSpec
from app.core.registry import ModuleRegistry, discover_modules

GAMMA_REVISION = '''\
"""gamma tables"""

import sqlalchemy as sa
from alembic import op

revision = "0001_gamma"
down_revision = None
branch_labels = ("gamma",)
depends_on = "core"


def upgrade() -> None:
    op.create_table("gamma_items", sa.Column("id", sa.Integer(), primary_key=True))


def downgrade() -> None:
    op.drop_table("gamma_items")
'''


@pytest.fixture
def empty_database(database_url: str) -> Iterator[str]:
    admin = make_url(database_url).set(database="postgres")
    name = f"mizan_mig_{uuid.uuid4().hex[:10]}"
    engine = create_engine(admin, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield admin.set(database=name).render_as_string(hide_password=False)
    finally:
        with engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        engine.dispose()


def test_module_branch_runs_after_core(tmp_path: Path, empty_database: str) -> None:
    migrations = tmp_path / "gamma_migrations"
    migrations.mkdir()
    (migrations / "0001_gamma.py").write_text(GAMMA_REVISION, encoding="utf-8")
    gamma = ModuleSpec(
        key="gamma",
        name=l10n("Gamma", "جاما"),
        description=l10n("Gamma", "جاما"),
        order=9,
        status=lambda _ctx: ModuleStatus.ready(),
        migrations_dir=migrations,
    )
    upgrade_heads(empty_database, ModuleRegistry([*discover_modules(), gamma]))
    upgrade_heads(empty_database, ModuleRegistry([*discover_modules(), gamma]))  # idempotent

    engine = create_engine(empty_database)
    try:
        tables = set(inspect(engine).get_table_names())
        assert {"gamma_items", "core_users", "core_audit_events"} <= tables
        with engine.connect() as conn:
            heads = set(conn.scalars(text("SELECT version_num FROM alembic_version")))
        # 0001_gamma depends on the core head, so Alembic records it (not core) as a current
        # head; real modules with their own branches add their heads next to it.
        assert "0001_gamma" in heads
        assert "0001_core" not in heads
    finally:
        engine.dispose()


def test_check_database_names_drift_left_by_a_removed_module(empty_database: str) -> None:
    registry = ModuleRegistry(discover_modules())
    fresh = check_database(empty_database, registry)
    assert (fresh.applied, fresh.unknown, fresh.ok) == ((), (), False)
    assert {"0001_core", "0002_core_drop_api_keys", "0003_core_notes"} <= set(fresh.pending)

    upgrade_heads(empty_database, registry)
    current = check_database(empty_database, registry)
    assert current.ok, current
    assert "0003_core_notes" in current.applied  # the core head (alembic_version keeps heads)

    # What a database migrated by the four-module version looks like after the cut.
    engine = create_engine(empty_database)
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES ('0003_gone')"))
            conn.execute(text("CREATE TABLE gone_items (id integer PRIMARY KEY)"))
    finally:
        engine.dispose()
    drift = check_database(empty_database, registry)
    assert drift.unknown == ("0003_gone",)
    assert drift.pending == ()  # not computable against an unknown revision
    assert drift.leftover_tables == ("gone_items",)
    assert not drift.ok
