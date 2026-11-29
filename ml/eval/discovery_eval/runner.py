"""Run one approach on one dataset and score it."""

from __future__ import annotations

import statistics
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.core.ai.calibration import Calibrator
from app.modules.discovery.ai.calibration import (
    agreement_band_for,
    calibrator_for,
    lowering_for,
    policy_for,
    strength_for,
)
from app.modules.discovery.ai.hybrid import (
    AgreementBand,
    AiPassReport,
    AiPlan,
    LoweringRule,
    classify_hybrid,
)
from app.modules.discovery.ai.producer import AI_ABSTAINED, AI_UNAVAILABLE, CategoryPolicy
from app.modules.discovery.classification import ColumnDecision
from discovery_eval import metrics as m
from discovery_eval.datasets import Dataset
from discovery_eval.llm import CachingLabeler

RULES = "rules"
LLM_PREFIX = "rules+llm:"
RAISE_ONLY = "~raise-only"  # Phase 8: the model's dev-chosen lowering rule switched off
FROM_ARTIFACT = "artifact"  # plan_for: take the agreement band from the model's calibrator


@dataclass(frozen=True)
class Approach:
    name: str  # "rules", "rules+llm:<model>" or "rules+llm:<model>~raise-only"

    @property
    def raise_only(self) -> bool:
        return self.name.endswith(RAISE_ONLY)

    @property
    def model(self) -> str | None:
        if not self.name.startswith(LLM_PREFIX):
            return None
        return self.name.removeprefix(LLM_PREFIX).removesuffix(RAISE_ONLY)

    @property
    def file_name(self) -> str:
        from app.modules.discovery.ai.calibration import slug

        if self.model is None:
            return "rules.json"
        return f"rules_llm_{slug(self.model)}{'_raise_only' if self.raise_only else ''}.json"

    @classmethod
    def parse(cls, text: str) -> Approach:
        if text != RULES and not (text.startswith(LLM_PREFIX) and len(text) > len(LLM_PREFIX)):
            raise ValueError(f"approach must be 'rules' or 'rules+llm:<model>', not {text!r}")
        return cls(text)


def plan_for(
    approach: Approach,
    dataset: Dataset,
    labeler: CachingLabeler | None,
    *,
    strength: float | None = None,
    calibrator: Calibrator | None = None,
    mode: str = "selective",
    batch_size: int = 10,
    policy: CategoryPolicy | None = None,
    agreement_band: AgreementBand | str | None = FROM_ARTIFACT,
    lowering: LoweringRule | str | None = FROM_ARTIFACT,
) -> AiPlan:
    if approach.model is None or labeler is None:
        return AiPlan()
    band = (
        agreement_band_for(approach.model)
        if agreement_band == FROM_ARTIFACT
        else agreement_band
        if isinstance(agreement_band, AgreementBand)
        else None
    )
    rule = (
        (None if approach.raise_only else lowering_for(approach.model))
        if lowering == FROM_ARTIFACT
        else lowering
        if isinstance(lowering, LoweringRule)
        else None
    )
    second = (
        labeler.sibling(rule.second_model)
        if rule is not None and rule.second_model is not None
        else None
    )
    return AiPlan(
        labeler=labeler,
        mode="all" if mode == "all" else "selective",
        batch_size=batch_size,
        strength=strength if strength is not None else strength_for(approach.model),
        calibrator=calibrator if calibrator is not None else calibrator_for(approach.model),
        only=dataset.scored_keys,  # unscored neighbours (gold) are context only
        max_failures=3,
        policy=policy if policy is not None else policy_for(approach.model),
        agreement_band=band,
        lowering=rule,
        second_labeler=second,
    )


def rows_for(dataset: Dataset, decisions: Sequence[ColumnDecision]) -> list[m.Row]:
    rows = []
    for d in decisions:
        gold = dataset.labels.get(d.key)
        if gold is None:
            continue
        ai = next((ev for ev in d.evidence if ev.ai), None)
        reasons = tuple(dict.fromkeys(r.key for r in d.reasons))
        rows.append(
            m.Row(
                key=d.key,
                gold_type=gold.type_key,
                gold_pdpl=gold.pdpl,
                gold_ndmo=gold.ndmo,
                style=gold.naming_style,
                type=d.type_key,
                pdpl=d.pdpl_category,
                ndmo=d.ndmo_level,
                band=d.band,
                certainty=d.certainty,
                review=d.needs_review,
                ai_sent=ai is not None or bool({AI_UNAVAILABLE, AI_ABSTAINED} & set(reasons)),
                ai_type=ai.type_key if ai else None,
                ai_pdpl=str(ai.params.get("pdpl")) if ai else None,
                ai_rationale=str(ai.params.get("rationale"))[:200] if ai else None,
                reasons=reasons,
            )
        )
    return rows


