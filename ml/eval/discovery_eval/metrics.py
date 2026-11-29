"""Metrics with bootstrap confidence intervals, confusion matrices, reliability and misses.

Every rate is computed over the scored columns of one dataset. 95% intervals are percentile
bootstraps over columns (2000 resamples, fixed seed); differences against the rules baseline
use the *same* resamples for both approaches (paired), so they reflect the change on the same
columns. Columns of one table are not independent, so the intervals are, if anything, narrow.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Any

PDPL = ("non_personal", "personal", "sensitive")
RANK = {label: i for i, label in enumerate(PDPL)}
BOOTSTRAP = 2000
SEED = 20261124
BINS = 10


@dataclass(frozen=True)
class Row:
    """One scored column (labels only; no values)."""

    key: str
    gold_type: str
    gold_pdpl: str
    gold_ndmo: str
    style: str
    type: str
    pdpl: str
    ndmo: str
    band: str
    certainty: float
    review: bool
    ai_sent: bool
    ai_type: str | None
    ai_pdpl: str | None
    ai_rationale: str | None
    reasons: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["reasons"] = list(self.reasons)
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Row:
        return cls(**{**data, "reasons": tuple(data.get("reasons") or ())})


# A metric is (numerator predicate, denominator predicate) over rows.
Predicate = Callable[[Row], bool]
METRICS: dict[str, tuple[Predicate, Predicate]] = {
    "pdpl_accuracy": (lambda r: r.pdpl == r.gold_pdpl, lambda r: True),
    "sensitive_recall": (
        lambda r: r.pdpl == "sensitive",
        lambda r: r.gold_pdpl == "sensitive",
    ),
    "personal_or_sensitive_recall": (
        lambda r: r.pdpl != "non_personal",
        lambda r: r.gold_pdpl != "non_personal",
    ),
    "over_flag_rate": (
        lambda r: r.pdpl != "non_personal",
        lambda r: r.gold_pdpl == "non_personal",
    ),
    "under_flag_rate": (lambda r: RANK[r.pdpl] < RANK[r.gold_pdpl], lambda r: True),
    "type_accuracy": (lambda r: r.type == r.gold_type, lambda r: True),
    "ndmo_accuracy": (lambda r: r.ndmo == r.gold_ndmo, lambda r: True),
    "review_share": (lambda r: r.review, lambda r: True),
    "high_band_share": (lambda r: r.band == "high", lambda r: True),
    "high_band_precision": (lambda r: r.pdpl == r.gold_pdpl, lambda r: r.band == "high"),
}
LOWER_IS_BETTER = frozenset({"over_flag_rate", "under_flag_rate", "review_share"})


def _vectors(rows: Sequence[Row]) -> dict[str, tuple[list[int], list[int]]]:
    return {
        name: ([int(num(r) and den(r)) for r in rows], [int(den(r)) for r in rows])
        for name, (num, den) in METRICS.items()
    }


def _ratio(num: int, den: int) -> float | None:
    return num / den if den else None


def point(rows: Sequence[Row]) -> dict[str, float | None]:
    vectors = _vectors(rows)
    return {name: _ratio(sum(n), sum(d)) for name, (n, d) in vectors.items()}


def counts(rows: Sequence[Row]) -> dict[str, list[int]]:
    """Numerator and denominator per metric (so a reader can recompute every rate)."""
    return {name: [sum(n), sum(d)] for name, (n, d) in _vectors(rows).items()}


def resamples(n: int, b: int = BOOTSTRAP, seed: int = SEED) -> list[list[int]]:
    rng = random.Random(seed)  # noqa: S311 - reproducible resampling, not security
    return [[rng.randrange(n) for _ in range(n)] for _ in range(b)]


def _percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return ordered[index]


def bootstrap_ci(
    rows: Sequence[Row], samples: Sequence[Sequence[int]] | None = None
) -> dict[str, list[float] | None]:
    vectors = _vectors(rows)
    samples = samples if samples is not None else resamples(len(rows))
    out: dict[str, list[float] | None] = {}
    for name, (num, den) in vectors.items():
        stats = []
        for idx in samples:
            d = sum(den[i] for i in idx)
            if d:
                stats.append(sum(num[i] for i in idx) / d)
        out[name] = (
            [round(_percentile(stats, 0.025), 4), round(_percentile(stats, 0.975), 4)]
            if len(stats) >= 0.9 * len(samples)
            else None
        )
    return out


def paired_delta(
    rows: Sequence[Row], baseline: Sequence[Row], samples: Sequence[Sequence[int]] | None = None
) -> dict[str, dict[str, Any] | None]:
    """Change against the baseline on the same columns: point and paired 95% interval."""
    by_key = {r.key: r for r in baseline}
    pairs = [(r, by_key[r.key]) for r in rows if r.key in by_key]
    ours = _vectors([a for a, _ in pairs])
    base = _vectors([b for _, b in pairs])
    samples = samples if samples is not None else resamples(len(pairs))
    out: dict[str, dict[str, Any] | None] = {}
    for name in METRICS:
        (num_a, den_a), (num_b, den_b) = ours[name], base[name]
        a, b = _ratio(sum(num_a), sum(den_a)), _ratio(sum(num_b), sum(den_b))
        if a is None or b is None:
            out[name] = None
            continue
        stats = []
        for idx in samples:
            da, db = sum(den_a[i] for i in idx), sum(den_b[i] for i in idx)
            if da and db:
                stats.append(sum(num_a[i] for i in idx) / da - sum(num_b[i] for i in idx) / db)
        ci = (
            [round(_percentile(stats, 0.025), 4), round(_percentile(stats, 0.975), 4)]
            if len(stats) >= 0.9 * len(samples)
            else None
        )
        out[name] = {
            "delta": round(a - b, 4),
            "ci": ci,
            "significant": bool(ci and (ci[0] > 0 or ci[1] < 0)),
            "better": (a < b) if name in LOWER_IS_BETTER else (a > b),
        }
    return out


def confusion(rows: Sequence[Row]) -> dict[str, dict[str, int]]:
    """gold -> predicted PDPL category counts."""
    table = {g: dict.fromkeys(PDPL, 0) for g in PDPL}
    for r in rows:
        table[r.gold_pdpl][r.pdpl] += 1
    return table


def reliability(rows: Sequence[Row], bins: int = BINS) -> dict[str, Any]:
    """Certainty vs observed PDPL accuracy in equal-width bins, and the expected calibration
    error (ECE)."""
    buckets: list[list[Row]] = [[] for _ in range(bins)]
    for r in rows:
        buckets[min(int(r.certainty * bins), bins - 1)].append(r)
    out_bins = []
    ece = 0.0
    for i, items in enumerate(buckets):
        if not items:
            continue
        confidence = sum(r.certainty for r in items) / len(items)
        accuracy = sum(r.pdpl == r.gold_pdpl for r in items) / len(items)
        ece += len(items) / max(len(rows), 1) * abs(confidence - accuracy)
        out_bins.append(
            {
                "low": round(i / bins, 2),
                "high": round((i + 1) / bins, 2),
                "n": len(items),
                "certainty": round(confidence, 4),
                "accuracy": round(accuracy, 4),
            }
        )
    return {"bins": out_bins, "ece": round(ece, 4)}


def miss_kind(r: Row) -> str | None:
    if RANK[r.pdpl] < RANK[r.gold_pdpl]:
        return "under_flag"
    if RANK[r.pdpl] > RANK[r.gold_pdpl]:
        return "over_flag"
    if r.type != r.gold_type:
        return "wrong_type"
    return None


def misses(rows: Sequence[Row], limit: int = 25) -> list[dict[str, Any]]:
    """The worst errors first: under-flags (unsafe), then over-flags, then wrong types."""
    order = {"under_flag": 0, "over_flag": 1, "wrong_type": 2}
    found = [(miss_kind(r), r) for r in rows]
    ranked = sorted(
        ((k, r) for k, r in found if k is not None),
        key=lambda kr: (order[kr[0]], -abs(RANK[kr[1].pdpl] - RANK[kr[1].gold_pdpl]), kr[1].key),
    )
    return [
        {
            "key": r.key,
            "kind": kind,
            "gold": {"type": r.gold_type, "pdpl": r.gold_pdpl},
            "pred": {"type": r.type, "pdpl": r.pdpl},
            "band": r.band,
            "certainty": r.certainty,
            "reasons": list(r.reasons[:5]),
            "ai": {"type": r.ai_type, "pdpl": r.ai_pdpl, "rationale": r.ai_rationale}
            if r.ai_type
            else None,
        }
        for kind, r in ranked[:limit]
    ]


def miss_counts(rows: Sequence[Row]) -> dict[str, int]:
    out = {"under_flag": 0, "over_flag": 0, "wrong_type": 0}
    for r in rows:
        kind = miss_kind(r)
        if kind:
            out[kind] += 1
    return out
