"""Shared fixtures. `tools/` is on sys.path via [tool.pytest.ini_options] pythonpath."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import risk_engine
from verify import Library

LEGAL = Path(__file__).resolve().parent.parent
REPO = LEGAL.parent.parent
SCENARIOS = REPO / "data" / "scenarios"


def scenario_files(kind: str) -> list[Path]:
    return sorted((SCENARIOS / kind).glob("*.json"))


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sources_present(lib: Library) -> bool:
    return all(lib.text(sid)[0] is not None for sid, s in lib.sources.items()
               if s.get("local_file") or s.get("format") == "html")


@pytest.fixture(scope="session")
def lib() -> Library:
    return Library(REPO)


@pytest.fixture(scope="session")
def rules() -> dict:
    return risk_engine.load_rules()
