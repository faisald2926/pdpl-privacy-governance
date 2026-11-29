"""Certainty calibration for the rules-only classifier.

`fit_isotonic` (pool-adjacent-violators) turns referee agreement scores and outcomes
(was the PDPL category right?) into a monotone score -> probability map, saved as a core
`IsotonicArtifact`. Until an artifact exists the core's conservative, uncalibrated table
is used and the UI says so.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from app.core.ai.calibration import (
    Calibrator,
    DefaultCalibrator,
    IsotonicArtifact,
    IsotonicCalibrator,
)

ARTIFACT_FILE = Path(__file__).with_name("calibration_rules_pdpl.json")
MODEL_NAME = "rules"
TASK_KEY = "discovery.classify_column"


def fit_isotonic(scores: list[float], outcomes: list[bool]) -> tuple[list[float], list[float]]:
    """Pool-adjacent-violators on (score, outcome) pairs; returns knots (x, y)."""
    if len(scores) != len(outcomes) or not scores:
        raise ValueError("need equally long, non-empty scores and outcomes")
    pairs = sorted(zip(scores, outcomes, strict=True))
    # Blocks of [sum_y, count, min_x, max_x]
    blocks: list[list[float]] = []
    for x, y in pairs:
        blocks.append([1.0 if y else 0.0, 1.0, x, x])
        while len(blocks) >= 2 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            top = blocks.pop()
            blocks[-1][0] += top[0]
            blocks[-1][1] += top[1]
            blocks[-1][3] = top[3]
    xs: list[float] = []
    ys: list[float] = []
    for total, count, low, high in blocks:
        mean = total / count
        for x in (low, high):
            if xs and x <= xs[-1]:
                ys[-1] = max(ys[-1], mean)
                continue
            xs.append(round(x, 6))
            ys.append(round(mean, 6))
    if len(xs) == 1:
        xs.append(xs[0] + 1e-6)
        ys.append(ys[0])
    # Monotone by construction; clamp rounding noise.
    for i in range(1, len(ys)):
        ys[i] = max(ys[i], ys[i - 1])
    return xs, ys


def save_artifact(
    xs: list[float], ys: list[float], n_samples: int, path: Path = ARTIFACT_FILE
) -> IsotonicArtifact:
    artifact = IsotonicArtifact(model=MODEL_NAME, task=TASK_KEY, x=xs, y=ys, n_samples=n_samples)
    path.write_text(json.dumps(artifact.model_dump(), indent=2) + "\n", encoding="utf-8")
    return artifact


@lru_cache(maxsize=1)
def default_calibrator() -> Calibrator:
    """The fitted rules calibrator when its artifact ships with the module, else uncalibrated."""
    if ARTIFACT_FILE.is_file():
        return IsotonicCalibrator.from_file(ARTIFACT_FILE)
    return DefaultCalibrator()
