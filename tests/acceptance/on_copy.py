"""Run the acceptance suite on a disposable copy of the stack's database.

The suite creates records through the API (a legacy source and its scan, processing activities,
approvals, notes, conversations), and the API has no way to delete some of them (processing
activities are kept for the record). So it does not run on the demo database itself:

1. stop `api` and `worker`, copy the database (`CREATE DATABASE <db>_acceptance_<time>
   TEMPLATE <db>`), and start `api` and `worker` on the copy (`--no-deps`: the database
   container is not touched);
2. run pytest on `tests/acceptance` against the stack as usual (the web container resolves the
   API at request time, so the same URL serves the copy);
3. always switch `api` and `worker` back to the demo database, even when the run fails.

The copy is kept for inspection (its name is printed); drop it when done, for example
`docker compose exec db psql -U postgres -c "DROP DATABASE <name>"`. Nothing here drops a
database.

    uv run --project tests/acceptance python tests/acceptance/on_copy.py -v \
        --report docs/acceptance-report.md

Arguments are passed to pytest. MIZAN_KEEP_COPY_ATTACHED=1 leaves the stack on the copy.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

REPO = Path(__file__).resolve().parents[2]


def _env() -> dict[str, str]:
    values: dict[str, str] = {}
    path = REPO / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return values


def compose(*args: str, env: dict[str, str] | None = None, check: bool = True) -> str:
    result = subprocess.run(  # noqa: S603 - fixed program, arguments built here
        ["docker", "compose", *args],  # noqa: S607
        cwd=REPO,
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
        check=False,
    )
    if check and result.returncode != 0:
        raise SystemExit(f"docker compose {' '.join(args[:3])}… failed: {result.stderr[-400:]}")
    return result.stdout


def psql(sql: str) -> None:
    compose(
        "exec",
        "-T",
        "db",
        "psql",
        "-v",
        "ON_ERROR_STOP=1",
        "-U",
        "postgres",
        "-d",
        "postgres",
        "-c",
        sql,
    )


def wait_healthy(url: str, timeout: float = 240.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(3)
    raise SystemExit(f"the API did not become healthy at {url}")


def attach(database: str | None) -> None:
    """Start api and worker on `database` (None: the configured one)."""
    override = {"POSTGRES_DB": database} if database else None
    compose("up", "-d", "--no-deps", "--force-recreate", "api", "worker", env=override)
    wait_healthy(os.environ.get("MIZAN_API_HEALTH", "http://localhost:8000/api/health"))


def main() -> int:
    env = _env()
    source = os.environ.get("POSTGRES_DB") or env.get("POSTGRES_DB", "governance")
    owner = env.get("APP_DB_USER", "mizan")
    copy = f"{source}_acceptance_{datetime.now(UTC).strftime('%Y%m%d%H%M')}"
    print(f"copying {source} to {copy} …", flush=True)
    compose("stop", "api", "worker")
    try:
        psql(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            f"WHERE datname = '{source}' AND pid <> pg_backend_pid()"
        )
        psql(f'CREATE DATABASE "{copy}" TEMPLATE "{source}" OWNER "{owner}"')
        psql(f'REVOKE ALL ON DATABASE "{copy}" FROM PUBLIC')
        attach(copy)
        print(f"api and worker now use {copy}; running the acceptance suite", flush=True)
        code = subprocess.call(  # noqa: S603
            [sys.executable, "-m", "pytest", str(REPO / "tests" / "acceptance"), *sys.argv[1:]],
            cwd=REPO,
            env={**os.environ, "MIZAN_ACCEPTANCE_DATABASE": copy},
        )
    finally:
        if os.environ.get("MIZAN_KEEP_COPY_ATTACHED") != "1":
            attach(None)
            print(f"api and worker are back on {source}", flush=True)
    print(f"the copy {copy} is kept for inspection; drop it when done", flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
