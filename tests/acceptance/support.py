"""Shared helpers for the acceptance suite: configuration, an HTTP client per user, polling,
the hand-written scenario files and fictional test data.

Credentials come from the environment (MIZAN_ADMIN_PASSWORD, MIZAN_DEMO_PASSWORD) or, when those
are not set, from the repository's .env that scripts/setup created. They are never printed.
"""

from __future__ import annotations

import json
import os
import random
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

import httpx

REPO = Path(__file__).resolve().parents[2]
SCENARIOS = REPO / "data" / "scenarios"
CSRF = {"X-Requested-With": "mizan"}
T = TypeVar("T")


# --------------------------------------------------------------------------- configuration
def _dotenv() -> dict[str, str]:
    path = REPO / ".env"
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


class Config:
    def __init__(self) -> None:
        env = _dotenv()
        self.base_url = os.environ.get("MIZAN_URL", "http://localhost:8080").rstrip("/")
        self.admin_username = os.environ.get(
            "MIZAN_ADMIN_USERNAME", env.get("ADMIN_USERNAME", "admin")
        )
        self._admin_password = os.environ.get("MIZAN_ADMIN_PASSWORD", env.get("ADMIN_PASSWORD", ""))
        self._demo_password = os.environ.get("MIZAN_DEMO_PASSWORD", env.get("DEMO_PASSWORD", ""))
        # docker compose is used only for read-only checks: known synthetic values in the
        # demo company DB and the containers' logs. MIZAN_SKIP_DOCKER=1 skips those checks.
        self.use_docker = os.environ.get("MIZAN_SKIP_DOCKER", "") != "1"
        self._env = env

    def env(self, key: str) -> str:
        """A configuration value (environment first, then .env), e.g. to search answers for a
        secret. Never print it."""
        return os.environ.get(key) or self._env.get(key, "")

    def password(self, username: str) -> str:
        secret = self._admin_password if username == self.admin_username else self._demo_password
        if not secret:
            raise RuntimeError(
                "No password for the demo users: set MIZAN_ADMIN_PASSWORD / MIZAN_DEMO_PASSWORD "
                "or run scripts/setup first (it writes .env)."
            )
        return secret


CONFIG = Config()


# --------------------------------------------------------------------------- HTTP client
class ApiError(AssertionError):
    pass


