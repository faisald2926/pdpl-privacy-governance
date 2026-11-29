"""Phase-5 diagnostics: the model alone, request latency, scan time and the agreement band.

- `model_alone`: every scored column is sent to the model (batches exactly as a scan builds
  them) and the answer alone is scored (stated PDPL category, type, NDMO level), with no rules.
  It shows what a model has learned; it is not a deployable approach (AI may only raise).
- `latency`: requests generated fresh (a scratch cache), so a model's speed is measured on an
  idle GPU whatever its cached answers say.
- `scan_time`: the rules + AI pass over one database with a fresh cache (profiling and
  persisting are not included; see docs/finetuning.md).
- `band_candidates`: rules high band vs rules + an agreement band, for choosing the band on
  dev sets (never on test).
"""

from __future__ import annotations

import contextlib
import statistics
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.core.ai.providers import AiError
from app.modules.discovery.ai.hybrid import AgreementBand, _batches, column_input
from app.modules.discovery.ai.producer import answer_category
from app.modules.discovery.ai.prompt import ColumnAiLabel
from discovery_eval import metrics as m
from discovery_eval.datasets import Dataset
from discovery_eval.llm import CachingLabeler
from discovery_eval.runner import Approach, decide, rows_for

SAFE = ("unknown", "personal", "confidential")  # what a missing answer counts as


def _batches_for(dataset: Dataset, batch_size: int, *, selective_keys: frozenset[str] | None):
    targets = [
        p
        for p in dataset.profiles
        if p.key in dataset.labels and (selective_keys is None or p.key in selective_keys)
    ]
    return _batches(targets, dataset.profiles, dataset.context, batch_size)


def model_alone(
    dataset: Dataset, labeler: CachingLabeler, *, batch_size: int = 10
) -> tuple[list[m.Row], dict[str, Any]]:
    """Score the model's own answers on every scored column (no rules, no referee)."""
    labeler.log.reset()
    answers: dict[str, ColumnAiLabel] = {}
    failed = 0
    batches = _batches_for(dataset, batch_size, selective_keys=None)
    for tctx, batch in batches:
        try:
            labels = labeler.label(tctx, [column_input(p) for p in batch])
        except AiError:
            failed += 1
            continue
        by_name = {p.column: p for p in batch}
        for label in labels:
            if label.column in by_name:
                answers[by_name[label.column].key] = label
    rows = []
    for profile in dataset.profiles:
        gold = dataset.labels.get(profile.key)
        if gold is None:
            continue
        label = answers.get(profile.key)
        rows.append(
            m.Row(
                key=profile.key,
                gold_type=gold.type_key,
                gold_pdpl=gold.pdpl,
                gold_ndmo=gold.ndmo,
                style=gold.naming_style,
                type=label.type_key if label else SAFE[0],
                pdpl=label.pdpl if label else SAFE[1],
                ndmo=label.ndmo if label else SAFE[2],
                band="review",
                certainty=0.0,
                review=True,
                ai_sent=True,
                ai_type=label.type_key if label else None,
                ai_pdpl=answer_category(label) if label else None,
                ai_rationale=label.rationale[:200] if label else None,
                reasons=(),
            )
        )
    lat = labeler.log.latencies
    stats = {
        "batches": len(batches),
        "failed_batches": failed,
        "answered": len(answers),
        "answered_share": round(len(answers) / max(1, len(rows)), 4),
        "from_cache": labeler.log.cached,
        "generated": labeler.log.fresh,
        "latency_mean_s": round(statistics.fmean(lat), 2) if lat else None,
    }
    return rows, stats


def block(rows: Sequence[m.Row], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "columns": len(rows),
        "metrics": {k: (round(v, 4) if v is not None else None) for k, v in m.point(rows).items()},
        "ci": m.bootstrap_ci(rows),
        "counts": m.counts(rows),
        "confusion": m.confusion(rows),
        **(extra or {}),
        "rows": [r.as_dict() for r in rows],
    }