def ai_stats(report: AiPassReport, labeler: CachingLabeler | None, n: int) -> dict[str, Any]:
    if labeler is None:
        return {"calls": 0}
    second: CachingLabeler | None = getattr(labeler, "second", None)
    lat = sorted(labeler.log.latencies)

    def pct(q: float) -> float | None:
        return round(lat[min(len(lat) - 1, int(q * len(lat)))], 2) if lat else None

    return {
        "model": labeler.model,
        "status": report.status,
        "columns_sent": report.columns_selected,
        "share_sent": round(report.columns_selected / n, 4) if n else None,
        "columns_answered": report.columns_answered,
        "columns_raised": report.columns_raised,
        "calls": report.calls,
        "failed_calls": report.failed_calls,
        "invalid_calls": report.invalid_calls,
        "skipped_calls": report.skipped_calls,
        "from_cache": labeler.log.cached,
        "generated": labeler.log.fresh,
        "latency_mean_s": round(statistics.fmean(lat), 2) if lat else None,
        "latency_p50_s": pct(0.5),
        "latency_p95_s": pct(0.95),
        "model_seconds": round(sum(lat), 1),
        "prompt_tokens_mean": round(statistics.fmean(labeler.log.prompt_tokens))
        if labeler.log.prompt_tokens
        else None,
        "answer_tokens_mean": round(statistics.fmean(labeler.log.answer_tokens))
        if labeler.log.answer_tokens
        else None,
        "errors": dict(report.errors),
        "strength": report.strength,
        "calibrator": report.calibrator,
        "calibrated": report.calibrated,
        # Phase 8: the safe-lowering rule (candidates, lowered columns, second-model calls)
        "lowering_candidates": report.lowering_candidates,
        "columns_lowered": report.columns_lowered,
        "second_model": second.model if second is not None else None,
        "second_calls": report.second_calls,
        "second_latency_mean_s": round(statistics.fmean(second.log.latencies), 2)
        if second is not None and second.log.latencies
        else None,
        "second_model_seconds": round(sum(second.log.latencies), 1) if second is not None else None,
    }


def decide(
    approach: Approach, dataset: Dataset, labeler: CachingLabeler | None, **plan_options: Any
) -> tuple[list[ColumnDecision], AiPassReport, float]:
    if labeler is not None:
        labeler.log.reset()
    plan = plan_for(approach, dataset, labeler, **plan_options)
    if labeler is not None:
        labeler.second = plan.second_labeler  # type: ignore[assignment]
    started = time.monotonic()
    decisions, report = classify_hybrid(dataset.profiles, dataset.context, plan)
    return decisions, report, time.monotonic() - started


def _with_reason_params(
    misses: list[dict[str, Any]], decisions: Sequence[ColumnDecision]
) -> list[dict[str, Any]]:
    """Misses carry their reasons with parameters (counts, matched words, the model's answer),
    so the page can phrase them; evidence never holds values."""
    by_key = {d.key: d for d in decisions}
    for miss in misses:
        decision = by_key.get(miss["key"])
        if decision is None:
            continue
        seen: list[dict[str, Any]] = []
        for reason in decision.reasons:
            if any(r["key"] == reason.key for r in seen):
                continue
            seen.append({"key": reason.key, "params": dict(reason.params)})
            if len(seen) == 5:
                break
        miss["reasons"] = seen
    return misses


def score(
    approach: Approach, dataset: Dataset, labeler: CachingLabeler | None, **plan_options: Any
) -> dict[str, Any]:
    decisions, report, seconds = decide(approach, dataset, labeler, **plan_options)
    rows = rows_for(dataset, decisions)
    reliability = m.reliability(rows)
    return {
        "dataset": dataset.name,
        "split": dataset.split,
        "kind": dataset.kind,
        "columns": len(rows),
        "metrics": {k: (round(v, 4) if v is not None else None) for k, v in m.point(rows).items()},
        "counts": m.counts(rows),
        "ci": m.bootstrap_ci(rows),
        "confusion": m.confusion(rows),
        "reliability": reliability["bins"],
        "ece": reliability["ece"],
        "miss_counts": m.miss_counts(rows),
        "misses": _with_reason_params(m.misses(rows), decisions),
        "ai": ai_stats(report, labeler, len(rows)),
        "calibrated_for": report.calibrated_for,
        "seconds": round(seconds, 1),
        "rows": [r.as_dict() for r in rows],
    }