class Api:
    """A logged-in session for one user. Paths are relative to /api."""

    def __init__(self, username: str, *, login: bool = True) -> None:
        self.username = username
        self.http = httpx.Client(base_url=f"{CONFIG.base_url}/api", timeout=120.0, headers=CSRF)
        if login:
            response = self.http.post(
                "/auth/login",
                json={"username": username, "password": CONFIG.password(username)},
            )
            if response.status_code != 200:
                raise ApiError(f"login failed for {username}: HTTP {response.status_code}")

    def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        return self.http.request(method, path, **kwargs)

    def get(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", path, **kwargs)

    def patch(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("PATCH", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("PUT", path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("DELETE", path, **kwargs)

    def ok(self, method: str, path: str, expect: int | tuple[int, ...] = 200, **kwargs: Any) -> Any:
        """The JSON body of a call that must answer `expect` (an error names the API error code)."""
        response = self.request(method, path, **kwargs)
        allowed = (expect,) if isinstance(expect, int) else expect
        if response.status_code not in allowed:
            raise ApiError(
                f"{method} {path} -> HTTP {response.status_code}, expected {allowed}: "
                f"{error_code(response)}"
            )
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    def close(self) -> None:
        self.http.close()


def error_code(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        return str(body["error"].get("code"))
    return json.dumps(body)[:200]


# --------------------------------------------------------------------------- polling
def wait_until(
    probe: Callable[[], T | None], *, timeout: float = 120.0, interval: float = 1.0, what: str = ""
) -> T:
    """Call `probe` until it returns something truthy; fail after `timeout` seconds."""
    deadline = time.monotonic() + timeout
    last: T | None = None
    while time.monotonic() < deadline:
        last = probe()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"timed out after {timeout:.0f} s waiting for {what or 'a condition'}")


# --------------------------------------------------------------------------- scenarios
def scenario(kind: str, case_id: str) -> dict[str, Any]:
    """A hand-written scenario from data/scenarios (the same files the engines are tested on)."""
    path = next((SCENARIOS / kind).glob(f"{case_id}-*.json"))
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def activity_body(facts: dict[str, Any], name: str, owner: str, **extra: Any) -> dict[str, Any]:
    """A Risk create body from scenario facts (data categories become declared elements)."""
    skip = {"activity_id", "activity_name", "purpose", "data_categories", "derived", "computed"}
    body: dict[str, Any] = {
        "name": {"en": name, "ar": name},
        "owner": owner,
        "facts": {k: v for k, v in facts.items() if k not in skip},
        "data_categories": [
            {
                "label": c["type"],
                "type": c["type"],
                "pdpl_category": c.get("pdpl_category"),
                "flags": c.get("flags") or [],
            }
            for c in facts.get("data_categories") or []
        ],
    }
    if facts.get("purpose"):
        body["purpose"] = {"en": facts["purpose"], "ar": facts["purpose"]}
    body.update(extra)
    return body


# --------------------------------------------------------------------------- fictional data
def _luhn_check_digit(body: str) -> str:
    total = 0
    for i, ch in enumerate(reversed(body)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return str((10 - total % 10) % 10)


def fictional_national_id(rng: random.Random, valid: bool = True) -> str:
    """A 10-digit number in the Saudi ID shape; it passes (or fails) the Luhn check only."""
    body = "1" + "".join(str(rng.randrange(10)) for _ in range(8))
    check = _luhn_check_digit(body)
    if not valid:
        check = str((int(check) + 1 + rng.randrange(8)) % 10)
    return body + check


def fictional_iban(rng: random.Random) -> str:
    """An SA IBAN shape with a valid mod-97 check (bank code 80 is fictional here)."""
    bban = "80" + "".join(str(rng.randrange(10)) for _ in range(18))
    numeric = "".join(str(int(c, 36)) for c in bban + "SA00")
    check = 98 - int(numeric) % 97
    return f"SA{check:02d}{bban}"


def legacy_csv(run_id: str) -> tuple[str, str, dict[str, list[str]]]:
    """A legacy export with cryptic and misleading headers. Returns (filename, text, values).

    c1: national IDs (a few fail the checksum, a quality defect); c2: mobile numbers;
    memo: free text about illnesses (sensitive content behind a neutral name); acct: one company
    refund IBAN on every row (personal by the rules, a company account in fact); ref_no:
    e-mail addresses behind a reference-like name; remarks: personal free text, no health terms;
    grp: short codes nobody documented (the rules cannot tell what they are).
    """
    rng = random.Random(f"mizan-acceptance-{run_id}")
    ids = [fictional_national_id(rng, valid=(i % 10 != 0)) for i in range(80)]
    phones = [f"05{rng.randrange(10**7, 10**8)}" for _ in range(80)]
    illnesses = ["مريض بالسكري", "يعاني من ضغط الدم", "حامل في الشهر السابع", "مريض ربو"]
    memos = [f"العميل {illnesses[i % 4]} ويحتاج توصيلاً سريعاً للأدوية" for i in range(80)]
    company_iban = fictional_iban(rng)
    emails = [f"member{rng.randrange(10**5, 10**6)}@example.com" for _ in range(80)]
    remarks = [f"طلب العميل تغيير موعد التوصيل إلى المساء رقم الطلب {1000 + i}" for i in range(80)]
    groups = [f"G{rng.randrange(1, 13):02d}" for _ in range(80)]
    header = "row,c1,c2,memo,acct,ref_no,remarks,grp"
    lines = [header] + [
        f"{i + 1},{ids[i]},{phones[i]},{memos[i]},{company_iban},{emails[i]},{remarks[i]},{groups[i]}"
        for i in range(80)
    ]
    values = {"c1": ids, "c2": phones, "ref_no": emails, "acct": [company_iban]}
    return f"legacy_export_{run_id}.csv", "\n".join(lines) + "\n", values


# --------------------------------------------------------------------------- docker (read-only)
def compose(*args: str, timeout: float = 60.0) -> str:
    """Run `docker compose <args>` in the repository root and return stdout (UTF-8)."""
    result = subprocess.run(
        ["docker", "compose", *args],
        cwd=REPO,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(f"docker compose {args[0]} failed with exit code {result.returncode}")
    return result.stdout.decode("utf-8", errors="replace")


def target_values(sql: str, database: str = "rawabi_retail") -> list[str]:
    """Values read from the demo company DB (fictional), as its read-only role would see them."""
    out = compose("exec", "-T", "target-db", "psql", "-U", "postgres", "-d", database, "-tAc", sql)
    return [line.strip() for line in out.splitlines() if line.strip()]


def git_commit() -> str:
    """The suite's commit, flagged when the suite's own files have local edits."""
    try:
        sha = (
            subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, check=True
            )
            .stdout.decode()
            .strip()
        )
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no", "--", "tests/acceptance"],
            cwd=REPO,
            capture_output=True,
            check=True,
        ).stdout.strip()
        return f"{sha}{' (with uncommitted changes)' if dirty else ''}"
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
