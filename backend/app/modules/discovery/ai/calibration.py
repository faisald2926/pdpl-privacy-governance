"""Per-model calibration: which certainty map and which AI signal strength a scan uses.

A rules-only scan uses the rules artifact (`classification/calibration_rules_pdpl.json`).
A rules+AI scan uses the artifact fitted for the *active* model (a platform setting), stored
in `calibrators/<slug>.json` by the evaluation harness (`ml/eval`), fitted on the train and
dev splits only. A model without an artifact, or one fitted for an older prompt contract,
runs uncalibrated (the core's conservative table) and the UI says so.

The artifact is the core `IsotonicArtifact` plus Discovery fields (`ai_strength`,
`prompt_version`, `fitted_on`, and optionally `agreement_band`, the dev-chosen rule that lets
the model's agreement make a column eligible for bulk confirmation); the core loader ignores
the extra fields. A fine-tuned model is fitted on dev sets it was not trained on.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.ai.calibration import (
    Calibrator,
    DefaultCalibrator,
    IsotonicArtifact,
    IsotonicCalibrator,
)
from app.modules.discovery.ai.hybrid import AgreementBand, LoweringRule
from app.modules.discovery.ai.producer import CATEGORY_POLICY, CategoryPolicy
from app.modules.discovery.ai.prompt import PROMPT_VERSION
from app.modules.discovery.classification.calibration import default_calibrator

ARTIFACT_DIR = Path(__file__).with_name("calibrators")
TASK_KEY = "discovery.classify_column"
RULES = "rules"

# Prior strength of a model's opinion before calibration refines it (train/dev grid search).
DEFAULT_STRENGTHS: dict[str, float] = {"qwen3:8b": 0.6, "iKhalid/ALLaM:7b": 0.55}
FALLBACK_STRENGTH = 0.5


class AgreementBandSpec(BaseModel):
    """`AgreementBand` as stored in an artifact, with the dev evidence it was chosen on."""

    min_certainty: float = Field(ge=0.0, le=1.0)
    match: Literal["type", "category"] = "type"
    selection: dict[str, Any] = Field(default_factory=dict)

    def band(self) -> AgreementBand:
        return AgreementBand(min_certainty=self.min_certainty, match=self.match)


class LoweringSpec(BaseModel):
    """`LoweringRule` as stored in an artifact (Phase 8), with the dev evidence it was chosen
    on. Absent means the model may only raise."""

    second_model: str | None = None
    self_consistency: bool = False
    from_sensitive: bool = False
    max_rule_strength: float = Field(default=1.0, ge=0.0, le=1.01)
    selection: dict[str, Any] = Field(default_factory=dict)

    def rule(self) -> LoweringRule:
        return LoweringRule(
            second_model=self.second_model,
            self_consistency=self.self_consistency,
            from_sensitive=self.from_sensitive,
            max_rule_strength=self.max_rule_strength,
        )


class ModelCalibration(BaseModel):
    """`calibrators/<slug>.json`: the isotonic map of one model plus how it was fitted."""

    kind: str = "isotonic"
    model: str
    task: str = TASK_KEY
    x: list[float] = Field(min_length=2)
    y: list[float] = Field(min_length=2)
    n_samples: int = Field(ge=1)
    ai_strength: float = Field(ge=0.2, le=0.95)
    category_policy: CategoryPolicy = CATEGORY_POLICY  # how an answer's category is read
    prompt_version: str
    fitted_on: list[str] = Field(default_factory=list)
    fitted_at: str = ""
    selection: dict[str, Any] = Field(default_factory=dict)  # strength grid results (train/dev)
    agreement_band: AgreementBandSpec | None = None  # chosen on dev only; None = AI never high
    lowering: LoweringSpec | None = None  # Phase 8, chosen on dev only; None = raise-only

    def isotonic(self) -> IsotonicArtifact:
        return IsotonicArtifact(
            model=self.model, task=self.task, x=self.x, y=self.y, n_samples=self.n_samples
        )


def slug(model: str) -> str:
    """A file-name-safe key for a model name (`iKhalid/ALLaM:7b` -> `ikhalid_allam_7b`)."""
    return re.sub(r"[^a-z0-9]+", "_", model.lower()).strip("_") or "model"


def artifact_path(model: str, directory: Path = ARTIFACT_DIR) -> Path:
    return directory / f"{slug(model)}.json"


@lru_cache(maxsize=16)
def load_artifact(model: str, directory: Path = ARTIFACT_DIR) -> ModelCalibration | None:
    """The fitted artifact for `model`, if one exists for the current prompt contract."""
    path = artifact_path(model, directory)
    if not path.is_file():
        return None
    artifact = ModelCalibration.model_validate(json.loads(path.read_text(encoding="utf-8")))
    if artifact.model != model or artifact.prompt_version != PROMPT_VERSION:
        return None
    return artifact


def calibrator_for(model: str | None, directory: Path = ARTIFACT_DIR) -> Calibrator:
    """Rules calibrator when no model is active; the model's own map when it has one;
    otherwise the conservative, uncalibrated default."""
    if model is None:
        return default_calibrator()
    artifact = load_artifact(model, directory)
    if artifact is None:
        return DefaultCalibrator()
    return IsotonicCalibrator(artifact.isotonic())


def strength_for(model: str, directory: Path = ARTIFACT_DIR) -> float:
    artifact = load_artifact(model, directory)
    if artifact is not None:
        return artifact.ai_strength
    return DEFAULT_STRENGTHS.get(model, FALLBACK_STRENGTH)


def policy_for(model: str, directory: Path = ARTIFACT_DIR) -> CategoryPolicy:
    artifact = load_artifact(model, directory)
    return artifact.category_policy if artifact is not None else CATEGORY_POLICY


def agreement_band_for(model: str, directory: Path = ARTIFACT_DIR) -> AgreementBand | None:
    artifact = load_artifact(model, directory)
    if artifact is None or artifact.agreement_band is None:
        return None
    return artifact.agreement_band.band()


def lowering_for(model: str, directory: Path = ARTIFACT_DIR) -> LoweringRule | None:
    """The dev-chosen safe-lowering rule of `model`, or None (the model may only raise)."""
    artifact = load_artifact(model, directory)
    if artifact is None or artifact.lowering is None:
        return None
    return artifact.lowering.rule()


def calibrated_for(model: str | None, directory: Path = ARTIFACT_DIR) -> str | None:
    """What the certainties are calibrated for: `rules`, a model name, or None (uncalibrated)."""
    if model is None:
        return RULES if default_calibrator().calibrated else None
    return model if load_artifact(model, directory) is not None else None


def fitted_models(directory: Path = ARTIFACT_DIR) -> list[str]:
    out = []
    for path in sorted(directory.glob("*.json")):
        try:
            out.append(str(json.loads(path.read_text(encoding="utf-8"))["model"]))
        except (OSError, ValueError, KeyError):
            continue
    return out


def save_artifact(artifact: ModelCalibration, directory: Path = ARTIFACT_DIR) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = artifact_path(artifact.model, directory)
    text = json.dumps(artifact.model_dump(), indent=2, ensure_ascii=False) + "\n"
    path.write_bytes(text.encode("utf-8"))  # LF on every platform
    load_artifact.cache_clear()
    return path
