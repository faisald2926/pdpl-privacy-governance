# Athar — backend

FastAPI + SQLAlchemy 2 + PostgreSQL 16, managed with `uv`. Contracts: `docs/architecture.md`
(engineering) and `docs/api-platform.md` (HTTP API the frontend uses).

## Layout

```
app/
  main.py          create_app(): platform API + every discovered module (uvicorn --factory)
  worker.py        background worker: jobs + outbox events + daily retention purge
  cli.py           operations CLI (migrate, db-check, bootstrap, seed-demo, verify-audit, wait-db)
  healthcheck.py   container healthcheck (API, or worker heartbeat with MIZAN_PROCESS=worker)
  core/            shared services; never imports app.modules or app.platform
    config.py db.py errors.py i18n.py logging.py middleware.py pagination.py
    module_spec.py registry.py migrate.py bootstrap.py retention.py
    audit.py events.py jobs.py settings_store.py
    security/      passwords, session tokens, sessions + lockout, RBAC, Fernet secret box
                   (data-source secrets at rest), route dependencies
    contracts/     DTOs + capability Protocols shared between modules (additive only)
    ai/            types (Signal, Decision, Basis), referee, calibration, masking,
                   providers (Ollama, Null), task registry, service
  platform/        /api routers: health, auth, modules, dashboard, settings, ai, jobs, audit, admin
  migrations/      core Alembic branch ("core"); env.py adds every module's migrations_dir
  modules/         discovery, risk (each exports `module: ModuleSpec`)
tests/             unit (no DB), db, api, architecture, CLI; fake_modules for registry tests
```

## Develop

Prerequisites: Python 3.13, `uv`, Docker. From the repository root, create `.env` once with
`scripts/setup.ps1 -NoStart` (Windows) or `scripts/setup.sh --no-start`, then start Postgres:

```sh
docker compose up -d db
cd backend
uv sync                                   # create .venv from uv.lock
uv run python -m app.cli migrate          # alembic upgrade heads (core + module branches)
uv run python -m app.cli bootstrap        # roles/permissions, admin and demo users
uv run uvicorn app.main:create_app --factory --reload --port 8000
uv run python -m app.worker               # in a second terminal
```

The backend reads `../.env` when run from `backend/`. API docs: http://localhost:8000/api/docs
(disabled when `ENVIRONMENT=production`).

## Quality gate

```sh
uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q
```

Tests use a real Postgres: each run creates and drops its own database through
`TEST_DATABASE_URL` (an admin URL), defaulting to `postgres:<POSTGRES_PASSWORD>@localhost:5433`
from the repository `.env`. Ollama is never called by the tests (HTTP is mocked).

## CLI

| Command | What it does |
|---|---|
| `python -m app.cli wait-db` | wait until Postgres accepts connections |
| `python -m app.cli migrate` | `alembic upgrade heads` (serialised with an advisory lock) |
| `python -m app.cli db-check` | read-only: lists Alembic revisions the database has but the code does not (left by a removed module), pending migrations and tables of no current module; exit 1 on any of them |
| `python -m app.cli bootstrap` | idempotent: sync roles/permissions, create `ADMIN_USERNAME` from `ADMIN_PASSWORD` if missing, one demo user per role (username = role key) when `DEMO_PASSWORD` is set |
| `python -m app.cli seed-demo` | run each enabled module's `seed_demo` |
| `python -m app.cli verify-audit` | verify the audit hash chain (exit 1 if broken) |

## Adding a module

Create `app/modules/<key>/__init__.py` exporting `module = ModuleSpec(...)` (see
`app/core/module_spec.py` and the Discovery and Risk modules). Import only from `app.core`.
Optional: `router` (mounted at `/api/m/<key>`), `migrations_dir` (an Alembic branch with `branch_labels=("<key>",)` and
`depends_on="core"`), `provides`/`consumes` capabilities, event and job handlers,
`dashboard`, `seed_demo`. Register model-backed tasks with `app.core.ai.tasks.ai_tasks`.
Restart the API: bootstrap seeds the new permissions and their default role grants once.

Create a module migration:

```sh
uv run alembic revision --autogenerate -m "discovery tables" \
  --head core@head --branch-label discovery --version-path app/modules/discovery/migrations
```

## Conventions

- UUID primary keys, `timestamptz`, JSONB for bilingual `{"en","ar"}` fields; tables are
  prefixed `core_` or with the module key.
- Errors: raise `ApiError(status, code, params)`; the UI translates `errors.<code>`.
- Every state-changing request needs `X-Requested-With: mizan`.
- Every endpoint declares its permission with `Depends(require("<perm>"))`.
- Record changes with `audit.record(...)` last in the transaction; summaries hold field
  names, counts and keys, never data values. Mask sample values with `core.ai.masking`.
- Queue work with `jobs.enqueue`; react to other modules with `events.publish` and
  `event_handlers` (handlers must be idempotent).

## Moving a four-module database

Phase 7 removed the Consent and Launch check modules (tag `v2-four-challenges` keeps them). A
database migrated by that version still records their Alembic heads, which this code cannot
resolve (`migrate` fails with "Can't locate revision"), and keeps their tables. Keep it as a
backup and start a fresh database. With the compose stack (names from `.env`: `POSTGRES_DB`,
default `governance`, and `APP_DB_USER`, default `mizan`):

```sh
docker compose build api worker web
docker compose run --rm api python -m app.cli db-check   # expected: unknown revisions, exit 1
docker compose stop api worker
docker compose exec db psql -U postgres -d postgres \
  -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'governance'"
docker compose exec db psql -U postgres -d postgres \
  -c "ALTER DATABASE governance RENAME TO governance_v2_four_backup"
docker compose exec db psql -U postgres -d postgres -c "CREATE DATABASE governance OWNER mizan"
docker compose exec db psql -U postgres -d postgres -c "REVOKE ALL ON DATABASE governance FROM PUBLIC"
docker compose up -d --remove-orphans                    # api: migrate + bootstrap; drops mock-systems
docker compose exec api python -m app.cli seed-demo
docker compose exec api python -m app.cli db-check       # expected: result: ok
```

Without containers, run the same SQL as the Postgres superuser, then from `backend/` with
`DATABASE_URL` pointing at the new database: `uv run alembic upgrade heads`,
`uv run python -m app.cli bootstrap`, `uv run python -m app.cli seed-demo`. To roll back, stop
`api` and `worker` and rename the databases the other way round. `CONSENT_*`, `FAIL_SYSTEMS` and
`LEGAL_SOURCES_DIR` can be deleted from an existing `.env`; nothing reads them any more.
