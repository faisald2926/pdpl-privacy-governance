"""Real public schemas as a fourth training source (schema only, never a value).

    cd backend
    DATABASE_URL=<the training platform> uv run python ../ml/eval_tasks/assistant/synth/public_schemas.py

Builds a Postgres database `governance_p8_assistant_pubschemas` on the dev server from the
column metadata of five BIRD dev databases (`data/public/processed/columns.jsonl`, CC BY-SA 4.0,
schema metadata only: table and column names and types, see `data/public/sources.json`):
financial, student_club, codebase_community, thrombosis_prediction, debit_card_specializing.
Each becomes a schema; tables keep their real column names (normalised to snake_case) and types;
a column `<t>_id` in table `<t>` is its primary key and the same column elsewhere a declared
foreign key. The tables stay empty: no value, real or invented, is ever written. A read-only
role (random password, never printed, stored only encrypted in the platform) is created, and
the database is registered and scanned (rules only) on the training platform as the source
"Public schemas (BIRD dev)", so the assistant's training conversations also cover real-world
naming. Never the Rawabi test company.
"""

from __future__ import annotations

import json
import re
import secrets
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "backend"))

import psycopg  # noqa: E402
from psycopg import sql  # noqa: E402
from sqlalchemy import make_url, select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.db import Database  # noqa: E402
from app.core.security.secret_box import SecretBox  # noqa: E402
from app.modules.discovery.models import Scan, Source  # noqa: E402
from app.modules.discovery.scan import connection_config, run_scan  # noqa: E402
from app.modules.discovery.service import connection_status, test_config  # noqa: E402

DATABASES = (
    "financial",
    "student_club",
    "codebase_community",
    "thrombosis_prediction",
    "debit_card_specializing",
)
TARGET = "governance_p8_assistant_pubschemas"
ROLE = "p8_pub_reader"
SOURCE = "Public schemas (BIRD dev)"
TYPES = {
    "integer": "bigint",
    "int": "bigint",
    "real": "double precision",
    "float": "double precision",
    "date": "date",
    "datetime": "timestamp",
    "text": "text",
}


def snake(name: str) -> str:
    name = re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", name.strip())
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "col"


def schema_ddl() -> tuple[list[str], dict[str, int]]:
    rows = [
        json.loads(line)
        for line in (REPO / "data/public/processed/columns.jsonl").read_text("utf-8").splitlines()
    ]
    tables: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    for r in rows:
        if r["source_dataset"] != "bird_dev" or r["database"] not in DATABASES:
            continue
        col = snake(r["column_norm"] or r["column"])
        typ = TYPES.get(str(r["data_type"]).strip().lower(), "text")
        key = (r["database"], snake(r["table"]))
        if col not in {c for c, _ in tables[key]}:
            tables[key].append((col, typ))
    ddl: list[str] = []
    pks: dict[tuple[str, str], str] = {}
    for db in DATABASES:
        ddl.append(f'CREATE SCHEMA IF NOT EXISTS "{db}"')
    for (db, table), cols in tables.items():
        body = ", ".join(f'"{c}" {t}' for c, t in cols)
        pk = f"{table}_id" if any(c == f"{table}_id" for c, _ in cols) else None
        if pk is None and any(c == "id" for c, _ in cols):
            pk = "id"
        if pk:
            pks[(db, table)] = pk
            body += f', PRIMARY KEY ("{pk}")'
        ddl.append(f'CREATE TABLE IF NOT EXISTS "{db}"."{table}" ({body})')
    for (db, table), cols in tables.items():
        for col, _ in cols:
            if not col.endswith("_id"):
                continue
            target = col.removesuffix("_id")
            if (db, target) in pks and pks[(db, target)] == col and target != table:
                ddl.append(
                    f'ALTER TABLE "{db}"."{table}" ADD FOREIGN KEY ("{col}") '
                    f'REFERENCES "{db}"."{target}" ("{col}")'
                )
    counts = {"tables": len(tables), "columns": sum(len(c) for c in tables.values())}
    return ddl, counts


def main() -> None:
    settings = get_settings()
    if "governance_p8_assistant_synth" not in settings.database_url:
        raise SystemExit("run against the training platform (governance_p8_assistant_synth)")
    url = make_url(settings.database_url)
    env = dict(
        line.split("=", 1)
        for line in (REPO / ".env").read_text("utf-8").splitlines()
        if "=" in line and not line.startswith("#")
    )
    admin = dict(
        host=url.host, port=url.port, user="postgres", password=env["POSTGRES_PASSWORD"].strip()
    )
    password = secrets.token_urlsafe(24)
    with psycopg.connect(**admin, dbname="postgres", autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (TARGET,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{TARGET}"')
        verb = (
            "ALTER"
            if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (ROLE,)).fetchone()
            else "CREATE"
        )
        conn.execute(
            sql.SQL(verb + " ROLE {} WITH LOGIN PASSWORD {}").format(
                sql.Identifier(ROLE), sql.Literal(password)
            )
        )
        conn.execute(f'ALTER ROLE "{ROLE}" SET default_transaction_read_only = on')
        conn.execute(f'GRANT CONNECT ON DATABASE "{TARGET}" TO "{ROLE}"')
    ddl, counts = schema_ddl()
    with psycopg.connect(**admin, dbname=TARGET, autocommit=True) as conn:
        for statement in ddl:
            try:
                conn.execute(statement)
            except psycopg.errors.DuplicateObject:
                pass
        for db in DATABASES:
            conn.execute(f'GRANT USAGE ON SCHEMA "{db}" TO "{ROLE}"')
            conn.execute(f'GRANT SELECT ON ALL TABLES IN SCHEMA "{db}" TO "{ROLE}"')
    db = Database(settings.database_url)
    with db.session() as session:
        source = session.scalars(select(Source).where(Source.name == SOURCE)).first()
        if source is None:
            source = Source(
                name=SOURCE,
                kind="postgresql",
                owner="Data Office (public reference schemas) / مكتب البيانات",
                business_description=(
                    "Five real public database schemas from the BIRD text-to-SQL benchmark (CC BY-SA "
                    "4.0): banking, a student club, a Q&A community, a hospital laboratory and fuel "
                    "cards. Schema only, no rows. مخططات عامة حقيقية بلا بيانات."
                ),
                environment="reference",
                access_limits="Read-only role; schema metadata only. دور للقراءة فقط.",
                visible_to_roles=[],
                connection={
                    "host": url.host,
                    "port": url.port,
                    "database": TARGET,
                    "username": ROLE,
                    "sslmode": "prefer",
                    "schemas": list(DATABASES),
                },
                sample_size=500,
            )
            session.add(source)
            session.flush()
        source.secret_encrypted = SecretBox.from_settings(settings).encrypt(password)
        check = test_config(connection_config(source, settings))
        source.connection_check = check
        source.connection_status = connection_status(check)
        session.commit()
        done = session.scalars(
            select(Scan).where(Scan.source_id == source.id, Scan.status == "succeeded")
        ).first()
        if done is None:
            scan = Scan(source_id=source.id, status="queued", stats={}, triggered_by_name="seed")
            session.add(scan)
            session.commit()
            run_scan(session, scan.id, lambda _: None, settings, use_ai=False)
            session.commit()
    print(json.dumps({"source": SOURCE, **counts, "connection": source.connection_status}))


if __name__ == "__main__":
    main()
