"""scripts/setup.sh writes a random value for every generated secret into .env."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SH = shutil.which("sh")


@pytest.mark.skipif(SH is None, reason="needs a POSIX shell")
def test_setup_sh_generates_every_secret(tmp_path: Path) -> None:
    # Regression: the demo DB passwords once stayed "__generated__".
    (tmp_path / "scripts").mkdir()
    shutil.copy(REPO / "scripts" / "setup.sh", tmp_path / "scripts" / "setup.sh")
    shutil.copy(REPO / ".env.example", tmp_path / ".env.example")
    result = subprocess.run(  # noqa: S603 - the repository's own setup script
        [str(SH), "scripts/setup.sh", "--no-start"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    lines = (tmp_path / ".env").read_text(encoding="utf-8").splitlines()
    values = dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
    assert not [k for k, v in values.items() if "__generated__" in v]
    for key in (
        "POSTGRES_PASSWORD",
        "APP_DB_PASSWORD",
        "SECRET_KEY",
        "ENCRYPTION_KEY",
        "ADMIN_PASSWORD",
        "DEMO_PASSWORD",
        "TARGET_DB_PASSWORD",
        "TARGET_DB_READER_PASSWORD",
    ):
        assert len(values[key]) >= 16, key
    assert values["APP_DB_PASSWORD"] in values["DATABASE_URL"]
