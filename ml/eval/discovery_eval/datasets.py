"""Evaluation datasets, split by database (never by column).

- Public gold set (`data/gold`, metadata only): `gold_train`, `gold_dev` (for fitting) and the
  frozen `gold_test` split, whose file hash is checked against `data/gold/CHECKSUMS`.
- Synthetic company databases on target-db (localhost:5434): `shifa_clinic` and
  `masar_fintech` are held out; the other four are for fitting. Profiles are read once with
  the scanner's own connector and profiler and cached to `.cache/profiles/<db>.json`, so
  re-runs need no database. The cache holds the (fictional) sample values the rules need; it
  is gitignored.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.modules.discovery.classification import ClassificationContext, ColumnProfile
from app.modules.discovery.classification.datatypes import TableInfo
from app.modules.discovery.eval import (
    GOLD_DIR,
    GoldLabel,
    gold_batch,
    gold_rows,
    synthetic_labels,
    synthetic_profiles,
)

CACHE = Path(__file__).resolve().parents[1] / ".cache"
PROFILE_CACHE = CACHE / "profiles"
FINETUNE_SPLITS = Path(__file__).resolve().parents[2] / "finetune" / "splits.json"
REAL_DIR = Path(__file__).resolve().parents[3] / "data" / "public" / "real"
REAL_CACHE = CACHE / "public_real" / "profiles.json"

Split = Literal["train", "dev", "test"]
GOLD_SETS: dict[str, Split] = {"gold_train": "train", "gold_dev": "dev", "gold_test": "test"}
SYNTHETIC_SETS: dict[str, Split] = {
    "rawabi_retail": "train",
    "nawras_telecom": "train",
    "manara_schools": "train",
    "qafila_logistics": "train",
    "shifa_clinic": "test",
    "masar_fintech": "test",
}
# Phase 8: real public tables (Qatar Open Data, UCI, US open-government portals), profiled with
# Discovery's own file connector; split by source group (data/public/real/splits.json).
REAL_SETS: dict[str, Split] = {
    "public_real_train": "train",
    "public_real_dev": "dev",
    "public_real_test": "test",
}
ALL_SETS: dict[str, Split] = {**GOLD_SETS, **SYNTHETIC_SETS, **REAL_SETS}
TEST_SETS = tuple(name for name, split in ALL_SETS.items() if split == "test")
FIT_SETS = tuple(name for name, split in ALL_SETS.items() if split != "test")
# The three held-out sets of Phases 4-5b (the "pooled 411").
LEGACY_TEST_SETS = ("gold_test", "shifa_clinic", "masar_fintech")


class ChecksumError(RuntimeError):
    pass


def trained_on(model: str) -> frozenset[str]:
    """The evaluation sets a fine-tuned model was trained on (ml/finetune/splits.json): its
    calibration may only use the others (the dev split), never these."""
    if not FINETUNE_SPLITS.is_file():
        return frozenset()
    data = json.loads(FINETUNE_SPLITS.read_text(encoding="utf-8"))
    for block in (data, *(data.get("versions") or {}).values()):
        if model in block.get("models", []):
            train = block.get("train", {})
            return frozenset(
                [*train.get("synthetic", []), *train.get("gold", []), *train.get("real", [])]
            )
    return frozenset()


@dataclass(frozen=True)
class Dataset:
    name: str
    split: Split
    kind: Literal["gold", "synthetic", "public_real"]
    profiles: list[ColumnProfile]
    labels: dict[str, GoldLabel]
    context: ClassificationContext

    @property
    def scored_keys(self) -> frozenset[str]:
        return frozenset(k for k in (p.key for p in self.profiles) if k in self.labels)


def verify_real_checksums(directory: Path = REAL_DIR) -> dict[str, str]:
    """The frozen real-data test file must match `data/public/real/CHECKSUMS`."""
    if not (directory / "CHECKSUMS").is_file():
        raise ChecksumError("data/public/real/CHECKSUMS is missing: the test set is not frozen")
    return verify_gold_checksums(directory)


def verify_gold_checksums(directory: Path = GOLD_DIR) -> dict[str, str]:
    """The frozen gold files must match `CHECKSUMS` byte for byte."""
    expected: dict[str, str] = {}
    for line in (directory / "CHECKSUMS").read_text(encoding="utf-8").splitlines():
        digest, _, name = line.strip().partition("  ")
        if digest and name:
            expected[name.strip()] = digest
    for name, digest in expected.items():
        actual = hashlib.sha256((directory / name).read_bytes()).hexdigest()
        if actual != digest:
            raise ChecksumError(f"{name}: sha256 {actual} != CHECKSUMS {digest}")
    return expected


def _profile_from_dict(data: dict[str, object]) -> ColumnProfile:
    fields = {f.name for f in dataclasses.fields(ColumnProfile)}
    values = {k: v for k, v in data.items() if k in fields}
    values["values"] = tuple(str(v) for v in data.get("values") or ())  # type: ignore[union-attr]
    return ColumnProfile(**values)  # type: ignore[arg-type]


def cached_profiles(
    db: str, *, host: str = "localhost", port: int = 5434, refresh: bool = False
) -> list[ColumnProfile]:
    path = PROFILE_CACHE / f"{db}.json"
    if path.is_file() and not refresh:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [_profile_from_dict(p) for p in data["profiles"]]
    profiles, seconds = synthetic_profiles(db, host=host, port=port, sample_size=500)
    PROFILE_CACHE.mkdir(parents=True, exist_ok=True)
    payload = {
        "db": db,
        "extracted_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "seconds": round(seconds, 2),
        "profiles": [dataclasses.asdict(p) for p in profiles],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return profiles


def real_label_rows(split: Split) -> list[dict[str, object]]:
    """Labelled real public columns of one split (the test file is checked against CHECKSUMS)."""
    if split == "test":
        verify_real_checksums()
        path = REAL_DIR / "public_real_v1_test.jsonl"
    else:
        path = REAL_DIR / "public_real_v1.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [r for r in rows if r["split"] == split]


def load_real(name: str) -> Dataset:
    """Profiles (with their sampled values) come from the local cache that
    `data/public/scripts/real/build_columns.py` writes from the raw downloads; labels and
    table titles from the committed files. Every column of a table is context; only the
    labelled columns are scored."""
    split = REAL_SETS[name]
    rows = real_label_rows(split)
    tables = {
        t["table"]: t
        for t in (
            json.loads(line)
            for line in (REAL_DIR / "tables.jsonl").read_text(encoding="utf-8").splitlines()
            if line
        )
        if t["split"] == split
    }
    if not REAL_CACHE.is_file():
        raise FileNotFoundError(
            f"{REAL_CACHE} is missing: run data/public/scripts/real/build_columns.py"
        )
    cached = json.loads(REAL_CACHE.read_text(encoding="utf-8"))
    profiles = [_profile_from_dict(p) for t in sorted(tables) for p in cached.get(t, [])]
    labels = {
        f"{r['table']}.{r['column']}": GoldLabel(
            str(r["type"]), str(r["pdpl"]), str(r["ndmo"]), str(r.get("language", ""))
        )
        for r in rows
    }
    context = ClassificationContext(
        tables={
            k: TableInfo(comment=t.get("title"), row_count=t.get("rows")) for k, t in tables.items()
        }
    )
    return Dataset(name, split, "public_real", profiles, labels, context)


def load(name: str, *, host: str = "localhost", port: int = 5434) -> Dataset:
    if name not in ALL_SETS:
        raise KeyError(f"unknown dataset {name!r}; choose from {sorted(ALL_SETS)}")
    split = ALL_SETS[name]
    if name in REAL_SETS:
        return load_real(name)
    context = ClassificationContext()  # no source name: the same input for every approach
    if name in GOLD_SETS:
        verify_gold_checksums()
        profiles, labels = gold_batch(gold_rows(split))
        return Dataset(name, split, "gold", profiles, labels, context)
    profiles = cached_profiles(name, host=host, port=port)
    return Dataset(name, split, "synthetic", profiles, synthetic_labels(name), context)
