from __future__ import annotations

import json
from pathlib import Path

import pytest

from mizan_synth.build import build_all

TEST_SEED = 42
TEST_SCALE = 0.15  # ~15 % of full row counts: fast, but every table still has rows


@pytest.fixture(scope="session")
def built(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("synth_a")
    build_all(TEST_SEED, out, scale=TEST_SCALE, quiet=True)
    return out


@pytest.fixture(scope="session")
def top_manifest(built) -> dict:
    return json.loads((built / "manifest.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def labels(built, top_manifest) -> dict[str, dict]:
    return {
        d["database"]: json.loads((built / d["database"] / "labels.json").read_text(encoding="utf-8"))
        for d in top_manifest["databases"]
    }


@pytest.fixture(scope="session")
def quality(built, top_manifest) -> dict[str, dict]:
    return {
        d["database"]: json.loads((built / d["database"] / "quality_defects.json").read_text(encoding="utf-8"))
        for d in top_manifest["databases"]
    }
