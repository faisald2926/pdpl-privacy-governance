"""Offline evaluation of the rules-only classifier (the pure pipeline, no platform DB).

    uv run python -m app.modules.discovery.eval gold --split test
    uv run python -m app.modules.discovery.eval synthetic --db shifa_clinic --db masar_fintech
    uv run python -m app.modules.discovery.eval report          # every held-out set, markdown
    uv run python -m app.modules.discovery.eval fit-calibration # train+dev only, never test

Gold rows (data/gold) carry metadata only (name, type, description, sibling columns); the
synthetic databases are profiled live (localhost:5434 by default) with the scanner's own
connector and profiler, and scored against their generated `labels.json`.
Never tune on the test splits: `gold --split test` and the two test databases are for
reporting only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.ai.calibration import AgreementFeatures, Calibrator, DefaultCalibrator
from app.modules.discovery.classification import (
    ClassificationContext,
    ColumnDecision,
    ColumnProfile,
    classify_columns,
)
from app.modules.discovery.classification.calibration import fit_isotonic, save_artifact
from app.modules.discovery.taxonomy import pdpl_rank

REPO = Path(__file__).resolve().parents[4]
GOLD_DIR = REPO / "data" / "gold"


def _synthetic_output() -> Path:
    """Generated output is gitignored: look in this checkout, then in the main checkout
    (when running from a worktree under .claude/worktrees)."""
    configured = os.environ.get("MIZAN_SYNTHETIC_OUTPUT")
    if configured:
        return Path(configured)
    for root in (REPO, *REPO.parents):
        candidate = root / "data" / "synthetic" / "output"
        if (candidate / "manifest.json").is_file():
            return candidate
    return REPO / "data" / "synthetic" / "output"


SYNTHETIC_OUTPUT = _synthetic_output()
TEST_DATABASES = ("shifa_clinic", "masar_fintech")
TRAIN_DATABASES = ("rawabi_retail", "nawras_telecom", "manara_schools", "qafila_logistics")


@dataclass(frozen=True)
class GoldLabel:
    type_key: str
    pdpl: str
    ndmo: str
    naming_style: str = ""


@dataclass
class Metrics:
    name: str
    n: int = 0
    pdpl_correct: int = 0
    type_correct: int = 0
    ndmo_correct: int = 0
    gold_sensitive: int = 0
    sensitive_found: int = 0
    gold_personal_or_sensitive: int = 0
    personal_or_sensitive_found: int = 0
    gold_non_personal: int = 0
    over_flagged: int = 0
    under_flagged: int = 0
    review: int = 0
    high: int = 0
    high_correct: int = 0
    confusion: Counter[tuple[str, str]] = field(default_factory=Counter)
    by_style: dict[str, list[int]] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def add(self, decision: ColumnDecision, gold: GoldLabel, label: str) -> None:
        self.n += 1
        pred = decision.pdpl_category
        ok = pred == gold.pdpl
        self.pdpl_correct += ok
        self.type_correct += decision.type_key == gold.type_key
        self.ndmo_correct += decision.ndmo_level == gold.ndmo
        if gold.pdpl == "sensitive":
            self.gold_sensitive += 1
            self.sensitive_found += pred == "sensitive"
        if gold.pdpl != "non_personal":
            self.gold_personal_or_sensitive += 1
            self.personal_or_sensitive_found += pred != "non_personal"
        else:
            self.gold_non_personal += 1
            self.over_flagged += pred != "non_personal"
        self.under_flagged += pdpl_rank(pred) < pdpl_rank(gold.pdpl)
        self.review += decision.needs_review
        if decision.band == "high":
            self.high += 1
            self.high_correct += ok
        self.confusion[(gold.pdpl, pred)] += 1
        style = self.by_style.setdefault(gold.naming_style or "-", [0, 0])
        style[0] += 1
        style[1] += ok
        if not ok or decision.type_key != gold.type_key:
            self.errors.append(
                f"{label}: gold={gold.type_key}/{gold.pdpl} pred={decision.type_key}/{pred}"
                f" band={decision.band} c={decision.certainty:.2f}"
            )

    @staticmethod
    def _pct(a: int, b: int) -> str:
        return f"{100 * a / b:.1f}%" if b else "n/a"

    def row(self) -> dict[str, str]:
        return {
            "set": self.name,
            "columns": str(self.n),
            "pdpl_accuracy": self._pct(self.pdpl_correct, self.n),
            "sensitive_recall": self._pct(self.sensitive_found, self.gold_sensitive),
            "personal_or_sensitive_recall": self._pct(
                self.personal_or_sensitive_found, self.gold_personal_or_sensitive
            ),
            "over_flag_rate": self._pct(self.over_flagged, self.gold_non_personal),
            "under_flag_rate": self._pct(self.under_flagged, self.n),
            "type_accuracy": self._pct(self.type_correct, self.n),
            "ndmo_accuracy": self._pct(self.ndmo_correct, self.n),
            "review_share": self._pct(self.review, self.n),
            "high_band_share": self._pct(self.high, self.n),
            "high_band_pdpl_precision": self._pct(self.high_correct, self.high),
        }


# ------------------------------------------------------------------ gold set
def gold_rows(split: str) -> list[dict[str, Any]]:
    path = GOLD_DIR / ("public_gold_v1_test.jsonl" if split == "test" else "public_gold_v1.jsonl")
    rows = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    return [r for r in rows if split == "all" or r["split"] == split]


def gold_batch(
    rows: Sequence[dict[str, Any]], *, use_descriptions: bool = True
) -> tuple[list[ColumnProfile], dict[str, GoldLabel]]:
    """Profiles for every column of every table mentioned (siblings give table context);
    only labelled columns are scored."""
    profiles: dict[str, ColumnProfile] = {}
    labels: dict[str, GoldLabel] = {}
    for row in rows:
        schema = row["database"]
        for sibling in row.get("table_columns") or []:
            key = f"{schema}.{row['table']}.{sibling}"
            profiles.setdefault(
                key, ColumnProfile(key=key, schema=schema, table=row["table"], column=sibling)
            )
        key = f"{schema}.{row['table']}.{row['column']}"
        profiles[key] = ColumnProfile(
            key=key,
            schema=schema,
            table=row["table"],
            column=row["column"],
            data_type=row.get("data_type") or "",
            comment=(row.get("description") or None) if use_descriptions else None,
            values=tuple(str(x) for x in row.get("value_examples") or []),
        )
        labels[key] = GoldLabel(row["type"], row["pdpl"], row["ndmo"], row.get("confidence", ""))
    return list(profiles.values()), labels


def evaluate(
    name: str,
    profiles: Sequence[ColumnProfile],
    labels: dict[str, GoldLabel],
    context: ClassificationContext | None = None,
) -> tuple[Metrics, list[tuple[ColumnDecision, GoldLabel]]]:
    decisions = classify_columns(profiles, context)
    metrics = Metrics(name)
    scored: list[tuple[ColumnDecision, GoldLabel]] = []
    for decision in decisions:
        gold = labels.get(decision.key)
        if gold is None:
            continue
        metrics.add(decision, gold, decision.key)
        scored.append((decision, gold))
    return metrics, scored


# ------------------------------------------------------------------ synthetic databases
def synthetic_labels(db: str) -> dict[str, GoldLabel]:
    data = json.loads((SYNTHETIC_OUTPUT / db / "labels.json").read_text(encoding="utf-8"))
    return {
        f"{c['schema']}.{c['table']}.{c['column']}": GoldLabel(
            c["type"], c["pdpl"], c["ndmo"], c.get("naming_style", "")
        )
        for c in data["columns"]
    }


def synthetic_profiles(
    db: str, *, host: str, port: int, sample_size: int
) -> tuple[list[ColumnProfile], float]:
    from app.modules.discovery.connectors.base import ConnectionConfig
    from app.modules.discovery.connectors.postgres import PostgresConnector
    from app.modules.discovery.profiling import build_profiles

    password = os.environ.get("TARGET_DB_READER_PASSWORD") or _dotenv("TARGET_DB_READER_PASSWORD")
    config = ConnectionConfig(
        kind="postgresql",
        host=host,
        port=port,
        database=db,
        username="mizan_reader",
        password=password or "",
        sample_size=sample_size,
    )
    started = time.monotonic()
    with PostgresConnector(config) as connector:
        snapshot = connector.snapshot()
    profiles = build_profiles(snapshot)
    return profiles, time.monotonic() - started


def _dotenv(key: str) -> str | None:
    for candidate in (REPO / ".env", REPO.parent.parent.parent / ".env"):
        if candidate.is_file():
            for line in candidate.read_text(encoding="utf-8").splitlines():
                name, sep, value = line.partition("=")
                if sep and name.strip() == key:
                    return value.strip()
    return None


# ------------------------------------------------------------------ calibration
def calibration_pairs(
    scored: Iterable[tuple[ColumnDecision, GoldLabel]],
) -> tuple[list[float], list[bool]]:
    scores: list[float] = []
    outcomes: list[bool] = []
    for decision, gold in scored:
        usable = [s for s in decision.signals if s.strength >= 0.2 or s.hard]
        features = AgreementFeatures.from_signals(
            usable,
            decision.pdpl_category,
            strong_disagreement="referee.strong_disagreement" in {r.key for r in decision.reasons},
        )
        scores.append(features.score)
        outcomes.append(decision.pdpl_category == gold.pdpl)
    return scores, outcomes


def expected_calibration_error(
    scored: Sequence[tuple[ColumnDecision, GoldLabel]], bins: int = 10
) -> float:
    if not scored:
        return 0.0
    buckets: dict[int, list[tuple[float, bool]]] = {}
    for decision, gold in scored:
        index = min(int(decision.certainty * bins), bins - 1)
        buckets.setdefault(index, []).append(
            (decision.certainty, decision.pdpl_category == gold.pdpl)
        )
    total = len(scored)
    error = 0.0
    for items in buckets.values():
        confidence = sum(c for c, _ in items) / len(items)
        accuracy = sum(1 for _, ok in items if ok) / len(items)
        error += len(items) / total * abs(confidence - accuracy)
    return round(error, 4)


# ------------------------------------------------------------------ CLI
def _print(metrics: Sequence[Metrics], *, errors: int) -> None:
    rows = [m.row() for m in metrics]
    headers = list(rows[0])
    print("| " + " | ".join(headers) + " |")
    print("|" + "---|" * len(headers))
    for row in rows:
        print("| " + " | ".join(row[h] for h in headers) + " |")
    for m in metrics:
        print(f"\n{m.name}: confusion (gold->pred) {dict(m.confusion)}")
        styles = {k: f"{v[1]}/{v[0]}" for k, v in sorted(m.by_style.items())}
        print(f"{m.name}: pdpl correct by naming style / confidence {styles}")
        for line in m.errors[:errors]:
            print("  ", line)


def main(argv: Sequence[str] | None = None) -> int:  # noqa: PLR0915 - one branch per command
    parser = argparse.ArgumentParser(prog="discovery-eval", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    g = sub.add_parser("gold")
    g.add_argument("--split", default="train", choices=["train", "dev", "test", "all"])
    g.add_argument("--no-descriptions", action="store_true")
    g.add_argument("--errors", type=int, default=0)
    g.add_argument("--uncalibrated", action="store_true")
    s = sub.add_parser("synthetic")
    s.add_argument("--db", action="append", required=True)
    s.add_argument("--host", default="localhost")
    s.add_argument("--port", type=int, default=5434)
    s.add_argument("--sample-size", type=int, default=500)
    s.add_argument("--errors", type=int, default=0)
    s.add_argument("--uncalibrated", action="store_true")
    r = sub.add_parser("report")
    r.add_argument("--host", default="localhost")
    r.add_argument("--port", type=int, default=5434)
    f = sub.add_parser("fit-calibration")
    f.add_argument("--host", default="localhost")
    f.add_argument("--port", type=int, default=5434)
    args = parser.parse_args(argv)

    def context(uncalibrated: bool = False) -> ClassificationContext:
        return ClassificationContext(calibrator=DefaultCalibrator() if uncalibrated else None)

    if args.command == "gold":
        profiles, labels = gold_batch(
            gold_rows(args.split), use_descriptions=not args.no_descriptions
        )
        metrics, _ = evaluate(f"gold:{args.split}", profiles, labels, context(args.uncalibrated))
        _print([metrics], errors=args.errors)
        return 0
    if args.command == "synthetic":
        results = []
        for db in args.db:
            profiles, seconds = synthetic_profiles(
                db, host=args.host, port=args.port, sample_size=args.sample_size
            )
            metrics, _ = evaluate(
                f"synthetic:{db}", profiles, synthetic_labels(db), context(args.uncalibrated)
            )
            print(f"{db}: profiled {len(profiles)} columns in {seconds:.1f}s", file=sys.stderr)
            results.append(metrics)
        _print(results, errors=args.errors)
        return 0
    if args.command == "report":
        results = []
        scored_all: list[tuple[ColumnDecision, GoldLabel]] = []
        for desc in (True, False):
            profiles, labels = gold_batch(gold_rows("test"), use_descriptions=desc)
            metrics, scored = evaluate(
                "gold:test" + ("" if desc else " (names only)"), profiles, labels, context()
            )
            results.append(metrics)
            if desc:
                scored_all += scored
        for db in TEST_DATABASES:
            profiles, _ = synthetic_profiles(db, host=args.host, port=args.port, sample_size=500)
            metrics, scored = evaluate(f"synthetic:{db}", profiles, synthetic_labels(db), context())
            results.append(metrics)
            scored_all += scored
        _print(results, errors=0)
        print(
            "\nexpected calibration error (held-out, PDPL):",
            expected_calibration_error(scored_all),
        )
        return 0
    if args.command == "fit-calibration":
        scored_all = []
        for split in ("train", "dev"):
            profiles, labels = gold_batch(gold_rows(split))
            _, scored = evaluate(f"gold:{split}", profiles, labels, context(True))
            scored_all += scored
        for db in TRAIN_DATABASES:
            profiles, _ = synthetic_profiles(db, host=args.host, port=args.port, sample_size=500)
            _, scored = evaluate(f"synthetic:{db}", profiles, synthetic_labels(db), context(True))
            scored_all += scored
        scores, outcomes = calibration_pairs(scored_all)
        xs, ys = fit_isotonic(scores, outcomes)
        save_artifact(xs, ys, len(scores))
        print(f"fitted isotonic calibration on {len(scores)} train/dev columns ({len(xs)} knots)")
        return 0
    return 2


def calibrator_name(calibrator: Calibrator) -> str:
    return calibrator.name


if __name__ == "__main__":
    raise SystemExit(main())
