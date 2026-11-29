"""Operations CLI: `python -m app.cli <command>`."""

from __future__ import annotations

import time

import structlog
import typer
from sqlalchemy import make_url

from app.core import audit
from app.core.bootstrap import BootstrapError, bootstrap
from app.core.config import get_settings
from app.core.db import Database
from app.core.logging import configure_logging, exception_fields
from app.core.migrate import check_database, upgrade_heads
from app.core.notes.seed import seed_demo_notes
from app.core.registry import ModuleRegistry

log = structlog.get_logger("app.cli")
cli = typer.Typer(no_args_is_help=True, add_completion=False, help="Athar operations.")


@cli.callback()
def _setup_logging() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)


@cli.command("wait-db")
def wait_db(timeout: int = typer.Option(60, help="Seconds to wait before giving up.")) -> None:
    """Wait until the database accepts connections."""
    db = Database(get_settings().database_url, pool_size=1, connect_timeout_s=2)
    deadline = time.monotonic() + timeout
    try:
        while not db.ping():
            if time.monotonic() > deadline:
                typer.echo("database not reachable", err=True)
                raise typer.Exit(1)
            time.sleep(1)
    finally:
        db.dispose()
    typer.echo("database is reachable")


@cli.command()
def migrate() -> None:
    """Apply every pending migration (core and module branches): `alembic upgrade heads`."""
    settings = get_settings()
    upgrade_heads(settings.database_url, ModuleRegistry.discover(settings))
    typer.echo("migrations applied")


@cli.command("db-check")
def db_check() -> None:
    """Read-only: can this code migrate the database? Exits 1 on any drift.

    Reports Alembic revisions the database records but the code no longer has (left by a
    removed module), pending migrations, and tables that belong to no current module.
    """
    settings = get_settings()
    registry = ModuleRegistry.discover(settings)
    result = check_database(settings.database_url, registry)
    url = make_url(settings.database_url)
    typer.echo(f"database {url.host}:{url.port}/{url.database}")
    typer.echo(f"applied revisions: {', '.join(result.applied) or 'none'}")
    if result.unknown:
        typer.echo(f"unknown revisions (not in this code): {', '.join(result.unknown)}")
        typer.echo("  this code cannot migrate the database: move to a fresh database")
    if result.pending:
        typer.echo(f"pending migrations: {', '.join(result.pending)}")
        typer.echo("  run: python -m app.cli migrate")
    if result.leftover_tables:
        typer.echo(
            f"tables of no current module ({len(result.leftover_tables)}): "
            f"{', '.join(result.leftover_tables)}"
        )
    typer.echo("result: " + ("ok" if result.ok else "drift"))
    if not result.ok:
        raise typer.Exit(1)


@cli.command("bootstrap")
def bootstrap_command() -> None:
    """Sync roles/permissions and create the admin (and demo users when DEMO_PASSWORD is set)."""
    settings = get_settings()
    db = Database(settings.database_url, pool_size=1)
    try:
        with db.transaction() as session:
            report = bootstrap(session, settings, ModuleRegistry.discover(settings))
    except BootstrapError as exc:
        typer.echo(f"bootstrap failed: {exc}", err=True)
        raise typer.Exit(1) from exc
    finally:
        db.dispose()
    typer.echo(
        f"permissions added={len(report.permissions.added)} "
        f"removed={len(report.permissions.removed)}; admin created={report.admin_created}; "
        f"demo users created={','.join(report.demo_users_created) or 'none'}"
    )


@cli.command("seed-demo")
def seed_demo() -> None:
    """Load each enabled module's synthetic demo data, then the demo notes.

    Providers seed before their consumers (Discovery's catalog exists before Risk links its
    processing activities to it).
    """
    settings = get_settings()
    registry = ModuleRegistry.discover(settings)
    db = Database(settings.database_url, pool_size=1)
    failed: list[str] = []
    try:
        with db.session() as session:
            for spec in registry.providers_first(registry.enabled_modules(session)):
                if spec.seed_demo is None:
                    continue
                try:
                    spec.seed_demo(session)
                    session.commit()
                    typer.echo(f"seeded {spec.key}")
                except Exception as exc:  # noqa: BLE001 - report every module, then fail
                    session.rollback()
                    log.error("seed_demo_failed", module=spec.key, **exception_fields(exc))
                    failed.append(spec.key)
            # Core seed hook: demo notes on the modules' objects (after the modules' seeds).
            try:
                typer.echo(f"seeded notes: {seed_demo_notes(session, registry)}")
                session.commit()
            except Exception as exc:  # noqa: BLE001 - reported like a module seed
                session.rollback()
                log.error("seed_demo_failed", module="notes", **exception_fields(exc))
                failed.append("notes")
    finally:
        db.dispose()
    if failed:
        typer.echo(f"seeding failed for: {', '.join(failed)}", err=True)
        raise typer.Exit(1)


@cli.command("verify-audit")
def verify_audit() -> None:
    """Verify the audit hash chain; exits 1 if it is broken."""
    db = Database(get_settings().database_url, pool_size=1)
    try:
        with db.session() as session:
            result = audit.verify_chain(session)
    finally:
        db.dispose()
    typer.echo(
        f"valid={result.valid} checked={result.checked} first_broken_id={result.first_broken_id}"
    )
    if not result.valid:
        raise typer.Exit(1)


if __name__ == "__main__":
    cli()
