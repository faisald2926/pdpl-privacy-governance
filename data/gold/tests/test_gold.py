"""Validator for the gold set: taxonomy keys, derived fields, split hygiene, frozen test checksum."""
import hashlib
import json
from pathlib import Path

import pytest

GOLD = Path(__file__).resolve().parent.parent
TAX = json.loads((GOLD.parent / "taxonomy" / "classification-taxonomy.json").read_text(encoding="utf-8"))
TYPES = {t["key"]: t for t in TAX["types"]}
PDPL = {c["key"] for c in TAX["pdpl_categories"]}
FLAGS = {f["key"] for f in TAX["special_flags"]}
NDMO = {c["key"]: c["rank"] for c in TAX["ndmo_levels"]}
IDENT = set(TAX["identifier_strength"])
ART_1_11 = {"health", "genetic", "biometric", "criminal", "belief", "ethnic", "parent_unknown"}


@pytest.fixture(scope="module")
def rows():
    return [json.loads(l) for l in (GOLD / "public_gold_v1.jsonl").read_text(encoding="utf-8").splitlines()]


def test_size_and_databases(rows):
    assert len(rows) >= 450
    assert len({r["database"] for r in rows}) >= 25


def test_ids_unique(rows):
    assert len({r["id"] for r in rows}) == len(rows)


def test_labels_use_valid_taxonomy_keys(rows):
    for r in rows:
        assert r["type"] in TYPES, r["id"]
        assert r["pdpl"] in PDPL, r["id"]
        assert set(r["flags"]) <= FLAGS, r["id"]
        assert r["ndmo"] in NDMO, r["id"]
        assert r["identifier"] in IDENT, r["id"]
        assert r["domain"] == TYPES[r["type"]]["domain"], r["id"]
        assert r["rationale"] and "\t" not in r["rationale"], r["id"]
        assert r["label_source"] == "assistant_draft" and r["needs_human_check"] is True


def test_sensitive_floor_rule(rows):
    for r in rows:
        if set(r["flags"]) & ART_1_11:
            assert r["pdpl"] == "sensitive" and NDMO[r["ndmo"]] >= NDMO["secret"], r["id"]
        if r["pdpl"] == "sensitive":
            assert set(r["flags"]) & ART_1_11, r["id"]


def test_flags_not_below_type_defaults(rows):
    for r in rows:
        assert set(TYPES[r["type"]]["flags"]) <= set(r["flags"]), r["id"]


def test_no_database_in_two_splits(rows):
    seen = {}
    for r in rows:
        assert seen.setdefault(r["database"], r["split"]) == r["split"], r["database"]
    splits = json.loads((GOLD / "splits.json").read_text(encoding="utf-8"))["databases"]
    assert splits == seen
    assert set(seen.values()) == {"train", "dev", "test"}


def test_split_ratio_roughly_60_15_25(rows):
    n = len(rows)
    share = {s: sum(r["split"] == s for r in rows) / n for s in ("train", "dev", "test")}
    assert abs(share["train"] - 0.60) < 0.08 and abs(share["dev"] - 0.15) < 0.06 and abs(share["test"] - 0.25) < 0.08


def test_frozen_checksums():
    for line in (GOLD / "CHECKSUMS").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        assert hashlib.sha256((GOLD / name).read_bytes()).hexdigest() == digest, f"{name} changed"


def test_test_file_matches_split(rows):
    test_ids = {json.loads(l)["id"] for l in (GOLD / "public_gold_v1_test.jsonl").read_text(
        encoding="utf-8").splitlines()}
    assert test_ids == {r["id"] for r in rows if r["split"] == "test"}
