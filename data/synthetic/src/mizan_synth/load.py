"""Load built databases into Postgres and manage the read-only reader role."""

from __future__ import annotations

import json
import time
from pathlib import Path

import psycopg
from psycopg import sql

from .companies import COMPANIES
from .model import qi, qt

MARKER_PREFIX = "mizan_synth:"
READER_ROLE = "mizan_reader"


def _connect(dsn: str, password: str | None, dbname: str | None = None, autocommit: bool = False) -> psycopg.Connection:
    kw: dict = {"autocommit": autocommit}
    if password:
        kw["password"] = password
    if dbname:
        kw["dbname"] = dbname
    return psycopg.connect(dsn, **kw)


def _manifests(out: Path, only: list[str] | None) -> list[dict]:
    res = []
    for m in COMPANIES:
        name = m.META.name
        if only and name not in only:
            continue
        mp = out / name / "manifest.json"
        if not mp.exists():
            raise SystemExit(f"{mp} not found: run `build` first")
        res.append(json.loads(mp.read_text(encoding="utf-8")))
    return res


def _marker(admin: psycopg.Connection, db: str) -> tuple[bool, dict | None]:
    row = admin.execute(
        "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = %s", (db,)
    ).fetchone()
    if row is None:
        return False, None
    text = row[0] or ""
    if text.startswith(MARKER_PREFIX):
        try:
            return True, json.loads(text[len(MARKER_PREFIX) :])
        except json.JSONDecodeError:
            return True, {}
    return True, None


def _user_table_count(dsn: str, password: str | None, db: str) -> int:
    with _connect(dsn, password, db, autocommit=True) as c:
        return c.execute(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema NOT IN ('pg_catalog', 'information_schema')"
        ).fetchone()[0]


def load(dsn: str, out: Path, *, password: str | None = None, force: bool = False, only: list[str] | None = None) -> list[dict]:
    """Idempotent load.

    * marker matches this build         -> skipped (``force`` reloads)
    * marker from another mizan_synth build -> dropped and reloaded
    * no marker, empty database           -> loaded (e.g. created by the init script)
    * no marker, has tables               -> left alone unless ``force``
    Dropping a database removes its grants: run ``create-reader`` afterwards (``seed`` does).
    """
    results = []
    with _connect(dsn, password, autocommit=True) as admin:
        for man in _manifests(out, only):
            db = man["database"]
            t0 = time.perf_counter()
            exists, marker = _marker(admin, db)
            if exists and marker is not None and marker.get("content_sha256") == man["content_sha256"] and not force:
                results.append({"database": db, "action": "skipped (already loaded)", "seconds": 0.0})
                continue
            replaced = False
            if exists and not force:
                if marker is not None:
                    # an older build of OUR generator (marker present): replace it with the current one
                    replaced = True
                elif _user_table_count(dsn, password, db):
                    results.append({"database": db, "action": "skipped (database has foreign tables; use --force)", "seconds": 0.0})
                    continue
            if exists and (force or replaced):
                admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(db)))
                exists = False
            if not exists:
                admin.execute(
                    sql.SQL("CREATE DATABASE {} ENCODING 'UTF8' TEMPLATE template0").format(sql.Identifier(db))
                )
            rows = _load_one(dsn, password, out / db, man)
            action = "reloaded (replaced an older build)" if replaced else "loaded"
            results.append({"database": db, "action": action, "rows": rows, "seconds": round(time.perf_counter() - t0, 1)})
    return results


def _load_one(dsn: str, password: str | None, folder: Path, man: dict) -> int:
    db = man["database"]
    marker = MARKER_PREFIX + json.dumps(
        {
            "generator_version": man["generator_version"],
            "seed": man["seed"],
            "scale": man["scale"],
            "content_sha256": man["content_sha256"],
            "split": man["split"],
            "fictional": True,
        }
    )
    total = 0
    with _connect(dsn, password, db) as conn:  # one transaction: all or nothing
        conn.execute("SET client_encoding TO 'UTF8'")
        conn.execute((folder / "schema.sql").read_text(encoding="utf-8"))
        labels = json.loads((folder / "labels.json").read_text(encoding="utf-8"))
        cols_by_table: dict[str, list[str]] = {}
        for c in labels["columns"]:
            cols_by_table.setdefault(f"{c['schema']}.{c['table']}", []).append(c["column"])
        with conn.cursor() as cur:
            for t in man["tables"]:
                fq = t["table"]
                cols = ", ".join(qi(c) for c in cols_by_table[fq])
                path = folder / "data" / f"{fq}.tsv"
                with cur.copy(f"COPY {qt(fq)} ({cols}) FROM STDIN") as cp, path.open("rb") as f:
                    while chunk := f.read(1 << 20):
                        cp.write(chunk)
                total += t["rows"]
        conn.execute((folder / "constraints.sql").read_text(encoding="utf-8"))
        conn.execute(sql.SQL("COMMENT ON DATABASE {} IS {}").format(sql.Identifier(db), sql.Literal(marker)))
        conn.execute(sql.SQL("ALTER DATABASE {} SET timezone TO 'Asia/Riyadh'").format(sql.Identifier(db)))
        conn.commit()
    return total


