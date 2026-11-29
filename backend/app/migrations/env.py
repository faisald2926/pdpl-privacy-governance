"""Alembic environment: core tables plus every discovered module's tables and migrations."""

from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine, pool, text

import app.core.models  # noqa: F401 - registers every core table on Base.metadata
from app.core.config import get_settings
from app.core.db import Base
from app.core.migrate import MIGRATION_LOCK_ID, version_locations
from app.core.registry import ModuleRegistry, discover_modules

config = context.config
# Importing the modules registers their tables; their migration directories join the
# configured versions so `alembic upgrade heads` covers every branch (also via plain `alembic`).
registry = ModuleRegistry(discover_modules())
_locations = list(context.script.version_locations or [])
_locations += [path for path in version_locations(registry) if path not in _locations]
context.script.version_locations = _locations


def _database_url() -> str:
    url = config.attributes.get("database_url")
    return str(url) if url else get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=Base.metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        # Serialise concurrent starts (api replicas, CLI): the second waits, then finds no work.
        connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": MIGRATION_LOCK_ID})
        connection.commit()
        try:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
        finally:
            connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": MIGRATION_LOCK_ID})
            connection.commit()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
