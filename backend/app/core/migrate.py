"""Alembic wiring: core versions plus every discovered module's `migrations_dir`."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, pool

from app.core.registry import ModuleRegistry

BACKEND_DIR = Path(__file__).resolve().parents[2]
SCRIPT_LOCATION = BACKEND_DIR / "app" / "migrations"
CORE_VERSIONS = SCRIPT_LOCATION / "versions"
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
# pg_advisory_lock key held while migrating, so concurrent starts never migrate twice.
MIGRATION_LOCK_ID = 0x4D5A4D47  # "MZMG"


def version_locations(registry: ModuleRegistry) -> list[str]:
    """Core versions first, then each module's own branch (deleting a module drops its dir)."""
    locations = [CORE_VERSIONS]
    locations += [
        spec.migrations_dir
        for spec in registry.modules
        if spec.migrations_dir is not None and spec.migrations_dir.is_dir()
    ]
    return [str(path) for path in locations]


def alembic_config(database_url: str, registry: ModuleRegistry) -> Config:
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(SCRIPT_LOCATION))
    config.set_main_option("path_separator", "os")
    config.set_main_option("version_locations", os.pathsep.join(version_locations(registry)))
    config.attributes["database_url"] = database_url
    return config


def upgrade_heads(database_url: str, registry: ModuleRegistry) -> None:
    """`alembic upgrade heads`: core and every module branch."""
    command.upgrade(alembic_config(database_url, registry), "heads")


@dataclass(frozen=True)
class DatabaseCheck:
    """How a database compares with this code's migrations and modules (read-only)."""

    applied: tuple[str, ...]  # revisions recorded in alembic_version
    unknown: tuple[str, ...]  # recorded, but no longer in the code (e.g. a deleted module)
    pending: tuple[str, ...]  # in the code, not applied yet
    leftover_tables: tuple[str, ...]  # tables of no core or current module

    @property
    def ok(self) -> bool:
        return not (self.unknown or self.pending or self.leftover_tables)


def check_database(database_url: str, registry: ModuleRegistry) -> DatabaseCheck:
    """Compare a database with the code: unknown or pending revisions, leftover tables.

    A database migrated by code that had more modules records those modules' Alembic heads;
    `alembic upgrade heads` then fails with "Can't locate revision". This check names them.
    """
    script = ScriptDirectory.from_config(alembic_config(database_url, registry))
    known = {rev.revision for rev in script.walk_revisions()}
    engine = create_engine(database_url, poolclass=pool.NullPool)
    try:
        with engine.connect() as conn:
            applied = set(MigrationContext.configure(conn).get_current_heads())
            tables = inspect(conn).get_table_names()
    finally:
        engine.dispose()
    unknown = applied - known
    covered: set[str] = set()
    if not unknown and applied:
        covered = {rev.revision for rev in script.iterate_revisions(tuple(applied), "base")}
    prefixes = ("core_", *(f"{spec.key}_" for spec in registry.modules))
    leftover = [t for t in tables if t != "alembic_version" and not t.startswith(prefixes)]
    return DatabaseCheck(
        applied=tuple(sorted(applied)),
        unknown=tuple(sorted(unknown)),
        pending=() if unknown else tuple(sorted(known - covered)),
        leftover_tables=tuple(sorted(leftover)),
    )