def loaded_databases(dsn: str, password: str | None) -> list[str]:
    with _connect(dsn, password, autocommit=True) as admin:
        rows = admin.execute(
            "SELECT datname FROM pg_database WHERE shobj_description(oid, 'pg_database') LIKE %s ORDER BY datname",
            (MARKER_PREFIX + "%",),
        ).fetchall()
    return [r[0] for r in rows]


def create_reader(dsn: str, *, password: str | None, reader_password: str, role: str = READER_ROLE) -> list[str]:
    """Create/refresh a login role that can only CONNECT, USAGE and SELECT on the synthetic databases."""
    if not reader_password:
        raise SystemExit("reader password is empty")
    dbs = loaded_databases(dsn, password)
    with _connect(dsn, password, autocommit=True) as admin:
        exists = admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
        verb = "ALTER" if exists else "CREATE"
        admin.execute(
            sql.SQL(
                "{} ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS "
                "CONNECTION LIMIT 20 PASSWORD {}"
            ).format(sql.SQL(verb), sql.Identifier(role), sql.Literal(reader_password))
        )
        admin.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(sql.Identifier(role)))
        admin.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = '60s'").format(sql.Identifier(role)))
        for db in dbs:
            admin.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(db)))
            admin.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(db), sql.Identifier(role)))
    for db in dbs:
        with _connect(dsn, password, db, autocommit=True) as c:
            schemas = [
                r[0]
                for r in c.execute(
                    "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg\\_%' AND nspname <> 'information_schema'"
                ).fetchall()
            ]
            c.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            for s in schemas:
                ident = sql.Identifier(s)
                r = sql.Identifier(role)
                c.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(ident, r))
                c.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(ident, r))
                c.execute(sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA {} GRANT SELECT ON TABLES TO {}").format(ident, r))
    return dbs


def check_reader(dsn: str, *, reader_password: str | None, role: str = READER_ROLE) -> list[dict]:
    """Prove the reader can SELECT but cannot write (even after trying to lift read-only mode)."""
    results = []
    with _connect(dsn, reader_password, autocommit=True) as c0:
        dbs = [
            r[0]
            for r in c0.execute(
                "SELECT datname FROM pg_database WHERE has_database_privilege(datname, 'CONNECT') "
                "AND shobj_description(oid, 'pg_database') LIKE %s ORDER BY datname",
                (MARKER_PREFIX + "%",),
            ).fetchall()
        ]
    for db in dbs:
        with _connect(dsn, reader_password, db, autocommit=True) as c:
            who = c.execute("SELECT current_user").fetchone()[0]
            sch, tbl = c.execute(
                "SELECT table_schema, table_name FROM information_schema.tables "
                "WHERE table_schema NOT IN ('pg_catalog','information_schema') AND table_type = 'BASE TABLE' "
                "ORDER BY 1, 2 LIMIT 1"
            ).fetchone()
            fq = f"{sch}.{tbl}"
            n = c.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.SQL(qt(fq)))).fetchone()[0]
            ro = c.execute("SHOW default_transaction_read_only").fetchone()[0]
            write_errors = []
            for attempt in (
                sql.SQL("INSERT INTO {} DEFAULT VALUES").format(sql.SQL(qt(fq))),
                sql.SQL("CREATE TABLE {}.mizan_probe (x int)").format(sql.Identifier(sch)),
            ):
                try:
                    c.execute(attempt)
                    write_errors.append("WRITE SUCCEEDED")
                except psycopg.Error as e:
                    write_errors.append(type(e).__name__)
            # even with read-only lifted for the session, privileges must block writes
            c.execute("SET default_transaction_read_only = off")
            try:
                c.execute(sql.SQL("INSERT INTO {} DEFAULT VALUES").format(sql.SQL(qt(fq))))
                write_errors.append("WRITE SUCCEEDED")
            except psycopg.Error as e:
                write_errors.append(type(e).__name__)
            results.append(
                {
                    "database": db,
                    "user": who,
                    "select_table": fq,
                    "select_rows": n,
                    "default_transaction_read_only": ro,
                    "write_attempts": write_errors,
                    "ok": all(x != "WRITE SUCCEEDED" for x in write_errors),
                }
            )
    return results


def db_column_counts(dsn: str, password: str | None, dbs: list[str]) -> dict[str, tuple[int, int]]:
    out = {}
    for db in dbs:
        with _connect(dsn, password, db, autocommit=True) as c:
            t, col = c.execute(
                "SELECT count(DISTINCT (table_schema, table_name)), count(*) FROM information_schema.columns "
                "WHERE table_schema NOT IN ('pg_catalog','information_schema')"
            ).fetchone()
            out[db] = (t, col)
    return out