def latency(
    model: str,
    dataset: Dataset,
    *,
    base_url: str,
    n: int,
    timeout_s: float,
    batch_size: int = 10,
) -> dict[str, Any]:
    """Generate `n` requests fresh (the rules' selective batches of `dataset`) and time them."""
    from app.modules.discovery.classification import classify_columns

    decisions = classify_columns(dataset.profiles, dataset.context)
    uncertain = frozenset(d.key for d in decisions if d.band != "high" and d.key in dataset.labels)
    planned = _batches_for(dataset, batch_size, selective_keys=uncertain)
    warmup, batches = planned[0], planned[1 : n + 1]
    with tempfile.TemporaryDirectory() as scratch:
        labeler = CachingLabeler(
            model, base_url=base_url, timeout_s=timeout_s, cache_dir=Path(scratch)
        )
        with contextlib.suppress(AiError):  # the first request also loads the model: not timed
            labeler.label(warmup[0], [column_input(p) for p in warmup[1]])
        labeler.log.reset()
        for tctx, batch in batches:
            with contextlib.suppress(AiError):
                labeler.label(tctx, [column_input(p) for p in batch])
        labeler.transport.shutdown()
        log = labeler.log
    lat = sorted(log.latencies)
    tokens = sum(log.answer_tokens)
    prompt_mean = round(statistics.fmean(log.prompt_tokens)) if log.prompt_tokens else None
    answer_mean = round(statistics.fmean(log.answer_tokens)) if log.answer_tokens else None
    return {
        "model": model,
        "dataset": dataset.name,
        "requests": len(lat),
        "columns": sum(len(b) for _, b in batches),
        "invalid": log.invalid,
        "latency_mean_s": round(statistics.fmean(lat), 2) if lat else None,
        "latency_p50_s": round(lat[len(lat) // 2], 2) if lat else None,
        "latency_p95_s": round(lat[min(len(lat) - 1, int(0.95 * len(lat)))], 2) if lat else None,
        "prompt_tokens_mean": prompt_mean,
        "answer_tokens_mean": answer_mean,
        "answer_tokens_per_s": round(tokens / sum(lat), 1) if lat else None,
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def scan_time(model: str, dataset: Dataset, *, base_url: str, timeout_s: float) -> dict[str, Any]:
    """Rules + AI over a whole database (selective invocation) with no cached answers."""
    with tempfile.TemporaryDirectory() as scratch:
        labeler = CachingLabeler(
            model, base_url=base_url, timeout_s=timeout_s, cache_dir=Path(scratch)
        )
        started = time.monotonic()
        _, report, _ = decide(Approach(f"rules+llm:{model}"), dataset, labeler)
        seconds = time.monotonic() - started
        labeler.transport.shutdown()
    out = report.as_dict()
    return {
        "model": model,
        "dataset": dataset.name,
        "columns": len(dataset.profiles),
        "seconds_total": round(seconds, 1),
        "seconds_ai_pass": out["seconds"],
        "columns_sent": out["columns_selected"],
        "calls": out["calls"],
        "invalid_calls": out["invalid_calls"],
        "latency_mean_s": out["latency_mean_s"],
        "latency_p95_s": out["latency_p95_s"],
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def band_point(rows: Sequence[m.Row]) -> dict[str, Any]:
    high = [r for r in rows if r.band == "high"]
    correct = sum(r.pdpl == r.gold_pdpl for r in high)
    return {
        "high": len(high),
        "high_share": round(len(high) / max(1, len(rows)), 4),
        "high_precision": round(correct / len(high), 4) if high else None,
        "high_correct": correct,
        "review_share": round(sum(r.review for r in rows) / max(1, len(rows)), 4),
    }


def band_candidates(
    model: str,
    sets: Sequence[Dataset],
    labeler: CachingLabeler,
    *,
    thresholds: Sequence[float] = (0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95),
    matches: Sequence[str] = ("type", "category"),
) -> dict[str, Any]:
    """Rules-only high band and each candidate agreement band, pooled over `sets` (dev)."""
    rules_rows: list[m.Row] = []
    for ds in sets:
        decisions, _, _ = decide(Approach("rules"), ds, None)
        rules_rows += rows_for(ds, decisions)
    out: dict[str, Any] = {"rules": band_point(rules_rows), "candidates": []}
    approach = Approach(f"rules+llm:{model}")
    for match in matches:
        for t in thresholds:
            rows: list[m.Row] = []
            for ds in sets:
                band = AgreementBand(min_certainty=t, match=match)  # type: ignore[arg-type]
                decisions, _, _ = decide(approach, ds, labeler, agreement_band=band)
                rows += rows_for(ds, decisions)
            out["candidates"].append({"match": match, "min_certainty": t, **band_point(rows)})
    return out


def choose_band(selection: dict[str, Any]) -> dict[str, Any] | None:
    """The candidate with the largest high band whose precision is at least the rules-only
    high band's (on the same dev sets); ties go to the stricter candidate."""
    floor = selection["rules"]["high_precision"]
    rules_high = selection["rules"]["high"]
    ok = [
        c
        for c in selection["candidates"]
        if c["high"] > rules_high
        and c["high_precision"] is not None
        and (floor is None or c["high_precision"] >= floor)
    ]
    if not ok:
        return None
    return max(ok, key=lambda c: (c["high"], c["match"] == "type", c["min_certainty"]))
