"""Fit a model's calibration on the train and dev sets ONLY (never on test).

For each candidate (category policy, AI signal strength) the hybrid pass runs on every
fitting set with the conservative uncalibrated table, an isotonic map (agreement score ->
P(PDPL correct)) is fitted on those decisions, the sets are decided again with that map, and
the candidate with the best train/dev PDPL accuracy (then type accuracy, then fewer
over-flags, then the earlier grid entry) wins. Model answers come from the disk cache after
the first candidate, so the grid costs no extra calls. The result is saved as
`discovery/ai/calibrators/<model>.json`.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any

from app.core.ai.calibration import DefaultCalibrator, IsotonicArtifact, IsotonicCalibrator
from app.modules.discovery.ai.calibration import ModelCalibration, save_artifact
from app.modules.discovery.ai.producer import CategoryPolicy
from app.modules.discovery.ai.prompt import PROMPT_VERSION
from app.modules.discovery.classification.calibration import fit_isotonic
from app.modules.discovery.eval import GoldLabel, calibration_pairs
from discovery_eval import metrics as m
from discovery_eval.datasets import Dataset
from discovery_eval.llm import CachingLabeler
from discovery_eval.runner import Approach, decide, rows_for

GRID = (0.4, 0.5, 0.6, 0.7)
POLICIES: tuple[CategoryPolicy, ...] = ("stated", "type", "max")
CRITERION = (
    "train/dev PDPL accuracy, then type accuracy, then fewer over-flags, then the earlier entry"
)


class TestSetError(ValueError):
    pass


def _run_all(
    approach: Approach, sets: Sequence[Dataset], labeler: CachingLabeler, **options: Any
) -> tuple[list[m.Row], list[tuple[Any, GoldLabel]]]:
    rows: list[m.Row] = []
    scored: list[tuple[Any, GoldLabel]] = []
    for ds in sets:
        decisions, _, _ = decide(approach, ds, labeler, **options)
        rows += rows_for(ds, decisions)
        scored += [(d, ds.labels[d.key]) for d in decisions if d.key in ds.labels]
    return rows, scored


def fit_model(
    model: str,
    sets: Sequence[Dataset],
    labeler: CachingLabeler,
    *,
    grid: Sequence[float] = GRID,
    policies: Sequence[CategoryPolicy] = POLICIES,
    save: bool = True,
) -> ModelCalibration:
    test = [ds.name for ds in sets if ds.split == "test"]
    if test:
        raise TestSetError(f"refusing to fit on test sets: {test}")
    approach = Approach(f"rules+llm:{model}")
    candidates: list[dict[str, Any]] = []
    best: dict[str, Any] | None = None
    for policy in policies:
        for strength in grid:
            options: dict[str, Any] = {
                "strength": strength,
                "policy": policy,
                "agreement_band": None,  # the band is chosen afterwards (cli `fit --band`)
                "lowering": None,  # so is the lowering rule (cli `fit-lowering`)
            }
            _, scored = _run_all(approach, sets, labeler, calibrator=DefaultCalibrator(), **options)
            scores, outcomes = calibration_pairs(scored)
            xs, ys = fit_isotonic(scores, outcomes)
            artifact = IsotonicArtifact(
                model=model, task="discovery.classify_column", x=xs, y=ys, n_samples=len(scores)
            )
            rows, _ = _run_all(
                approach, sets, labeler, calibrator=IsotonicCalibrator(artifact), **options
            )
            point = m.point(rows)
            key = (
                round(point["pdpl_accuracy"] or 0.0, 6),
                round(point["type_accuracy"] or 0.0, 6),
                -round(point["over_flag_rate"] or 0.0, 6),
            )
            entry = {
                "policy": policy,
                "strength": strength,
                "pdpl_accuracy": round(key[0], 4),
                "type_accuracy": round(key[1], 4),
                "over_flag_rate": round(-key[2], 4),
                "sensitive_recall": round(point["sensitive_recall"] or 0.0, 4),
                "personal_or_sensitive_recall": round(
                    point["personal_or_sensitive_recall"] or 0.0, 4
                ),
                "review_share": round(point["review_share"] or 0.0, 4),
                "ece_train_dev": m.reliability(rows)["ece"],
            }
            candidates.append(entry)
            print(f"  {entry}", flush=True)
            if best is None or key > best["key"]:
                best = {"key": key, "entry": entry, "artifact": artifact}
    if best is None:
        raise ValueError("empty grid")
    fitted: IsotonicArtifact = best["artifact"]
    result = ModelCalibration(
        model=model,
        x=fitted.x,
        y=fitted.y,
        n_samples=fitted.n_samples,
        ai_strength=best["entry"]["strength"],
        category_policy=best["entry"]["policy"],
        prompt_version=PROMPT_VERSION,
        fitted_on=[ds.name for ds in sets],
        fitted_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
        selection={"criterion": CRITERION, "chosen": best["entry"], "grid": candidates},
    )
    if save:
        save_artifact(result)
    return result
