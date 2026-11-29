"""Command-line interface: ``python -m mizan_synth <command>``.

Passwords are never taken from the command line (they would show up in the
process list); they come from environment variables named by ``--password-env``
or from libpq's own ``PGPASSWORD``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

from . import __version__


def _pw(env_name: str | None) -> str | None:
    if not env_name:
        return None
    val = os.environ.get(env_name)
    return val or None


def cmd_build(a: argparse.Namespace) -> int:
    from .build import build_all

    t0 = time.perf_counter()
    print(f"mizan_synth {__version__}: building seed={a.seed} scale={a.scale} -> {a.out}")
    top = build_all(a.seed, Path(a.out), scale=a.scale, only=a.only)
    print(f"done in {time.perf_counter() - t0:.1f}s, content sha256 {top['content_sha256'][:16]}...")
    return 0


def cmd_load(a: argparse.Namespace) -> int:
    from .load import load

    t0 = time.perf_counter()
    res = load(a.dsn, Path(a.out), password=_pw(a.password_env), force=a.force, only=a.only)
    for r in res:
        extra = f" {r['rows']:,} rows" if "rows" in r else ""
        print(f"  {r['database']:<18} {r['action']}{extra} ({r['seconds']}s)")
    print(f"load finished in {time.perf_counter() - t0:.1f}s")
    return 0


def cmd_create_reader(a: argparse.Namespace) -> int:
    from .load import create_reader

    rp = _pw(a.reader_password_env)
    if not rp:
        print(f"environment variable {a.reader_password_env} is not set", file=sys.stderr)
        return 2
    dbs = create_reader(a.dsn, password=_pw(a.password_env), reader_password=rp, role=a.role)
    print(f"role {a.role}: CONNECT + USAGE + SELECT on {', '.join(dbs)}; default_transaction_read_only=on")
    return 0


def cmd_check_reader(a: argparse.Namespace) -> int:
    from .load import check_reader

    res = check_reader(a.dsn, reader_password=_pw(a.password_env), role=a.role)
    ok = True
    for r in res:
        ok &= r["ok"]
        print(
            f"  {r['database']:<18} user={r['user']} SELECT {r['select_table']} -> {r['select_rows']} rows; "
            f"read_only={r['default_transaction_read_only']}; writes blocked: {', '.join(r['write_attempts'])}"
        )
    if not res:
        print("reader can connect to no synthetic database", file=sys.stderr)
        return 1
    print("OK: reader is read-only" if ok else "FAIL: reader could write")
    return 0 if ok else 1


def cmd_seed(a: argparse.Namespace) -> int:
    """Container entry point: wait for the server, load (idempotent), refresh the reader role."""
    import psycopg

    from .load import create_reader, load

    pw = _pw(a.password_env)
    for attempt in range(60):
        try:
            psycopg.connect(a.dsn, password=pw, connect_timeout=3).close()
            break
        except psycopg.OperationalError as e:
            if attempt == 59:
                raise
            print(f"waiting for database ({e.__class__.__name__})...")
            time.sleep(2)
    t0 = time.perf_counter()
    for r in load(a.dsn, Path(a.out), password=pw, force=a.force):
        extra = f" {r['rows']:,} rows" if "rows" in r else ""
        print(f"  {r['database']:<18} {r['action']}{extra} ({r['seconds']}s)")
    print(f"load finished in {time.perf_counter() - t0:.1f}s")
    rp = _pw(a.reader_password_env)
    if not rp:
        print(f"{a.reader_password_env} not set: reader role NOT created", file=sys.stderr)
        return 2
    dbs = create_reader(a.dsn, password=pw, reader_password=rp, role=a.role)
    print(f"role {a.role}: CONNECT + USAGE + SELECT on {len(dbs)} databases; default_transaction_read_only=on")
    return 0


def cmd_stats(a: argparse.Namespace) -> int:
    out = Path(a.out)
    top = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    styles = ["clear", "transliterated", "arabic", "abbreviated", "cryptic", "misleading", "free_text", "json"]
    pdpls = ["non_personal", "personal", "sensitive"]
    grid: Counter = Counter()
    types: Counter = Counter()
    print(f"{'database':<18} {'split':<6} {'tables':>6} {'columns':>7} {'rows':>10}")
    for d in top["databases"]:
        print(f"{d['database']:<18} {d['split']:<6} {d['tables']:>6} {d['columns']:>7} {d['rows']:>10,}")
        labels = json.loads((out / d["database"] / "labels.json").read_text(encoding="utf-8"))
        for c in labels["columns"]:
            grid[(c["pdpl"], c["naming_style"])] += 1
            types[c["type"]] += 1
    if a.dsn:
        from .load import db_column_counts

        live = db_column_counts(a.dsn, _pw(a.password_env), [d["database"] for d in top["databases"]])
        print("\nlive database (information_schema):")
        for d in top["databases"]:
            t, c = live[d["database"]]
            status = "match" if (t, c) == (d["tables"], d["columns"]) else "MISMATCH"
            print(f"  {d['database']:<18} {t:>4} tables {c:>5} columns  [{status} with labels]")
    print("\nlabel distribution: PDPL category x naming style (columns)")
    print(f"{'':<14}" + "".join(f"{s[:10]:>11}" for s in styles) + f"{'total':>8}")
    for p in pdpls:
        row = [grid[(p, s)] for s in styles]
        print(f"{p:<14}" + "".join(f"{x:>11}" for x in row) + f"{sum(row):>8}")
    tot = [sum(grid[(p, s)] for p in pdpls) for s in styles]
    print(f"{'total':<14}" + "".join(f"{x:>11}" for x in tot) + f"{sum(tot):>8}")
    if a.types:
        print("\ncolumns per taxonomy type:")
        for k, v in types.most_common():
            print(f"  {k:<28}{v:>5}")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="mizan_synth", description="Fictional Saudi company databases with ground-truth labels")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="generate all databases into an output folder")
    b.add_argument("--seed", type=int, default=42)
    b.add_argument("--out", default="output")
    b.add_argument("--scale", type=float, default=1.0, help="row-count multiplier (tests use small scales)")
    b.add_argument("--only", nargs="*", help="build only these databases")
    b.set_defaults(fn=cmd_build)

    def conn_args(sp: argparse.ArgumentParser, default_env: str) -> None:
        sp.add_argument("--dsn", required=True, help="libpq DSN of the admin connection (no password inside)")
        sp.add_argument("--password-env", default=default_env, help="env var holding the password (default %(default)s)")

    ld = sub.add_parser("load", help="load built databases (idempotent; --force recreates)")
    conn_args(ld, "TARGET_DB_PASSWORD")
    ld.add_argument("--out", default="output")
    ld.add_argument("--force", action="store_true")
    ld.add_argument("--only", nargs="*")
    ld.set_defaults(fn=cmd_load)

    cr = sub.add_parser("create-reader", help="create/refresh the read-only role")
    conn_args(cr, "TARGET_DB_PASSWORD")
    cr.add_argument("--reader-password-env", default="TARGET_DB_READER_PASSWORD")
    cr.add_argument("--role", default="mizan_reader")
    cr.set_defaults(fn=cmd_create_reader)

    ck = sub.add_parser("check-reader", help="prove the reader role can SELECT but not write")
    conn_args(ck, "TARGET_DB_READER_PASSWORD")
    ck.add_argument("--role", default="mizan_reader")
    ck.set_defaults(fn=cmd_check_reader)

    sd = sub.add_parser("seed", help="container entry point: wait, load, create reader")
    conn_args(sd, "TARGET_DB_PASSWORD")
    sd.add_argument("--out", default="output")
    sd.add_argument("--force", action="store_true")
    sd.add_argument("--reader-password-env", default="TARGET_DB_READER_PASSWORD")
    sd.add_argument("--role", default="mizan_reader")
    sd.set_defaults(fn=cmd_seed)

    st = sub.add_parser("stats", help="table/column counts and label distribution")
    st.add_argument("--out", default="output")
    st.add_argument("--dsn", help="optional: also count columns in the live databases")
    st.add_argument("--password-env", default="TARGET_DB_PASSWORD")
    st.add_argument("--types", action="store_true", help="also list columns per taxonomy type")
    st.set_defaults(fn=cmd_stats)

    a = p.parse_args(argv)
    return a.fn(a)
